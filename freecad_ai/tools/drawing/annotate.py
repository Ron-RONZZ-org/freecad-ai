"""Create, place and reconcile TechDraw dimension annotations."""

import json
import math

from .common import (
    DIMENSION_PREFIX,
    mm_value,
    parse_dimension_mode,
)
from .footprint import (
    ARROW_SIZE_MM,
    CLEARANCE_MM,
    DIMENSION_GAP_MM,
    FONT_SIZE_MM,
    LANE_STEP_MM,
    AnnotationGeometry,
    box_inside,
    boxes_overlap,
    dimension_fontsize,
    dimension_format,
    dimension_page_anchor,
    footprint_box,
    text_box,
    text_box_size,
    view_page_origin,
)
from .candidates import generate_options
from .solver import StaticScene, plan_placements
from .layout import _template_layout_rects
from .refs import (
    is_dimension_invalid,
    parse_geometry_spec,
    resolve_dim_references,
    dim_refs,
)
from .spec import (
    build_dimension_spec,
    view_geometry_from_view,
    _geometry_points,
)

# Backwards compatible names used by callers of the legacy helper.
_DIMENSION_GAP = DIMENSION_GAP_MM
_DIMENSION_PADDING = 12.0

_MAX_LANES = 80
_MAX_CALLOUT_SLOTS = 40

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


def _set_geometry_spec(dim, signature):
    add_property = getattr(dim, "addProperty", None)
    if callable(add_property) and not hasattr(dim, "FCAIGeomSpec"):
        try:
            add_property("App::PropertyString", "FCAIGeomSpec", "FreeCADAI",
                         "Geometry signature of the dimension candidate")
        except Exception:
            pass
    try:
        dim.FCAIGeomSpec = json.dumps(signature or {}, ensure_ascii=False,
                                      sort_keys=True)
    except Exception:
        pass


def _normalise_existing_dim(dim, view_objs, all_geoms):
    """Re-resolve an existing dimension's references; False if broken."""
    if is_dimension_invalid(dim):
        return False
    view_name = _dim_ref_view_name(dim)
    geom = all_geoms.get(view_name)
    if geom is None:
        return True
    new_refs = resolve_dim_references(dim, geom)
    if new_refs is None:
        return False
    view = view_objs.get(view_name)
    if view is None:
        view = dim_refs(dim)[0]
    if view is None:
        return False
    _current_view, current_refs = dim_refs(dim)
    if new_refs != current_refs:
        try:
            dim.References2D = [(view, new_refs)]
        except Exception:
            return False
    return True


def _dim_ref_view_name(dim):
    view = dim_refs(dim)[0]
    return str(getattr(view, "Name", "") or "")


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


def _page_free_sides(bbox, frame, obstacles):
    """Free margin (mm) on each side of a page-space bbox."""
    left, bottom, right, top = bbox
    fx, fy, fw, fh = frame
    free_left = left - fx
    free_right = fx + fw - right
    free_below = bottom - fy
    free_above = fy + fh - top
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


def _obstacle_rects(page, group, view_objs, all_geoms, existing_boxes):
    """Page-space obstacles: view geometry, title block, existing dims."""
    frame, title = _template_layout_rects(page)
    obstacles = []
    for view_name, view in view_objs.items():
        geom = all_geoms.get(view_name)
        if geom is None:
            continue
        bbox = _geom_bbox(geom)
        ox, oy = view_page_origin(group, view)
        obstacles.append((ox + bbox[0], oy + bbox[1],
                          ox + bbox[2], oy + bbox[3]))
    if title is not None:
        tx, ty, tw, th = title
        band_top = min(frame[1] + frame[3], ty + th + 20.0)
        obstacles.append((tx, ty, tx + tw, max(ty + th, band_top)))
    obstacles.extend(existing_boxes)
    return frame, obstacles


