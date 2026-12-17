"""Message rendering helpers for the chat widget.

Converts chat messages (with markdown-ish formatting and code blocks)
into HTML suitable for display in a QTextBrowser.
"""

import base64
import hashlib
import html
import re

from ..i18n import translate

# QTextDocument resource name of the copy icon embedded in message headers.
# ChatDockWidget registers a tinted QImage under this URL for its document.
COPY_ICON_RESOURCE = "fcai-icon-copy"

# Match ```python ... ``` code blocks
CODE_BLOCK_RE = re.compile(r"```(\w*)\n(.*?)```", re.DOTALL)

# Match a trailing fence that was opened but never closed (truncated response)
UNCLOSED_BLOCK_RE = re.compile(r"```(\w*)[ \t]*\n((?:(?!```).)*)\Z", re.DOTALL)

# Match <think>...</think> blocks
THINK_BLOCK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL)

# Match inline `code`
INLINE_CODE_RE = re.compile(r"`([^`]+)`")

# Match **bold**
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")

# Match *italic*
ITALIC_RE = re.compile(r"\*(.+?)\*")

# Match ~~strike~~
STRIKE_RE = re.compile(r"~~(.+?)~~")

# Match [label](https://...) or [label](mailto:...)
LINK_RE = re.compile(r"\[([^\]]+)\]\(((?:https?://|mailto:)[^\s)]+)\)")

# Block-level markdown patterns
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
OL_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")

_CACHED_THEME_NAME = None
_CACHED_THEME_COLORS = None

_LIGHT_THEME_COLORS = {
    "chat_bg": "#ffffff",
    "chat_text": "#000000",
    "chat_border": "#ababab",
    "user_bg": "#e3f2fd",
    "user_label": "#1565c0",
    "assistant_bg": "#dcffdc",
    "assistant_label": "#2e7d32",
    "system_bg": "#ffffff5e",
    "system_label": "#e65100",
    "code_bg": "#f5f7fa",
    "code_border": "#d6dde8",
    "code_lang_bg": "#e9eef5",
    "code_lang": "#475569",
    "code_text": "#666565",
    "result_bg": "#fafafa",
    "stdout_bg": "#f0f0f0",
    "stdout_text": "#333333",
    "stderr_bg": "#fce4ec",
    "stderr_text": "#b71c1c",
    "tool_success_bg": "#e8f5e9",
    "tool_success_border": "#4caf50",
    "tool_success_text": "#2e7d32",
    "tool_error_bg": "#fce4ec",
    "tool_error_border": "#ef5350",
    "tool_error_text": "#c62828",
    "tool_output_bg": "rgba(0,0,0,0.05)",
    "thinking_bg": "#f0f0f0",
    "thinking_border": "#cccccc",
    "thinking_text": "#999999",
    "thinking_label": "#aaaaaa",
    "inline_code_bg": "#e0e0e0",
    "inline_code_text": "#111111",
}

_DARK_THEME_COLORS = {
    "chat_bg": "#252525",
    "chat_text": "#ffffff",
    "chat_border": "#020202",
    "user_bg": "#163142",
    "user_label": "#8cc8ff",
    "assistant_bg": "#243229",
    "assistant_label": "#22CA00",
    "system_bg": "#3d2f1f",
    "system_label": "#ffffff65",
    "code_bg": "#141414",
    "code_border": "#2a2a2a",
    "code_lang_bg": "#525252",
    "code_lang": "#ffffff",
    "code_text": "#aaaaaa",
    "result_bg": "#242424",
    "stdout_bg": "#1f1f1f",
    "stdout_text": "#dddddd",
    "stderr_bg": "#3a2028",
    "stderr_text": "#ff9aa2",
    "tool_success_bg": "#1f3323",
    "tool_success_border": "#4caf50",
    "tool_success_text": "#9de7a7",
    "tool_error_bg": "#3a2028",
    "tool_error_border": "#ef5350",
    "tool_error_text": "#ff9aa2",
    "tool_output_bg": "rgba(255,255,255,0.08)",
    "thinking_bg": "#242424",
    "thinking_border": "#555555",
    "thinking_text": "#b0b0b0",
    "thinking_label": "#c0c0c0",
    "inline_code_bg": "#3a3a3a",
    "inline_code_text": "#f2f2f2",
}


