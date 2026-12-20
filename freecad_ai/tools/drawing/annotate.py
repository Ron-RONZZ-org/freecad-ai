"""Create, place and reconcile TechDraw dimension annotations."""

import math

from .common import (
    DIMENSION_PREFIX,
    mm_value,
    parse_dimension_mode,
)
from .layout import _template_layout_rects
from .spec import (
    build_dimension_spec,
    view_geometry_from_view,
    _geometry_points,
)

FONT_SIZE_MM = 5.0
ARROW_SIZE_MM = 3.5
LANE_STEP_MM = 7.0
DIMENSION_GAP_MM = 5.0
# Backwards compatible names used by the export layout planner.
_DIMENSION_GAP = DIMENSION_GAP_MM
_DIMENSION_PADDING = 8.0

_ALLOWED_MANUAL_TYPES = (
    "DistanceX", "DistanceY", "Distance", "Diameter", "Radius", "Angle",
)

# Only identical measurement directions are adoptable.  A generic
# "Distance" dimension has no axis and is kept as an extra rather than
# pretending it covers a DistanceX/DistanceY candidate.
_TYPE_FAMILY = {
    "Distance": ("Distance",),
    "DistanceX": ("DistanceX",),
    "DistanceY": ("DistanceY",),
    "Diameter": ("Diameter",),
    "Radius": ("Radius",),
}


def style_dimension(dim, fontsize=FONT_SIZE_MM, arrowsize=ARROW_SIZE_MM):
    """Apply the sheet's ISO dimension style to a DrawViewDimension."""
    vo = getattr(dim, "ViewObject", None)
    if vo is None:
        return
    for attr, value in (
            ("Fontsize", fontsize),
            ("Arrowsize", arrowsize),
            ("ArrowStyle", "Filled arrow"),
            ("StandardAndStyle", "ISO Oriented"),
    ):
        try:
            setattr(vo, attr, value)
        except Exception:
            pass


def _set_marker_key(dim, key):
    add_property = getattr(dim, "addProperty", None)
    if callable(add_property) and not hasattr(dim, "FCAIDimKey"):
        try:
            add_property("App::PropertyString", "FCAIDimKey", "FreeCADAI",
                         "Key of the geometry-derived dimension candidate")
        except Exception:
            pass
    try:
        dim.FCAIDimKey = key
    except Exception:
        pass


def remove_auto_dimensions(doc, page):
    """Remove dimensions previously added by the automatic annotator."""
    for view in list(getattr(page, "Views", []) or []):
        if not str(getattr(view, "Name", "")).startswith(
                DIMENSION_PREFIX + "_"):
            continue
        try:
            page.removeView(view)
        except Exception:
            pass
        try:
            doc.removeObject(view.Name)
        except Exception:
            pass


def _make_auto_dimension(doc, page, view, name, dim_type, subelements,
                         x, y):
    """Low-level creator kept for callers of the legacy helper."""
    dim = doc.addObject("TechDraw::DrawViewDimension", name)
    dim.Type = dim_type
    dim.MeasureType = "Projected"
    try:
        dim.ScaleType = "Page"
    except Exception:
        pass
    dim.References2D = [(view, subelements)]
    dim.X = float(x)
    dim.Y = float(y)
    page.addView(dim)
    style_dimension(dim)
    return dim


