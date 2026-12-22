"""Concrete page-space placement candidates for dimension annotations.

Candidate rings and the diameter corridor are adapted from TechDraw Studio's
``rt_plan_wymiarow.py`` (Copyright (c) 2026 SQ2KRR, MIT License); see
``THIRD_PARTY_NOTICES.md``.  The implementation here is integrated with our
``DimensionCandidate``/``ViewGeom`` model and emits full leader and
extension-line geometry for the shared placement/checker footprint.
"""

from dataclasses import dataclass
import math

from .footprint import (
    CALLOUT_STEP_MM,
    DIMENSION_GAP_MM,
    LANE_STEP_MM,
    MAX_CALLOUT_SLOTS,
    MAX_LEADER_LENGTH_MM,
    MAX_LINEAR_LANES,
    MIN_LINE_GAP_MM,
    AnnotationGeometry,
    rotated_box_size,
    text_box_size,
)
from .segments import DIMENSION, EXTENSION, LEADER, normalize_segment

_DIAMETER_ANGLES = (0, 180, 45, 135, 315, 225, 90, 270)
_RADIUS_ANGLES = (45, 135, 315, 225, 0, 180, 90, 270)
# TechDraw places the dimension line below horizontal text / right of
# vertical text, while X/Y remain the text anchor.  Calibrated against
# FreeCAD 1.1.4's exported SVG for a DistanceX/DistanceY sheet.
TEXT_TO_LINE_OFFSET_MM = 4.8938


@dataclass(frozen=True)
class PlacementOption:
    """One concrete placement choice for a dimension candidate."""
    dimension_key: str
    local_anchor: tuple
    geometry: AnnotationGeometry
    side: str = ""
    lane: int = 0
    angle: float | None = None
    unary_cost: float = 0.0


def _page_point(origin, point):
    return (origin[0] + point[0], origin[1] + point[1])


def _vertex_page(geom, origin, ref):
    if geom is None or not str(ref).startswith("Vertex"):
        return None
    try:
        index = int(str(ref)[6:])
    except ValueError:
        return None
    if 0 <= index < len(geom.verts):
        return _page_point(origin, geom.verts[index])
    return None


def _edge_center_radius(geom, ref, origin):
    if geom is None or not str(ref).startswith("Edge"):
        return None
    try:
        index = int(str(ref)[4:])
    except ValueError:
        return None
    edge = next((e for e in geom.edges if e.index == index), None)
    if edge is None or edge.center is None or not edge.radius:
        return None
    return (_page_point(origin, edge.center), float(edge.radius), edge)


def _span_page(cand, origin):
    if not cand.span:
        return None
    if cand.kind == "DistanceX":
        return (origin[0] + cand.span[0], origin[0] + cand.span[1])
    if cand.kind == "DistanceY":
        return (origin[1] + cand.span[0], origin[1] + cand.span[1])
    return None


def _box_centered(anchor, kind, value, fmt, vertical=None):
    width, height = text_box_size(kind, value, fmt, vertical=vertical)
    x, y = anchor
    return (x - width / 2.0, y - height / 2.0,
            x + width / 2.0, y + height / 2.0)


def _support(ux, uy, half_w, half_h):
    return abs(ux) * half_w + abs(uy) * half_h


def _bbox_support(center, bbox, ux, uy):
    cx, cy = center
    return max((x - cx) * ux + (y - cy) * uy
               for x in (bbox[0], bbox[2])
               for y in (bbox[1], bbox[3]))


def _linear_geometry(cand, origin, anchor, span, geom):
    return _linear_geometry_from_span(
        cand.kind, cand.expected, cand.fmt, cand.refs, anchor, span,
        origin, geom)


def callout_geometry(kind, value, fmt, center, radius, anchor, angle):
    """Build the conservative callout footprint (label box + leader/corridor)."""
    ux, uy = math.cos(angle), math.sin(angle)
    base_w, base_h = text_box_size(kind, value, fmt, vertical=False)
    box_w, box_h = rotated_box_size(base_w, base_h, angle)
    box = (anchor[0] - box_w / 2.0, anchor[1] - box_h / 2.0,
           anchor[0] + box_w / 2.0, anchor[1] + box_h / 2.0)
    # Stop the leader at the label edge rather than inside the text box.
    support = _support(ux, uy, box_w / 2.0, box_h / 2.0)
    end_dist = math.hypot(anchor[0] - center[0], anchor[1] - center[1]) - support
    end = (center[0] + ux * max(0.0, end_dist),
           center[1] + uy * max(0.0, end_dist))
    if str(kind) == "Diameter":
        start = (center[0] - radius * ux, center[1] - radius * uy)
    else:
        start = (center[0] + radius * ux, center[1] + radius * uy)
    seg = normalize_segment(start, end, LEADER)
    leader_length = max(0.0, end_dist - radius) if radius else end_dist
    return AnnotationGeometry(
        label_box=box, segments=(seg,) if seg else (), kind=str(kind),
        anchor=anchor, vertical=abs(uy) > abs(ux),
        leader_length=leader_length)


