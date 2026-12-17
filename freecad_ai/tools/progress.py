"""Cooperative progress reporting for long-running tool handlers.

A tool handler can call :func:`report_progress` with a short human-readable
status while it works. The chat widget installs a callback for the duration
of a main-thread tool execution via :func:`progress_context`; when no
callback is installed (tests, MCP server, console use) reporting is a no-op.
Thread-local state keeps a worker-thread tool from reaching a UI callback
that belongs to another thread.
"""

import contextlib
import threading

_state = threading.local()


def report_progress(message: str) -> None:
    """Report a progress line to the active callback, if any."""
    callback = getattr(_state, "callback", None)
    if callback is not None and message:
        callback(message)


@contextlib.contextmanager
def progress_context(callback):
    """Install *callback* for tool handlers run in this thread."""
    previous = getattr(_state, "callback", None)
    _state.callback = callback
    try:
        yield
    finally:
        _state.callback = previous