def _read_freecad_mode_name() -> str:
    """Read FreeCAD's current UI mode/theme name from preferences.

    Typical values (from PreferencePacks) are:
      - "FreeCAD Dark"
      - "FreeCAD Light"
      - "FreeCAD Classic"

    A user can also run a dark/light UI by setting only the `StyleSheet`
    preference (e.g. "OpenDark.qss") without selecting a PreferencePack,
    leaving `Theme` empty. We consult `StyleSheet` as a secondary signal
    so those sessions don't fall through to the unreliable QPalette probe
    and render unreadable light-on-dark text (issue #16).

    Returns:
        The theme name string, or a sensible fallback like "Custom/Unknown".
    """
    try:
        import FreeCAD as App

        hgrp = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow")
        theme = hgrp.GetString("Theme", "").strip()

        if theme:
            return theme

        stylesheet = hgrp.GetString("StyleSheet", "").strip()
        if stylesheet:
            return stylesheet

        return "Custom/Unknown"
    except Exception:
        return "Custom/Unknown"


def get_freecad_mode_name(force_refresh: bool = False) -> str:
    """Return cached FreeCAD mode name.
    Args:
        force_refresh: Re-read FreeCAD preferences instead of using cached value.
    """
    global _CACHED_THEME_NAME

    if force_refresh or _CACHED_THEME_NAME is None:
        _CACHED_THEME_NAME = _read_freecad_mode_name()
    return _CACHED_THEME_NAME


_LIGHT_THEME_HINTS = ("light", "classic", "default")
_DARK_THEME_HINTS = ("dark",)


def _is_dark_mode(theme_name: str) -> bool:
    """Return True when FreeCAD is using a dark color scheme.

    The user's `Theme` preference (from preference packs like
    "FreeCAD Light", "FreeCAD Dark", "OpenLight", "OpenDark") is the
    most reliable signal: it reflects the choice the user made, and
    won't be misled by Qt palette quirks.

    Why we don't lead with the palette: FreeCAD 1.1+ applies themes
    via QSS stylesheets, which override visual appearance but do NOT
    update QPalette on Linux when the system Qt theme is dark. A
    "FreeCAD Light" workbench on a KDE-dark host renders light but
    `widget.palette().color(Base)` still reports dark — the previous
    palette-first logic flipped to dark mode incorrectly.

    Palette probing remains as a fallback for the unnamed/custom case.
    Note: switching themes mid-session requires restarting FreeCAD.
    """
    name = (theme_name or "").strip().lower()
    if any(hint in name for hint in _DARK_THEME_HINTS):
        return True
    if any(hint in name for hint in _LIGHT_THEME_HINTS):
        return False
    # No name match — fall back to palette introspection.
    try:
        import FreeCADGui as Gui
        from .compat import QtWidgets, QtGui
        mw = Gui.getMainWindow()
        if mw:
            trees = mw.findChildren(QtWidgets.QTreeView)
            if trees:
                bg = trees[0].palette().color(QtGui.QPalette.Base)
                return bg.lightness() < 128
    except Exception:
        pass
    return False


def _colors_for_theme(theme_name: str) -> dict:
    """Return color palette matching a theme name."""
    if _is_dark_mode(theme_name):
        return _DARK_THEME_COLORS
    # Unknown/custom theme names intentionally fall back to light for readability.
    return _LIGHT_THEME_COLORS


def refresh_theme_cache() -> str:
    """Force refresh theme name and colors, then return the current theme name."""
    global _CACHED_THEME_NAME
    global _CACHED_THEME_COLORS

    _CACHED_THEME_NAME = _read_freecad_mode_name()
    _CACHED_THEME_COLORS = _colors_for_theme(_CACHED_THEME_NAME)
    return _CACHED_THEME_NAME


def _get_theme_colors(force_refresh: bool = False) -> dict:
    """Return cached colors selected by FreeCAD mode."""
    global _CACHED_THEME_COLORS

    if force_refresh:
        refresh_theme_cache()
    elif _CACHED_THEME_COLORS is None:
        _CACHED_THEME_COLORS = _colors_for_theme(get_freecad_mode_name())

    return _CACHED_THEME_COLORS


