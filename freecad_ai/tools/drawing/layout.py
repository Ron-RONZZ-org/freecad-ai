"""Template layout and projection placement for TechDraw sheets."""

import math
import os
import re

from .common import (
    DEFAULT_TEMPLATE,
    _ISO_VIEWS,
    _VIEW_AXES,
    _group_bbox,
    _mm_value,
    _view_local_bbox,
)

_DIMENSION_PADDING = 12.0
# Per-view annotation band reserved when dimensioning is enabled.  Larger
# multi-view sheets need room for dimension lanes/callout columns on every
# side of a view; the reserve grows with the number of projected views.
_ANNOTATION_MARGIN = 8.0
_ANNOTATION_MARGIN_PER_VIEW = 1.5


def _annotation_margin_for_views(view_names):
    return _ANNOTATION_MARGIN + _ANNOTATION_MARGIN_PER_VIEW * max(
        0, len(list(view_names or [])) - 1)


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
                            requested_scale, padding=3.0, dimensions=False,
                            template_path=None):
    """Choose (scale, spacing, area, positions) before HLR runs.

    Estimates projected view sizes from sampled source edges, lays them out
    with standard orthographic alignment and compact isometric placement, then
    tries standard scales and spacing values against the template's free
    areas (above / left of the title block). The group is created at its final
    scale with these positions, so HLR only runs once.
    """
    view_sizes = _projected_view_sizes(sources, view_names)
    frame, title = _template_layout_rects(page, template_path=template_path)
    areas = _candidate_layout_areas(frame, title)
    annotation_margin = 0.0
    if dimensions:
        padding = max(padding, _DIMENSION_PADDING)
        annotation_margin = _annotation_margin_for_views(view_names)
        spacing_candidates = (16.0, 14.0, 12.0, 10.0, 8.0)
    else:
        spacing_candidates = (14.0, 12.0, 10.0, 8.0, 5.0, 3.0)
    best = None
    for spacing in spacing_candidates:
        for scale in _scale_candidates(requested_scale):
            layout_sizes = {
                name: (w * scale + 2.0 * annotation_margin,
                       h * scale + 2.0 * annotation_margin)
                for name, (w, h) in view_sizes.items()
            }
            positions, bbox = _layout_view_centers(
                layout_sizes, view_names, projection, spacing)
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
    layout_sizes = {
        name: (w * scale + 2.0 * annotation_margin,
               h * scale + 2.0 * annotation_margin)
        for name, (w, h) in view_sizes.items()
    }
    positions, _bbox = _spread_layout(
        layout_sizes, view_names, projection, spacing, area, padding)
    return scale, spacing, area, positions


def _plan_projection_layout_with_templates(
        page, sources, view_names, projection, requested_scale,
        template_variants, padding=3.0, dimensions=False):
    """Pick the best template variant and layout before running HLR.

    Evaluates each template variant against the requested-scale cap and
    returns ``(variant_index, scale, spacing, area, positions)``.  The
    largest achievable scale wins; ties prefer larger spacing and then the
    smaller/first template so the sheet is not enlarged needlessly.  This
    keeps ``density_policy="auto"`` enlarge-first while avoiding a first
    projection at a scale that would immediately be abandoned.
    """
    variants = list(template_variants or [None])
    best = None
    for index, variant in enumerate(variants):
        scale, spacing, area, positions = _plan_projection_layout(
            page, sources, view_names, projection, requested_scale,
            padding=padding, dimensions=dimensions,
            template_path=variant)
        key = (scale, spacing, -index)
        if best is None or key > best[0]:
            best = (key, index, scale, spacing, area, positions)
    _key, index, scale, spacing, area, positions = best
    return index, scale, spacing, area, positions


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


def _resolve_template_svg_path(template_path):
    """Resolve a saved template path, tolerating stale AppImage mount paths.

    Documents saved from an AppImage store the old ``/tmp/.mount_...`` template
    path; the same stock template still exists under the current resource dir.
    """
    if not template_path:
        return ""
    if os.path.isfile(template_path):
        return template_path
    name = os.path.basename(template_path)
    if not name:
        return ""
    try:
        import FreeCAD as App
        root = os.path.join(
            App.getResourceDir(), "Mod", "TechDraw", "Templates")
        for candidate in (os.path.join(root, "ISO", name),
                          os.path.join(root, name)):
            if os.path.isfile(candidate):
                return candidate
        for dirpath, _dirnames, filenames in os.walk(root):
            if name in filenames:
                return os.path.join(dirpath, name)
    except Exception:
        pass
    return ""


def _svg_length_mm(value):
    """Parse an SVG length attribute (e.g. ``297mm``) as millimetres."""
    if not value:
        return None
    match = re.match(r"\s*([-+]?\d+(?:\.\d+)?)\s*([a-zA-Z]*)\s*$", str(value))
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "mm").lower()
    factors = {
        "mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0,
        "pc": 25.4 / 6.0, "px": 25.4 / 96.0,
    }
    factor = factors.get(unit)
    return number * factor if factor else None


def _svg_template_size_mm(template_path):
    """Return (width, height) in mm from an SVG template root, or None."""
    if not template_path:
        return None
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(template_path).getroot()
        width = _svg_length_mm(root.get("width"))
        height = _svg_length_mm(root.get("height"))
        if width and height and width > 0 and height > 0:
            return width, height
        view_box = root.get("viewBox")
        if view_box:
            parts = re.split(r"[\s,]+", view_box.strip())
            if len(parts) == 4:
                width = float(parts[2])
                height = float(parts[3])
                if width > 0 and height > 0:
                    # FreeCAD's exported template files use 0.1 mm user units.
                    return width / 10.0, height / 10.0
    except Exception:
        return None
    return None


def _template_layout_rects(page, template_path=None):
    """Return (frame_rect, title_block_rect) in page coordinates (mm).

    Both are (x, y, width, height) with page origin at bottom-left, converted
    from the SVG template's top-left coordinates. Falls back to a 10 mm border
    frame and no title block when the template cannot be parsed.  Pass
    *template_path* to inspect a candidate template file without having to
    assign it to ``page.Template`` first.
    """
    template = getattr(page, "Template", None)
    raw_template_path = (
        template_path if template_path is not None
        else (getattr(template, "Template", "") if template else ""))
    resolved_template = _resolve_template_svg_path(raw_template_path)
    svg_size = _svg_template_size_mm(resolved_template)
    if svg_size is not None:
        page_w, page_h = svg_size
    else:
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
        template_path = resolved_template
        if not template_path:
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

