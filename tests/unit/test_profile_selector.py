"""Profile management: rename cascades, delete never orphans, list order,
editing vs. the default profile, and the working-copy boundary (#75, #99).

The ordered profile list lives on ProfilePage. Its order is the fallback
order, and the top profile is the default (chat) profile (#104 successor).
"""

import copy
import os
import types
from unittest import mock
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtWidgets
except ImportError:
    try:
        from PySide2 import QtWidgets
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.config import (  # noqa: E402
    AppConfig,
    PROVIDER_PRESETS,
    ProviderConfig,
)
from freecad_ai.llm.providers import get_provider_names  # noqa: E402
import freecad_ai.ui.settings_pages.profile_page as pg  # noqa: E402
from freecad_ai.ui.settings_pages.profile_page import ProfilePage  # noqa: E402
from freecad_ai.ui.settings_pages.utility_page import UtilityPage  # noqa: E402
from freecad_ai.ui.settings_dialog import SettingsDialog  # noqa: E402
from freecad_ai.ui.settings_pages.provider_page import ProviderPage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _cfg():
    cfg = AppConfig()
    cfg.profiles = {
        "cloud": ProviderConfig(name="anthropic", model="claude-sonnet-4-6"),
        "local": ProviderConfig(name="ollama", model="qwen3:8b",
                                base_url="http://localhost:11434/v1"),
    }
    cfg.active_profile = "cloud"
    return cfg


@pytest.fixture
def page(qapp):
    p = ProfilePage()
    yield p
    p.deleteLater()


class TestRenameCascade:
    def test_profile_is_renamed(self, page):
        page.load(_cfg())
        page._rename_profile("local", "ollama-local")
        assert set(page.profiles()) == {"cloud", "ollama-local"}

    def test_settings_travel_with_the_name(self, page):
        page.load(_cfg())
        page._rename_profile("local", "ollama-local")
        assert page.profiles()["ollama-local"].model == "qwen3:8b"

    def test_active_profile_follows(self, page):
        page.load(_cfg())
        page._rename_profile("cloud", "anthropic-main")
        assert page.active_label() == "anthropic-main"

    def test_ordering_is_preserved(self, page):
        page.load(_cfg())
        page._rename_profile("cloud", "zzz")
        assert list(page.profiles()) == ["zzz", "local"]

    def test_collision_is_refused(self, page):
        page.load(_cfg())
        with pytest.raises(ValueError):
            page._rename_profile("local", "cloud")

    def test_empty_name_is_refused(self, page):
        page.load(_cfg())
        with pytest.raises(ValueError):
            page._rename_profile("local", "  ")

    def test_renaming_to_itself_is_a_no_op(self, page):
        page.load(_cfg())
        page._rename_profile("local", "local")
        assert set(page.profiles()) == {"cloud", "local"}

    def test_rename_signal_carries_both_names(self, page):
        seen = []
        page.profileRenamed.connect(lambda *a: seen.append(a))
        page.load(_cfg())
        page._rename_profile("local", "cheap")
        assert seen == [("local", "cheap")]

    def test_utility_mappings_follow_via_utility_page(self, page):
        """The dialog wires ProfilePage.profileRenamed to UtilityPage."""
        cfg = _cfg()
        cfg.utility_profiles = {"compaction": "local", "rerank": "local"}
        util = UtilityPage()
        try:
            page.load(cfg)
            util.load(cfg)
            page.profileRenamed.connect(util.on_profile_renamed)
            page._rename_profile("local", "cheap")
            assert util.utility_selection("compaction") == "cheap"
            assert util.utility_selection("rerank") == "cheap"
        finally:
            util.deleteLater()


class TestDelete:
    def test_profile_is_removed(self, page):
        page.load(_cfg())
        page._delete_profile("local")
        assert set(page.profiles()) == {"cloud"}

    def test_deleting_the_last_profile_is_refused(self, page):
        cfg = _cfg()
        del cfg.profiles["local"]
        page.load(cfg)
        with pytest.raises(ValueError):
            page._delete_profile("cloud")

    def test_deleting_the_default_profile_moves_it_to_the_next(self, page):
        page.load(_cfg())
        page._delete_profile("cloud")
        assert page.active_label() == "local"
        assert page.current_label() == "local"

    def test_deleting_an_unknown_profile_is_refused(self, page):
        page.load(_cfg())
        with pytest.raises(ValueError):
            page._delete_profile("nope")

    def test_utility_mapping_is_cleared_via_utility_page(self, page):
        cfg = _cfg()
        cfg.utility_profiles = {"compaction": "local"}
        util = UtilityPage()
        try:
            page.load(cfg)
            util.load(cfg)
            page.profileDeleted.connect(util.on_profile_deleted)
            page._delete_profile("local")
            assert util.utility_selection("compaction") == ""
        finally:
            util.deleteLater()


