"""StoragePage: paths and retention policy, plus chat-history migration."""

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

from freecad_ai.config import AppConfig  # noqa: E402
from freecad_ai.ui.settings_pages import storage_page as sp  # noqa: E402
from freecad_ai.ui.settings_pages.storage_page import StoragePage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


@pytest.fixture
def page(qapp, tmp_config_dir):
    p = StoragePage()
    yield p
    p.deleteLater()


def _group_of(widget):
    w = widget.parent()
    while w is not None and not isinstance(w, QtWidgets.QGroupBox):
        w = w.parent()
    return w.title() if w is not None else None


def test_group_boxes_in_order(page):
    titles = [g.title() for g in page.findChildren(QtWidgets.QGroupBox)]
    assert titles == ["Path", "Retention policy"]


def test_path_fields_live_in_path_group(page):
    for w in (page.chat_history_edit, page.export_dir_edit,
              page.session_log_edit):
        assert _group_of(w) == "Path"


_RETENTION = {
    "max_saved_conversations": "conversations_keep_spin",
    "max_session_logs": "session_logs_keep_spin",
    "max_backups": "backups_keep_spin",
    "max_retention_age_days": "retention_days_spin",
}


def test_retention_lives_in_retention_policy(page):
    for attr in _RETENTION.values():
        assert _group_of(getattr(page, attr)) == "Retention policy"


def test_retention_shows_the_config(page):
    cfg = AppConfig(max_saved_conversations=50, max_session_logs=20,
                    max_backups=10, max_retention_age_days=90)
    page.load(cfg)
    for key, attr in _RETENTION.items():
        assert getattr(page, attr).value() == getattr(cfg, key)


def test_zero_reads_as_keep_all(page):
    page.load(AppConfig())
    for attr in _RETENTION.values():
        spin = getattr(page, attr)
        assert spin.value() == 0
        assert spin.minimum() == 0
        assert spin.specialValueText()


def test_retention_edits_write_only_what_changed(page):
    page.load(AppConfig())
    page.backups_keep_spin.setValue(5)
    page.retention_days_spin.setValue(30)
    target = AppConfig(max_saved_conversations=7)
    page.apply_to(target)
    assert target.max_backups == 5
    assert target.max_retention_age_days == 30
    assert target.max_saved_conversations == 7
    assert target.max_session_logs == 0


def test_paths_round_trip(page):
    page.load(AppConfig())
    page.chat_history_edit.setText("/data/chats")
    page.export_dir_edit.setText("/data/export")
    page.session_log_edit.setText("/data/logs")
    target = AppConfig()
    page.apply_to(target)
    assert target.chat_history_dir == "/data/chats"
    assert target.export_dir == "/data/export"
    assert target.session_log_dir == "/data/logs"


def test_untouched_load_is_clean_and_shows_nothing(page):
    page.load(AppConfig())
    assert page.chat_history_edit.text() == ""
    assert page.export_dir_edit.text() == ""
    assert page.session_log_edit.text() == ""
    assert page.is_dirty() is False


def test_blank_value_clears_the_override(page):
    cfg = AppConfig(chat_history_dir="/data/chats",
                    export_dir="/data/export",
                    session_log_dir="/data/logs")
    page.load(cfg)
    page.chat_history_edit.setText("   ")
    page.export_dir_edit.setText(" ")
    page.session_log_edit.setText("")
    target = AppConfig(chat_history_dir="/data/chats",
                       export_dir="/data/export",
                       session_log_dir="/data/logs")
    page.apply_to(target)
    assert target.chat_history_dir == ""
    assert target.export_dir == ""
    assert target.session_log_dir == ""


class TestChatHistoryMoveOnSave:
    def test_changing_path_moves_old_conversations(self, page, tmp_path,
                                                   monkeypatch, tmp_config_dir):
        from freecad_ai.config import conversations_dir, conversations_dir_for
        old_dir = conversations_dir_for("")
        os.makedirs(old_dir, exist_ok=True)
        src = os.path.join(old_dir, "conv_old.json")
        with open(src, "w") as f:
            f.write("{}")
        new_dir = tmp_path / "moved-chats"
        shown = []
        monkeypatch.setattr(sp.QMessageBox, "information",
                            lambda *a, **k: shown.append(a))
        monkeypatch.setattr(sp.QMessageBox, "warning",
                            lambda *a, **k: shown.append(("warn",) + a))
        cfg = AppConfig()
        page.load(cfg)
        page.chat_history_edit.setText(str(new_dir))
        page.apply_to(cfg)
        page.after_save(cfg)
        assert os.path.isfile(str(new_dir / "conv_old.json"))
        assert not os.path.exists(src)
        assert shown
        assert os.path.abspath(conversations_dir(cfg)) == str(new_dir)

    def test_unchanged_path_does_nothing(self, page, monkeypatch):
        calls = []
        monkeypatch.setattr(sp, "QMessageBox", QtWidgets.QMessageBox)
        cfg = AppConfig()
        page.load(cfg)
        page.after_save(cfg)
        assert not calls
