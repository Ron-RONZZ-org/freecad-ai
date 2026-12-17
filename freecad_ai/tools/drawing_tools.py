"""Native TechDraw drawing export.

A drawing sheet must be a real ``TechDraw::DrawPage`` built with a template and
projected views, then exported by ``TechDrawGui``.  Callers pass explicit
``objects`` to project; there is no implicit all-visible export.  Hand-rendering a sheet from
view geometry loses the template, the title block and collision-free layout.

``TechDrawGui`` is only available in a GUI-enabled FreeCAD process (desktop
FreeCAD or the freecad-mcp service under xvfb), never in ``freecadcmd`` /
``freecad -c``.  The error message says so instead of silently falling back.
"""

import json
import math
import os
import re

from .registry import ToolParam, ToolDefinition, ToolResult
from .freecad_tools import _coerce_str_list, _get_object, _with_undo

DEFAULT_TEMPLATE = "A4_Landscape_ISO5457_minimal.svg"
DEFAULT_VIEWS = ["Front", "Top", "Right"]

_GUI_UNAVAILABLE_MESSAGE = (
    "Native TechDraw export requires FreeCAD's GUI module "
    "(FreeCADGui/TechDrawGui), which cannot load in the console/headless "
    "binary (freecadcmd or `freecad -c`): {detail}. Run export_drawing inside "
    "the FreeCAD GUI (or the freecad-mcp GUI service under xvfb). Do NOT work "
    "around this by rendering a sheet directly from view geometry or writing "
    "an ad-hoc SVG/HTML sheet — that loses the template, title block, and "
    "collision-free view layout."
)


def resolve_template_path(template: str | None,
                          resource_dir: str | None = None) -> str:
    """Resolve a template path or filename against FreeCAD's TechDraw templates.

    An explicit existing path wins.  Otherwise the name is looked up under
    FreeCAD's resource directory, preferring the ISO folder where A4 lives.
    """
    name = (template or "").strip()
    if name:
        expanded = os.path.expanduser(name)
        if os.path.isabs(expanded) or os.path.exists(expanded):
            if os.path.isfile(expanded):
                return expanded
            raise FileNotFoundError(f"TechDraw template not found: {expanded}")
    else:
        name = DEFAULT_TEMPLATE

    if resource_dir is None:
        import FreeCAD as App
        resource_dir = App.getResourceDir()

    root = os.path.join(resource_dir, "Mod", "TechDraw", "Templates")
    direct = [
        os.path.join(root, "ISO", name),
        os.path.join(root, name),
    ]
    for candidate in direct:
        if os.path.isfile(candidate):
            return candidate

    for dirpath, _dirnames, filenames in os.walk(root):
        if name in filenames:
            return os.path.join(dirpath, name)

    raise FileNotFoundError(
        f"TechDraw template {name!r} not found under {root}; "
        "pass an absolute SVG template path instead."
    )


def _import_techdraw_gui():
    """Import FreeCADGui + TechDrawGui or raise an actionable error."""
    try:
        import FreeCADGui  # noqa: F401
    except Exception as exc:
        raise RuntimeError(_GUI_UNAVAILABLE_MESSAGE.format(detail=exc)) from exc
    try:
        import TechDraw  # noqa: F401
        import TechDrawGui
    except Exception as exc:
        raise RuntimeError(_GUI_UNAVAILABLE_MESSAGE.format(detail=exc)) from exc
    return TechDrawGui


def _apply_title_block(template, title_block: dict | None):
    """Override template EditableTexts; reject unknown keys with the valid list.

    Returns True when the editable text map actually changed.
    """
    if not title_block:
        return False
    if not isinstance(title_block, dict):
        raise ValueError("title_block must be an object mapping template fields to text")
    original = dict(template.EditableTexts)
    texts = dict(original)
    unknown = sorted(set(title_block) - set(texts))
    if unknown:
        raise ValueError(
            "Unknown title_block field(s): "
            f"{', '.join(unknown)}. Valid fields: {', '.join(sorted(texts))}"
        )
    for key, value in title_block.items():
        texts[key] = "" if value is None else str(value)
    if texts == original:
        return False
    template.EditableTexts = texts
    return True


# Sample values baked into FreeCAD's ISO templates (A4/A3 ... minimal) that
# must not leak into a generated drawing as if they described the user's part.
_TEMPLATE_PLACEHOLDERS = {
    "part_material": "Stainless steel Mat.No. 1.4301",
    "title": "ISO 5457 template",
    "drawing_number": "DN",
    "revision_index": "AAA",
    "approval_person": "B. Hecate",
    "creator": "A. Nemesis",
    "date_of_issue": "YYYY-MM-DD",
    "sheet_number": "X / Y",
}


def _clear_template_placeholders(template, supplied_keys, page_label):
    """Blank sample template texts that the caller did not override.

    The stock TechDraw templates ship with example values (e.g. the material
    "Stainless steel Mat.No. 1.4301", creator "A. Nemesis"). Those are not
    facts about the user's model, so clear them unless title_block explicitly
    supplied that field. The title defaults to the page label when still a
    placeholder or empty.
    """
    if template is None:
        return False
    try:
        texts = dict(template.EditableTexts)
    except Exception:
        return False
    original = dict(texts)
    supplied = set(supplied_keys or ())
    for key, sample in _TEMPLATE_PLACEHOLDERS.items():
        if key in supplied:
            continue
        if texts.get(key) == sample:
            texts[key] = ""
    if "title" not in supplied and (
            texts.get("title") in ("", _TEMPLATE_PLACEHOLDERS["title"])):
        texts["title"] = page_label or ""
    if "sheet_number" not in supplied:
        current_sheet = str(texts.get("sheet_number", "") or "").strip()
        if current_sheet in ("", _TEMPLATE_PLACEHOLDERS["sheet_number"]) or \
                re.match(r"^\d+\s*/\s*\d+$", current_sheet):
            texts["sheet_number"] = "1 / 1"
    if texts == original:
        return False
    template.EditableTexts = texts
    return True


