"""Doom-loop prevention: repeated identical tool calls are intercepted."""

from freecad_ai.core.loop_control import (
    ToolLoopGuard,
    canonical_tool_fingerprint,
)


class TestToolLoopGuard:
    def test_fingerprint_ignores_argument_order(self):
        a = canonical_tool_fingerprint("tool", {"a": 1, "b": 2})
        b = canonical_tool_fingerprint("tool", {"b": 2, "a": 1})
        assert a == b
        assert a != canonical_tool_fingerprint("other", {"a": 1, "b": 2})

    def test_first_allows_then_warns_then_stops(self):
        guard = ToolLoopGuard(repeat_limit=3)
        args = {"x": 1}
        assert guard.check("inspect", args).kind == "allow"
        guard.record("inspect", args, "same result", success=True, mutated=False)

        warn = guard.check("inspect", args)
        assert warn.kind == "warn"
        assert "same result" in warn.message
        assert "DOOMLOOP GUARD" in warn.message

        stop = guard.check("inspect", args)
        assert stop.kind == "stop"
        assert "3 times" in stop.message

    def test_mutation_resets_history(self):
        guard = ToolLoopGuard(repeat_limit=3)
        args = {"x": 1}
        guard.check("create", args)
        guard.record("create", args, "ok", success=True, mutated=True)
        assert guard.check("create", args).kind == "allow"

    def test_failed_mutation_does_not_reset(self):
        guard = ToolLoopGuard(repeat_limit=3)
        args = {"x": 1}
        guard.check("create", args)
        guard.record("create", args, "Error: bad", success=False, mutated=False)
        assert guard.check("create", args).kind == "warn"

    def test_alternating_repeated_calls_are_detected(self):
        guard = ToolLoopGuard(repeat_limit=3)
        for name in ("a", "b"):
            assert guard.check(name, {}).kind == "allow"
            guard.record(name, {}, "r", success=True, mutated=False)
        assert guard.check("a", {}).kind == "warn"
        assert guard.check("b", {}).kind == "warn"
        assert guard.check("a", {}).kind == "stop"

    def test_repeat_limit_must_be_at_least_two(self):
        import pytest
        with pytest.raises(ValueError):
            ToolLoopGuard(repeat_limit=1)