def _callout_geometry(cand, center, radius, anchor, angle):
    return callout_geometry(cand.kind, cand.expected, cand.fmt,
                            center, radius, anchor, angle)


def _linear_geometry_from_span(kind, value, fmt, refs, anchor, span, origin,
                               geom, vertical=None):
    if vertical is None:
        vertical = str(kind) == "DistanceY"
    box = _box_centered(anchor, kind, value, fmt, vertical=vertical)
    segments = []
    points = [_vertex_page(geom, origin, ref) for ref in (refs or ())]
    points = [p for p in points if p is not None]
    if span is not None:
        lo, hi = sorted(span)
        if str(kind) == "DistanceX":
            y = anchor[1] - TEXT_TO_LINE_OFFSET_MM
            line = normalize_segment((lo, y), (hi, y), DIMENSION)
            if line:
                segments.append(line)
            for point in points or [(lo, y), (hi, y)]:
                seg = normalize_segment((point[0], point[1]),
                                        (point[0], y), EXTENSION)
                if seg:
                    segments.append(seg)
        elif str(kind) == "DistanceY":
            x = anchor[0] + TEXT_TO_LINE_OFFSET_MM
            line = normalize_segment((x, lo), (x, hi), DIMENSION)
            if line:
                segments.append(line)
            for point in points or [(x, lo), (x, hi)]:
                seg = normalize_segment((point[0], point[1]),
                                        (x, point[1]), EXTENSION)
                if seg:
                    segments.append(seg)
    return AnnotationGeometry(
        label_box=box, segments=tuple(segments), kind=str(kind),
        anchor=anchor, vertical=vertical)


def geometry_for_dimension(kind, refs, value, fmt, anchor_local, origin, geom,
                           vertical=None):
    """Build the shared footprint for an existing/auto DrawViewDimension."""
    kind_text = str(kind or "")
    anchor = _page_point(origin, anchor_local)
    refs = list(refs or ())
    if kind_text in ("Diameter", "Radius"):
        feature = None
        for ref in refs:
            feature = _edge_center_radius(geom, ref, origin)
            if feature is not None:
                break
        if feature is not None:
            center, radius, _edge = feature
            dx = anchor[0] - center[0]
            dy = anchor[1] - center[1]
            if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                angle = math.atan2(dy, dx)
            else:
                angle = math.pi / 2.0 if vertical else 0.0
        else:
            center, radius = anchor, 0.0
            angle = math.pi / 2.0 if vertical else 0.0
        return callout_geometry(kind_text, value, fmt, center, radius,
                                anchor, angle)
    # Linear dimension: recover the measured span from referenced vertices.
    points = []
    for ref in refs:
        point = _vertex_page(geom, origin, ref)
        if point is not None:
            points.append(point)
    span = None
    axis_kind = kind_text
    if len(points) >= 2:
        if axis_kind == "Distance":
            dx = max(p[0] for p in points) - min(p[0] for p in points)
            dy = max(p[1] for p in points) - min(p[1] for p in points)
            axis_kind = "DistanceX" if dx >= dy else "DistanceY"
        if axis_kind == "DistanceX":
            span = (min(p[0] for p in points),
                    max(p[0] for p in points))
        elif axis_kind == "DistanceY":
            span = (min(p[1] for p in points),
                    max(p[1] for p in points))
    return _linear_geometry_from_span(
        axis_kind, value, fmt, refs, anchor, span, origin, geom,
        vertical=vertical)


def _axis_positions(mid, span, label_extent):
    """Candidate label positions along the dimension line.

    Prefer the centred label; offset toward either span end (or just outside
    a short span) when an extension line would otherwise cross the text.
    """
    positions = [mid]
    if span is not None:
        lo, hi = sorted(span)
        length = hi - lo
        outside_gap = MIN_LINE_GAP_MM + 1.0
        if length < label_extent + 1.0:
            candidates = [lo - label_extent / 2.0 - outside_gap,
                          hi + label_extent / 2.0 + outside_gap]
        else:
            candidates = [lo + label_extent / 2.0,
                          hi - label_extent / 2.0]
        for value in candidates:
            if all(abs(value - existing) > 0.5 for existing in positions):
                positions.append(value)
    return positions