def _show_and_update_page(page):
    """Show and update the page view provider; TechDrawGui needs that first."""
    if getattr(page, "ViewObject", None) is None:
        raise RuntimeError(
            "TechDraw page has no view provider in this FreeCAD process; "
            "export_drawing must run in the GUI (not the console binary)."
        )
    page.ViewObject.show()
    page.ViewObject.update()
    from ..ui.compat import QtWidgets
    QtWidgets.QApplication.processEvents()


_PROJECTION_TIMEOUT_S = 240.0


def _view_has_geometry(view) -> bool:
    """True once TechDraw has produced visible/hidden geometry for *view*."""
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


def _projection_is_ready(view) -> bool:
    """True once HLR has produced geometry for this view.

    Layout positions are assigned by our own planner, so readiness must not
    depend on FreeCAD's auto-distribute moving the view away from (0, 0).
    """
    return _view_has_geometry(view)


def _wait_for_projections(group, timeout: float = _PROJECTION_TIMEOUT_S):
    """Wait for TechDraw's asynchronous HLR to finish for every child view.

    DrawPage/DrawProjGroup computes projections in background HLR workers;
    an export launched right after ``doc.recompute()`` races those workers
    and can produce a blank or partial sheet (e.g. only one misplaced
    view). Pump Qt events while waiting so the GUI stays responsive, then
    verify every child view has geometry and auto-distribution positions.
    """
    import time
    try:
        from ..ui.compat import QtWidgets
    except ImportError:
        QtWidgets = None
    from .progress import report_progress
    views = list(getattr(group, "Views", []) or [])
    if not views:
        return

    def _pump():
        if QtWidgets is not None:
            QtWidgets.QApplication.processEvents()

    started = time.monotonic()
    deadline = started + timeout
    last_report = 0.0
    last_ready = -1
    while time.monotonic() < deadline:
        _pump()
        ready = sum(1 for v in views if _projection_is_ready(v))
        now = time.monotonic()
        if ready != last_ready or now - last_report >= 1.0:
            report_progress(
                "Computing TechDraw projections: "
                f"{ready}/{len(views)} views ready "
                f"({now - started:.0f}s)")
            last_ready = ready
            last_report = now
        if ready == len(views):
            # Let the group's auto-distribute update settle, then re-check.
            for _ in range(3):
                _pump()
                time.sleep(0.02)
            if all(_projection_is_ready(v) for v in views):
                report_progress("TechDraw projections ready; writing sheet...")
                return
        time.sleep(0.05)
    pending = [
        f"{getattr(v, 'Label', getattr(v, 'Name', '?'))}"
        for v in views if not _projection_is_ready(v)
    ]
    raise RuntimeError(
        "TechDraw projection did not finish within "
        f"{int(timeout)}s (unfinished views: {', '.join(pending) or 'unknown'}). "
        "The sheet was not exported rather than writing an incomplete PDF/SVG."
    )


def _add_views(doc, page, sources, views, projection, scale,
               spacing=8.0, positions=None):
    """Create the DrawProjGroup and its projections, returning the group.

    Layout positions are assigned explicitly (AutoDistribute is off) so the
    sheet can use the wide free area above the title block; HLR projection
    itself does not depend on the view position.
    """
    group = doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
    group.Source = list(sources)
    if projection:
        group.ProjectionType = projection
    group.ScaleType = "Custom"
    group.Scale = float(scale)
    group.AutoDistribute = False
    try:
        group.spacingX = float(spacing)
        group.spacingY = float(spacing)
    except Exception:
        pass
    page.addView(group)
    created = []
    for view_name in views:
        try:
            view = group.addProjection(view_name)
        except Exception as exc:
            raise ValueError(
                f"Unknown projection view {view_name!r} for TechDraw "
                f"DrawProjGroup: {exc}"
            ) from exc
        created.append(view)
    if positions:
        for view in created:
            view_type = str(getattr(view, "Type", ""))
            center = positions.get(view_type)
            if center is None:
                continue
            try:
                view.X = float(center[0])
                view.Y = float(center[1])
            except Exception:
                pass
    return group


# View direction (into the page) and horizontal axis for each TechDraw
# projection type, matching DrawProjGroup's own orientation table. Used to
# estimate projected sizes before TechDraw's asynchronous HLR runs so the
# final scale can be chosen up-front (no second HLR pass).
_VIEW_AXES = {
    "Front": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    "Top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "Bottom": ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "Left": ((-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
    "Right": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "Rear": ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),
    "FrontTopRight": (
        (0.5773502691896258, -0.5773502691896258, 0.5773502691896258),
        (0.7071067811865475, 0.7071067811865475, 0.0)),
    "FrontTopLeft": (
        (-0.5773502691896258, -0.5773502691896258, 0.5773502691896258),
        (0.7071067811865475, -0.7071067811865475, 0.0)),
    "FrontBottomRight": (
        (0.5773502691896258, -0.5773502691896258, -0.5773502691896258),
        (0.7071067811865475, 0.7071067811865475, 0.0)),
    "FrontBottomLeft": (
        (-0.5773502691896258, -0.5773502691896258, -0.5773502691896258),
        (0.7071067811865475, -0.7071067811865475, 0.0)),
}

_VIEW_INDEX_FIRST = {
    "Front": 4, "Left": 5, "Right": 3, "Top": 8, "Bottom": 1, "Rear": 6,
    "FrontTopLeft": 9, "FrontTopRight": 7, "FrontBottomLeft": 2,
    "FrontBottomRight": 0,
}
_VIEW_INDEX_THIRD = {
    "Front": 4, "Left": 3, "Right": 5, "Top": 1, "Bottom": 8, "Rear": 6,
    "FrontTopLeft": 0, "FrontTopRight": 2, "FrontBottomLeft": 7,
    "FrontBottomRight": 9,
}


