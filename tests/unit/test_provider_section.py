"""ProfilePage and UtilityPage: the profile list/editor and utility routing.

Real widgets under offscreen Qt. Both pages edit private copies of the
config, so these tests never need a dialog or FreeCAD.
"""

import dataclasses
import os
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtWidgets
except ImportError:
    try:
        from PySide2 import QtWidgets
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.config import AppConfig, PROVIDER_PRESETS, ProviderConfig  # noqa: E402
from freecad_ai.llm.providers import get_provider_names  # noqa: E402
import freecad_ai.ui.settings_pages.profile_page as pg_mod  # noqa: E402
from freecad_ai.ui.settings_pages.profile_page import ProfilePage  # noqa: E402
from freecad_ai.ui.settings_pages.utility_page import UtilityPage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _cfg():
    cfg = AppConfig()
    cfg.profiles = {
        "cloud": ProviderConfig(
            name="anthropic", model="claude-sonnet-4-6", api_key="k1",
            params={"temperature": 0.2}, vision_detected=True,
            tools_detected=False, thinking_detected=True),
        "local": ProviderConfig(
            name="ollama", model="qwen3:8b",
            base_url="http://localhost:11434/v1", vision_override=False),
    }
    cfg.active_profile = "cloud"
    cfg.utility_profiles = {"rerank": "local"}
    return cfg


@pytest.fixture
def page(qapp):
    p = ProfilePage()
    yield p
    p.deleteLater()


@pytest.fixture
def utility(qapp):
    p = UtilityPage()
    yield p
    p.deleteLater()


def _as_dicts(profiles):
    return {k: dataclasses.asdict(v) for k, v in profiles.items()}


def _select(page, label):
    page.select_profile(label)


class TestRoundTrip:
    def test_an_edited_apply_is_lossless(self, page):
        """Including fields the page never shows: params, the three
        *_detected probe results and vision_override."""
        cfg = _cfg()
        page.load(cfg)
        page.base_url_edit.setText("http://edited/v1")
        out = AppConfig()
        page.apply_to(out)
        expected = _cfg()
        expected.profiles["cloud"].base_url = "http://edited/v1"
        assert _as_dicts(out.profiles) == _as_dicts(expected.profiles)
        assert out.active_profile == "cloud"

    def test_edits_stay_out_of_the_config_until_apply(self, page):
        cfg = _cfg()
        page.load(cfg)
        page.base_url_edit.setText("http://elsewhere/v1")
        page.commit()
        assert cfg.profiles["cloud"].base_url != "http://elsewhere/v1"

    def test_mutating_the_working_copy_leaves_cfg_alone(self, page):
        cfg = _cfg()
        page.load(cfg)
        page.profiles()["local"].base_url = "http://mutated:9999/v1"
        assert cfg.profiles["local"].base_url != "http://mutated:9999/v1"

    def test_apply_does_not_alias_the_scratch_copy(self, page):
        page.load(_cfg())
        page.base_url_edit.setText("http://edited/v1")
        out = AppConfig()
        page.apply_to(out)
        out.profiles["cloud"].model = "mutated"
        assert page.profiles()["cloud"].model == "claude-sonnet-4-6"

    def test_load_shows_the_active_profile(self, page):
        page.load(_cfg())
        assert page.current_label() == "cloud"
        assert page.model_edit.text() == "claude-sonnet-4-6"

    def test_load_can_show_a_named_profile(self, page):
        page.load(_cfg(), label="local")
        assert page.current_label() == "local"
        assert page.profile_list.currentRow() == 1

    def test_an_unknown_label_falls_back_to_active(self, page):
        page.load(_cfg(), label="gone")
        assert page.current_label() == "cloud"

    def test_the_provider_list_is_the_registry(self, page):
        assert page.provider_combo.count() == len(get_provider_names())


