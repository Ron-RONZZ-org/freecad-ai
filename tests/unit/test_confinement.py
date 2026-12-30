"""Workspace confinement for model-supplied code (core.confinement).

The audit hook is process-wide once installed; every test that relies on an
unconfined state runs with FREECAD_MCP_WORKSPACE_DIR unset, which makes the
hook a no-op.
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading

import pytest

from freecad_ai.core import confinement
from freecad_ai.core.confinement import (
    ConfinementError,
    apply_server_policy,
    child_guard_import,
    confine,
    confine_from_env,
    workspace_root,
)
from freecad_ai.tools.registry import (
    ToolDefinition,
    ToolParam,
    ToolRegistry,
    ToolResult,
)


def _tool(name: str) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=name,
        parameters=[ToolParam("x", "string", "x", required=False)],
        handler=lambda **_: ToolResult(success=True, output=""),
    )


@pytest.fixture(autouse=True)
def _clean_policy(monkeypatch):
    monkeypatch.delenv(confinement.ENV_VAR, raising=False)
    monkeypatch.setattr(confinement, "_default_policy", None)
    local = getattr(confinement._local, "stack", None)
    if local:
        local.clear()
    yield
    local = getattr(confinement._local, "stack", None)
    if local:
        local.clear()
    confinement._default_policy = None


def _set_workspace(monkeypatch, path):
    path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(confinement.ENV_VAR, str(path))
    return path


def test_workspace_root_unset_is_none():
    assert workspace_root() is None


def test_workspace_root_missing_raises(monkeypatch, tmp_path):
    monkeypatch.setenv(confinement.ENV_VAR, str(tmp_path / "nope"))
    with pytest.raises(ValueError):
        workspace_root()


def test_workspace_root_file_raises(monkeypatch, tmp_path):
    doc = tmp_path / "a.txt"
    doc.write_text("x")
    monkeypatch.setenv(confinement.ENV_VAR, str(doc))
    with pytest.raises(ValueError):
        workspace_root()


def test_apply_server_policy_drops_exec_tools_without_workspace():
    registry = ToolRegistry()
    for name in ("execute_code", "execute_code_headless", "run_macro",
                 "create_primitive"):
        registry.register(_tool(name))
    apply_server_policy(registry)
    names = {t.name for t in registry.list_tools()}
    assert names == {"create_primitive"}


def test_apply_server_policy_keeps_exec_tools_with_workspace(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    registry = ToolRegistry()
    for name in ("execute_code", "execute_code_headless", "run_macro"):
        registry.register(_tool(name))
    apply_server_policy(registry)
    assert {t.name for t in registry.list_tools()} == {
        "execute_code", "execute_code_headless", "run_macro"}


def test_confine_allows_write_inside_workspace(monkeypatch, tmp_path):
    ws = _set_workspace(monkeypatch, tmp_path / "ws")
    with confine():
        (ws / "inside.txt").write_text("ok")
        assert os.getcwd() == str(ws)
        open("relative.txt", "w").write("ok")
    assert (ws / "inside.txt").read_text() == "ok"
    assert (ws / "relative.txt").read_text() == "ok"


def test_confine_blocks_write_outside_workspace(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    outside = tmp_path / "outside.txt"
    with confine():
        with pytest.raises(ConfinementError):
            open(outside, "w").write("nope")
    assert not outside.exists()


def test_confine_blocks_remove_and_rename_outside(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    with confine():
        with pytest.raises(ConfinementError):
            os.remove(victim)
        with pytest.raises(ConfinementError):
            os.rename(victim, tmp_path / "moved.txt")
    assert victim.exists()


def test_confine_allows_read_outside_workspace(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    with confine():
        with open("/etc/hostname") as handle:
            handle.read()


def test_confine_inactive_after_context(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    outside = tmp_path / "outside.txt"
    with confine():
        pass
    outside.write_text("allowed")
    assert outside.exists()


def test_confine_blocks_process_spawning(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    with confine():
        with pytest.raises(ConfinementError):
            os.system("true")
        with pytest.raises(ConfinementError):
            subprocess.Popen(["true"])


def test_confine_blocks_sockets_and_ctypes(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    import ctypes

    probe = socket.socket()
    try:
        with confine():
            with pytest.raises(ConfinementError):
                probe.connect(("127.0.0.1", 1))
            with pytest.raises(ConfinementError):
                ctypes.CDLL("libc.so.6")
    finally:
        probe.close()


def test_nested_confine_keeps_policy_after_inner_exit(monkeypatch, tmp_path):
    ws = _set_workspace(monkeypatch, tmp_path / "ws")
    outside = tmp_path / "outside.txt"
    with confine():
        with confine():
            (ws / "inner.txt").write_text("ok")
        with pytest.raises(ConfinementError):
            open(outside, "w").write("nope")
    assert (ws / "inner.txt").read_text() == "ok"


def test_child_policy_applies_to_every_thread(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    outside = tmp_path / "outside.txt"
    errors = []

    def worker():
        try:
            open(outside, "w").write("nope")
        except ConfinementError as error:
            errors.append(error)

    with confine_from_env():
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
    assert errors and not outside.exists()
    outside.write_text("allowed again outside the block")


def test_child_policy_is_scoped_to_its_block(monkeypatch, tmp_path):
    _set_workspace(monkeypatch, tmp_path / "ws")
    outside = tmp_path / "after.txt"
    with confine_from_env():
        with pytest.raises(ConfinementError):
            open(outside, "w").write("nope")
    outside.write_text("ok")
    assert outside.exists()


def test_child_guard_import_switches_on_env(monkeypatch, tmp_path):
    assert "nullcontext" in child_guard_import()
    _set_workspace(monkeypatch, tmp_path / "ws")
    guard = child_guard_import()
    assert "confine_from_env" in guard
    assert confinement.PKG_PARENT in guard


def test_child_script_embeds_guard(monkeypatch, tmp_path):
    from freecad_ai.core import executor

    (tmp_path / "ws").mkdir()
    monkeypatch.setenv(confinement.ENV_VAR, str(tmp_path / "ws"))
    script = executor._build_child_script(
        "x = 1", document_path=None, result_path=str(tmp_path / "r.json"),
        mode="headless")
    assert "confine_from_env" in script
    assert "with _fcai_confine():" in script

    monkeypatch.delenv(confinement.ENV_VAR, raising=False)
    script = executor._build_child_script(
        "x = 1", document_path=None, result_path=str(tmp_path / "r.json"),
        mode="headless")
    assert "nullcontext" in script

    monkeypatch.setenv(confinement.ENV_VAR, str(tmp_path / "ws"))
    sandbox = executor._build_child_script(
        "x = 1", document_path=None, result_path=str(tmp_path / "r.json"),
        mode="sandbox", ready_path=str(tmp_path / "r.ready"))
    assert "with _fcai_confine():" in sandbox