def _slot_is_free(box, frame, obstacles, placed_boxes, require_inside):
    if require_inside and not box_inside(box, frame):
        return False
    for obstacle in obstacles:
        if boxes_overlap(box, obstacle, CLEARANCE_MM):
            return False
    for placed in placed_boxes:
        if boxes_overlap(box, placed, CLEARANCE_MM):
            return False
    return True


def _span_page(cand, origin):
    if not cand.span:
        return None
    if cand.kind == "DistanceX":
        return (origin[0] + cand.span[0], origin[0] + cand.span[1])
    if cand.kind == "DistanceY":
        return (origin[1] + cand.span[0], origin[1] + cand.span[1])
    return None


def _place_linear(cand, origin, bbox_page, frame, obstacles, placed_boxes,
                  free):
    """Find the nearest free lane on either side of a view for one dim."""
    kind = cand.kind
    span = _span_page(cand, origin)
    box_w, box_h = text_box_size(kind, cand.expected, cand.fmt)
    if kind == "DistanceX":
        sides = sorted(("above", "below"), key=lambda s: -free[s])
        mid = ((span[0] + span[1]) / 2.0 if span
               else origin[0] + cand.anchor[0])
    else:
        sides = sorted(("left", "right"), key=lambda s: -free[s])
        mid = ((span[0] + span[1]) / 2.0 if span
               else origin[1] + cand.anchor[1])

    for require_inside in (True, False):
        for side in sides:
            for lane in range(_MAX_LANES):
                offset = DIMENSION_GAP_MM + lane * LANE_STEP_MM
                if kind == "DistanceX":
                    x = mid
                    if side == "above":
                        y = bbox_page[3] + offset
                    else:
                        y = bbox_page[1] - offset
                else:
                    y = mid
                    if side == "left":
                        x = bbox_page[0] - offset
                    else:
                        x = bbox_page[2] + offset
                anchor = (x, y)
                box = footprint_box(kind, cand.expected, cand.fmt, anchor,
                                    span=span)
                if _slot_is_free(box, frame, obstacles, placed_boxes,
                                 require_inside):
                    return (x - origin[0], y - origin[1]), box
    return None, None


def _callout_pitches(candidates):
    widths = []
    heights = []
    for cand in candidates:
        if cand.side != "callout":
            continue
        width, _ = text_box_size(
            cand.kind, cand.expected, cand.fmt, vertical=False)
        _, height = text_box_size(
            cand.kind, cand.expected, cand.fmt, vertical=True)
        widths.append(width)
        heights.append(height)
    col_pitch = (max(widths) if widths else 18.0) + 3.0
    row_pitch = max(8.0, (max(heights) if heights else 18.0) + 3.0)
    return col_pitch, row_pitch


def _place_callout(cand, origin, bbox_page, frame, obstacles, placed_boxes,
                   free, col_pitch, row_pitch):
    """Place a diameter/radius label outside the view on a free side."""
    cx = origin[0] + cand.anchor[0]
    cy = origin[1] + cand.anchor[1]
    sides = sorted(("right", "left", "above", "below"),
                   key=lambda s: -free.get(s, 0.0))

    for require_inside in (True, False):
        for side in sides:
            vertical = side in ("above", "below")
            box_w, box_h = text_box_size(
                cand.kind, cand.expected, cand.fmt, vertical=vertical)
            for slot in range(_MAX_CALLOUT_SLOTS):
                if side in ("right", "left"):
                    sign = 1.0 if side == "right" else -1.0
                    edge = bbox_page[2] if side == "right" else bbox_page[0]
                    x = edge + sign * (DIMENSION_GAP_MM + box_w / 2.0
                                       + slot * col_pitch)
                    y = cy
                else:
                    sign = 1.0 if side == "above" else -1.0
                    edge = bbox_page[3] if side == "above" else bbox_page[1]
                    y = edge + sign * (DIMENSION_GAP_MM + box_h / 2.0
                                       + slot * row_pitch)
                    x = cx
                anchor = (x, y)
                box = text_box(cand.kind, cand.expected, cand.fmt, anchor,
                               vertical=vertical)
                if _slot_is_free(box, frame, obstacles, placed_boxes,
                                 require_inside):
                    return (x - origin[0], y - origin[1]), box
    return None, None


