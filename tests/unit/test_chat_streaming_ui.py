"""Chat dock streaming UI: block separation, markdown, wrapping, scroll, toggles."""

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

try:
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
except ImportError:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets  # noqa: F401
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.ui import chat_widget as cw
from freecad_ai.ui import message_view as mv


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _browser(qapp, width=320, height=300):
    b = QtWidgets.QTextBrowser()
    b.resize(width, height)
    b.setLineWrapMode(b.LineWrapMode.WidgetWidth)
    option = b.document().defaultTextOption()
    option.setWrapMode(
        QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    b.document().setDefaultTextOption(option)
    return b


class TestBlockSeparation:
    def test_ai_message_starts_on_new_block(self, qapp):
        w = SimpleNamespace(chat_display=_browser(qapp))
        w._expanded_blocks = set()
        w._streaming_text = ""
        w._streaming_thinking = ""
        w._live_tool_calls = []
        w._live_notes = []
        cw.ChatDockWidget._append_html (
            w, mv.render_message("user", "hello user"))
        cw._begin_streaming_display(w)
        cw.ChatDockWidget._refresh_streaming_display(w)
        plain = w.chat_display.document().toPlainText()
        assert "hello user\nAI" in plain or plain.startswith("You")
        assert not plain.startswith("Youhello")
        assert "\nAI" in plain

    def test_streaming_text_is_rendered_as_markdown(self, qapp):
        b = _browser(qapp)
        w = SimpleNamespace(chat_display=b, _expanded_blocks=set())
        cw.ChatDockWidget._append_html(
            w, mv.render_message("user", "go"))
        cw._begin_streaming_display(w)
        w._streaming_text = "## Heading\n- one\n- two with **bold**"
        cw._refresh_streaming_display(w)
        plain = b.document().toPlainText()
        assert "Heading\n" in plain
        assert "one\n" in plain
        assert "two with bold" in plain
        assert "##" not in plain
        assert "**" not in plain

    def test_rerender_keeps_message_blocks_separate(self, qapp):
        b = _browser(qapp)
        w = SimpleNamespace(
            chat_display=b,
            mode_combo=SimpleNamespace(currentIndex=lambda: 1),
            conversation=SimpleNamespace(messages=[
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "hello"},
            ]),
            _expanded_blocks=set(),
        )
        cw.ChatDockWidget._rerender_chat(w)
        plain = b.document().toPlainText()
        assert "hi\nAI" in plain


class TestWrapping:
    def test_long_prose_line_wraps_in_narrow_browser(self, qapp):
        b = _browser(qapp, width=180)
        b.setHtml(mv.render_message("assistant", "A" * 300))
        b.show()
        qapp.processEvents()
        assert b.document().idealWidth() <= b.viewport().width() + 2

    def test_long_code_line_does_not_create_horizontal_overflow(self, qapp):
        b = _browser(qapp, width=180)
        b.setHtml(mv.render_code_block("x = " + "A" * 300, "python"))
        b.show()
        qapp.processEvents()
        assert b.document().idealWidth() <= b.viewport().width() + 2


class TestScroll:
    def test_append_preserves_scroll_when_user_scrolled_up(self, qapp):
        b = _browser(qapp, width=300, height=120)
        b.show()
        w = SimpleNamespace(chat_display=b)
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "line\n" * 200))
        qapp.processEvents()
        bar = b.verticalScrollBar()
        bar.setValue(0)
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "more"))
        assert bar.value() == 0

    def test_append_follows_when_at_bottom(self, qapp):
        b = _browser(qapp, width=300, height=120)
        b.show()
        w = SimpleNamespace(chat_display=b)
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "line\n" * 200))
        qapp.processEvents()
        bar = b.verticalScrollBar()
        bar.setValue(bar.maximum())
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "more"))
        assert bar.value() >= bar.maximum() - 8

    def test_rerender_preserves_scroll_when_scrolled_up(self, qapp):
        b = _browser(qapp, width=300, height=120)
        b.show()
        messages = [
            {"role": "assistant", "content": f"m{i}\nline\nline\nline"}
            for i in range(30)
        ]
        w = SimpleNamespace(
            chat_display=b,
            mode_combo=SimpleNamespace(currentIndex=lambda: 1),
            conversation=SimpleNamespace(messages=messages),
            _expanded_blocks=set(),
        )
        cw.ChatDockWidget._rerender_chat(w)
        qapp.processEvents()
        bar = b.verticalScrollBar()
        bar.setValue(10)
        cw.ChatDockWidget._rerender_chat(w)
        assert bar.value() == 10