class TestWorkingCopy:
    def test_delete_leaves_the_config_object_untouched(self, page):
        cfg = _cfg()
        page.load(cfg)
        page._delete_profile("local")
        assert "local" in cfg.profiles
        assert "local" not in page.profiles()

    def test_a_field_edit_reaches_the_config_only_on_apply(self, page):
        cfg = _cfg()
        page.load(cfg)
        page.base_url_edit.setText("http://spark-2448:11434/v1")
        page.commit()
        assert cfg.profiles["cloud"].base_url != "http://spark-2448:11434/v1"
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].base_url == "http://spark-2448:11434/v1"

    def test_editing_a_profile_and_returning_keeps_the_edit(self, page):
        page.load(_cfg())
        page.select_profile("local")
        page.base_url_edit.setText("http://spark-2448:11434/v1")
        page.select_profile("cloud")
        assert page.base_url_edit.text() == "https://api.anthropic.com"
        page.select_profile("local")
        assert page.base_url_edit.text() == "http://spark-2448:11434/v1"

    def test_programmatic_provider_move_is_signal_guarded(self, page):
        """_show_profile must block the combo's signal or the preset handler
        overwrites the profile's URL with the vendor's default (#75)."""
        cfg = _cfg()
        cfg.profiles["local"].base_url = "u2"
        page.load(cfg, label="local")
        assert page.base_url_edit.text() == "u2"

    def test_selecting_a_profile_does_not_move_the_default(self, page):
        page.load(_cfg())
        page.select_profile("local")
        assert page.current_label() == "local"
        assert page.active_label() == "cloud"


class TestSelectionAndDefault:
    def test_the_new_profile_is_selected_for_editing(self, page):
        page.load(_cfg())
        page._on_profile_add()
        assert page.current_label() not in ("cloud", "local")
        assert page.current_label() in page.profiles()

    def test_adding_leaves_the_default_alone(self, page):
        page.load(_cfg())
        page._on_profile_add()
        assert page.active_label() == "cloud"

    def test_rename_keeps_the_selection_on_the_renamed_profile(self, page,
                                                             monkeypatch):
        page.load(_cfg(), label="local")
        monkeypatch.setattr(pg, "QInputDialog", types.SimpleNamespace(
            getText=lambda *a, **k: ("cheap", True)))
        page._on_profile_rename()
        assert page.current_label() == "cheap"
        assert page.active_label() == "cloud"

    def test_list_marks_the_default_profile(self, page):
        page.load(_cfg())
        texts = [page.profile_list.item(i).text()
                 for i in range(page.profile_list.count())]
        assert texts == ["cloud (default)", "local"]

    def test_the_default_marker_is_translated(self, page, monkeypatch):
        monkeypatch.setattr(pg, "translate", lambda c, t: {
            ("SettingsDialog", "{} (default)"): "{} (Standard)"}.get((c, t), t))
        page.load(_cfg())
        assert page.profile_list.item(0).text() == "cloud (Standard)"


def _fake_save_dialog():
    """MagicMock fake for SettingsDialog._save orchestration."""
    fake = MagicMock()
    fake.accept = lambda: None
    fake._pages.return_value = ()
    fake._remember_size.return_value = False
    return fake