class TestDirty:
    def test_clean_before_load(self, page):
        assert page.is_dirty() is False

    def test_clean_after_load(self, page):
        page.load(_cfg())
        assert page.is_dirty() is False

    def test_selecting_another_profile_is_clean(self, page):
        page.load(_cfg())
        _select(page, "local")
        assert page.is_dirty() is False

    def test_a_field_edit_is_dirty(self, page):
        page.load(_cfg())
        page.base_url_edit.setText("http://elsewhere/v1")
        assert page.is_dirty() is True

    def test_a_reverted_edit_is_clean(self, page):
        page.load(_cfg())
        original = page.base_url_edit.text()
        page.base_url_edit.setText("http://elsewhere/v1")
        assert page.is_dirty() is True
        page.base_url_edit.setText(original)
        assert page.is_dirty() is False

    def test_new_is_dirty(self, page):
        page.load(_cfg())
        page._on_profile_add()
        assert page.is_dirty() is True

    def test_rename_is_dirty(self, page, monkeypatch):
        page.load(_cfg())
        monkeypatch.setattr(pg_mod, "QInputDialog", types.SimpleNamespace(
            getText=lambda *a, **k: ("renamed", True)))
        _select(page, "local")
        page._on_profile_rename()
        assert "renamed" in page.profiles()
        assert page.is_dirty() is True

    def test_delete_is_dirty(self, page, monkeypatch):
        page.load(_cfg(), label="local")
        monkeypatch.setattr(pg_mod, "QMessageBox", types.SimpleNamespace(
            question=lambda *a, **k: "yes", Yes="yes",
            warning=lambda *a, **k: None))
        page._on_profile_delete()
        assert "local" not in page.profiles()
        assert page.is_dirty() is True

    def test_setting_default_is_dirty(self, page):
        page.load(_cfg(), label="local")
        page._set_default("local")
        assert page.active_label() == "local"
        assert page.is_dirty() is True


class TestUnknownProvider:
    """Review Focus 1: a provider the combo cannot show must survive."""

    def _cfg(self):
        cfg = _cfg()
        cfg.profiles["cloud"].name = "futurevendor"
        return cfg

    def test_an_untouched_page_is_clean(self, page):
        page.load(self._cfg())
        assert page.is_dirty() is False

    def test_apply_keeps_the_name(self, page):
        page.load(self._cfg())
        page.base_url_edit.setText("http://edited/v1")
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].name == "futurevendor"
        assert out.profiles["cloud"].base_url == "http://edited/v1"

    def test_the_probe_results_survive(self, page):
        page.load(self._cfg())
        page.base_url_edit.setText("http://edited/v1")
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].vision_detected is True

    def test_a_real_choice_replaces_it(self, page):
        page.load(self._cfg())
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("ollama"))
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].name == "ollama"

    def test_the_stored_name_is_shown_not_the_first_provider(self, page):
        page.load(self._cfg())
        combo = page.provider_combo
        assert combo.currentIndex() == combo.count() - 1
        assert combo.currentText() == "futurevendor (unknown provider)"
        assert combo.currentData() == "futurevendor"
        assert combo.count() == len(get_provider_names()) + 1

    def test_a_known_profile_removes_the_temporary_item(self, page):
        page.load(self._cfg())
        _select(page, "local")
        assert page.provider_combo.count() == len(get_provider_names())
        assert page.provider_combo.currentText() != ""
        assert page.current_provider_name() == "ollama"

    def test_switching_back_and_forth_never_duplicates_it(self, page):
        page.load(self._cfg())
        for label in ("local", "cloud", "local", "cloud"):
            _select(page, label)
        assert page.provider_combo.count() == len(get_provider_names()) + 1
        texts = [page.provider_combo.itemText(i)
                 for i in range(page.provider_combo.count())]
        assert texts.count("futurevendor (unknown provider)") == 1

    def test_picking_the_first_provider_really_switches(self, page):
        page.load(self._cfg())
        first = get_provider_names()[0]
        page.provider_combo.setCurrentIndex(0)
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].name == first
        assert page.provider_combo.count() == len(get_provider_names())

    def test_the_real_pick_applies_the_preset(self, page):
        page.load(self._cfg())
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("ollama"))
        assert page.base_url_edit.text() == \
            PROVIDER_PRESETS["ollama"]["base_url"]

    def test_current_provider_name_is_empty_while_unknown(self, page):
        page.load(self._cfg())
        assert page.current_provider_name() == ""