def get_chat_display_stylesheet() -> str:
    """Return QTextBrowser stylesheet based on current FreeCAD mode."""
    colors = _get_theme_colors()
    return (
        "QTextBrowser { "
        f"border: 1px solid {colors['chat_border']}; "
        f"background-color: {colors['chat_bg']}; "
        f"color: {colors['chat_text']}; "
        "}"
    )


def _message_copy_text(content) -> str:
    """Plain text copied by the per-message copy button."""
    if isinstance(content, list):
        return "\n".join(
            block.get("text", "") for block in content
            if isinstance(block, dict) and block.get("type") == "text")
    return "" if content is None else str(content)


def _thinking_key(thinking_text: str) -> str:
    digest = hashlib.sha1(thinking_text.encode("utf-8")).hexdigest()[:12]
    return f"think:{digest}"


def render_message(role: str, content, *, reasoning_content: str | None = None,
                   expanded_blocks=None, expand_thinking: bool = False) -> str:
    """Render a single chat message as an HTML block.

    Args:
        role: "user", "assistant", or "system"
        content: The message text (str) or list of content blocks
        reasoning_content: Optional stored reasoning for an assistant message
        expanded_blocks: Set of toggled-open keys (thinking / tool blocks)
        expand_thinking: Force thinking blocks open (live streaming view)

    Returns:
        HTML string for insertion into QTextBrowser
    """
    colors = _get_theme_colors()
    expanded_blocks = expanded_blocks or set()

    if role == "user":
        label = translate("MessageView", "You")
        bg_color = colors["user_bg"]
        label_color = colors["user_label"]
    elif role == "assistant":
        label = translate("MessageView", "AI")
        bg_color = colors["assistant_bg"]
        label_color = colors["assistant_label"]
    else:
        label = translate("MessageView", "System")
        bg_color = colors["system_bg"]
        label_color = colors["system_label"]

    if isinstance(content, list):
        formatted_content = _format_content_blocks(
            content, expanded_blocks, expand_thinking)
    else:
        formatted_content = _format_content(
            content or "", expanded_blocks, expand_thinking)

    thinking_html = ""
    if reasoning_content:
        key = _thinking_key(reasoning_content)
        thinking_html = _render_thinking_block(
            reasoning_content,
            expanded=expand_thinking or key in expanded_blocks,
            key=key)

    copy_text = _message_copy_text(content)
    copy_icon = ""
    if copy_text.strip():
        encoded = base64.b64encode(copy_text.encode("utf-8")).decode("ascii")
        copy_icon = (
            f' <a href="copymsg:{encoded}" '
            f'title="{translate("MessageView", "Copy message")}" '
            f'style="text-decoration: none; color: {label_color}; '
            f'font-weight: normal; font-size: 12px;">'
            f'<img src="{COPY_ICON_RESOURCE}" width="13" height="13" '
            f'style="vertical-align: middle;"></a>'
        )

    body = thinking_html + formatted_content
    return (
        f'<div style="margin: 12px 0; padding: 8px 12px; '
        f'background-color: {bg_color}; border-radius: 6px;">'
        f'<div style="font-weight: bold; color: {label_color}; '
        f'margin-bottom: 4px;">{label}{copy_icon}</div>'
        f'<div style="white-space: normal;">{body}</div>'
        f'</div>'
    )


def render_code_block(code: str, language: str = "python") -> str:
    """Render a code block as a standalone HTML element with a copy-friendly format."""
    colors = _get_theme_colors()
    escaped = html.escape(code.strip())
    return (
        f'<div style="margin: 6px 0; background-color: {colors["code_bg"]}; '
        f'border: 1px solid {colors["code_border"]}; border-radius: 4px; padding: 2px 0;">'
        f'<div style="padding: 2px 8px; font-size: 11px; color: {colors["code_lang"]}; '
        f'background-color: {colors["code_lang_bg"]};">{language}</div>'
        f'<div style="margin: 0; padding: 8px; color: {colors["code_text"]}; '
        f'font-family: monospace; font-size: 13px; white-space: pre-wrap;">'
        f'{escaped}</div></div>'
    )


