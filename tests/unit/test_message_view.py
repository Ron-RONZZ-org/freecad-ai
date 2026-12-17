"""Message rendering: markdown, expansion toggles, copy icon, wrapping."""

import base64
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6 import QtWidgets
except ImportError:
    try:
        from PySide2 import QtWidgets
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.ui import message_view as mv


@pytest.fixture(scope="module", autouse=True)
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


class TestMessageBlock:
    def test_copy_icon_is_an_image_not_a_glyph(self):
        html = mv.render_message("assistant", "hello")
        assert "&#x29C9;" not in html
        assert f'<img src="{mv.COPY_ICON_RESOURCE}"' in html
        assert "Copy message" in html
        encoded = base64.b64encode(b"hello").decode()
        assert f'href="copymsg:{encoded}"' in html

    def test_copy_text_joins_text_blocks(self):
        content = [
            {"type": "text", "text": "first"},
            {"type": "text", "text": "second"},
        ]
        html = mv.render_message("user", content)
        encoded = base64.b64encode(b"first\nsecond").decode()
        assert f'href="copymsg:{encoded}"' in html

    def test_message_body_does_not_rely_on_pre_wrap_for_prose(self):
        html = mv.render_message("assistant", "line1\nline2")
        assert "line1" in html and "line2" in html
        assert "white-space: pre-wrap;" not in html.split('white-space: normal;')[0]

    def test_header_labels_present(self):
        assert mv.render_message("user", "x").count("You") >= 1
        assert mv.render_message("assistant", "x").count("AI") >= 1
        assert mv.render_message("system", "x").count("System") >= 1


class TestMarkdown:
    def test_heading(self):
        html = mv.render_message("assistant", "## Section")
        assert "Section" in html
        assert "<h2" in html
        assert "## Section" not in html

    def test_unordered_list(self):
        html = mv.render_message("assistant", "- one\n- two")
        assert "<ul" in html
        assert "<li" in html
        assert "one" in html and "two" in html
        assert "- one" not in html

    def test_ordered_list(self):
        html = mv.render_message("assistant", "1. first\n2. second")
        assert "<ol" in html
        assert "first" in html and "second" in html

    def test_blockquote(self):
        html = mv.render_message("assistant", "> quoted")
        assert "quoted" in html
        assert "> quoted" not in html

    def test_horizontal_rule(self):
        html = mv.render_message("assistant", "above\n\n---\n\nbelow")
        assert "<hr>" in html

    def test_http_link_rendered(self):
        html = mv.render_message("assistant", "[docs](https://example.org/a?b=1)")
        assert '<a href="https://example.org/a?b=1"' in html
        assert "docs" in html

    def test_unsafe_link_scheme_not_linked(self):
        html = mv.render_message("assistant", "[x](javascript:alert(1))")
        assert '<a href="javascript:' not in html
        assert "javascript:" not in html
        assert "x" in html

    def test_strikethrough(self):
        html = mv.render_message("assistant", "~~old~~")
        assert "line-through" in html
        assert "old" in html
        assert "~~" not in html

    def test_inline_code_bold_italic(self):
        html = mv.render_message("assistant", "`x` **b** *i*")
        assert "monospace" in html
        assert "font-weight:700" in html
        assert "font-style:italic" in html
        assert "**" not in html

    def test_html_is_escaped(self):
        html = mv.render_message("assistant", "<script>alert(1)</script>")
        assert "<script>" not in html
        assert "&lt;script&gt;" in html

    def test_inline_code_and_code_block_wrap(self):
        html = mv.render_message("assistant", "```python\nprint('x')\n```")
        assert "white-space: pre-wrap;" in html
        assert "<pre" not in html

    def test_gfm_table_renders_in_qtextbrowser(self, qapp):
        markdown = ("| Part | Size |\n|---|---|\n"
                    "| Cup Body | 130 |\n")
        browser = QtWidgets.QTextBrowser()
        browser.setHtml(mv.render_message("assistant", markdown))
        plain = browser.toPlainText()
        assert "Part" in plain and "Cup Body" in plain and "130" in plain
        assert "|---|" not in plain

    def test_gfm_table_rendered(self):
        markdown = (
            "| Part | Type | Size (mm) |\n"
            "|---|---|---|\n"
            "| **Cup Body** | tapered cone | 76 x 130 |\n"
            "| Lid | lid + rods | 80 x 22 |\n")
        html = mv.render_message("assistant", markdown)
        assert "<table" in html
        assert "<td" in html
        for text in ("Part", "Type", "Size (mm)", "Cup Body",
                     "tapered cone", "80 x 22"):
            assert text in html
        assert "|---|" not in html
        assert "| Part |" not in html

    def test_ordered_list_with_table_stays_intact(self):
        markdown = "See:\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
        html = mv.render_message("assistant", markdown)
        assert "See:" in html and "<table" in html

    def test_render_markdown_false_is_plain_escaped(self):
        html = mv.render_message(
            "assistant", "**bold**\n<table>", render_markdown=False)
        assert "**bold**" in html
        assert "&lt;table&gt;" in html
        assert "font-weight:700" not in html
        assert "white-space: pre-wrap;" in html

    def test_role_display_settings_control_markdown(self, monkeypatch):
        import freecad_ai.config as config_mod
        monkeypatch.setattr(config_mod, "_config", config_mod.AppConfig(
            render_markdown_user=False, render_markdown_assistant=True))
        user_html = mv.render_message("user", "**bold**")
        assert "**bold**" in user_html
        assistant_html = mv.render_message("assistant", "**bold**")
        assert "**bold**" not in assistant_html
        assert "font-weight:700" in assistant_html


class TestCodeBlockWrapping:
    def test_no_unwrapped_pre(self):
        html = mv.render_code_block("x = 1", "python")
        assert "<pre" not in html
        assert "white-space: pre-wrap;" in html


class TestExpandableBlocks:
    def test_thinking_collapsed_hides_text(self):
        html = mv.render_message("assistant", "", reasoning_content="secret thoughts")
        assert "toggle:think:" in html
        assert "secret thoughts" not in html
        assert "&#9656;" in html  # right-pointing arrow

    def test_thinking_expanded_shows_text(self):
        key = mv._thinking_key("secret thoughts")
        html = mv.render_message(
            "assistant", "", reasoning_content="secret thoughts",
            expanded_blocks={key})
        assert "secret thoughts" in html
        assert "&#9662;" in html  # down arrow

    def test_think_tag_block_is_toggleable(self):
        key = mv._thinking_key("abc")
        collapsed = mv.render_message("assistant", "<think>abc</think>done")
        assert f"toggle:{key}" in collapsed
        assert ">abc<" not in collapsed
        expanded = mv.render_message(
            "assistant", "<think>abc</think>done", expanded_blocks={key})
        assert ">abc<" in expanded

    def test_started_tool_call_shows_progress_line(self):
        html = mv.render_tool_call(
            "export_drawing", "call-1", started=True,
            output="Computing TechDraw projections: 2/4 views ready (12s)")
        assert "Calling" in html and "export_drawing" in html
        assert "2/4 views ready (12s)" in html
        assert "Computing TechDraw" in html

    def test_tool_output_collapsed_and_expanded(self):
        collapsed = mv.render_tool_call(
            "measure", "call-1", started=False, success=True,
            output="volume 123")
        assert "toggle:tool:call-1" in collapsed
        assert "volume 123" not in collapsed
        expanded = mv.render_tool_call(
            "measure", "call-1", started=False, success=True,
            output="volume 123", expanded=True)
        assert "volume 123" in expanded
        assert "&#9662;" in expanded