class TestProbeResult:
    def test_it_lands_on_the_named_profile(self, page):
        page.load(_cfg())
        page.set_probe_result("local", vision=True, tools=True)
        prof = page.profiles()["local"]
        assert (prof.vision_detected, prof.tools_detected) == (True, True)
        assert prof.thinking_detected is None

    def test_false_is_recorded_not_skipped(self, page):
        page.load(_cfg())
        page.set_probe_result("cloud", vision=False)
        assert page.profiles()["cloud"].vision_detected is False

    def test_an_unknown_label_is_ignored(self, page):
        page.load(_cfg())
        page.set_probe_result("gone", vision=True)

    def test_it_stays_out_of_the_config_until_apply(self, page):
        cfg = _cfg()
        page.load(cfg)
        page.set_probe_result("local", vision=True)
        assert page.profiles()["local"].vision_detected is True
        assert cfg.profiles["local"].vision_detected is None

    def test_the_vision_row_refreshes_for_the_shown_profile(self, page):
        cfg = _cfg()
        cfg.profiles["cloud"].vision_detected = None
        page.load(cfg)
        assert "not tested" in page._vision_status_label.text()
        page.set_probe_result("cloud", vision=True)
        assert "auto-detected" in page._vision_status_label.text()

    def test_another_profiles_result_leaves_the_row_alone(self, page):
        page.load(_cfg())
        before = page._vision_status_label.text()
        page.set_probe_result("local", vision=True)
        assert page._vision_status_label.text() == before


class TestSignals:
    def _record(self, signal):
        seen = []
        signal.connect(lambda *a: seen.append(a))
        return seen

    def test_profile_shown_fires_on_load(self, page):
        seen = self._record(page.profileShown)
        page.load(_cfg())
        assert seen[-1][0].model == "claude-sonnet-4-6"

    def test_about_to_commit_fires_on_apply_with_the_shown_profile(self, page):
        page.load(_cfg())
        page.base_url_edit.setText("http://edited/v1")
        seen = self._record(page.aboutToCommit)
        page.apply_to(AppConfig())
        assert seen and seen[-1][0] is not None

    def test_about_to_commit_can_write_into_the_profile(self, page):
        page.load(_cfg())
        page.base_url_edit.setText("http://edited/v1")
        page.aboutToCommit.connect(
            lambda prof: setattr(prof, "params", {"top_p": 0.9}))
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].params == {"top_p": 0.9}

    def test_preset_applied_fires_on_a_user_switch(self, page):
        page.load(_cfg())
        seen = self._record(page.presetApplied)
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("ollama"))
        assert seen == [(PROVIDER_PRESETS["ollama"],)]

    def test_preset_applied_does_not_fire_on_load(self, page):
        seen = self._record(page.presetApplied)
        page.load(_cfg())
        page.load(_cfg(), label="local")
        assert seen == []

    def test_model_changed_carries_the_stripped_text(self, page):
        page.load(_cfg())
        seen = self._record(page.modelChanged)
        page.model_edit.setText("  other-model ")
        page.model_edit.editingFinished.emit()
        assert seen == [("other-model",)]


