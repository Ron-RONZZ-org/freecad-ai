"""Worker-loop doom-loop behaviour (needs FreeCAD's bundled PySide6)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from tests.unit._worker_harness import (
    DONE, OneClientWalker, ScriptedClient, add_seams, call, text)


class TestWorkerStopsDoomloop:
    def _worker(self, tool_output="same"):
        execute = MagicMock(return_value={
            "success": True, "output": tool_output, "error": ""})
        worker = add_seams(SimpleNamespace(
            system_prompt="", api_style="openai", registry=None,
            _max_tool_turns=30, _doomloop_repeat_limit=3,
            _full_response="", _thinking_text="",
            _strip_thinking=False, _optimize_caching=False,
            _preserve_reasoning=True, _final_reasoning="",
            _tool_results=[], _tool_timeline=[],
            _response_truncated=False,
            isInterruptionRequested=lambda: False,
            token_received=MagicMock(), thinking_received=MagicMock(),
            tool_call_started=MagicMock(), tool_call_finished=MagicMock(),
            response_finished=MagicMock(),
            _execute_tool_on_main_thread=execute,
            _capture_viewport_after_change=lambda: [],
        ))
        return worker, execute

    def test_identical_call_executes_once_then_warns_then_stops(self):
        from freecad_ai.ui.chat_widget import _LLMWorker
        worker, execute = self._worker()
        rounds = [
            [call("c1", "inspect", face="X"), DONE],
            [call("c2", "inspect", face="X"), DONE],
            [call("c3", "inspect", face="X"), DONE],
        ]
        client = ScriptedClient(rounds)
        _LLMWorker._tool_loop(worker, OneClientWalker(client))  # type: ignore[arg-type]

        assert execute.call_count == 1
        assert len(worker._tool_results) == 3
        assert worker._tool_results[1]["results"][0]["content"].startswith(
            "Error: DOOMLOOP GUARD")
        assert worker._tool_results[2]["results"][0]["content"].startswith(
            "Error: Doomloop guard stopped")
        assert "Stopped: repeated identical tool call `inspect`" in worker._full_response
        worker.response_finished.emit.assert_called_once()
        # The stored working copy has a tool_result for every tool_call id.
        results = [m["tool_call_id"] for m in worker._work.messages
                   if m["role"] == "tool_result"]
        assert results == ["c1", "c2", "c3"]

    def test_successful_mutating_call_may_repeat(self):
        from freecad_ai.ui.chat_widget import _LLMWorker
        worker, execute = self._worker(tool_output="ok")
        rounds = [
            [call("c1", "undo"), DONE],
            [call("c2", "undo"), DONE],
            [call("c3", "undo"), DONE],
            [text("Done."), DONE],
        ]
        client = ScriptedClient(rounds)
        _LLMWorker._tool_loop(worker, OneClientWalker(client))  # type: ignore[arg-type]

        assert execute.call_count == 3
        assert "Doomloop guard" not in worker._full_response

    def test_successful_readonly_execute_code_does_not_reset_guard(self):
        """A printing snippet succeeds too; identical repeats must still trip."""
        from freecad_ai.ui.chat_widget import _LLMWorker
        worker, execute = self._worker(tool_output="same output")
        rounds = [
            [call("c1", "execute_code", code="print('x')"), DONE],
            [call("c2", "execute_code", code="print('x')"), DONE],
            [call("c3", "execute_code", code="print('x')"), DONE],
        ]
        client = ScriptedClient(rounds)
        _LLMWorker._tool_loop(worker, OneClientWalker(client))  # type: ignore[arg-type]

        assert execute.call_count == 1
        assert "DOOMLOOP GUARD" in worker._tool_results[1]["results"][0]["content"]
        assert "Stopped: repeated identical tool call `execute_code`" in worker._full_response
