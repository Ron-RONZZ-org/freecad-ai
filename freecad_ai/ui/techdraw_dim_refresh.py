"""Refresh saved TechDraw auto-dimensions after a document is reopened.

``export_drawing(dimensions="full")`` creates ``TechDraw::DrawViewDimension``
objects named ``FCAIDim_*`` (and ``add_dimension`` creates ``UserDim_*``).
Their projected views are rebuilt by TechDraw's asynchronous HLR worker on
document restore.  FreeCAD runs the dimensions during the restore pass
*before* that worker finishes, so they compute zero and are not touched again
when the view geometry arrives — the saved sheet then shows ``0`` (or missing)
dimensions until the user recomputes manually.

This module installs a small document observer that watches for those
dimensions on restored/activated documents and, once the referenced view has
geometry, enforces and recomputes only the zero-valued ``FCAIDim_*`` objects
(fast: no re-projection).  It is intentionally limited to freecad-ai's own
auto-dimension names.

Broken dimensions are not retried forever: dimensions in an ``Invalid``/``Error``
state are skipped, each referenced view geometry token is attempted at most a
few times, and reference signatures (``FCAIGeomSpec``) are re-resolved against
the current view geometry before recomputing.
"""

import time

_POLL_MS = 400
_MAX_WAIT_S = 120.0
_MAX_ATTEMPTS = 3
_DIM_PREFIXES = ("FCAIDim_", "UserDim_")
_INVALID_STATES = ("Invalid", "Error")

_pending = {}
_attempts = {}
_observer = None
_timer = None


def _doc_key(doc):
    name = getattr(doc, "Name", "")
    return str(name) if name else f"id:{id(doc)}"


def _dimension_value(dim) -> float:
    try:
        return float(dim.getRawValue())
    except Exception:
        return 0.0


def _dimension_is_invalid(dim) -> bool:
    try:
        states = getattr(dim, "State", ()) or ()
    except Exception:
        return False
    return any(str(state) in _INVALID_STATES for state in states)


def _referenced_view(dim):
    refs = getattr(dim, "References2D", None) or []
    try:
        if refs and refs[0]:
            return refs[0][0]
    except Exception:
        return None
    return None


def _view_has_geometry(view) -> bool:
    for method_name in ("getVisibleEdges", "getVisibleVertexes",
                        "getHiddenEdges", "getHiddenVertexes"):
        method = getattr(view, method_name, None)
        if method is None:
            continue
        try:
            if method():
                return True
        except Exception:
            continue
    return False


def _view_token(view):
    """Cheap fingerprint of a view's projected geometry state."""
    parts = []
    for method_name in ("getVisibleEdges", "getVisibleVertexes",
                        "getHiddenEdges", "getHiddenVertexes"):
        method = getattr(view, method_name, None)
        if method is None:
            parts.append(-1)
            continue
        try:
            parts.append(len(method() or []))
        except Exception:
            parts.append(-1)
    return tuple(parts)


def dims_needing_refresh(doc):
    """Return zero-valued FCAIDim objects whose view geometry is now ready."""
    ready = []
    try:
        objects = list(doc.Objects)
    except Exception:
        return ready
    for obj in objects:
        if getattr(obj, "TypeId", None) != "TechDraw::DrawViewDimension":
            continue
        if not str(getattr(obj, "Name", "")).startswith(_DIM_PREFIXES):
            continue
        if _dimension_is_invalid(obj):
            continue
        if _dimension_value(obj) > 1e-9:
            continue
        view = _referenced_view(obj)
        if view is not None and _view_has_geometry(view):
            ready.append(obj)
    return ready


def _repair_references(dim):
    """Re-resolve a stored geometry signature against the current view.

    Returns True when references were rewritten, False when no repair was
    needed/possible for a legacy dim, and None when a stored signature could
    not be resolved (the dimension must not be recomputed).
    """
    signature = getattr(dim, "FCAIGeomSpec", None)
    if not signature:
        return False
    try:
        from ..tools.drawing.refs import dim_refs, resolve_dim_references
        from ..tools.drawing.spec import view_geometry_from_view
    except Exception:
        return False
    try:
        view, current_refs = dim_refs(dim)
        if view is None:
            return None
        geom = view_geometry_from_view(view, 1.0)
        new_refs = resolve_dim_references(dim, geom)
        if new_refs is None:
            return None
        if new_refs == current_refs:
            return False
        dim.References2D = [(view, new_refs)]
        return True
    except Exception:
        return None