def render_plan_buttons(code: str, allow_execute: bool = True,
                        replay_ref=None) -> str:
    """Render the Plan-mode Execute/Copy buttons for a code block.

    ``allow_execute=False`` withholds Execute for a truncated block: a script cut
    off mid-expression would raise a SyntaxError or leave half-built geometry, so
    the user gets Copy only (issue #50).

    ``replay_ref`` is ``(message_index, block_index)`` naming the snippet this
    row belongs to. It adds a Replay link that re-runs every snippet up to this
    one — the recovery path for a session that died before a save. The reference
    is resolved against the transcript at click time, so the anchor stays small
    however large the scripts are.
    """
    encoded = base64.b64encode(code.encode()).decode()
    buttons = []
    if allow_execute:
        buttons.append(
            f'<a href="execute:{encoded}" style="text-decoration: none; '
            f'background-color: #2e7d32; color: white; padding: 3px 12px; '
            f'border-radius: 3px; font-size: 12px; margin-right: 6px;">'
            f'{translate("ChatDockWidget", "Execute")}</a> '
        )
    if replay_ref is not None and allow_execute:
        message_index, block_index = replay_ref
        buttons.append(
            f'<a href="replay:{message_index}:{block_index}" '
            f'title="{translate("ChatDockWidget", "Replay every snippet up to this one")}" '
            f'style="text-decoration: none; '
            f'background-color: #1565c0; color: white; padding: 3px 12px; '
            f'border-radius: 3px; font-size: 12px; margin-right: 6px;">'
            f'{translate("ChatDockWidget", "Replay")}</a> '
        )
    buttons.append(
        f'<a href="copy:{encoded}" style="text-decoration: none; '
        f'background-color: #666; color: white; padding: 3px 12px; '
        f'border-radius: 3px; font-size: 12px;">'
        f'{translate("ChatDockWidget", "Copy")}</a>'
    )
    return '<div style="margin: 2px 0 8px 0;">{}</div>'.format("".join(buttons))


def render_truncation_warning(max_tokens: int) -> str:
    """Warn that the response was cut off at the output-token limit.

    Without this the truncation is silent: the plan simply stops mid-line and the
    user has no way to tell why it looks unfinished (issue #50).
    """
    colors = _get_theme_colors()
    msg = translate(
        "MessageView",
        "Response was cut off at the output limit ({max_tokens} tokens). "
        "Raise Max Output Tokens in Settings → Behavior, "
        "or this profile's max_tokens row, "
        "or ask the model to continue."
    ).replace("{max_tokens}", str(max_tokens))
    return (
        f'<div style="margin: 6px 0; padding: 6px 10px; '
        f'border-left: 3px solid {colors["tool_error_border"]}; '
        f'background-color: {colors["system_bg"]}; border-radius: 0 4px 4px 0; '
        f'color: {colors["stdout_text"]}; font-size: 12px;">'
        f'&#9888; {html.escape(msg)}</div>'
    )


def render_execution_result(success: bool, stdout: str, stderr: str) -> str:
    """Render code execution results."""
    colors = _get_theme_colors()

    if success:
        icon = "&#10003;"  # checkmark
        color = colors["tool_success_text"]
        status = translate("MessageView", "Code executed successfully")
    else:
        icon = "&#10007;"  # X
        color = colors["tool_error_text"]
        status = translate("MessageView", "Execution failed")

    parts = [
        f'<div style="margin: 6px 0; padding: 8px 12px; '
        f'border-left: 3px solid {color}; background-color: {colors["result_bg"]}; '
        f'border-radius: 0 4px 4px 0;">'
        f'<span style="color: {color}; font-weight: bold;">'
        f'{icon} {status}</span>'
    ]

    if stdout.strip():
        escaped_out = html.escape(stdout.strip())
        parts.append(
            f'<div style="margin: 4px 0 0 0; padding: 4px 8px; '
            f'background-color: {colors["stdout_bg"]}; font-size: 12px; '
            f'font-family: monospace; white-space: pre-wrap; '
            f'color: {colors["stdout_text"]};">{escaped_out}</div>'
        )

    if stderr.strip():
        escaped_err = html.escape(stderr.strip())
        parts.append(
            f'<div style="margin: 4px 0 0 0; padding: 4px 8px; '
            f'background-color: {colors["stderr_bg"]}; font-size: 12px; '
            f'font-family: monospace; white-space: pre-wrap; '
            f'color: {colors["stderr_text"]};">{escaped_err}</div>'
        )

    parts.append('</div>')
    return "".join(parts)