class TestRerankDefaults:
    """#10 at save time: a switch to a preset with default_rerank sets the
    reranker only while the live config is still at factory defaults."""

    GH = PROVIDER_PRESETS["github"]["default_rerank"]

    def _switch_to_github(self, page):
        page.load(_cfg())
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("github"))

    def test_untouched_reranker_takes_the_preset(self, page):
        self._switch_to_github(page)
        out = AppConfig()
        page.apply_to(out)
        assert out.rerank_method == self.GH["method"]
        assert out.rerank_top_n == self.GH["top_n"]

    def test_an_explicit_choice_survives(self, page):
        self._switch_to_github(page)
        out = AppConfig()
        out.rerank_method = "llm"
        page.apply_to(out)
        assert out.rerank_method == "llm"
        assert out.rerank_top_n == 15

    def test_a_changed_top_n_alone_counts_as_explicit(self, page):
        self._switch_to_github(page)
        out = AppConfig()
        out.rerank_top_n = 20
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 20)

    def test_no_switch_no_change(self, page):
        page.load(_cfg())
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 15)

    def test_last_switch_wins(self, page):
        self._switch_to_github(page)
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("ollama"))
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 15)

    def test_load_clears_the_record(self, page):
        self._switch_to_github(page)
        page.load(_cfg())
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 15)

    def _switch_local_to_github(self, page):
        page.load(_cfg(), label="local")        # a non-active profile
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("github"))
        assert page._pending_rerank == self.GH

    def test_deleting_the_switched_profile_drops_the_record(
            self, page, monkeypatch):
        self._switch_local_to_github(page)
        monkeypatch.setattr(pg_mod.QMessageBox, "question",
                            lambda *a, **k: pg_mod.QMessageBox.Yes)
        page._on_profile_delete()
        assert "local" not in page.profiles()
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 15)

    def test_renaming_the_switched_profile_keeps_the_record(
            self, page, monkeypatch):
        self._switch_local_to_github(page)
        monkeypatch.setattr(pg_mod.QInputDialog, "getText",
                            lambda *a, **k: ("gh", True))
        page._on_profile_rename()
        assert "gh" in page.profiles()
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == (
            self.GH["method"], self.GH["top_n"])

    def test_apply_consumes_the_record(self, page):
        self._switch_to_github(page)
        page.apply_to(AppConfig())
        out = AppConfig()
        page.apply_to(out)
        assert (out.rerank_method, out.rerank_top_n) == ("off", 15)


def _cw_cfg():
    cfg = _cfg()
    cfg.profiles["cloud"].context_window = 3000     # a hand edit below 4000
    return cfg


class TestCompactAbove:
    """#103: the per-profile compaction threshold."""

    def _label(self, page):
        form = page.compact_above_spin.parentWidget().layout()
        return form.labelForField(page.compact_above_spin).text()

    def test_label_special_text_and_range(self, page):
        spin = page.compact_above_spin
        assert self._label(page) == "Compact above:"
        assert spin.specialValueText() == "Use global"
        assert (spin.minimum(), spin.maximum()) == (0, 1000000)
        assert spin.singleStep() == 10000
        assert "Behavior" in spin.toolTip()

    def test_each_profile_shows_its_own_value(self, page):
        page.load(_cw_cfg())
        assert page.compact_above_spin.value() == 3000
        _select(page, "local")
        assert page.compact_above_spin.value() == 0

    def test_untouched_load_is_clean(self, page):
        page.load(_cw_cfg())
        assert page.is_dirty() is False

    def test_a_hand_edit_survives_an_unrelated_edit(self, page):
        page.load(_cw_cfg())
        page.base_url_edit.setText("http://elsewhere/v1")
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].context_window == 3000

    def test_zero_saves_none(self, page):
        page.load(_cw_cfg())
        page.compact_above_spin.setValue(0)
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].context_window is None

    def test_a_typed_small_value_is_raised_to_4000(self, page):
        page.load(_cw_cfg())
        page.compact_above_spin.setValue(1500)
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].context_window == 4000

    def test_a_typed_value_is_saved(self, page):
        page.load(_cw_cfg())
        page.compact_above_spin.setValue(150000)
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].context_window == 150000

    def test_a_reverted_edit_is_clean(self, page):
        page.load(_cw_cfg())
        page.compact_above_spin.setValue(80000)
        assert page.is_dirty() is True
        page.compact_above_spin.setValue(3000)
        assert page.is_dirty() is False

    def test_an_edit_follows_its_profile_across_a_switch(self, page):
        page.load(_cw_cfg())
        page.compact_above_spin.setValue(80000)
        _select(page, "local")
        assert page.compact_above_spin.value() == 0
        out = AppConfig()
        page.apply_to(out)
        assert out.profiles["cloud"].context_window == 80000
        assert out.profiles["local"].context_window is None


