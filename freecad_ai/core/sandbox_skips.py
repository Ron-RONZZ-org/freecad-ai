"""Per-document sandbox pre-check policy (session only).

The headless sandbox pre-check opens a copy of the active document in a fresh
FreeCAD console process. A document restore can hang there (for example a
heavy TechDraw projection), making every ``execute_code`` call wait for the
full timeout and fail even for ``print(1)``.

Two session-only records keep that from turning into a dead session:

* a document whose restore was found to hang is remembered (with its file
  revision) so later calls fail fast instead of repeating the hang;
* after an explicit user confirmation, that document may skip *only* the
  sandbox pre-check for the rest of the session. Static validation, the
  execution timeout, the undo transaction and the auto-save backup still
  apply.

Nothing here is persisted, and calling :func:`approve_skip` is NEVER done by
model-facing tools on their own — the GUI asks the user first.
"""

import os

_approved = {}          # document key -> label
_restore_failures = {}  # document key -> (revision, message, label)


def document_key(doc) -> str:
    """Stable session key for *doc*: resolved file path or unsaved name."""
    if doc is None:
        return ""
    filename = getattr(doc, "FileName", "") or ""
    if filename:
        try:
            path = os.path.realpath(os.path.abspath(os.path.expanduser(str(filename))))
        except Exception:
            path = str(filename)
        return "file:" + path
    name = getattr(doc, "Name", "") or getattr(doc, "Label", "") or "untitled"
    return "unsaved:" + str(name)


def document_label(doc) -> str:
    """Human-readable label for confirmation dialogs and warnings."""
    if doc is None:
        return ""
    label = getattr(doc, "Label", "") or getattr(doc, "Name", "") or ""
    if label:
        return str(label)
    filename = getattr(doc, "FileName", "") or ""
    if filename:
        return os.path.basename(str(filename))
    return "Untitled"


def document_revision(doc):
    """Best-effort revision token for a saved document (size, mtime)."""
    filename = getattr(doc, "FileName", "") or ""
    if not filename:
        return None
    try:
        st = os.stat(filename)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def approve_skip(doc_or_key, label: str = "") -> str:
    """Record the user's explicit approval to skip the pre-check for a doc."""
    if isinstance(doc_or_key, str) and doc_or_key:
        key = doc_or_key
        label = str(label or _approved.get(key, ""))
    else:
        key = document_key(doc_or_key)
        label = str(label or document_label(doc_or_key))
    if not key:
        return ""
    _approved[key] = label
    _restore_failures.pop(key, None)
    return key


def is_skip_approved(doc_or_key) -> bool:
    if isinstance(doc_or_key, str) and doc_or_key:
        key = doc_or_key
    else:
        key = document_key(doc_or_key)
    return bool(key and key in _approved)


def approved_label(doc_or_key) -> str:
    if isinstance(doc_or_key, str) and doc_or_key:
        key = doc_or_key
    else:
        key = document_key(doc_or_key)
    return _approved.get(key, "") if key else ""


def revoke_skip(doc_or_key) -> None:
    if isinstance(doc_or_key, str) and doc_or_key:
        key = doc_or_key
    else:
        key = document_key(doc_or_key)
    _approved.pop(key, None)


def record_restore_failure(doc, message: str) -> None:
    """Remember that opening a copy of *doc* headlessly hung."""
    key = document_key(doc)
    if not key:
        return
    _restore_failures[key] = (
        document_revision(doc), str(message), document_label(doc))


def restore_failure_message(doc):
    """Return the recorded restore-hang message if it still applies.

    A saved file whose size/mtime changed is given a fresh attempt; an unsaved
    document is remembered for the session until the user approves skipping.
    """
    key = document_key(doc)
    if not key or key not in _restore_failures:
        return None
    revision, message, _label = _restore_failures[key]
    current = document_revision(doc)
    if revision is not None and current != revision:
        _restore_failures.pop(key, None)
        return None
    return message


def clear_restore_failure(doc) -> None:
    key = document_key(doc)
    if key:
        _restore_failures.pop(key, None)


def reset_session_policy() -> None:
    """Clear both session records (tests and explicit session reset)."""
    _approved.clear()
    _restore_failures.clear()