def _projection_sample_points(sources):
    """Sample source edges so projected sizes can be estimated cheaply."""
    points = []
    for obj in sources:
        try:
            shape = obj.Shape
        except Exception:
            continue
        try:
            edges = shape.Edges
        except Exception:
            edges = []
        for edge in edges:
            try:
                samples = edge.discretize(Deflection=0.2)
            except Exception:
                samples = []
            for point in samples:
                points.append((point.x, point.y, point.z))
        if not edges:
            try:
                bb = shape.BoundBox
                for x in (bb.XMin, bb.XMax):
                    for y in (bb.YMin, bb.YMax):
                        for z in (bb.ZMin, bb.ZMax):
                            points.append((x, y, z))
            except Exception:
                continue
    return points


def _projected_view_sizes(sources, view_names):
    """Estimate each view's projected (width, height) before HLR."""
    points = _projection_sample_points(sources)
    source_boxes = []
    for obj in sources:
        try:
            bb = obj.Shape.BoundBox
            source_boxes.append(bb)
        except Exception:
            pass
    sizes = {}
    safety = 0.5
    for name in view_names:
        axes = _VIEW_AXES.get(name)
        if axes is None or not points:
            sizes[name] = (1.0, 1.0)
            continue
        direction, x_axis = axes
        y_axis = (
            direction[1] * x_axis[2] - direction[2] * x_axis[1],
            direction[2] * x_axis[0] - direction[0] * x_axis[2],
            direction[0] * x_axis[1] - direction[1] * x_axis[0],
        )
        xs = []
        ys = []
        for px, py, pz in points:
            xs.append(px * x_axis[0] + py * x_axis[1] + pz * x_axis[2])
            ys.append(px * y_axis[0] + py * y_axis[1] + pz * y_axis[2])
        if not xs or not ys:
            sizes[name] = (1.0, 1.0)
            continue
        sizes[name] = (max(xs) - min(xs) + safety,
                       max(ys) - min(ys) + safety)
    return sizes


def _layout_view_centers(view_sizes, view_names, projection, spacing):
    """Place view centres in group-local coordinates.

    Front is the anchor at (0, 0); orthographic views keep standard
    first/third-angle alignment (Right/Left beside Front, Top/Bottom above or
    below). Isometric views are packed into the side of the existing block
    that yields the most compact overall bounding box instead of being forced
    into the tall 2x2 corner layout — that lets a four-view sheet use the
    wide free area above the title block.
    """
    if not view_names:
        return {}, None
    if "Front" not in view_names:
        x = 0.0
        positions = {}
        heights = []
        for name in view_names:
            w, h = view_sizes.get(name, (1.0, 1.0))
            positions[name] = (x + w / 2.0, 0.0)
            x += w + spacing
            heights.append(h)
        max_h = max(heights) if heights else 1.0
        bbox = (0.0, -max_h / 2.0, max(0.0, x - spacing), max_h / 2.0)
        return positions, bbox
    third = str(projection or "First angle").lower().startswith("third")

    def size(name):
        return view_sizes.get(name, (1.0, 1.0))

    positions = {"Front": (0.0, 0.0)}
    fw, fh = size("Front")

    side_left = "Left" if third else "Right"
    side_right = "Right" if third else "Left"
    if side_left in view_names:
        w, _h = size(side_left)
        positions[side_left] = (-(fw / 2.0 + spacing + w / 2.0), 0.0)
    right_cursor = fw / 2.0
    if side_right in view_names:
        w, _h = size(side_right)
        cx = right_cursor + spacing + w / 2.0
        positions[side_right] = (cx, 0.0)
        right_cursor = cx + w / 2.0
    if "Rear" in view_names:
        w, _h = size("Rear")
        cx = right_cursor + spacing + w / 2.0
        positions["Rear"] = (cx, 0.0)
        right_cursor = cx + w / 2.0

    above_name = "Top" if third else "Bottom"
    below_name = "Bottom" if third else "Top"
    if above_name in view_names:
        _w, h = size(above_name)
        positions[above_name] = (0.0, fh / 2.0 + spacing + h / 2.0)
    if below_name in view_names:
        _w, h = size(below_name)
        positions[below_name] = (0.0, -(fh / 2.0 + spacing + h / 2.0))

    placed = list(positions)
    iso_names = [name for name in view_names if name not in positions]

    def _bbox(names, pos_map):
        xs = []
        ys = []
        for n in names:
            w, h = size(n)
            cx, cy = pos_map[n]
            xs.extend((cx - w / 2.0, cx + w / 2.0))
            ys.extend((cy - h / 2.0, cy + h / 2.0))
        if not xs:
            return None
        return (min(xs), min(ys), max(xs), max(ys))

    for name in iso_names:
        w, h = size(name)
        current = _bbox(placed, positions)
        if current is None:
            positions[name] = (0.0, 0.0)
            placed.append(name)
            continue
        minx, miny, maxx, maxy = current
        candidates = [
            (maxx + spacing + w / 2.0, 0.0),
            (minx - spacing - w / 2.0, 0.0),
            (0.0, maxy + spacing + h / 2.0),
            (0.0, miny - spacing - h / 2.0),
            (maxx + spacing + w / 2.0, (miny + maxy) / 2.0),
            (minx - spacing - w / 2.0, (miny + maxy) / 2.0),
        ]
        best_pos = None
        best_key = None
        for cx, cy in candidates:
            trial = dict(positions)
            trial[name] = (cx, cy)
            bb = _bbox(placed + [name], trial)
            if bb is None:
                continue
            area = (bb[2] - bb[0]) * (bb[3] - bb[1])
            key = (area, abs(cx) + abs(cy))
            if best_key is None or key < best_key:
                best_key = key
                best_pos = (cx, cy)
        positions[name] = best_pos or (0.0, 0.0)
        placed.append(name)
    return positions, _bbox(list(positions), positions)


_ISO_VIEWS = frozenset({
    "FrontTopRight", "FrontTopLeft", "FrontBottomRight", "FrontBottomLeft",
})