def render_tool_call(tool_name: str, call_id: str, started: bool = True,
                     success: bool = True, output: str = "",
                     expanded: bool = False) -> str:
    """Render a tool call indicator in the chat.

    Args:
        tool_name: Name of the tool being called
        call_id: Unique ID of the tool call
        started: True for "calling..." state, False for completed
        success: Whether the tool call succeeded (only used when started=False)
        output: Tool result output (only used when started=False)
        expanded: Show the full output under the header
    """
    colors = _get_theme_colors()
    key = f"tool:{call_id}"

    if started:
        calling_text = translate("MessageView", "Calling {}...").format(
            '<b>{}</b>'.format(html.escape(tool_name)))
        return (
            f'<div style="margin: 4px 0; padding: 6px 10px; '
            f'background-color: {colors["tool_success_bg"]}; '
            f'border-left: 3px solid {colors["tool_success_border"]}; '
            f'border-radius: 0 4px 4px 0; font-size: 12px;">'
            f'<span style="color: {colors["tool_success_text"]};">&#9881; {{}}</span>'
            '</div>'.format(calling_text)
        )
    else:
        if success:
            icon = "&#10003;"
            color = colors["tool_success_text"]
            bg = colors["tool_success_bg"]
            border_color = colors["tool_success_border"]
        else:
            icon = "&#10007;"
            color = colors["tool_error_text"]
            bg = colors["tool_error_bg"]
            border_color = colors["tool_error_border"]

        parts = [
            f'<div style="margin: 4px 0; padding: 6px 10px; '
            f'background-color: {bg}; border-left: 3px solid {border_color}; '
            f'border-radius: 0 4px 4px 0; font-size: 12px;">'
            f'<span style="color: {color};">{icon} <b>{html.escape(tool_name)}</b></span>'
        ]

        if output:
            arrow = "&#9662;" if expanded else "&#9656;"
            parts.append(
                f' <a href="toggle:{html.escape(key, quote=True)}" '
                f'title="{translate("MessageView", "Show/hide tool output")}" '
                f'style="text-decoration: none; color: {colors["code_text"]}; '
                f'font-size: 11px;">{arrow}</a>'
            )
            if expanded:
                escaped_output = html.escape(output.strip())
                parts.append(
                    f'<div style="margin: 4px 0 0 0; padding: 4px 8px; '
                    f'background-color: {colors["tool_output_bg"]}; font-size: 11px; '
                    f'font-family: monospace; white-space: pre-wrap; '
                    f'color: {colors["stdout_text"]};">{escaped_output}</div>'
                )

        parts.append('</div>')
        return "".join(parts)


