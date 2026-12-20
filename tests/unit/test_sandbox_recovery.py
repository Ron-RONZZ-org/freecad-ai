"""Sandbox restore-hang recovery: phase handshake, process group, skip policy."""

import sys
import types
from unittest.mock import MagicMock, patch

import pytest

from freecad_ai.core import executor, sandbox_skips
from freecad_ai.core.executor import ExecutionResult
from freecad_ai.tools import freecad_tools as ft


@pytest.fixture(autouse=True)
def _reset_skips():
    sandbox_skips.reset_session_policy()
    yield
    sandbox_skips.reset_session_policy()


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _NeverProc:
    pid = 4242

    def __init__(self):
        self.returncode = None

    def poll(self):
        return None

    def wait(self, timeout=None):
        self.returncode = 0
        return 0

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9


class TestWaitForSandboxPhases:
    def test_timeout_before_ready_is_a_restore_hang(self, tmp_path):
        clock = _Clock()
        proc = _NeverProc()
        phase, restore_timeout = executor._wait_for_sandbox(
            proc, str(tmp_path / "missing.ready"), timeout=5,
            clock=clock, sleep=clock.sleep)
        assert phase == "restore"
        assert restore_timeout == 5

    def test_timeout_after_ready_is_a_code_timeout(self, tmp_path):
        clock = _Clock()
        proc = _NeverProc()
        ready = tmp_path / "copy.ready"
        ready.write_text("ready\n")
        phase, restore_timeout = executor._wait_for_sandbox(
            proc, str(ready), timeout=5, clock=clock, sleep=clock.sleep)
        assert phase == "code"
        assert restore_timeout == 5
        # The code phase got its own full timeout after the ready marker.
        assert clock.t >= 5

    def test_restore_budget_is_capped_below_a_long_code_timeout(self, tmp_path):
        clock = _Clock()
        proc = _NeverProc()
        phase, restore_timeout = executor._wait_for_sandbox(
            proc, str(tmp_path / "missing.ready"), timeout=120,
            clock=clock, sleep=clock.sleep)
        assert phase == "restore"
        assert restore_timeout == executor._SANDBOX_RESTORE_TIMEOUT

    def test_wait_hook_runs_while_waiting(self, tmp_path):
        class _QuickProc:
            pid = 1

            def __init__(self):
                self._polls = 3
                self.returncode = None

            def poll(self):
                if self._polls <= 0:
                    self.returncode = 0
                    return 0
                self._polls -= 1
                return None

        calls = []
        clock = _Clock()
        phase, _ = executor._wait_for_sandbox(
            _QuickProc(), str(tmp_path / "r.ready"), timeout=5,
            wait_hook=lambda: calls.append(1),
            clock=clock, sleep=clock.sleep)
        assert phase is None
        assert len(calls) >= 2


class _SimpleProc:
    pid = 1
    returncode = None


class TestRestoreTimeoutReporting:
    def _run(self, monkeypatch, phase):
        monkeypatch.setattr(executor, "_find_freecad_cmd", lambda: "/bin/true")
        monkeypatch.setattr(
            executor, "_wait_for_sandbox",
            lambda *a, **k: (phase, 12))
        monkeypatch.setattr(executor, "terminate_process_group", lambda proc: None)
        fake = _SimpleProc()
        with patch.object(executor.subprocess, "Popen", return_value=fake):
            return executor._sandbox_test("print(1)", timeout=30)

    def test_restore_hang_is_not_reported_as_a_code_timeout(self, monkeypatch):
        ok, msg = self._run(monkeypatch, "restore")
        assert ok is False
        assert msg.startswith(executor.SANDBOX_RESTORE_TIMEOUT_PREFIX)
        assert "NOT run" in msg
        assert "code timed out" not in msg
        assert executor._is_sandbox_restore_timeout(msg)

    def test_code_timeout_message_kept(self, monkeypatch):
        ok, msg = self._run(monkeypatch, "code")
        assert ok is False
        assert msg == "Sandbox: code timed out after 30 seconds"
        assert not executor._is_sandbox_restore_timeout(msg)

    def test_timed_out_child_is_killed_by_process_group(self, monkeypatch):
        killed = []
        monkeypatch.setattr(executor, "_find_freecad_cmd", lambda: "/bin/true")
        monkeypatch.setattr(executor, "_wait_for_sandbox", lambda *a, **k: ("code", 12))
        monkeypatch.setattr(executor, "terminate_process_group", killed.append)
        proc = _SimpleProc()
        with patch.object(executor.subprocess, "Popen", return_value=proc):
            executor._sandbox_test("print(1)", timeout=30)
        assert killed == [proc]