def _geom_bbox(geom):
    pts = _geometry_points(geom)
    if not pts:
        return 0.0, 0.0, 1.0, 1.0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _free_sides(page, group, view, geom, all_geoms):
    """Free margin (mm) on each side of one view inside its group/frame."""
    b = _geom_bbox(geom)
    vx = mm_value(getattr(view, "X", 0.0)) or 0.0
    vy = mm_value(getattr(view, "Y", 0.0)) or 0.0
    left, bottom = vx + b[0], vy + b[1]
    right, top = vx + b[2], vy + b[3]
    gx = mm_value(getattr(group, "X", 0.0)) or 0.0
    gy = mm_value(getattr(group, "Y", 0.0)) or 0.0
    frame, title = _template_layout_rects(page)
    frame_left = frame[0] - gx
    frame_bottom = frame[1] - gy
    frame_right = frame[0] - gx + frame[2]
    frame_top = frame[1] - gy + frame[3]
    obstacles = []
    for other in getattr(group, "Views", []) or []:
        if other is view:
            continue
        ogeom = all_geoms.get(getattr(other, "Name", ""))
        if ogeom is None:
            continue
        ob = _geom_bbox(ogeom)
        ox = mm_value(getattr(other, "X", 0.0)) or 0.0
        oy = mm_value(getattr(other, "Y", 0.0)) or 0.0
        obstacles.append((ox + ob[0], oy + ob[1], ox + ob[2], oy + ob[3]))
    if title is not None:
        obstacles.append((
            title[0] - gx, title[1] - gy,
            title[0] - gx + title[2], title[1] - gy + title[3]))
    free_left = left - frame_left
    free_right = frame_right - right
    free_below = bottom - frame_bottom
    free_above = frame_top - top
    for ob_left, ob_bottom, ob_right, ob_top in obstacles:
        if ob_right <= left:
            free_left = min(free_left, left - ob_right)
        if ob_left >= right:
            free_right = min(free_right, ob_left - right)
        if ob_top <= bottom:
            free_below = min(free_below, bottom - ob_top)
        if ob_bottom >= top:
            free_above = min(free_above, ob_bottom - top)
    return {
        "left": max(0.0, free_left), "right": max(0.0, free_right),
        "below": max(0.0, free_below), "above": max(0.0, free_above),
    }


def _pack_lanes(intervals):
    """First-fit interval packing; returns (assignments, lane_count)."""
    lanes = []
    assignments = {}
    for key, lo, hi in sorted(intervals, key=lambda item: item[1]):
        placed = False
        for index, lane in enumerate(lanes):
            if all(hi < a or lo > b for a, b in lane):
                lane.append((lo, hi))
                assignments[key] = index
                placed = True
                break
        if not placed:
            lanes.append([(lo, hi)])
            assignments[key] = len(lanes) - 1
    return assignments, len(lanes)


def _text_half_width(cand):
    # Dimension text is ~6 characters; conservative estimate in mm.
    return max(3.0, 0.32 * FONT_SIZE_MM * (len(cand.uid) + 4))


def _place_candidates(page, group, view, geom, candidates, all_geoms):
    """Compute (x, y) view-local anchor per candidate using lane packing."""
    bbox = _geom_bbox(geom)
    minx, miny, maxx, maxy = bbox
    free = _free_sides(page, group, view, geom, all_geoms)
    x_side = "above" if free["above"] > free["below"] else "below"
    y_side = "left" if free["left"] > free["right"] else "right"

    x_cands = [c for c in candidates if c.kind == "DistanceX"]
    y_cands = [c for c in candidates
               if c.kind == "DistanceY" or c.side == "callout"]

    placements = {}
    x_intervals = []
    for c in x_cands:
        lo, hi = c.span if c.span else (minx, maxx)
        pad = _text_half_width(c)
        x_intervals.append((c.key, lo - pad, hi + pad))
    x_lanes, _ = _pack_lanes(x_intervals)
    for c in x_cands:
        lo, hi = c.span if c.span else (minx, maxx)
        lane = x_lanes.get(c.key, 0)
        x = (lo + hi) / 2.0
        if x_side == "above":
            y = maxy + DIMENSION_GAP_MM + lane * LANE_STEP_MM
        else:
            y = miny - DIMENSION_GAP_MM - lane * LANE_STEP_MM
        placements[c.key] = (x, y)

    y_intervals = []
    for c in y_cands:
        if c.side == "callout":
            cx, cy = c.anchor
            if c.kind == "Diameter":
                r_view = (c.expected / 2.0) * geom.scale
            else:
                r_view = c.expected * geom.scale
            item = (cy - r_view, cy + r_view)
            pad = FONT_SIZE_MM * 0.5
        else:
            lo, hi = c.span if c.span else (miny, maxy)
            item = (lo, hi)
            pad = FONT_SIZE_MM * 0.5
        y_intervals.append((c.key, item[0] - pad, item[1] + pad))
    y_lanes, _ = _pack_lanes(y_intervals)
    for c in y_cands:
        lane = y_lanes.get(c.key, 0)
        if y_side == "left":
            x = minx - DIMENSION_GAP_MM - lane * LANE_STEP_MM
        else:
            x = maxx + DIMENSION_GAP_MM + lane * LANE_STEP_MM
        if c.side == "callout":
            y = c.anchor[1]
        elif c.span:
            y = (c.span[0] + c.span[1]) / 2.0
        else:
            y = c.anchor[1]
        placements[c.key] = (x, y)
    return placements