class TestSaveHandsTheProfilesToThePage:
    def test_save_commits_confirms_then_applies(self, monkeypatch):
        cfg = AppConfig()
        monkeypatch.setattr(
            "freecad_ai.ui.settings_dialog.get_config", lambda: cfg)
        monkeypatch.setattr(
            "freecad_ai.ui.settings_dialog.save_current_config", lambda: None)
        fake = MagicMock()
        fake.accept = lambda: None
        fake._confirm_incomplete_profiles.return_value = True
        order = []
        fake.profile_page._commit_current.side_effect = (
            lambda: order.append("commit"))
        fake._confirm_incomplete_profiles.side_effect = (
            lambda profiles: order.append("confirm") or True)
        fake.profile_page.apply_to.side_effect = (
            lambda c: order.append("apply"))
        SettingsDialog._save(fake)
        assert order == ["commit", "confirm", "apply"]
        fake.profile_page.apply_to.assert_called_once_with(cfg)

    def test_a_declined_confirmation_writes_nothing(self, monkeypatch):
        cfg = AppConfig()
        monkeypatch.setattr(
            "freecad_ai.ui.settings_dialog.get_config", lambda: cfg)
        fake = MagicMock()
        fake._confirm_incomplete_profiles.return_value = False
        SettingsDialog._save(fake)
        fake.profile_page.apply_to.assert_not_called()

    def test_load_from_config_loads_the_profile_page(self, monkeypatch):
        cfg = _cfg()
        fake = MagicMock()
        fake._pages = lambda: SettingsDialog._pages(fake)
        monkeypatch.setattr(
            "freecad_ai.ui.settings_dialog.get_config", lambda: cfg)
        SettingsDialog._load_from_config(fake)
        fake.profile_page.load.assert_called_once_with(cfg)


class TestParamsTableShowsOnlyTheProfile:
    def test_profile_params_are_shown(self, page):
        cfg = _cfg()
        prof = cfg.profiles["cloud"]
        prof.params = {"temperature": 0.9, "top_p": 0.5}
        page.load(cfg)
        assert page._read_model_params_table() == {
            "temperature": 0.9, "top_p": 0.5}

    def test_legacy_model_params_never_reach_the_table(self, page):
        cfg = _cfg()
        prof = cfg.profiles["cloud"]
        prof.params = {"temperature": 0.9}
        cfg.model_params = {prof.model: {"temperature": 0.1, "max_tokens": 999}}
        page.load(cfg)
        assert page._read_model_params_table() == {"temperature": 0.9}

    def test_a_removed_row_stays_removed_after_apply(self, page):
        cfg = _cfg()
        cfg.profiles["cloud"].params = {"temperature": 0.9}
        page.load(cfg)
        page._load_model_params_table(cfg.profiles["cloud"].model, cfg,
                                      cfg.profiles["cloud"])
        page.model_params_table.setRowCount(0)
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].params == {}

    def test_a_param_edit_reaches_the_profile(self, page):
        cfg = _cfg()
        page.load(cfg)
        page.model_params_table.item(0, 1).setText("0.7")
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].params["temperature"] == 0.7


class TestOnModelChangedDoesNotMutateLiveConfig:
    def test_stashes_into_profile_not_live_config(self, page):
        cfg = _cfg()
        cfg.model_params = {"claude-sonnet-4-6": {"temperature": 0.1}}
        page.load(cfg)
        page._loaded_params = {"temperature": 0.2}
        page.model_params_table.item(0, 1).setText("0.42")
        page._on_model_changed("new-model-name")
        assert cfg.model_params == {"claude-sonnet-4-6": {"temperature": 0.1}}
        assert page.profiles()["cloud"].params == {"temperature": 0.42}
        assert page._last_model_name == "new-model-name"


class TestTestConnectionKeyResolution:
    def _capture(self, monkeypatch, captured):
        def fake_thread(provider_name, base_url, api_key, model,
                        model_params, **kwargs):
            captured["api_key"] = api_key
            return MagicMock()
        monkeypatch.setattr(pg, "_TestConnectionThread", fake_thread)

    def test_profile_key_wins_over_provider_keys(self, page, monkeypatch):
        cfg = _cfg()
        cfg.provider_keys = {"anthropic": "vendor-default"}
        cfg.profiles["cloud"].api_key = "profile-key"
        captured = {}
        self._capture(monkeypatch, captured)
        page.load(cfg)
        page._test_connection()
        assert captured["api_key"] == "profile-key"

    def test_blank_profile_key_falls_back_to_provider_keys(self, page,
                                                           monkeypatch):
        cfg = _cfg()
        cfg.provider_keys = {"anthropic": "vendor-default"}
        monkeypatch.setattr(pg, "get_config", lambda: cfg)
        captured = {}
        self._capture(monkeypatch, captured)
        page.load(cfg)
        page._test_connection()
        assert captured["api_key"] == "vendor-default"

    def test_both_blank_yields_empty_string(self, page, monkeypatch):
        cfg = _cfg()
        cfg.provider_keys = {}
        monkeypatch.setattr(pg, "get_config", lambda: cfg)
        captured = {}
        self._capture(monkeypatch, captured)
        page.load(cfg)
        page._test_connection()
        assert captured["api_key"] == ""