def _spread_layout(view_sizes, view_names, projection, spacing, area,
                   padding=1.0):
    """Spread the orthographic block and isometric views across the free area.

    Keeps the orthographic views as one aligned group and distributes the
    horizontal slack as [margin, gap, margin] with gap = 2*margin, placing the
    isometric column on the right; both groups are centred vertically. Falls
    back to the compact layout when there is nothing to spread or the area is
    tight.
    """
    positions, compact_bbox = _layout_view_centers(
        view_sizes, view_names, projection, spacing)
    iso_names = [n for n in view_names if n in _ISO_VIEWS]
    ortho_names = [n for n in view_names if n not in _ISO_VIEWS]
    if not iso_names or not ortho_names or "Front" not in positions:
        return positions, compact_bbox

    def size(name):
        return view_sizes.get(name, (1.0, 1.0))

    xs = []
    ys = []
    for n in ortho_names:
        w, h = size(n)
        cx, cy = positions[n]
        xs.extend((cx - w / 2.0, cx + w / 2.0))
        ys.extend((cy - h / 2.0, cy + h / 2.0))
    ominx, omaxx = min(xs), max(xs)
    ominy, omaxy = min(ys), max(ys)
    ow = omaxx - ominx
    oh = omaxy - ominy
    iso_sizes = [size(n) for n in iso_names]
    iw = max(w for w, _h in iso_sizes)
    ih = sum(h for _w, h in iso_sizes) + spacing * (len(iso_sizes) - 1)
    usable_w = max(1.0, area[2] - 2 * padding)
    usable_h = max(1.0, area[3] - 2 * padding)
    if ow + iw + spacing > usable_w or max(oh, ih) > usable_h:
        return positions, compact_bbox
    slack = usable_w - (ow + iw)
    margin = slack / 4.0
    gap = slack / 2.0
    if gap < spacing:
        return positions, compact_bbox

    area_cx = area[0] + area[2] / 2.0
    area_cy = area[1] + area[3] / 2.0
    ortho_left = area[0] + padding + margin
    ortho_cx_target = ortho_left + ow / 2.0
    ortho_cy = (ominy + omaxy) / 2.0
    dx = ortho_cx_target - (ominx + omaxx) / 2.0
    dy = area_cy - ortho_cy
    new_positions = {}
    for n in ortho_names:
        cx, cy = positions[n]
        new_positions[n] = (cx + dx, cy + dy)
    iso_cx = ortho_left + ow + gap + iw / 2.0
    cursor_top = area_cy + ih / 2.0
    for n in iso_names:
        w, h = size(n)
        cy = cursor_top - h / 2.0
        new_positions[n] = (iso_cx, cy)
        cursor_top -= h + spacing
    # Re-base so Front sits at the group origin; the handler centres the
    # resulting group bounding box in the area.
    front_x, front_y = new_positions["Front"]
    for n in list(new_positions):
        cx, cy = new_positions[n]
        new_positions[n] = (cx - front_x, cy - front_y)
    bx = []
    by = []
    for n in view_names:
        w, h = size(n)
        cx, cy = new_positions[n]
        bx.extend((cx - w / 2.0, cx + w / 2.0))
        by.extend((cy - h / 2.0, cy + h / 2.0))
    bbox = (min(bx), min(by), max(bx), max(by))
    return new_positions, bbox


def _scale_candidates(requested_scale):
    standards = (1.0, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01,
                 0.005, 0.002, 0.001)
    values = [float(requested_scale)]
    for value in standards:
        if value < requested_scale - 1e-9 and value not in values:
            values.append(value)
    return values


def _plan_projection_layout(page, sources, view_names, projection,
                            requested_scale, padding=3.0, dimensions=False):
    """Choose (scale, spacing, area, positions) before HLR runs.

    Estimates projected view sizes from sampled source edges, lays them out
    with standard orthographic alignment and compact isometric placement, then
    tries standard scales and spacing values against the template's free
    areas (above / left of the title block). The group is created at its final
    scale with these positions, so HLR only runs once.
    """
    view_sizes = _projected_view_sizes(sources, view_names)
    frame, title = _template_layout_rects(page)
    areas = _candidate_layout_areas(frame, title)
    if dimensions:
        padding = max(padding, _DIMENSION_PADDING)
        spacing_candidates = (14.0, 12.0, 10.0, 8.0)
    else:
        spacing_candidates = (14.0, 12.0, 10.0, 8.0, 5.0, 3.0)
    best = None
    for spacing in spacing_candidates:
        for scale in _scale_candidates(requested_scale):
            scaled = {name: (w * scale, h * scale)
                      for name, (w, h) in view_sizes.items()}
            positions, bbox = _layout_view_centers(
                scaled, view_names, projection, spacing)
            if bbox is None:
                continue
            width = bbox[2] - bbox[0]
            height = bbox[3] - bbox[1]
            for area in areas:
                usable_w = max(1.0, area[2] - 2 * padding)
                usable_h = max(1.0, area[3] - 2 * padding)
                if width > usable_w or height > usable_h:
                    continue
                key = (scale, spacing, area[2] * area[3])
                if best is None or key > (best[0], best[1],
                                          best[2][2] * best[2][3]):
                    best = (scale, spacing, area)
                break
    if best is None:
        best = (0.001, 3.0, (areas[0] if areas else frame))
    scale, spacing, area = best
    scaled = {name: (w * scale, h * scale)
              for name, (w, h) in view_sizes.items()}
    positions, _bbox = _spread_layout(
        scaled, view_names, projection, spacing, area, padding)
    return scale, spacing, area, positions


_ORTHO_VIEW_TYPES = frozenset({
    "Front", "Top", "Bottom", "Left", "Right", "Rear",
})
_DIMENSION_GAP = 5.0
_DIMENSION_PADDING = 8.0


def _cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _axis_label(vector) -> str:
    """Return the model axis a projected view axis measures (X, Y or Z)."""
    idx = max(range(3), key=lambda i: abs(vector[i]))
    return ("X", "Y", "Z")[idx]