class TestHarnessReadyMarker:
    def test_ready_marker_is_written_before_user_code(self):
        src = executor._build_child_script(
            "MY_UNIQUE_USER_CODE = 1", document_path=None,
            result_path="/tmp/r.json", mode="sandbox",
            ready_path="/tmp/r.ready")
        assert "/tmp/r.ready" in src
        ready = src.index("/tmp/r.ready")
        begin = src.index("__FCAI_USER_CODE_BEGIN__")
        user = src.index("MY_UNIQUE_USER_CODE")
        assert ready < begin < user


class TestTechDrawRestoreGuard:
    @pytest.mark.parametrize("mode", ["sandbox", "headless"])
    def test_document_open_disables_techdraw_auto_update_first(self, mode):
        # A KeepUpdated TechDraw page re-projects every view on restore
        # (DrawPage::onDocumentRestored -> updateAllViews), synchronously in
        # headless console mode. Gate the update off before opening the copy.
        src = executor._build_child_script(
            "pass", document_path="/s/main.FCStd",
            result_path="/tmp/r.json", mode=mode)
        guard = src.index("GlobalUpdateDrawings")
        assert "_fcai_td.SetBool('GlobalUpdateDrawings', False)" in src
        assert "_fcai_td.SetBool('AllowPageOverride', False)" in src
        assert src.index("AllowPageOverride") > guard
        assert guard < src.index("App.openDocument('/s/main.FCStd')")

    def test_new_document_does_not_touch_techdraw_prefs(self):
        src = executor._build_child_script(
            "pass", document_path=None, result_path="/tmp/r.json",
            mode="sandbox")
        assert "GlobalUpdateDrawings" not in src


class _Doc:
    def __init__(self, path=None, name="Doc", label="WaterCup"):
        self.Name = name
        self.Label = label
        self.FileName = str(path) if path else ""
        self.transactions = []

    def openTransaction(self, name):
        self.transactions.append(("open", name))

    def commitTransaction(self):
        self.transactions.append(("commit", ""))

    def abortTransaction(self):
        self.transactions.append(("abort", ""))

    def recompute(self, *a, **k):
        pass


def _freecad_modules(doc):
    app = MagicMock()
    app.getDocument.return_value = doc
    app.ActiveDocument = doc
    return {"FreeCAD": app, "FreeCADGui": MagicMock()}