class TestAnchorsAndBlocks:
    def test_toggle_tool_block(self, qapp):
        w = SimpleNamespace(
            _expanded_blocks=set(), _streaming_active=False,
            _rerender_chat=MagicMock())
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl("toggle:tool:c1"))
        assert "tool:c1" in w._expanded_blocks
        w._rerender_chat.assert_called_once()
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl("toggle:tool:c1"))
        assert "tool:c1" not in w._expanded_blocks

    def test_toggle_think_block(self, qapp):
        w = SimpleNamespace(
            _expanded_blocks=set(), _streaming_active=False,
            _rerender_chat=MagicMock())
        key = mv._thinking_key("thoughts")
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl(f"toggle:{key}"))
        assert key in w._expanded_blocks

    def test_copy_message_copies_raw_text(self, qapp):
        w = SimpleNamespace()
        text = "raw **markdown**"
        encoded = base64.b64encode(text.encode()).decode()
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl(f"copymsg:{encoded}"))
        qapp.processEvents()
        assert QtWidgets.QApplication.clipboard().text() == text

    def test_live_turn_uses_theme_colors_not_hardcoded(self, qapp):
        w = SimpleNamespace(
            _streaming_text="hello",
            _streaming_thinking="",
            _live_tool_calls=[],
            _live_notes=[],
            _expanded_blocks=set(),
        )
        html = cw._render_live_turn(w)
        colors = mv._get_theme_colors()
        assert colors["assistant_bg"] in html
        assert colors["assistant_label"] in html
        assert "#f5f5f5" not in html


class TestStreamingResponsiveness:
    def test_token_burst_does_not_keep_restarting_the_timer(self, qapp):
        """A fast stream used to reset the single-shot timer on every token,
        so the debounce never fired and the bubble stood still until the
        response paused. Only an idle timer may be started."""
        started = []
        timer = SimpleNamespace(
            isActive=lambda: bool(started),
            start=lambda: started.append(True),
        )
        w = SimpleNamespace(_stream_timer=timer)
        cw._schedule_stream_refresh(w)
        cw._schedule_stream_refresh(w)
        cw._schedule_stream_refresh(w)
        assert len(started) == 1

    def test_idle_timer_starts_again(self, qapp):
        started = []
        timer = SimpleNamespace(
            isActive=lambda: False,
            start=lambda: started.append(True),
        )
        w = SimpleNamespace(_stream_timer=timer)
        cw._schedule_stream_refresh(w)
        assert started == [True]

    def test_refresh_is_skipped_while_user_scrolled_up(self, qapp):
        b = _browser(qapp, width=300, height=120)
        b.show()
        w = SimpleNamespace(chat_display=b, _expanded_blocks=set())
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "line\n" * 200))
        qapp.processEvents()
        cw._begin_streaming_display(w)
        w._streaming_text = "first"
        cw._refresh_streaming_display(w)
        qapp.processEvents()
        bar = b.verticalScrollBar()
        bar.setValue(0)
        before = b.document().toPlainText()
        w._streaming_text = "second\n" * 50
        cw._refresh_streaming_display(w)
        assert bar.value() == 0
        assert b.document().toPlainText() == before

    def test_refresh_does_not_move_the_widget_cursor_to_the_end(self, qapp):
        """The old refresh called setTextCursor, which scrolls the end into
        view under a scrolled-up reader."""
        b = _browser(qapp, width=300, height=120)
        b.show()
        w = SimpleNamespace(chat_display=b, _expanded_blocks=set())
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "line\n" * 200))
        qapp.processEvents()
        bar = b.verticalScrollBar()
        bar.setValue(bar.maximum())
        qapp.processEvents()
        cw._begin_streaming_display(w)
        w._streaming_text = "hello"
        cw._refresh_streaming_display(w)
        assert bar.value() >= bar.maximum() - 8

    def test_toggle_on_an_earlier_block_rerenders_during_streaming(self, qapp):
        w = SimpleNamespace(
            _expanded_blocks=set(),
            _streaming_active=True,
            _live_tool_calls=[],
            _streaming_thinking="",
            _rerender_chat=MagicMock(),
            _refresh_streaming_display=MagicMock(),
        )
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl("toggle:tool:old"))
        assert "tool:old" in w._expanded_blocks
        w._rerender_chat.assert_called_once()
        w._refresh_streaming_display.assert_not_called()

    def test_toggle_on_the_live_tool_refreshes_only_the_live_turn(self, qapp,
                                                                 monkeypatch):
        refreshed = []
        monkeypatch.setattr(cw, "_refresh_streaming_display",
                            lambda w: refreshed.append(w))
        w = SimpleNamespace(
            _expanded_blocks=set(),
            _streaming_active=True,
            _live_tool_calls=[{"id": "c1"}],
            _streaming_thinking="",
            _rerender_chat=MagicMock(),
        )
        cw.ChatDockWidget._handle_anchor_click(
            w, QtCore.QUrl("toggle:tool:c1"))
        assert "tool:c1" in w._expanded_blocks
        assert refreshed == [w]
        w._rerender_chat.assert_not_called()

    def test_rerender_mid_turn_keeps_the_live_turn(self, qapp):
        b = _browser(qapp)
        w = SimpleNamespace(
            chat_display=b,
            mode_combo=SimpleNamespace(currentIndex=lambda: 1),
            conversation=SimpleNamespace(messages=[
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "hello"},
            ]),
            _expanded_blocks=set(),
            _streaming_active=True,
            _streaming_text="still streaming",
            _streaming_thinking="",
            _live_tool_calls=[],
            _live_notes=[],
        )
        cw.ChatDockWidget._rerender_chat(w)
        plain = b.document().toPlainText()
        assert "hello" in plain
        assert "still streaming" in plain

    def test_loading_disables_new_chat_and_load(self, qapp):
        w = SimpleNamespace(
            send_btn=MagicMock(), input_edit=MagicMock(),
            _new_chat_btn=MagicMock(), _load_chat_btn=MagicMock(),
            _update_send_icon=MagicMock(),
        )
        cw.ChatDockWidget._set_loading(w, True)
        w._new_chat_btn.setEnabled.assert_called_with(False)
        w._load_chat_btn.setEnabled.assert_called_with(False)
        cw.ChatDockWidget._set_loading(w, False)
        w._new_chat_btn.setEnabled.assert_called_with(True)
        w._load_chat_btn.setEnabled.assert_called_with(True)