def _full_circle_center(edge):
    """Return a full visible circle's (center_x, center_y) in view coordinates."""
    try:
        curve = edge.Curve
        if str(curve.TypeId) != "Part::GeomCircle":
            return None
        verts = list(getattr(edge, "Vertexes", []) or [])
        if len(verts) > 1:
            p0 = verts[0].Point
            p1 = verts[-1].Point
            if (abs(p0.x - p1.x) > 1e-6 or abs(p0.y - p1.y) > 1e-6
                    or abs(p0.z - p1.z) > 1e-6):
                return None
        center = curve.Center
        return float(center.x), float(center.y)
    except Exception:
        return None


def _remove_auto_dimensions(doc, page) -> None:
    """Remove dimensions previously added by the automatic annotator."""
    for view in list(getattr(page, "Views", []) or []):
        if not str(getattr(view, "Name", "")).startswith("FCAIDim"):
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
    dim = doc.addObject("TechDraw::DrawViewDimension", name)
    dim.Type = dim_type
    dim.MeasureType = "Projected"
    dim.References2D = [(view, subelements)]
    dim.X = float(x)
    dim.Y = float(y)
    page.addView(dim)
    return dim


def _apply_auto_dimensions(doc, page, group, enabled, spacing=14.0) -> list:
    """Add overall size and circular-feature dimensions to orthographic views.

    One overall dimension per model axis (X/Y/Z) is added across the
    orthographic views, so a three-view part drawing shows length, width and
    height once each without duplicate dimensions. Visible full circles get a
    diameter dimension. Isometric views are never dimensioned.
    """
    _remove_auto_dimensions(doc, page)
    if not enabled:
        return []
    gap = max(2.5, min(6.0, float(spacing) * 0.4))
    added = []
    seen_axes = set()
    for view in list(getattr(group, "Views", []) or []):
        view_type = str(getattr(view, "Type", ""))
        if view_type not in _ORTHO_VIEW_TYPES:
            continue
        axes = _VIEW_AXES.get(view_type)
        if axes is None:
            continue
        direction, x_axis = axes
        y_axis = _cross3(direction, x_axis)
        try:
            verts = list(view.getVisibleVertexes() or [])
            edges = list(view.getVisibleEdges() or [])
        except Exception:
            continue
        if not verts:
            continue
        xs = [float(v.x) for v in verts]
        ys = [float(v.y) for v in verts]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)
        width = maxx - minx
        height = maxy - miny
        if width <= 1e-6 or height <= 1e-6:
            continue

        x_label = _axis_label(x_axis)
        if x_label not in seen_axes:
            seen_axes.add(x_label)
            i_min = min(range(len(verts)), key=lambda i: verts[i].x)
            i_max = max(range(len(verts)), key=lambda i: verts[i].x)
            added.append(_make_auto_dimension(
                doc, page, view, f"FCAIDim_{view_type}_Width",
                "DistanceX", [f"Vertex{i_min}", f"Vertex{i_max}"],
                0.0, -(height / 2.0 + gap)))

        y_label = _axis_label(y_axis)
        if y_label not in seen_axes:
            seen_axes.add(y_label)
            i_min = min(range(len(verts)), key=lambda i: verts[i].y)
            i_max = max(range(len(verts)), key=lambda i: verts[i].y)
            added.append(_make_auto_dimension(
                doc, page, view, f"FCAIDim_{view_type}_Height",
                "DistanceY", [f"Vertex{i_min}", f"Vertex{i_max}"],
                width / 2.0 + gap, 0.0))

        for index, edge in enumerate(edges):
            center = _full_circle_center(edge)
            if center is None:
                continue
            cx, _cy = center
            added.append(_make_auto_dimension(
                doc, page, view, f"FCAIDim_{view_type}_Dia{index}",
                "Diameter", [f"Edge{index}"],
                cx, -(height / 2.0 + gap + 7.0)))
    return added


def _area_for_existing_projection(page, bbox, padding=1.0):
    frame, title = _template_layout_rects(page)
    areas = _candidate_layout_areas(frame, title)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    for area in areas:
        if (width <= max(1.0, area[2] - 2 * padding)
                and height <= max(1.0, area[3] - 2 * padding)):
            return area
    return max(areas or [frame], key=lambda a: a[2] * a[3])


def _mm_value(value):
    """Read a FreeCAD length/Quantity/string value as millimetres (float)."""
    if value is None:
        return None
    if callable(value):
        try:
            value = value()
        except Exception:
            return None
    if hasattr(value, "Value"):
        try:
            return float(value.Value)
        except Exception:
            pass
    match = re.search(r"[-+]?\d+(?:\.\d+)?", str(value))
    return float(match.group()) if match else None