def _refresh_doc(doc) -> None:
    dims = dims_needing_refresh(doc)
    if not dims:
        return
    book = _attempts.setdefault(_doc_key(doc), {})
    selected = []
    for dim in dims:
        name = str(getattr(dim, "Name", "") or "")
        view = _referenced_view(dim)
        token = _view_token(view) if view is not None else ()
        previous = book.get(name)
        if previous is not None:
            if previous[0] == token or previous[1] >= _MAX_ATTEMPTS:
                continue
            count = previous[1] + 1
        else:
            count = 1
        repair = _repair_references(dim)
        if repair is None:
            book[name] = (token, _MAX_ATTEMPTS)
            continue
        book[name] = (token, count)
        selected.append(dim)
    if not selected:
        return
    for dim in selected:
        try:
            dim.enforceRecompute()
        except Exception:
            try:
                dim.touch()
            except Exception:
                pass
    try:
        doc.recompute(selected)
    except Exception:
        try:
            doc.recompute()
        except Exception:
            pass


def _tick():
    now = time.monotonic()
    for name in list(_pending):
        deadline = _pending[name]
        doc = None
        try:
            import FreeCAD as App
            doc = App.getDocument(name)
        except Exception:
            doc = None
        if doc is None:
            _pending.pop(name, None)
            _attempts.pop(name, None)
            continue
        try:
            _refresh_doc(doc)
        except Exception:
            pass
        if _has_unresolved_dims(doc) and now < deadline:
            continue
        _pending.pop(name, None)
        _attempts.pop(name, None)
    if not _pending and _timer is not None:
        _timer.stop()


def _has_unresolved_dims(doc) -> bool:
    book = _attempts.get(_doc_key(doc), {})
    try:
        for obj in doc.Objects:
            if (getattr(obj, "TypeId", None) != "TechDraw::DrawViewDimension"
                    or not str(getattr(obj, "Name", "")).startswith(_DIM_PREFIXES)):
                continue
            if _dimension_value(obj) > 1e-9:
                continue
            if _dimension_is_invalid(obj):
                continue
            view = _referenced_view(obj)
            token = _view_token(view) if view is not None else ()
            previous = book.get(str(getattr(obj, "Name", "") or ""))
            if previous is not None:
                if previous[0] == token:
                    continue
                if previous[1] >= _MAX_ATTEMPTS:
                    continue
            return True
    except Exception:
        return False
    return False


def _schedule(doc) -> None:
    if doc is None:
        return
    name = getattr(doc, "Name", "")
    if not name:
        return
    try:
        has_dims = any(
            getattr(obj, "TypeId", None) == "TechDraw::DrawViewDimension"
            and str(getattr(obj, "Name", "")).startswith(_DIM_PREFIXES)
            for obj in doc.Objects
        )
    except Exception:
        has_dims = False
    if not has_dims:
        return
    _pending[name] = time.monotonic() + _MAX_WAIT_S
    if _timer is not None and not _timer.isActive():
        _timer.start()


class _DimensionRefreshObserver:
    def slotFinishRestoreDocument(self, doc):
        _schedule(doc)

    def slotActivateDocument(self, doc):
        _schedule(doc)

    def slotCloseDocument(self, doc):
        name = getattr(doc, "Name", "")
        if name:
            _pending.pop(name, None)
            _attempts.pop(name, None)


def install() -> bool:
    """Install the observer and polling timer once per GUI session."""
    global _observer, _timer
    if _observer is not None:
        return True
    try:
        from .compat import QtCore
    except Exception:
        return False
    try:
        import FreeCAD as App
        _observer = _DimensionRefreshObserver()
        App.addDocumentObserver(_observer)
        _timer = QtCore.QTimer()
        _timer.setInterval(_POLL_MS)
        _timer.timeout.connect(_tick)
        return True
    except Exception:
        _observer = None
        return False