def render_tool_summary(timeline: list[dict]) -> str:
    """Render a compact summary of tool calls after the agentic loop.

    Args:
        timeline: List of dicts with keys: name, success, elapsed, turn.

    Returns HTML for a summary panel showing tool flow, counts, and timing.
    """
    if not timeline:
        return ""

    colors = _get_theme_colors()
    total = len(timeline)
    succeeded = sum(1 for t in timeline if t["success"])
    failed = total - succeeded
    total_time = sum(t["elapsed"] for t in timeline)

    # Build flow diagram: tool1 → tool2 → tool3
    flow_parts = []
    for t in timeline:
        name = html.escape(t["name"])
        if t["success"]:
            flow_parts.append(
                f'<span style="color: {colors["tool_success_text"]};">{name}</span>')
        else:
            flow_parts.append(
                f'<span style="color: {colors["tool_error_text"]};">{name}</span>')
    flow_html = ' <span style="color: {col};">&rarr;</span> '.format(
        col=colors["thinking_text"]).join(flow_parts)

    # Stats line
    if failed:
        stats = translate("MessageView",
                          "{total} tools ({succeeded} ok, {failed} failed) in {time:.1f}s"
                          ).format(total=total, succeeded=succeeded,
                                   failed=failed, time=total_time)
    else:
        stats = translate("MessageView",
                          "{total} tools in {time:.1f}s"
                          ).format(total=total, time=total_time)

    # Per-tool timing (compact)
    timing_parts = []
    for t in timeline:
        name = html.escape(t["name"])
        ms = t["elapsed"] * 1000
        if ms >= 1000:
            time_str = f"{t['elapsed']:.1f}s"
        else:
            time_str = f"{ms:.0f}ms"
        icon = "&#10003;" if t["success"] else "&#10007;"
        col = colors["tool_success_text"] if t["success"] else colors["tool_error_text"]
        timing_parts.append(
            f'<span style="color: {col};">{icon}</span> {name} '
            f'<span style="color: {colors["thinking_text"]};">{time_str}</span>')
    timing_html = " &middot; ".join(timing_parts)

    return (
        f'<div style="margin: 8px 0 4px 0; padding: 8px 10px; '
        f'background-color: {colors["code_bg"]}; '
        f'border: 1px solid {colors["code_border"]}; '
        f'border-radius: 4px; font-size: 11px;">'
        f'<div style="margin-bottom: 4px; color: {colors["thinking_label"]};">'
        f'&#9881; {stats}</div>'
        f'<div style="margin-bottom: 4px; line-height: 1.6;">{flow_html}</div>'
        f'<div style="color: {colors["code_text"]}; line-height: 1.6;">{timing_html}</div>'
        f'</div>'
    )


def _render_thinking_block(thinking_text: str, expanded: bool = False,
                           key: str | None = None) -> str:
    """Render a <think> block as a dimmed, expandable block."""
    colors = _get_theme_colors()
    escaped = html.escape(thinking_text.strip())
    key = key or _thinking_key(thinking_text)
    arrow = "&#9662;" if expanded else "&#9656;"
    parts = [
        f'<div style="margin: 4px 0; padding: 4px 8px; '
        f'background-color: {colors["thinking_bg"]}; '
        f'border-left: 2px solid {colors["thinking_border"]}; '
        f'font-size: 11px; color: {colors["thinking_text"]}; font-style: italic;">'
        f'<span style="color: {colors["thinking_label"]};">'
        f'{translate("MessageView", "Thinking")}</span> '
        f'<a href="toggle:{html.escape(key, quote=True)}" '
        f'title="{translate("MessageView", "Show/hide thinking")}" '
        f'style="text-decoration: none; color: {colors["thinking_label"]};">{arrow}</a>'
    ]
    if expanded:
        parts.append(
            f'<div style="margin-top: 2px; white-space: pre-wrap;">{escaped}</div>')
    parts.append('</div>')
    return "".join(parts)


def _format_content_blocks(blocks: list, expanded_blocks=None,
                           expand_thinking: bool = False) -> str:
    """Convert a list of content blocks (text + images) to HTML."""
    parts = []
    for i, block in enumerate(blocks):
        if block.get("type") == "text":
            parts.append(_format_content(
                block["text"], expanded_blocks, expand_thinking))
        elif block.get("type") == "image":
            data_uri = f"data:{block['media_type']};base64,{block['data']}"
            parts.append(
                f'<a href="image:{i}">'
                f'<img src="{data_uri}" '
                f'style="max-width:150px; max-height:150px; border-radius:4px; cursor:pointer;" '
                f'title="Click to enlarge" />'
                f'</a>'
            )
    return "".join(parts)