def _dimension_value(dim):
    try:
        return float(dim.getRawValue())
    except Exception:
        return None


def _existing_dimensions(page, exclude_generated=True):
    result = []
    for view in list(getattr(page, "Views", []) or []):
        if not str(getattr(view, "TypeId", "")).endswith("DrawViewDimension"):
            continue
        name = str(getattr(view, "Name", ""))
        if exclude_generated and name.startswith(DIMENSION_PREFIX + "_"):
            continue
        result.append(view)
    return result


def _dim_ref_view_name(dim):
    try:
        refs = dim.References2D
        if refs and refs[0]:
            return str(getattr(refs[0][0], "Name", ""))
    except Exception:
        pass
    return ""


def _values_close(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) <= max(0.05, 0.005 * abs(b))


def apply_dimensions(doc, page, group, mode="full", spacing=14.0,
                     clear_auto=True):
    """Generate and place dimensions for *group* according to *mode*.

    Returns ``(manifest, created_dimension_objects)``.  The manifest is JSON
    serialisable and lists created/adopted candidates.
    """
    mode = parse_dimension_mode(mode, default="full")
    try:
        group_scale = mm_value(getattr(group, "Scale", 1.0)) or 1.0
    except Exception:
        group_scale = 1.0
    geoms = []
    view_objs = {}
    for view in list(getattr(group, "Views", []) or []):
        geom = view_geometry_from_view(view, group_scale)
        geoms.append(geom)
        view_objs[geom.name] = view
    all_geoms = {geom.name: geom for geom in geoms}
    candidates = build_dimension_spec(geoms, mode)

    if clear_auto:
        remove_auto_dimensions(doc, page)

    existing = _existing_dimensions(page, exclude_generated=clear_auto)
    existing_info = []
    for dim in existing:
        existing_info.append({
            "dim": dim,
            "view": _dim_ref_view_name(dim),
            "type": str(getattr(dim, "Type", "")),
            "value": _dimension_value(dim),
            "key": getattr(dim, "FCAIDimKey", None),
            "used": False,
        })

    created = []
    created_objects = []
    adopted = []
    unresolved = []
    by_view = {}
    for cand in candidates:
        view = view_objs.get(cand.view_name)
        if view is None:
            unresolved.append({
                "view": cand.view_name, "kind": cand.kind,
                "expected": cand.expected, "reason": "view not found"})
            continue
        match = None
        for info in existing_info:
            if info["used"]:
                continue
            if info["key"] and info["key"] == cand.key:
                match = info
                break
            if info["view"] != cand.view_name:
                continue
            if info["type"] not in _TYPE_FAMILY.get(cand.kind, (cand.kind,)):
                continue
            if info["key"] and info["key"] != cand.key:
                continue
            if _values_close(info["value"], cand.expected):
                match = info
                break
        if match is not None:
            match["used"] = True
            adopted.append({
                "name": str(getattr(match["dim"], "Name", "")),
                "view": cand.view_name, "type": cand.kind,
                "expected": cand.expected, "value": match["value"]})
            continue
        by_view.setdefault(cand.view_name, (view, all_geoms[cand.view_name],
                                            []))[2].append(cand)

    for view_name, (view, geom, cand_list) in by_view.items():
        placements = _place_candidates(page, group, view, geom, cand_list,
                                       all_geoms)
        for cand in cand_list:
            x, y = placements.get(cand.key, cand.anchor)
            name = f"{DIMENSION_PREFIX}_{cand.view_type}_{cand.uid}"
            try:
                dim = doc.addObject("TechDraw::DrawViewDimension", name)
                dim.Type = cand.kind
                dim.MeasureType = "Projected"
                try:
                    dim.ScaleType = "Page"
                except Exception:
                    pass
                dim.References2D = [(view, list(cand.refs))]
                dim.FormatSpec = cand.fmt
                dim.X = float(x)
                dim.Y = float(y)
                page.addView(dim)
                style_dimension(dim)
                _set_marker_key(dim, cand.key)
                created.append({
                    "name": str(getattr(dim, "Name", name)),
                    "view": cand.view_name, "type": cand.kind,
                    "value": cand.expected, "refs": list(cand.refs),
                    "x": round(float(x), 2), "y": round(float(y), 2)})
                created_objects.append(dim)
            except Exception as exc:
                unresolved.append({
                    "view": cand.view_name, "kind": cand.kind,
                    "expected": cand.expected,
                    "reason": f"creation failed: {exc}"})

    manifest = {
        "mode": mode,
        "candidates": len(candidates),
        "created": created,
        "adopted": adopted,
        "unresolved": unresolved,
        "counts": {
            "candidates": len(candidates),
            "created": len(created),
            "adopted": len(adopted),
            "unresolved": len(unresolved),
        },
    }
    return manifest, created_objects


