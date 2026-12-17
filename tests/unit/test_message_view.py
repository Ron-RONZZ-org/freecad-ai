"""Message rendering: markdown, expansion toggles, copy icon, wrapping."""

import base64

from freecad_ai.ui import message_view as mv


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
        assert "<br>" in html
        assert "white-space: pre-wrap;" not in html.split('white-space: normal;')[0]

    def test_header_labels_present(self):
        assert mv.render_message("user", "x").count("You") >= 1
        assert mv.render_message("assistant", "x").count("AI") >= 1
        assert mv.render_message("system", "x").count("System") >= 1


class TestMarkdown:
    def test_heading(self):
        html = mv.render_message("assistant", "## Section")
        assert "Section" in html
        assert "font-size: 16px" in html
        assert "font-weight: bold" in html

    def test_unordered_list(self):
        html = mv.render_message("assistant", "- one\n- two")
        assert "<ul" in html
        assert "<li>one</li>" in html and "<li>two</li>" in html

    def test_ordered_list(self):
        html = mv.render_message("assistant", "1. first\n2. second")
        assert "<ol" in html
        assert "<li>first</li>" in html and "<li>second</li>" in html

    def test_blockquote(self):
        html = mv.render_message("assistant", "> quoted")
        assert "quoted" in html
        assert "border-left" in html

    def test_horizontal_rule(self):
        html = mv.render_message("assistant", "above\n\n---\n\nbelow")
        assert "<hr>" in html

    def test_http_link_rendered(self):
        html = mv.render_message("assistant", "[docs](https://example.org/a?b=1)")
        assert '<a href="https://example.org/a?b=1"' in html
        assert ">docs</a>" in html

    def test_unsafe_link_scheme_not_linked(self):
        html = mv.render_message("assistant", "[x](javascript:alert(1))")
        assert '<a href="javascript:' not in html
        assert "[x]" in html  # kept as plain markdown text

    def test_strikethrough(self):
        html = mv.render_message("assistant", "~~old~~")
        assert "<s>old</s>" in html

    def test_inline_code_bold_italic(self):
        html = mv.render_message("assistant", "`x` **b** *i*")
        assert "<code" in html and ">x</code>" in html
        assert "<b>b</b>" in html
        assert "<i>i</i>" in html

    def test_html_is_escaped(self):
        html = mv.render_message("assistant", "<script>alert(1)</script>")
        assert "<script>" not in html
        assert "&lt;script&gt;" in html

    def test_inline_code_and_code_block_wrap(self):
        html = mv.render_message("assistant", "```python\nprint('x')\n```")
        assert "white-space: pre-wrap;" in html
        assert "<pre" not in html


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