def _format_content(text: str, expanded_blocks=None,
                    expand_thinking: bool = False) -> str:
    """Convert markdown text to HTML (code, think, headings, lists, links)."""
    expanded_blocks = expanded_blocks or set()
    parts = []
    last_end = 0

    # Combine code blocks and think blocks into a single pass
    # by finding all special blocks and processing in order
    code_matches = list(CODE_BLOCK_RE.finditer(text))
    think_matches = list(THINK_BLOCK_RE.finditer(text))

    # Merge and sort all matches by start position
    all_matches = [(m, "code") for m in code_matches] + [(m, "think") for m in think_matches]
    all_matches.sort(key=lambda x: x[0].start())

    for match, match_type in all_matches:
        if match.start() < last_end:
            continue  # Skip overlapping matches

        # Process text before this block
        before = text[last_end:match.start()]
        if before:
            parts.append(_format_markdown_text(before))

        if match_type == "code":
            language = match.group(1) or "python"
            code = match.group(2)
            parts.append(render_code_block(code, language))
        elif match_type == "think":
            think_text = match.group(1)
            key = _thinking_key(think_text)
            parts.append(_render_thinking_block(
                think_text, expanded=expand_thinking or key in expanded_blocks,
                key=key))

        last_end = match.end()

    # Process remaining text after last block. A trailing fence that was never
    # closed means the response was cut off mid-block (issue #50) — still render
    # it as code rather than dumping a wall of unformatted source on the user.
    remaining = text[last_end:]
    if remaining:
        truncated = UNCLOSED_BLOCK_RE.search(remaining)
        if truncated:
            before = remaining[:truncated.start()]
            if before:
                parts.append(_format_markdown_text(before))
            parts.append(render_code_block(truncated.group(2), truncated.group(1) or "python"))
        else:
            parts.append(_format_markdown_text(remaining))

    return "".join(parts)


def _format_markdown_text(text: str) -> str:
    """Render prose markdown blocks to Qt rich-text HTML."""
    colors = _get_theme_colors()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []
    i = 0
    heading_sizes = {1: 18, 2: 16, 3: 14, 4: 13, 5: 12, 6: 11}
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            out.append("<br>")
            i += 1
            continue
        if HR_RE.match(stripped):
            out.append("<hr><br>")
            i += 1
            continue
        heading = HEADING_RE.match(stripped)
        if heading:
            size = heading_sizes[len(heading.group(1))]
            out.append(
                f'<div style="font-size: {size}px; font-weight: bold; '
                f'margin: 6px 0 2px 0;">'
                f'{_format_inline(html.escape(heading.group(2)))}</div><br>')
            i += 1
            continue
        ul = UL_RE.match(line)
        if ul:
            out.append('<ul style="margin: 2px 0;">')
            while i < len(lines):
                ul = UL_RE.match(lines[i])
                if not ul:
                    break
                out.append(
                    f'<li>{_format_inline(html.escape(ul.group(1)))}</li>')
                i += 1
            out.append('</ul><br>')
            continue
        ol = OL_RE.match(line)
        if ol:
            out.append('<ol style="margin: 2px 0;">')
            while i < len(lines):
                ol = OL_RE.match(lines[i])
                if not ol:
                    break
                out.append(
                    f'<li>{_format_inline(html.escape(ol.group(1)))}</li>')
                i += 1
            out.append('</ol><br>')
            continue
        quote = QUOTE_RE.match(line)
        if quote:
            quoted = []
            while i < len(lines):
                quote = QUOTE_RE.match(lines[i])
                if not quote:
                    break
                quoted.append(_format_inline(html.escape(quote.group(1))))
                i += 1
            out.append(
                f'<div style="margin: 4px 0; padding-left: 8px; '
                f'border-left: 3px solid {colors["code_border"]}; '
                f'color: {colors["code_text"]};">'
                + "<br>".join(quoted) + "</div><br>")
            continue
        out.append(_format_inline(html.escape(line)))
        out.append("<br>")
        i += 1
    while out and out[-1] == "<br>":
        out.pop()
    return "".join(out)


def _format_inline(text: str) -> str:
    """Apply inline formatting to already-escaped HTML text."""
    colors = _get_theme_colors()

    # Inline code
    text = INLINE_CODE_RE.sub(
        '<code style="background-color: {bg}; color: {fg}; padding: 1px 4px; '
        'border-radius: 3px; font-family: monospace;">\\1</code>'.format(
            bg=colors["inline_code_bg"],
            fg=colors["inline_code_text"],
        ),
        text
    )
    # Links (only http/https/mailto — never javascript:/file:)
    def _link(match):
        label = match.group(1)
        url = match.group(2)
        return (f'<a href="{url}" style="color: {colors["user_label"]};">'
                f'{label}</a>')
    text = LINK_RE.sub(_link, text)
    # Strikethrough
    text = STRIKE_RE.sub(r"<s>\1</s>", text)
    # Bold
    text = BOLD_RE.sub(r"<b>\1</b>", text)
    # Italic
    text = ITALIC_RE.sub(r"<i>\1</i>", text)
    return text