class TestProfileOrder:
    """The profile list order is the fallback chain; top is the default."""

    def _loaded(self, page):
        c = _cfg()
        c.profiles["spare"] = ProviderConfig(name="openai", model="m3")
        page.load(c)
        return c

    def _listed(self, page):
        return [page.profile_list.item(i).data(pg_mod.QtCore.Qt.UserRole)
                for i in range(page.profile_list.count())]

    def test_default_marker_is_on_the_top_profile(self, page):
        self._loaded(page)
        assert "default" in page.profile_list.item(0).text()
        assert "default" not in page.profile_list.item(1).text()

    def test_moving_a_profile_up_changes_the_order_and_default(self, page):
        self._loaded(page)
        _select(page, "local")
        page._move_profile(-1)
        assert list(page.profiles()) == ["local", "cloud", "spare"]
        assert page.active_label() == "local"
        assert page.is_dirty() is True
        page._move_profile(1)
        assert list(page.profiles()) == ["cloud", "local", "spare"]
        assert page.active_label() == "cloud"

    def test_up_on_the_first_row_does_nothing(self, page):
        self._loaded(page)
        _select(page, "cloud")
        page._move_profile(-1)
        assert list(page.profiles()) == ["cloud", "local", "spare"]

    def test_set_as_default_moves_the_profile_to_the_top(self, page):
        self._loaded(page)
        _select(page, "spare")
        page._set_default("spare")
        assert list(page.profiles()) == ["spare", "cloud", "local"]
        assert page.active_label() == "spare"

    def test_apply_writes_the_order_and_active_profile(self, page):
        self._loaded(page)
        _select(page, "local")
        page._set_default("local")
        target = _cfg()
        page.apply_to(target)
        assert list(target.profiles) == ["local", "cloud", "spare"]
        assert target.active_profile == "local"

    def test_rename_keeps_the_position(self, page):
        self._loaded(page)
        page._rename_profile("cloud", "zzz")
        assert list(page.profiles()) == ["zzz", "local", "spare"]
        assert page.active_label() == "zzz"

    def test_delete_drops_from_the_order_and_moves_default(self, page):
        self._loaded(page)
        page._delete_profile("cloud")
        assert list(page.profiles()) == ["local", "spare"]
        assert page.active_label() == "local"

    def test_duplicate_inserts_after_the_source(self, page):
        self._loaded(page)
        page._duplicate_profile("local")
        assert list(page.profiles())[:3] == ["cloud", "local", "local copy"]
        assert page.profiles()["local copy"].model == \
            page.profiles()["local"].model

    def test_add_inserts_after_the_selected_profile(self, page):
        self._loaded(page)
        _select(page, "local")
        page._on_profile_add()
        assert list(page.profiles())[:3] == ["cloud", "local", "New profile"]
        assert page.current_label() == "New profile"


