"""Cooperative tool progress reporting."""

from freecad_ai.tools.progress import progress_context, report_progress


def test_report_without_context_is_noop():
    report_progress("nothing listening")  # must not raise


def test_context_reports_and_restores_previous_callback():
    seen = []
    with progress_context(seen.append):
        report_progress("first")
        with progress_context(lambda m: seen.append("nested:" + m)):
            report_progress("second")
        report_progress("third")
    report_progress("after")
    assert seen == ["first", "nested:second", "third"]


def test_empty_message_is_ignored():
    seen = []
    with progress_context(seen.append):
        report_progress("")
    assert seen == []