def apply_auto_dimensions(doc, page, group, enabled, spacing=14.0):
    """Legacy helper: ``enabled`` false removes dimensions, true adds overall."""
    mode = "overall" if enabled else "none"
    _manifest, objects = apply_dimensions(
        doc, page, group, mode=mode, spacing=spacing)
    return objects


_apply_auto_dimensions = apply_auto_dimensions
_remove_auto_dimensions = remove_auto_dimensions


def add_manual_dimension(doc, page, view, dim_type, references,
                         x=None, y=None, fmt=None, name=None):
    """Create one explicit DrawViewDimension on *page* referencing *view*."""
    dim_type = str(dim_type or "").strip()
    if dim_type not in _ALLOWED_MANUAL_TYPES:
        raise ValueError(
            f"Unknown dimension type {dim_type!r}. Use one of: "
            f"{', '.join(_ALLOWED_MANUAL_TYPES)}")
    refs = list(references or [])
    if not refs or not all(isinstance(r, str) and r for r in refs):
        raise ValueError(
            "references must be a non-empty list of subelement names "
            '(e.g. ["Vertex0", "Vertex1"] or ["Edge0"])')
    try:
        group_scale = mm_value(
            getattr(getattr(view, "Scale", None), "Value", None)) or 1.0
    except Exception:
        group_scale = 1.0
    geom = view_geometry_from_view(view, group_scale)
    bbox = _geom_bbox(geom)
    if x is None:
        x = (bbox[0] + bbox[2]) / 2.0
    if y is None:
        y = bbox[1] - DIMENSION_GAP_MM
    if fmt is None:
        fmt = {"Diameter": "⌀%.2w", "Radius": "R%.2w"}.get(
            dim_type, "%.2w")
    if not name:
        prefix = "UserDim_" + str(getattr(view, "Type", "View"))
        n = 1
        existing = {str(getattr(v, "Name", ""))
                    for v in getattr(page, "Views", [])}
        existing |= {str(getattr(o, "Name", ""))
                     for o in getattr(doc, "Objects", [])}
        while f"{prefix}_{n}" in existing:
            n += 1
        name = f"{prefix}_{n}"
    dim = doc.addObject("TechDraw::DrawViewDimension", name)
    dim.Type = dim_type
    dim.MeasureType = "Projected"
    try:
        dim.ScaleType = "Page"
    except Exception:
        pass
    dim.References2D = [(view, refs)]
    dim.FormatSpec = fmt
    dim.X = float(x)
    dim.Y = float(y)
    page.addView(dim)
    style_dimension(dim)
    try:
        doc.recompute()
    except Exception:
        pass
    return dim