def _plan_page_placements(page, group, view_objs, all_geoms,
                          candidates_by_view, existing_boxes):
    """Globally place every candidate with collision-aware candidate search."""
    frame, title = _template_layout_rects(page)
    frame_box = (frame[0], frame[1],
                 frame[0] + frame[2], frame[1] + frame[3])
    title_box = None
    if title is not None:
        tx, ty, tw, th = title
        band_top = min(frame_box[3], ty + th + 20.0)
        title_box = (tx, ty, tx + tw, max(ty + th, band_top))
    view_boxes = []
    for view_name, view in view_objs.items():
        geom = all_geoms.get(view_name)
        if geom is None:
            continue
        origin = view_page_origin(group, view)
        local = _geom_bbox(geom)
        view_boxes.append((
            view_name,
            (origin[0] + local[0], origin[1] + local[1],
             origin[0] + local[2], origin[1] + local[3]),
        ))
    fixed_geometries = tuple(
        AnnotationGeometry(label_box=tuple(box)) for box in existing_boxes)
    scene = StaticScene(
        frame=frame_box, title_box=title_box,
        view_boxes=tuple(view_boxes),
        fixed_geometries=fixed_geometries)

    groups = []
    for view_name, (_view, geom, cand_list) in candidates_by_view.items():
        view = view_objs.get(view_name)
        if view is None or geom is None:
            continue
        origin = view_page_origin(group, view)
        local = _geom_bbox(geom)
        bbox_page = (origin[0] + local[0], origin[1] + local[1],
                     origin[0] + local[2], origin[1] + local[3])
        for cand in cand_list:
            options = generate_options(cand, origin, bbox_page, geom)
            groups.append({
                "view_name": view_name,
                "candidate": cand,
                "options": options,
            })
    placements_geometry, warnings = plan_placements(groups, scene)
    placements = {
        key: anchor
        for key, (anchor, _geometry) in placements_geometry.items()
    }
    return placements, warnings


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


def _values_close(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) <= max(0.05, 0.005 * abs(b))


def _existing_dimension_boxes(doc, page, group, existing_info, view_objs):
    """Page-space text boxes of manual/adopted dimensions already on sheet."""
    boxes = []
    for info in existing_info:
        dim = info["dim"]
        view = view_objs.get(info["view"])
        if view is None and hasattr(doc, "getObject"):
            view = doc.getObject(info["view"])
        if view is None:
            continue
        anchor = dimension_page_anchor(
            doc, page, dim, view, group=group)
        dim_type = str(getattr(dim, "Type", "") or info["type"])
        fmt = dimension_format(dim_type, getattr(dim, "FormatSpec", None))
        boxes.append(text_box(
            dim_type, info.get("value"), fmt, anchor,
            fontsize=dimension_fontsize(dim)))
    return boxes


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
            "geometry_spec": parse_geometry_spec(
                getattr(dim, "FCAIGeomSpec", None)),
            "valid": _normalise_existing_dim(dim, view_objs, all_geoms),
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
            if info["used"] or not info.get("valid", True):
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
            if (info.get("geometry_spec")
                    and info["geometry_spec"] == cand.geometry_spec):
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

    existing_boxes = _existing_dimension_boxes(
        doc, page, group, existing_info, view_objs)
    placements, placement_warnings = _plan_page_placements(
        page, group, view_objs, all_geoms, by_view, existing_boxes)

    for view_name, (view, geom, cand_list) in by_view.items():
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
                _set_geometry_spec(dim, cand.geometry_spec)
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
        "placement_warnings": placement_warnings,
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