def _view_local_bbox(view):
    """Bounding box of one projected view in view-local coordinates."""
    xs = []
    ys = []
    for method_name in ("getVisibleEdges", "getHiddenEdges"):
        method = getattr(view, method_name, None)
        if method is None:
            continue
        try:
            edges = method() or []
        except Exception:
            continue
        for edge in edges:
            try:
                bb = edge.BoundBox
                coords = (float(bb.XMin), float(bb.YMin),
                          float(bb.XMax), float(bb.YMax))
            except Exception:
                continue
            # Invalid/degenerate geometry can leave a BoundBox at ±DBL_MAX;
            # ignore those edges rather than poisoning the whole layout.
            if not all(math.isfinite(c) and abs(c) < 1e6 for c in coords):
                continue
            xs.extend((coords[0], coords[2]))
            ys.extend((coords[1], coords[3]))
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _group_bbox(group):
    """Combined projection bounding box in group-local coordinates."""
    xs = []
    ys = []
    for view in getattr(group, "Views", []) or []:
        local = _view_local_bbox(view)
        if local is None:
            continue
        vx = _mm_value(getattr(view, "X", 0.0)) or 0.0
        vy = _mm_value(getattr(view, "Y", 0.0)) or 0.0
        xs.extend((vx + local[0], vx + local[2]))
        ys.extend((vy + local[1], vy + local[3]))
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _template_layout_rects(page):
    """Return (frame_rect, title_block_rect) in page coordinates (mm).

    Both are (x, y, width, height) with page origin at bottom-left, converted
    from the SVG template's top-left coordinates. Falls back to a 10 mm border
    frame and no title block when the template cannot be parsed.
    """
    template = getattr(page, "Template", None)
    page_w = (_mm_value(getattr(page, "PageWidth", None))
              or _mm_value(getattr(template, "Width", None)) or 297.0)
    page_h = (_mm_value(getattr(page, "PageHeight", None))
              or _mm_value(getattr(template, "Height", None)) or 210.0)
    margin = 10.0
    fallback_frame = (margin, margin,
                      max(1.0, page_w - 2 * margin),
                      max(1.0, page_h - 2 * margin))
    try:
        import xml.etree.ElementTree as ET
        template_path = getattr(template, "Template", "") if template else ""
        if not template_path or not os.path.isfile(template_path):
            return fallback_frame, None
        root = ET.parse(template_path).getroot()
        frame = None
        title = None
        for element in root.iter():
            tag = element.tag.split("}")[-1]
            if tag != "rect":
                continue
            rect_id = element.get("id", "")
            if rect_id not in ("drawing_space_frame", "title_block_frame"):
                continue
            x = float(element.get("x", "0"))
            y = float(element.get("y", "0"))
            width = float(element.get("width", "0"))
            height = float(element.get("height", "0"))
            if (width <= 0 or height <= 0 or x < 0 or y < 0
                    or x + width > page_w * 1.05
                    or y + height > page_h * 1.05):
                continue
            rect = (x, page_h - (y + height), width, height)
            if rect_id == "drawing_space_frame":
                frame = rect
            elif rect_id == "title_block_frame":
                title = rect
        return frame or fallback_frame, title
    except Exception:
        return fallback_frame, None


def _candidate_layout_areas(frame, title):
    """Free rectangular areas of the sheet, excluding the title block."""
    fx, fy, fw, fh = frame
    if title is None:
        return [frame]
    tx, ty, tw, th = title
    # The title block's editable labels and projection symbol sit slightly
    # above the frame rect in common templates; reserve that band too.
    title_top = min(fy + fh, ty + th + 20.0)
    areas = []
    if fy < title_top < fy + fh:
        # Area above the title block, full frame width.
        areas.append((fx, title_top, fw, fy + fh - title_top))
    if tx > fx:
        # Column left of the title block, full frame height.
        areas.append((fx, fy, tx - fx, fh))
    return areas or [frame]


def _choose_page_scale(allowed: float, current: float) -> float:
    """Pick the largest standard drawing scale that does not exceed *allowed*."""
    standard = (1.0, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01,
                0.005, 0.002, 0.001)
    fits = [s for s in standard if s <= allowed + 1e-9]
    if fits:
        return max(fits)
    return allowed if allowed > 0 else current


def _format_scale_text(scale: float) -> str:
    if scale >= 1.0:
        return f"{scale:g} : 1"
    inverse = 1.0 / scale
    rounded = round(inverse)
    if abs(inverse - rounded) < 1e-6:
        return f"1 : {int(rounded)}"
    return f"1 : {inverse:.2f}".rstrip("0").rstrip(".")


def _set_template_scale_text(template, scale: float) -> None:
    if template is None:
        return
    try:
        texts = dict(template.EditableTexts)
        if "scale" in texts:
            texts["scale"] = _format_scale_text(scale)
            template.EditableTexts = texts
    except Exception:
        pass


def _layout_projection_page(doc, page, group, area=None) -> None:
    """Centre the projection group's bounding box inside a free page area.

    Scale is chosen before HLR (in _plan_projection_layout), so this only
    shifts the group to centre its real bounding box in the chosen area.
    """
    bbox = _group_bbox(group)
    if bbox is None or not all(math.isfinite(v) for v in bbox):
        return
    if area is None:
        area = _area_for_existing_projection(page, bbox)
    local_cx = (bbox[0] + bbox[2]) / 2.0
    local_cy = (bbox[1] + bbox[3]) / 2.0
    target_cx = area[0] + area[2] / 2.0
    target_cy = area[1] + area[3] / 2.0
    group.X = target_cx - local_cx
    group.Y = target_cy - local_cy
    current = _mm_value(getattr(group, "Scale", 1.0)) or 1.0
    _set_template_scale_text(getattr(page, "Template", None), current)


def _set_export_marker(page, key: str, group) -> None:
    """Mark a generated page with its reuse key and its projection group."""
    add_property = getattr(page, "addProperty", None)
    if callable(add_property):
        if not hasattr(page, "FCAIExportKey"):
            add_property("App::PropertyString", "FCAIExportKey", "FreeCADAI",
                         "Key identifying the projection setup of this sheet")
        if not hasattr(page, "FCAIGroupName"):
            add_property("App::PropertyString", "FCAIGroupName", "FreeCADAI",
                         "Name of the projection group created for this sheet")
    page.FCAIExportKey = key
    page.FCAIGroupName = group.Name


def _export_key(sources, view_names, projection, scale, template_path,
                page_name) -> str:
    payload = {
        "sources": sorted(obj.Name for obj in sources),
        "views": list(view_names),
        "projection": projection or "",
        "scale": round(float(scale), 6),
        "template": template_path,
        "page_name": page_name or "Drawing",
    }
    return json.dumps(payload, sort_keys=True)


