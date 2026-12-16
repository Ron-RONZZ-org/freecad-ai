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