def _linear_options(cand, origin, bbox_page, geom):
    span = _span_page(cand, origin)
    default_anchor = _page_point(origin, cand.anchor)
    base_w, base_h = text_box_size(cand.kind, cand.expected, cand.fmt)
    options = []
    if cand.kind == "DistanceX":
        sides = ("below", "above")
        mid = ((span[0] + span[1]) / 2.0 if span else default_anchor[0])
        axis_positions = _axis_positions(mid, span, base_w)
        for side in sides:
            for lane in range(MAX_LINEAR_LANES):
                offset = DIMENSION_GAP_MM + lane * LANE_STEP_MM
                # TechDraw renders the dimension line below the text.
                # "below" has the text nearest the view (offset from the
                # bottom edge); "above" has the line nearest the view, so
                # add the text-to-line offset to keep the line clear.
                y = (bbox_page[1] - offset if side == "below"
                     else bbox_page[3] + offset + TEXT_TO_LINE_OFFSET_MM)
                for shift_index, x in enumerate(axis_positions):
                    anchor = (x, y)
                    geometry = _linear_geometry(
                        cand, origin, anchor, span, geom)
                    unary = 0.35 * lane + 0.8 * shift_index
                    if side == ("below" if default_anchor[1] <=
                                (bbox_page[1] + bbox_page[3]) / 2.0
                                else "above"):
                        unary += 0.0
                    else:
                        unary += 1.5
                    options.append(PlacementOption(
                        dimension_key=cand.key,
                        local_anchor=(anchor[0] - origin[0],
                                      anchor[1] - origin[1]),
                        geometry=geometry, side=side, lane=lane,
                        unary_cost=unary))
    else:
        sides = ("left", "right")
        mid = ((span[0] + span[1]) / 2.0 if span else default_anchor[1])
        axis_positions = _axis_positions(mid, span, base_h)
        for side in sides:
            for lane in range(MAX_LINEAR_LANES):
                offset = DIMENSION_GAP_MM + lane * LANE_STEP_MM
                # TechDraw renders the dimension line right of the text.
                # "right" has the text nearest the view; "left" has the
                # line nearest the view, so subtract the offset there.
                x = (bbox_page[0] - offset - TEXT_TO_LINE_OFFSET_MM
                     if side == "left" else bbox_page[2] + offset)
                for shift_index, y in enumerate(axis_positions):
                    anchor = (x, y)
                    geometry = _linear_geometry(
                        cand, origin, anchor, span, geom)
                    unary = 0.35 * lane + 0.8 * shift_index
                    if side == ("right" if default_anchor[0] >=
                                (bbox_page[0] + bbox_page[2]) / 2.0
                                else "left"):
                        unary += 0.0
                    else:
                        unary += 1.5
                    options.append(PlacementOption(
                        dimension_key=cand.key,
                        local_anchor=(anchor[0] - origin[0],
                                      anchor[1] - origin[1]),
                        geometry=geometry, side=side, lane=lane,
                        unary_cost=unary))
    return options


def _callout_options(cand, origin, bbox_page, geom):
    default_anchor = _page_point(origin, cand.anchor)
    feature = None
    for ref in cand.refs or ():
        feature = _edge_center_radius(geom, ref, origin)
        if feature is not None:
            break
    if feature is None:
        feature = (default_anchor, 0.0, None)
    center, radius, _edge = feature
    angles = _DIAMETER_ANGLES if cand.kind == "Diameter" else _RADIUS_ANGLES
    options = []
    base_w, base_h = text_box_size(
        cand.kind, cand.expected, cand.fmt, vertical=False)
    for order, degrees in enumerate(angles):
        angle = math.radians(degrees)
        ux, uy = math.cos(angle), math.sin(angle)
        box_w, box_h = rotated_box_size(base_w, base_h, angle)
        label_support = _support(ux, uy, box_w / 2.0, box_h / 2.0)
        bbox_support = _bbox_support(center, bbox_page, ux, uy)
        base = max(0.0, bbox_support) + label_support + DIMENSION_GAP_MM
        for slot in range(MAX_CALLOUT_SLOTS):
            dist = base + slot * CALLOUT_STEP_MM
            leader_length = max(0.0, dist - radius - label_support)
            if leader_length > MAX_LEADER_LENGTH_MM:
                break
            anchor = (center[0] + ux * dist, center[1] + uy * dist)
            geometry = _callout_geometry(
                cand, center, radius, anchor, angle)
            unary = 0.2 * leader_length + 0.08 * order + 0.8 * slot
            options.append(PlacementOption(
                dimension_key=cand.key,
                local_anchor=(anchor[0] - origin[0],
                              anchor[1] - origin[1]),
                geometry=geometry, side="callout", lane=slot,
                angle=angle, unary_cost=unary))
    if not options:
        # Keep a deterministic fallback; the solver will report its conflicts.
        anchor = default_anchor
        geometry = _callout_geometry(cand, center, radius, anchor, 0.0)
        options.append(PlacementOption(
            dimension_key=cand.key,
            local_anchor=cand.anchor, geometry=geometry, side="callout",
            unary_cost=1000.0))
    return options


def generate_options(cand, origin, bbox_page, geom):
    """Generate placement options for one spec candidate in page space."""
    if cand.side == "callout" or cand.kind in ("Diameter", "Radius"):
        return _callout_options(cand, origin, bbox_page, geom)
    return _linear_options(cand, origin, bbox_page, geom)
