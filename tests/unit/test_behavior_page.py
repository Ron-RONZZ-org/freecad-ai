"""BehaviorPage: Limits, Behavior, Display, System Prompt (#101)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.config import AppConfig  # noqa: E402
from freecad_ai.ui.settings_pages.behavior_page import BehaviorPage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


@pytest.fixture
def page(qapp, tmp_config_dir):
    p = BehaviorPage()
    yield p
    p.deleteLater()


def _group_of(widget):
    w = widget.parent()
    while w is not None and not isinstance(w, QtWidgets.QGroupBox):
        w = w.parent()
    return w.title() if w is not None else None


def test_group_boxes_in_order(page):
    titles = [g.title() for g in page.findChildren(QtWidgets.QGroupBox)]
    assert titles == ["Limits", "Behavior", "Display", "System Prompt"]


def test_the_limits_live_in_limits(page):
    for w in (page.max_tokens_spin, page.context_window_spin,
              page.max_tool_turns_spin, page.doomloop_repeat_limit_spin,
              page.execution_timeout_spin):
        assert _group_of(w) == "Limits"


def test_the_viewport_combos_live_in_behavior(page):
    assert _group_of(page.viewport_capture_combo) == "Behavior"
    assert _group_of(page.viewport_resolution_combo) == "Behavior"


def test_max_tokens_note_mentions_reasoning_tokens(page):
    assert hasattr(page, "max_tokens_note")
    assert "reasoning tokens" in page.max_tokens_note.text()
    assert "total max-token limit" in page.max_tokens_note.text()
    assert "Thinking-mode reasoning tokens" in page.max_tokens_spin.toolTip()


def test_the_tool_calling_label(page):
    assert page.enable_tools_check.text() == \
        "Use tool calling (uncheck to fall back to code generation)"


def test_no_mode_control_and_mode_survives(page):
    assert not hasattr(page, "mode_combo")
    cfg = AppConfig()
    cfg.mode = "plan"
    page.load(cfg)
    page.max_tokens_spin.setValue(8192)
    page.apply_to(cfg)
    assert cfg.mode == "plan"


def test_limits_load_and_apply(page):
    cfg = AppConfig()
    cfg.max_tokens, cfg.context_window = 65536, 200000
    cfg.max_tool_turns, cfg.execution_timeout = 0, 120
    cfg.doomloop_repeat_limit = 4
    page.load(cfg)
    assert page.max_tokens_spin.value() == 65536
    assert page.max_tool_turns_spin.value() == 0
    assert page.doomloop_repeat_limit_spin.value() == 4
    page.execution_timeout_spin.setValue(90)
    page.doomloop_repeat_limit_spin.setValue(5)
    target = AppConfig()
    page.apply_to(target)
    assert target.execution_timeout == 90
    assert target.doomloop_repeat_limit == 5
    assert target.max_tokens == AppConfig().max_tokens   # untouched


def test_untouched_load_writes_nothing(page):
    page.load(AppConfig())
    target = AppConfig()
    target.thinking = "extended"
    page.apply_to(target)
    assert target.thinking == "extended"


def test_an_unshowable_thinking_survives_an_unrelated_edit(page):
    cfg = AppConfig()
    cfg.thinking = "max"
    cfg.viewport_capture = "sometimes"
    page.load(cfg)
    page.auto_execute_check.setChecked(not cfg.auto_execute)
    page.apply_to(cfg)
    assert (cfg.thinking, cfg.viewport_capture) == ("max", "sometimes")


def test_strip_thinking_auto_round_trips(page):
    cfg = AppConfig()
    cfg.strip_thinking_history = None
    page.load(cfg)
    assert page.strip_thinking_check.checkState() == QtCore.Qt.PartiallyChecked
    assert page.is_dirty() is False


class TestSystemPrompt:
    def test_unedited_default_writes_nothing(self, page):
        page.load(AppConfig())
        target = AppConfig()
        target.system_prompt_override = "set elsewhere"
        page.apply_to(target)
        assert target.system_prompt_override == "set elsewhere"

    def test_an_edit_is_saved(self, page):
        page.load(AppConfig())
        page.system_prompt_edit.setPlainText("Be terse.")
        target = AppConfig()
        page.apply_to(target)
        assert target.system_prompt_override == "Be terse."

    def test_editing_back_to_the_default_clears_the_override(self, page):
        cfg = AppConfig()
        cfg.system_prompt_override = "Be terse."
        page.load(cfg)
        page._reset_system_prompt()
        page.apply_to(cfg)
        assert cfg.system_prompt_override == ""


def test_after_save_sets_the_keep_dock_checkmark(page, monkeypatch):
    calls = []
    monkeypatch.setattr("freecad_ai.ui.command_state.set_command_checked",
                        lambda name, value: calls.append((name, value)))
    cfg = AppConfig()
    cfg.keep_dock_on_workbench_switch = True
    page.after_save(cfg)
    assert calls == [("FreeCADAI_ToggleKeepDock", True)]


def _row_label(widget):
    form = widget.parentWidget().layout()
    return form.labelForField(widget).text()


def test_context_window_is_labelled_compact_above(page):
    assert _row_label(page.context_window_spin) == "Compact above:"
    tip = page.context_window_spin.toolTip()
    assert "compacted" in tip and "Provider page" in tip


def test_max_output_tokens_tooltip_mentions_the_row(page):
    assert _row_label(page.max_tokens_spin) == "Max Output Tokens:"
    tip = page.max_tokens_spin.toolTip()
    assert "max_tokens row" in tip
    assert "determined by the model" not in tip


class TestDisplayMarkdown:
    def test_display_group_holds_the_two_render_markdown_choices(self, page):
        assert _group_of(page.render_markdown_user_check) == "Display"
        assert _group_of(page.render_markdown_assistant_check) == "Display"
        assert page.render_markdown_user_check.text() == "User message"
        assert page.render_markdown_assistant_check.text() == "Model response"

    def test_both_default_on(self, page):
        page.load(AppConfig())
        assert page.render_markdown_user_check.isChecked()
        assert page.render_markdown_assistant_check.isChecked()

    def test_values_round_trip_and_write_only_changes(self, page):
        cfg = AppConfig(render_markdown_user=False,
                        render_markdown_assistant=True)
        page.load(cfg)
        assert not page.render_markdown_user_check.isChecked()
        assert page.render_markdown_assistant_check.isChecked()
        page.render_markdown_user_check.setChecked(True)
        target = AppConfig(render_markdown_user=False,
                           render_markdown_assistant=False)
        page.apply_to(target)
        assert target.render_markdown_user is True
        assert target.render_markdown_assistant is False

    def test_untouched_load_is_clean(self, page):
        page.load(AppConfig())
        assert page.is_dirty() is False