def _find_reusable_page(doc, key: str, sources, view_names):
    """Find a previous generated page/group matching *key*, if still valid."""
    for obj in getattr(doc, "Objects", []) or []:
        if getattr(obj, "TypeId", None) != "TechDraw::DrawPage":
            continue
        if getattr(obj, "FCAIExportKey", None) != key:
            continue
        if getattr(obj, "Template", None) is None:
            continue
        group_name = getattr(obj, "FCAIGroupName", "")
        if not group_name:
            continue
        group = doc.getObject(group_name) if hasattr(doc, "getObject") else None
        if group is None or getattr(group, "TypeId", None) != "TechDraw::DrawProjGroup":
            continue
        try:
            if [s.Name for s in group.Source] != [s.Name for s in sources]:
                continue
            if [str(v.Type) for v in group.Views] != list(view_names):
                continue
        except Exception:
            continue
        return obj, group
    return None


def _output_targets(filename: str, formats: list) -> dict:
    """Resolve one output path per requested format."""
    from ..config import resolve_export_path
    if len(formats) == 1:
        return {formats[0]: resolve_export_path(filename)}
    raw = filename.strip()
    base = raw[:-4] if raw.lower().endswith((".pdf", ".svg")) else raw
    return {fmt: resolve_export_path(f"{base}.{fmt}") for fmt in formats}


def _handle_export_drawing(
    format: str = "",
    filename: str = "",
    objects: list | None = None,
    template: str = "",
    views: list | None = None,
    scale: float = 1.0,
    projection: str = "First angle",
    title_block: dict | None = None,
    page_name: str = "Drawing",
    formats: list | None = None,
    dimensions: bool = False,
) -> ToolResult:
    """Create a native TechDraw page and export it as SVG and/or PDF."""
    try:
        techdraw_gui = _import_techdraw_gui()
    except RuntimeError as exc:
        return ToolResult(success=False, output="", error=str(exc))

    requested = []
    raw_format = (format or "").strip().lower()
    if raw_format:
        requested.append(raw_format)
    coerced = _coerce_str_list(formats)
    if coerced is not None:
        if isinstance(coerced, str):
            coerced = [coerced]
        if not isinstance(coerced, (list, tuple)):
            return ToolResult(
                success=False, output="",
                error="formats must be a list of strings (svg, pdf)",
            )
        for item in coerced:
            if isinstance(item, str) and item.strip():
                requested.append(item.strip().lower())
    selected_formats = []
    for fmt_name in requested:
        if fmt_name not in ("svg", "pdf"):
            return ToolResult(
                success=False, output="",
                error=f"Unknown drawing format: {fmt_name}. Use: svg, pdf",
            )
        if fmt_name not in selected_formats:
            selected_formats.append(fmt_name)
    if not selected_formats:
        return ToolResult(
            success=False, output="",
            error="format or formats is required. Use: svg, pdf",
        )
    if not filename:
        return ToolResult(success=False, output="", error="filename is required")
    objects = _coerce_str_list(objects)
    if isinstance(objects, str):
        objects = [objects] if objects.strip() else []
    if not objects:
        return ToolResult(
            success=False, output="",
            error=(
                "objects is required: pass the explicit object name(s) to "
                "project (e.g. objects=[\"Body\"]). Implicit all-visible "
                "export is disabled so a drawing only shows the requested "
                "part(s)."
            ),
        )
    views = _coerce_str_list(views)
    view_names = list(views) if views else list(DEFAULT_VIEWS)
    if isinstance(title_block, str):
        try:
            title_block = json.loads(title_block)
        except ValueError as exc:
            return ToolResult(
                success=False, output="",
                error=f"title_block must be a JSON object: {exc}",
            )
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        return ToolResult(
            success=False, output="",
            error=f"scale must be a number, got {scale!r}",
        )
    if scale <= 0:
        return ToolResult(
            success=False, output="", error="scale must be greater than 0"
        )
    if isinstance(dimensions, str):
        dimensions = dimensions.strip().lower() in (
            "1", "true", "yes", "on", "auto", "dimensions")
    else:
        dimensions = bool(dimensions)

    def do(doc):
        sources = []
        missing = []
        for name in objects:
            obj = _get_object(doc, name)
            if obj is None:
                missing.append(name)
            else:
                sources.append(obj)
        if missing:
            return ToolResult(
                success=False, output="",
                error=f"Objects not found: {', '.join(map(str, missing))}",
            )

        template_path = resolve_template_path(template)
        page_label = page_name or "Drawing"
        key = _export_key(sources, view_names, projection, scale,
                          template_path, page_label)
        from .progress import report_progress

        reused = _find_reusable_page(doc, key, sources, view_names)
        if reused is not None:
            page, group = reused
            report_progress("Reusing ready TechDraw projections (no recompute)")
            views_ready = all(_projection_is_ready(v)
                              for v in (getattr(group, "Views", []) or []))
            doc_touched = False
            try:
                doc_touched = bool(doc.isTouched())
            except Exception:
                doc_touched = True
            if title_block:
                _apply_title_block(page.Template, title_block)
            _clear_template_placeholders(
                page.Template,
                title_block.keys() if isinstance(title_block, dict) else (),
                page_label)
            if doc_touched or not views_ready:
                doc.recompute()
                _show_and_update_page(page)
                _wait_for_projections(group)
            _layout_projection_page(doc, page, group)
            added_dims = _apply_auto_dimensions(
                doc, page, group, dimensions,
                _mm_value(getattr(group, "spacingX", 14.0)) or 14.0)
            if added_dims:
                doc.recompute()
        else:
            page = doc.addObject("TechDraw::DrawPage", page_label)
            page.Label = page_label
            tmpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
            tmpl.Template = template_path
            _apply_title_block(tmpl, title_block)
            _clear_template_placeholders(
                tmpl, title_block.keys() if isinstance(title_block, dict) else (),
                page_label)
            page.Template = tmpl

            layout_scale, spacing, area, positions = _plan_projection_layout(
                page, sources, view_names, projection, scale,
                dimensions=dimensions)
            if abs(layout_scale - scale) > 1e-9:
                report_progress(
                    f"Fitting drawing to page at {_format_scale_text(layout_scale)}...")
            group = _add_views(doc, page, sources, view_names, projection,
                               layout_scale, spacing=spacing,
                               positions=positions)
            _set_export_marker(page, key, group)
            report_progress(
                f"Starting TechDraw projection ({len(sources)} object(s), "
                f"{len(view_names)} view(s))...")
            doc.recompute()

            _show_and_update_page(page)
            _wait_for_projections(group)
            _layout_projection_page(doc, page, group, area)
            added_dims = _apply_auto_dimensions(
                doc, page, group, dimensions, spacing)
            if added_dims:
                doc.recompute()

        targets = _output_targets(filename, selected_formats)
        files = {}
        for fmt_name in selected_formats:
            target = targets[fmt_name]
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            report_progress(f"Exporting {fmt_name.upper()}...")
            if fmt_name == "svg":
                techdraw_gui.exportPageAsSvg(page, target)
            else:
                techdraw_gui.exportPageAsPdf(page, target)
            if not os.path.isfile(target) or os.path.getsize(target) == 0:
                raise RuntimeError(
                    f"TechDraw exported an empty/missing {fmt_name.upper()} "
                    f"file: {target}"
                )
            files[fmt_name] = {
                "filename": target,
                "size": os.path.getsize(target),
            }

        actual_scale = _mm_value(getattr(group, "Scale", scale))
        data = {
            "filename": targets[selected_formats[0]],
            "format": selected_formats[0],
            "page": page.Name,
            "views": view_names,
            "objects": [obj.Name for obj in sources],
            "scale": float(actual_scale if actual_scale else scale),
            "requested_scale": float(scale),
            "template": template_path,
            "proj_group": group.Name,
            "reused": reused is not None,
            "files": {fmt_name: info["filename"]
                      for fmt_name, info in files.items()},
            "sizes": {fmt_name: info["size"]
                      for fmt_name, info in files.items()},
        }
        if len(selected_formats) > 1:
            data["formats"] = selected_formats
        if len(selected_formats) == 1:
            fmt_name = selected_formats[0]
            output = (
                f"Exported native TechDraw drawing {page.Name} "
                f"({len(sources)} object(s), views: {', '.join(view_names)}) "
                f"to {targets[fmt_name]} ({fmt_name.upper()}, "
                f"{files[fmt_name]['size']} bytes)"
            )
        else:
            parts = [
                f"{fmt_name.upper()}: {targets[fmt_name]} "
                f"({files[fmt_name]['size']} bytes)"
                for fmt_name in selected_formats
            ]
            output = (
                f"Exported native TechDraw drawing {page.Name} "
                f"({len(sources)} object(s), views: {', '.join(view_names)}) "
                f"to " + "; ".join(parts)
            )
        return ToolResult(success=True, output=output, data=data)

    return _with_undo("Export drawing", do)


