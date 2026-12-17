"""Settings dialog Export / Import / Restore default buttons."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtWidgets
except ImportError:
    try:
        from PySide2 import QtWidgets
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

import freecad_ai.config as config_mod  # noqa: E402
import freecad_ai.ui.settings_dialog as sd  # noqa: E402
from freecad_ai.config import ProviderConfig  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


@pytest.fixture
def cfg(tmp_config_dir):
    c = config_mod.get_config()
    c.profiles = {
        "main": ProviderConfig(name="anthropic", api_key="sk-secret",
                               model="m1"),
    }
    c.active_profile = "main"
    c.max_tokens = 1234
    c.mcp_servers = [{"name": "srv", "command": "x", "args": []}]
    c.mcp_server_port = 3456
    c.mcp_server_auth_token = "mcp-token"
    config_mod.save_current_config()
    return c


@pytest.fixture
def calls(monkeypatch):
    log = []
    monkeypatch.setattr(sd, "save_current_config", lambda: log.append("save"))
    monkeypatch.setattr(sd, "notify_config_changed",
                        lambda: log.append("notify"))
    return log


@pytest.fixture
def dialog(qapp, cfg, calls):
    d = sd.SettingsDialog()
    yield d
    d.deleteLater()


def _no_box(monkeypatch):
    seen = []
    monkeypatch.setattr(sd.QMessageBox, "information",
                        lambda *a, **k: seen.append(("info", a)))
    monkeypatch.setattr(sd.QMessageBox, "critical",
                        lambda *a, **k: seen.append(("crit", a)))
    return seen


def test_export_writes_a_credential_free_file(dialog, cfg, tmp_path,
                                              monkeypatch):
    seen = _no_box(monkeypatch)
    path = tmp_path / "out.json"
    monkeypatch.setattr(sd.QFileDialog, "getSaveFileName",
                        lambda *a, **k: (str(path), ""))
    dialog._export_settings()
    data = json.loads(path.read_text())
    assert data["profiles"]["main"]["api_key"] == ""
    assert data["mcp_server_auth_token"] == ""
    assert any(kind == "info" for kind, _ in seen)


def test_import_replaces_settings_and_keeps_local_credentials(
        dialog, cfg, calls, tmp_path, monkeypatch):
    _no_box(monkeypatch)
    path = tmp_path / "in.json"
    path.write_text(json.dumps({
        "profiles": {"fresh": {"name": "openai", "api_key": "leaked"}},
        "active_profile": "fresh",
        "max_tokens": 777,
    }))
    monkeypatch.setattr(sd.QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(path), ""))
    dialog._import_settings()
    live = config_mod.get_config()
    assert list(live.profiles) == ["fresh"]
    assert live.profiles["fresh"].api_key == ""
    assert live.max_tokens == 777
    assert calls == ["save", "notify"]
    # The dialog reloaded its pages from the new config.
    assert dialog.behavior_page.max_tokens_spin.value() == 777
    assert dialog.profile_page.current_label() == "fresh"


def test_import_error_warns_and_changes_nothing(dialog, cfg, calls,
                                                tmp_path, monkeypatch):
    seen = _no_box(monkeypatch)
    path = tmp_path / "bad.json"
    path.write_text("{bad")
    monkeypatch.setattr(sd.QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(path), ""))
    dialog._import_settings()
    assert calls == []
    assert config_mod.get_config().max_tokens == 1234
    assert any(kind == "crit" for kind, _ in seen)


def test_restore_default_asks_with_the_exact_warning_and_defaults_to_no(
        dialog, cfg, calls, monkeypatch):
    asked = {}

    def _question(*a, **k):
        asked["args"] = a
        return sd.QMessageBox.No

    monkeypatch.setattr(sd.QMessageBox, "question", _question)
    dialog._restore_default_settings()
    text = " ".join(str(x) for x in asked["args"])
    assert ("You are about to restore all settings to default. This cannot "
            "be undone. You are strongly encouraged to export current "
            "setting first in case of later regret.") in text
    assert calls == []
    assert config_mod.get_config().max_tokens == 1234


def test_restore_default_resets_settings_but_keeps_connections(
        dialog, cfg, calls, monkeypatch):
    _no_box(monkeypatch)
    monkeypatch.setattr(sd.QMessageBox, "question",
                        lambda *a, **k: sd.QMessageBox.Yes)
    dialog._restore_default_settings()
    live = config_mod.get_config()
    assert live.max_tokens == config_mod.AppConfig().max_tokens
    assert list(live.profiles) == ["main"]
    assert live.profiles["main"].api_key == "sk-secret"
    assert live.mcp_servers == [{"name": "srv", "command": "x", "args": []}]
    assert live.mcp_server_port == 3456
    assert live.mcp_server_auth_token == "mcp-token"
    assert calls == ["save", "notify"]


def test_buttons_sit_left_of_save(dialog):
    layout = dialog.save_btn.parentWidget().layout()
    # The command row is the last layout in the dialog's outer layout.
    outer = dialog.layout()
    row = outer.itemAt(outer.count() - 1).layout()
    widgets = [row.itemAt(i).widget() for i in range(row.count())
               if row.itemAt(i).widget() is not None]
    assert widgets[-2:] == [dialog.save_btn, dialog.cancel_btn]
    assert widgets[-5:-2] == [dialog.export_btn, dialog.import_btn,
                              dialog.restore_default_btn]
