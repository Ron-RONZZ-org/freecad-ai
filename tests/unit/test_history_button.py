"""The chat dock's History button opens the configured chat history folder."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtCore
except ImportError:
    from PySide2 import QtCore  # noqa: F401

from freecad_ai.config import AppConfig  # noqa: E402
import freecad_ai.config as config_mod  # noqa: E402
from freecad_ai.ui import chat_widget as cw  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from freecad_ai.ui.compat import QtWidgets
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def test_history_button_opens_the_default_folder(qapp, tmp_config_dir,
                                                 monkeypatch):
    opened = []
    monkeypatch.setattr(cw.QtGui.QDesktopServices, "openUrl",
                        lambda url: opened.append(url) or True)
    monkeypatch.setattr(config_mod, "_config", AppConfig())
    text = type("W", (), {"_append_html": lambda self, h: None})()
    cw.ChatDockWidget._open_history_folder(text)
    assert opened
    assert opened[0].toLocalFile() == config_mod.CONVERSATIONS_DIR
    assert os.path.isdir(config_mod.CONVERSATIONS_DIR)


def test_history_button_opens_the_configured_folder(qapp, tmp_config_dir,
                                                    monkeypatch, tmp_path):
    custom = str(tmp_path / "chats")
    monkeypatch.setattr(config_mod, "_config",
                        AppConfig(chat_history_dir=custom))
    opened = []
    monkeypatch.setattr(cw.QtGui.QDesktopServices, "openUrl",
                        lambda url: opened.append(url) or True)
    text = type("W", (), {"_append_html": lambda self, h: None})()
    cw.ChatDockWidget._open_history_folder(text)
    assert opened[0].toLocalFile() == custom
    assert os.path.isdir(custom)


def test_failed_open_warns_with_the_path(qapp, tmp_config_dir, monkeypatch,
                                         tmp_path):
    custom = str(tmp_path / "chats")
    monkeypatch.setattr(config_mod, "_config",
                        AppConfig(chat_history_dir=custom))
    monkeypatch.setattr(cw.QtGui.QDesktopServices, "openUrl",
                        lambda url: False)
    warned = []
    monkeypatch.setattr(cw.QtWidgets.QMessageBox, "warning",
                        lambda *a, **k: warned.append(a))
    text = type("W", (), {"_append_html": lambda self, h: None})()
    cw.ChatDockWidget._open_history_folder(text)
    assert warned and custom in " ".join(str(x) for x in warned[0])