class TestThinking:
    """#108: the per-profile thinking value."""

    def _cfg(self):
        cfg = _cfg()
        cfg.thinking = "extended"
        cfg.profiles["cloud"].thinking = "xhigh"
        return cfg

    def _items(self, page):
        c = page.thinking_combo
        return [c.itemText(i) for i in range(c.count())]

    def test_label_and_editable(self, page):
        form = page.thinking_combo.parentWidget().layout()
        assert form.labelForField(page.thinking_combo).text() == "Thinking:"
        assert page.thinking_combo.isEditable()

    def test_anthropic_suggestions(self, page):
        page.load(self._cfg())
        assert self._items(page) == [
            "Use global", "Model default", "off",
            "low", "medium", "high", "xhigh", "max"]

    def test_openai_style_suggestions(self, page):
        page.load(self._cfg())
        _select(page, "local")
        assert self._items(page)[3:] == [
            "none", "minimal", "low", "medium", "high", "xhigh", "max"]

    def test_each_profile_shows_its_own_value(self, page):
        page.load(self._cfg())
        assert page.thinking_combo.currentText() == "xhigh"
        _select(page, "local")
        assert page.thinking_combo.currentText() == "Use global"

    def test_use_global_tooltip_names_the_global_value(self, page):
        page.load(self._cfg())
        tip = page.thinking_combo.itemData(
            0, pg_mod.QtCore.Qt.ToolTipRole)
        assert "extended" in tip

    def test_untouched_load_is_clean(self, page):
        page.load(self._cfg())
        assert not page.is_dirty()

    @pytest.mark.parametrize("typed,stored", [
        ("Use global", None), ("Model default", "default"), ("off", "off"),
        ("Low", "Low"), ("  high ", "high"), ("", None), ("9000", "9000")])
    def test_typed_value_is_stored(self, page, typed, stored):
        page.load(self._cfg())
        page.thinking_combo.setEditText(typed)
        page.commit()
        assert page.profiles()["cloud"].thinking == stored

    def test_a_stored_unknown_value_round_trips(self, page):
        cfg = self._cfg()
        cfg.profiles["cloud"].thinking = "ultra"
        page.load(cfg)
        assert page.thinking_combo.currentText() == "ultra"
        assert not page.is_dirty()

    def test_vendor_switch_keeps_the_value_and_swaps_suggestions(self, page):
        page.load(self._cfg())
        page.provider_combo.setCurrentIndex(
            get_provider_names().index("ollama"))
        assert page.thinking_combo.currentText() == "xhigh"
        assert "none" in self._items(page)
        assert page.profiles()["cloud"].thinking == "xhigh"

    @pytest.mark.parametrize("typed", ["Low", "OFF"])
    def test_typed_keys_keep_their_case(self, page, typed):
        try:
            from PySide6 import QtTest
        except ImportError:
            from PySide2 import QtTest
        page.load(self._cfg())
        combo = page.thinking_combo
        combo.lineEdit().clear()
        QtTest.QTest.keyClicks(combo.lineEdit(), typed)
        QtTest.QTest.keyClick(combo.lineEdit(), pg_mod.QtCore.Qt.Key_Return)
        page.commit()
        assert page.profiles()["cloud"].thinking == typed


class TestUtilityPage:
    def test_utility_dropdowns_save_the_mapping(self, utility):
        cfg = _cfg()
        utility.load(cfg)
        combo = utility.utility_combos["compaction"]
        combo.setCurrentIndex(combo.findData("local"))
        assert utility.is_dirty() is True
        out = AppConfig()
        utility.apply_to(out)
        assert out.utility_profiles["compaction"] == "local"

    def test_untouched_load_writes_nothing(self, utility):
        cfg = _cfg()
        utility.load(cfg)
        out = AppConfig()
        out.utility_profiles = {"rerank": "cloud"}
        utility.apply_to(out)
        assert out.utility_profiles == {"rerank": "cloud"}

    def test_rename_cascades_into_the_utility_mapping(self, utility):
        utility.load(_cfg())
        utility.on_profile_renamed("local", "cheap")
        assert utility.utility_selection("rerank") == "cheap"
        out = AppConfig()
        utility.apply_to(out)
        assert out.utility_profiles["rerank"] == "cheap"

    def test_delete_clears_the_utility_mapping(self, utility):
        utility.load(_cfg())
        utility.on_profile_deleted("local")
        assert utility.utility_selection("rerank") == ""
