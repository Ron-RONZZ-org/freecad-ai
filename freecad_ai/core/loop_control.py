"""Pure decision helpers for the agentic tool loop."""

import hashlib
import json
from dataclasses import dataclass


DEFAULT_DOOMPLOOP_REPEAT_LIMIT = 3


def should_continue_loop(max_turns: int, turn: int, interrupted: bool) -> bool:
    """Return whether the agentic loop should run another turn.

    max_turns == 0 means endless. An interruption always stops the loop.
    """
    if interrupted:
        return False
    if max_turns == 0:
        return True
    return turn < max_turns


def resolve_turn_outcome(truncated: bool, tool_calls: list, interrupted: bool) -> str:
    """Classify a finished turn: "stopped", "truncated", "done" or "continue".

    Precedence matters. An interruption is the user's explicit stop and outranks
    everything. Truncation halts next: a response cut off at the output limit can
    carry half-formed tool calls, and acting on a partial payload is worse than
    stopping (issue #52). Only an intact turn earns the right to continue.
    """
    if interrupted:
        return "stopped"
    if truncated:
        return "truncated"
    return "continue" if tool_calls else "done"


def reasoning_to_persist(turn_thinking: str | None, strip_thinking: bool,
                         optimize_caching: bool,
                         api_style: str = "openai",
                         preserve_history: bool = True) -> str:
    """Return the thinking to carry from a finished turn into the history.

    The answer is "whatever the provider was actually shown, and nothing
    else". ``_tool_loop`` echoes ``reasoning_content`` back on every
    assistant turn unless the model rejects it, so leaving it out of the
    stored turn makes the next request re-render bytes the provider has
    already cached -- the #47 invariant, broken from the other side.

    ``strip_thinking`` means it was never sent (Gemma), so storing it would
    be the same divergence in reverse, and the same goes for Anthropic --
    it carries thinking as its own signed content block, which this key
    cannot represent and the loop never sends. Those two are hard
    exclusions: no switch may override them.

    Everything else is ``preserve_history``, and it defaults on. This used
    to ride on ``optimize_caching``, on the theory that keeping thinking was
    a cache optimisation. It is not. Moonshot's engineers report a clear,
    measurable drop in reply quality on turns whose ``reasoning_content`` is
    absent -- in ordinary multi-turn chat, not merely in tool loops -- and
    recommend preserving every turn's reasoning regardless of caching
    (forum thread 602). Keeping the flag as an escape hatch costs nothing;
    leaving quality behind a switch labelled for billing was the mistake.

    ``optimize_caching`` still forces preservation on, because a byte-for-
    byte prefix is exactly what that switch promises and it cannot be kept
    while dropping bytes the provider has already seen.
    """
    if strip_thinking or api_style == "anthropic":
        return ""
    if not (preserve_history or optimize_caching):
        return ""
    return turn_thinking or ""


def canonical_tool_fingerprint(tool_name: str, arguments) -> str:
    """Stable key for one tool call (same name + same arguments)."""
    try:
        rendered = json.dumps(
            arguments, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, default=str,
        )
    except (TypeError, ValueError):
        rendered = repr(arguments)
    digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    return f"{tool_name}:{digest}"


@dataclass(frozen=True)
class LoopGuardDecision:
    """What the guard decided about one tool call before execution."""

    kind: str  # "allow", "warn" or "stop"
    tool_name: str = ""
    repeat_count: int = 0
    message: str = ""


class ToolLoopGuard:
    """Stop a model that keeps repeating the same tool call without progress.

    Counts identical ``(tool_name, arguments)`` occurrences while no
    successful mutating tool has run. The first occurrence is allowed; a
    repeat returns ``warn`` (the caller skips execution and returns a notice
    with the previous result); hitting the repeat limit returns ``stop``.
    Any successful mutating tool clears the history, so legitimate repeated
    read-only calls after a model change still work.
    """

    def __init__(self, repeat_limit: int = DEFAULT_DOOMPLOOP_REPEAT_LIMIT,
                 max_entries: int = 20):
        if repeat_limit < 2:
            raise ValueError("repeat_limit must be at least 2")
        self._limit = repeat_limit
        self._max_entries = max_entries
        self._counts: dict[str, int] = {}
        self._results: dict[str, str] = {}

    @property
    def repeat_limit(self) -> int:
        return self._limit

    def reset(self) -> None:
        self._counts.clear()
        self._results.clear()

    def check(self, tool_name: str, arguments) -> LoopGuardDecision:
        """Decide before executing ``tool_name(arguments)``."""
        key = canonical_tool_fingerprint(tool_name, arguments)
        count = self._counts.get(key, 0) + 1
        if count == 1:
            return LoopGuardDecision("allow", tool_name, count)
        self._counts[key] = count
        if count >= self._limit:
            return LoopGuardDecision(
                "stop", tool_name, count,
                f"identical call to `{tool_name}` repeated {count} times "
                "with no document change — possible doom loop",
            )
        previous = self._results.get(key, "")
        return LoopGuardDecision(
            "warn", tool_name, count, self._notice(tool_name, count, previous))

    def record(self, tool_name: str, arguments, result_text: str,
               success: bool, mutated: bool) -> None:
        """Record the outcome of an allowed call."""
        if mutated and success:
            self.reset()
            return
        key = canonical_tool_fingerprint(tool_name, arguments)
        if key not in self._counts:
            self._counts[key] = 1
        self._results[key] = result_text or ""
        # Keep only the newest entries so a long legitimate conversation
        # does not grow the guard without bound.
        while len(self._counts) > self._max_entries:
            oldest = next(iter(self._counts))
            self._counts.pop(oldest, None)
            self._results.pop(oldest, None)

    @staticmethod
    def _notice(tool_name: str, count: int, previous_result: str) -> str:
        previous = (previous_result or "").strip()
        if len(previous) > 1000:
            previous = previous[:1000] + "\n…(truncated)"
        return (
            f"DOOMLOOP GUARD: `{tool_name}` was already called with the same "
            f"arguments ({count} identical calls, no document change). Do not "
            "repeat it — use the previous result below, change approach, use "
            "another tool, or ask the user for guidance.\n"
            f"Previous result:\n{previous}"
        )