class TestStreamingCostControls:
    def test_unchanged_live_turn_is_not_rerendered(self, qapp, monkeypatch):
        b = _browser(qapp, width=300, height=200)
        w = SimpleNamespace(chat_display=b, _expanded_blocks=set())
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "old"))
        cw._begin_streaming_display(w)
        w._streaming_text = "first"
        calls = []

        def render(widget):
            calls.append(1)
            return '<div>live</div>'

        monkeypatch.setattr(cw, "_render_live_turn", render)
        cw._refresh_streaming_display(w)
        cw._refresh_streaming_display(w)
        assert len(calls) == 1

    def test_slow_render_backs_off_the_refresh_interval(self, qapp):
        b = _browser(qapp, width=300, height=200)
        intervals = []
        timer = SimpleNamespace(setInterval=lambda v: intervals.append(v))
        w = SimpleNamespace(chat_display=b, _expanded_blocks=set(),
                            _stream_timer=timer)
        cw.ChatDockWidget._append_html(
            w, mv.render_message("assistant", "old"))
        cw._begin_streaming_display(w)
        w._streaming_text = "first"
        cw._refresh_streaming_display(w)
        assert intervals
        assert intervals[0] >= cw._STREAM_REFRESH_MS

    def test_tool_progress_updates_the_live_tool_card(self, monkeypatch):
        refreshed = []
        monkeypatch.setattr(cw, "_schedule_stream_refresh",
                            lambda w: refreshed.append(w))
        calls = [{"name": "export_drawing", "id": "c1", "started": True,
                  "success": True, "output": ""}]
        w = SimpleNamespace(_live_tool_calls=calls)
        cw.ChatDockWidget._on_tool_progress(
            w, "export_drawing", "Computing TechDraw projections: 1/3 views ready")
        assert calls[0]["output"].startswith("Computing TechDraw")
        assert refreshed == [w]
        count = len(refreshed)
        cw.ChatDockWidget._on_tool_progress(
            w, "export_drawing", "Computing TechDraw projections: 1/3 views ready")
        assert len(refreshed) == count  # identical line does not re-render

    def test_worker_coalesces_a_token_burst(self, qapp, monkeypatch):
        from freecad_ai.core.conversation import Conversation
        clock = [0.0]
        monkeypatch.setattr(cw.time, "monotonic", lambda: clock[0])
        worker = cw._LLMWorker(Conversation(messages=[
            {"role": "user", "content": "hi"}]), "S")
        got = []
        worker.token_received.connect(got.append)
        cw._emit_worker_stream_delta(worker, "token",
                                     worker.token_received, "a")
        cw._emit_worker_stream_delta(worker, "token",
                                     worker.token_received, "b")
        cw._emit_worker_stream_delta(worker, "token",
                                     worker.token_received, "c")
        assert got == ["a"]
        cw._flush_worker_stream_deltas(worker)
        assert "".join(got) == "abc"