EXPORT_DRAWING = ToolDefinition(
    name="export_drawing",
    description=(
        "Create a native TechDraw drawing page (DrawPage + DrawSVGTemplate + "
        "projected views) and export it as SVG and/or PDF with TechDrawGui. "
        "Pass `formats` (e.g. [\"pdf\", \"svg\"]) to export several formats "
        "from one projection pass; an existing compatible sheet is reused so "
        "repeated exports do not recompute projections. `objects` is required: "
        "pass the explicit object names to project. This is a GUI-only tool: "
        "it fails loudly in the console binary because TechDrawGui cannot load "
        "there — never emulate a sheet by drawing view geometry yourself. "
        "Pass model-specific title_block fields such as part_material, title "
        "and drawing_number; stock template sample values are cleared. Set "
        "dimensions=true for automatic overall size dimensions and diameters "
        "of circular features on orthographic views."
    ),
    category="file",
    parameters=[
        ToolParam("format", "string",
                  "Export format (svg or pdf); optional when formats is given",
                  required=False, default="", enum=["svg", "pdf"]),
        ToolParam("formats", "array",
                  "Export formats to write from one projection pass "
                  "(e.g. [\"pdf\", \"svg\"])",
                  required=False,
                  items={"type": "string", "enum": ["svg", "pdf"]}),
        ToolParam("filename", "string",
                  "Output file path (absolute paths are honored; relative or "
                  "bare names resolve under the configured Export path). With "
                  "multiple formats the extension is replaced per format."),
        ToolParam("objects", "array",
                  "Explicit object names to project (required; no implicit "
                  "all-visible default)",
                  items={"type": "string"}),
        ToolParam("template", "string",
                  "SVG template path or filename (default: A4_Landscape_ISO5457_minimal.svg)",
                  required=False, default=""),
        ToolParam("views", "array",
                  "Projection views to add: e.g. Front, Top, Right, Left, "
                  "Rear, Bottom, FrontTopRight, FrontTopLeft (default: Front, Top, Right)",
                  required=False, items={"type": "string"}),
        ToolParam("scale", "number", "Drawing scale, e.g. 1.0 for 1:1 (default 1.0)",
                  required=False, default=1.0),
        ToolParam("projection", "string", "Projection convention",
                  required=False, default="First angle",
                  enum=["First angle", "Third angle"]),
        ToolParam("title_block", "object",
                  "Map of template EditableTexts fields to override, e.g. "
                  '{"title": "Flip Tab", "drawing_number": "WC-FLIPTAB-001", '
                  '"part_material": "Wood cup body, plastic lid"}. Other common '
                  "fields: document_type, general_tolerances, revision_index, "
                  "approval_person, creator, language_code, scale. Template "
                  "sample values (like 'Stainless steel Mat.No. 1.4301') are "
                  "cleared when not supplied.",
                  required=False),
        ToolParam("page_name", "string", "Label for the created TechDraw page",
                  required=False, default="Drawing"),
        ToolParam("dimensions", "boolean",
                  "Add automatic dimension annotations: one overall size per "
                  "model axis (length/width/height) and diameter dimensions "
                  "for full circular features on the orthographic views "
                  "(default False). Isometric views are never dimensioned.",
                  required=False, default=False),
    ],
    handler=_handle_export_drawing,
)

DRAWING_TOOLS = [EXPORT_DRAWING]