class TestDocumentSkipPolicy:
    def test_approval_is_session_only_and_keyed_by_resolved_path(self, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("x")
        doc = _Doc(path)
        assert not sandbox_skips.is_skip_approved(doc)
        key = sandbox_skips.approve_skip(doc, "WaterCup")
        assert key == sandbox_skips.document_key(doc)
        assert sandbox_skips.is_skip_approved(doc)
        assert sandbox_skips.approved_label(doc) == "WaterCup"
        sandbox_skips.revoke_skip(doc)
        assert not sandbox_skips.is_skip_approved(doc)

    def test_unsaved_document_key_uses_name(self):
        doc = _Doc(None, name="Unnamed")
        assert sandbox_skips.document_key(doc) == "unsaved:Unnamed"
        sandbox_skips.approve_skip(doc)
        assert sandbox_skips.is_skip_approved(doc)

    def test_approved_skip_bypasses_only_the_sandbox(self, monkeypatch, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("x")
        doc = _Doc(path)
        sandbox_skips.approve_skip(doc)
        with patch("freecad_ai.core.executor._sandbox_test",
                   side_effect=AssertionError("sandbox must be skipped")), \
                patch("freecad_ai.core.executor._make_sandbox_copy",
                      side_effect=AssertionError("copy must be skipped")), \
                patch("freecad_ai.core.active_document.get_synced_active_document",
                      return_value=doc), \
                patch("freecad_ai.core.active_document.resolve_active_document",
                      return_value=doc), \
                patch("freecad_ai.core.active_document.refresh_gui_for_document"), \
                patch.dict(sys.modules, _freecad_modules(doc)):
            result = executor.execute_code("x = 1", timeout=5)
        assert result.success, result.stderr
        assert result.sandbox_skipped is True
        assert result.sandbox_restore_failed is False
        # Layer 3/4 still ran.
        assert any(tx[0] == "open" for tx in doc.transactions)

    def test_restore_hang_is_cached_and_does_not_repeat(self, monkeypatch, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("x")
        doc = _Doc(path)
        copy_path = tmp_path / "copy.FCStd"
        copy_path.write_text("x")
        calls = {"copy": 0, "sandbox": 0}

        def fake_copy(_doc):
            calls["copy"] += 1
            return str(copy_path), None, []

        def fake_sandbox(code, timeout=15, document_path=None, **kwargs):
            calls["sandbox"] += 1
            return False, executor._restore_timeout_error(15)

        with patch("freecad_ai.core.executor._make_sandbox_copy",
                   side_effect=fake_copy), \
                patch("freecad_ai.core.executor._sandbox_test",
                      side_effect=fake_sandbox), \
                patch("freecad_ai.core.active_document.get_synced_active_document",
                      return_value=doc):
            first = executor.execute_code("x = 1", timeout=5)
            second = executor.execute_code("x = 1", timeout=5)

        assert not first.success and first.sandbox_restore_failed is True
        assert first.stderr.startswith(executor.SANDBOX_RESTORE_TIMEOUT_PREFIX)
        assert not second.success and second.sandbox_restore_failed is True
        assert second.stderr == first.stderr
        assert calls == {"copy": 1, "sandbox": 1}, (
            "the circuit breaker must not copy/open the document again")

    def test_revision_change_gets_a_fresh_attempt(self, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("a")
        doc = _Doc(path)
        sandbox_skips.record_restore_failure(doc, "hung")
        assert sandbox_skips.restore_failure_message(doc) == "hung"
        path.write_text("changed and longer")
        assert sandbox_skips.restore_failure_message(doc) is None

    def test_approval_clears_recorded_failure(self, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("a")
        doc = _Doc(path)
        sandbox_skips.record_restore_failure(doc, "hung")
        sandbox_skips.approve_skip(doc)
        assert sandbox_skips.restore_failure_message(doc) is None


class TestToolResultCarriesSandboxState:
    def test_restore_failure_is_flagged_without_auto_approval(self, monkeypatch, tmp_path):
        path = tmp_path / "part.FCStd"
        path.write_text("x")
        doc = _Doc(path)
        result = ExecutionResult(
            success=False, stdout="", stderr=executor._restore_timeout_error(15),
            code="x = 1", sandbox_restore_failed=True)
        with patch.object(ft, "execute_code", return_value=result), \
                patch("freecad_ai.core.active_document.resolve_active_document",
                      return_value=doc):
            out = ft._handle_execute_code("x = 1")
        assert out.success is False
        assert out.data["sandbox_restore_failed"] is True
        assert out.data["document_key"] == sandbox_skips.document_key(doc)
        assert not sandbox_skips.is_skip_approved(doc), (
            "a tool result alone must never approve skipping the pre-check")

    def test_skipped_precheck_is_announced(self, monkeypatch, tmp_path):
        doc = _Doc(tmp_path / "part.FCStd")
        result = ExecutionResult(
            success=True, stdout="1\n", stderr="", code="print(1)",
            sandbox_skipped=True)
        with patch.object(ft, "execute_code", return_value=result), \
                patch("freecad_ai.core.active_document.resolve_active_document",
                      return_value=doc):
            out = ft._handle_execute_code("print(1)")
        assert out.success is True
        assert "Sandbox pre-check skipped" in out.output
        assert out.data["sandbox_skipped"] is True
