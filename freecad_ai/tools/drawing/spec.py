"""Geometry-derived dimension candidates for TechDraw projection views.

Candidates are derived from the *projected view geometry* of the orthographic
views (visible vertices / edges) rather than from raw model faces, so the
same description that creates a dimension can also be matched against an
existing one by the checker.

View-local coordinates are page millimetres (model size × group scale) in
the dimension-anchor frame (Y up; TechDraw's visible-geometry Y is converted
by ``_view_xy``); the expected dimension value is divided by the scale so it
equals the real-world measurement TechDraw reports from
``DrawViewDimension.getRawValue()``.
"""

import hashlib
import math
from dataclasses import dataclass, field

from .common import (
    _ISO_VIEWS,
    _ORTHO_VIEW_TYPES,
    _VIEW_AXES,
    _axis_label,
    _cross3,
    parse_dimension_mode,
)
from .refs import build_geometry_signature

FMT_DIST = "%.2w"
FMT_DIA = "⌀%.2w"
FMT_RAD = "R%.2w"

# An arc group whose arcs together sweep this many radians around the same
# centre/radius counts as a (possibly interrupted) full circle -> Diameter.
_FULL_CIRCLE_SWEEP = 1.7 * math.pi

# An edge component smaller than this fraction of the view's bbox diagonal is
# decorative detail (e.g. engraved text outlines fragmented into many tiny
# edges), not a structural feature to dimension.
_COMPONENT_MIN_FRACTION = 0.15

# Line edges shorter than this fraction of the view's largest dimension are
# tessellation slivers, not feature edges.
_MIN_LINE_FRACTION = 0.01

# An arc sweeping less than this angle (radians) is a near-straight HLR curve
# fitted with a giant radius, not a feature fillet.
_MIN_ARC_SWEEP = 0.2


@dataclass
class EdgeGeom:
    """One visible edge of a projected view, in view-local (page) mm."""
    index: int
    kind: str = "other"          # line | circle | arc | other
    p0: tuple | None = None
    p1: tuple | None = None
    center: tuple | None = None
    radius: float | None = None
    closed: bool = False
    sweep: float = 0.0           # radians swept (arcs/circles)
    length: float = 0.0


@dataclass
class ViewGeom:
    """Projected geometry of one DrawProjGroupItem."""
    name: str
    type: str
    scale: float
    verts: list = field(default_factory=list)
    edges: list = field(default_factory=list)


@dataclass
class DimensionCandidate:
    """One dimension the full spec wants on a view."""
    key: str
    view_name: str
    view_type: str
    kind: str                     # DistanceX | DistanceY | Diameter | Radius
    refs: list                    # ["Vertex3", "Vertex7"] or ["Edge2"]
    expected: float               # model mm (degrees for future Angle)
    fmt: str
    anchor: tuple                 # (x, y) view-local text anchor
    span: tuple | None = None     # (lo, hi) along the measurement axis
    side: str = "callout"         # "x" (below/above) | "y" (left/right) | callout
    uid: str = ""
    geometry_spec: dict = field(default_factory=dict)


def _view_xy(x, y):
    """Convert a TechDraw view-local geometry point to page/dim coordinates.

    TechDraw's visible edge/vertex coordinates have the opposite Y sign from
    the page frame used by DrawViewDimension X/Y anchors and exported SVG
    coordinates (verified on FreeCAD 1.1.4).  Store every ViewGeom point in
    the dimension-anchor frame (Y up) so spans, label anchors, extension
    lines and the checker share one coordinate system.
    """
    return (float(x), -float(y))


def _has_attr_point(obj):
    try:
        return _view_xy(obj.x, obj.y)
    except Exception:
        return None


def _edge_geom(index, edge):
    p0 = p1 = None
    length = 0.0
    try:
        length = float(edge.Length)
    except Exception:
        length = 0.0
    try:
        verts = list(getattr(edge, "Vertexes", []) or [])
    except Exception:
        verts = []
    if verts:
        try:
            p0 = _view_xy(verts[0].Point.x, verts[0].Point.y)
        except Exception:
            p0 = None
        try:
            p1 = _view_xy(verts[-1].Point.x, verts[-1].Point.y)
        except Exception:
            p1 = None
    tid = ""
    center = None
    radius = None
    try:
        curve = edge.Curve
        tid = str(curve.TypeId)
        if tid == "Part::GeomCircle":
            c = curve.Center
            center = _view_xy(c.x, c.y)
            radius = float(curve.Radius)
    except Exception:
        pass

    if tid == "Part::GeomCircle" and center is not None and radius:
        if radius > 0 and length > 0:
            sweep = length / radius
        else:
            sweep = 0.0
        closed = len(verts) <= 1
        if p0 is not None and p1 is not None:
            if (abs(p0[0] - p1[0]) < 1e-6 and abs(p0[1] - p1[1]) < 1e-6):
                closed = True
        if closed:
            sweep = 2.0 * math.pi
            kind = "circle"
        else:
            kind = "arc"
        return EdgeGeom(index=index, kind=kind, p0=p0, p1=p1,
                        center=center, radius=radius, closed=closed,
                        sweep=sweep, length=length)
    if tid == "Part::GeomLine" and p0 is not None and p1 is not None:
        return EdgeGeom(index=index, kind="line", p0=p0, p1=p1,
                        length=length)
    return EdgeGeom(index=index, kind="other", p0=p0, p1=p1,
                    center=center, radius=radius, length=length)


def view_geometry_from_view(view, default_scale=1.0):
    """Build a ViewGeom from a FreeCAD DrawProjGroupItem (duck-typed)."""
    name = str(getattr(view, "Name", "") or "")
    vtype = str(getattr(view, "Type", "") or "")
    verts = []
    try:
        for point in (view.getVisibleVertexes() or []):
            xy = _has_attr_point(point)
            if xy is not None:
                verts.append(xy)
    except Exception:
        verts = []
    edges = []
    try:
        raw_edges = list(view.getVisibleEdges() or [])
    except Exception:
        raw_edges = []
    for index, edge in enumerate(raw_edges):
        try:
            edges.append(_edge_geom(index, edge))
        except Exception:
            edges.append(EdgeGeom(index=index))
    try:
        scale = float(default_scale)
    except Exception:
        scale = 1.0
    if scale <= 0:
        scale = 1.0
    return ViewGeom(name=name, type=vtype, scale=scale, verts=verts,
                    edges=edges)


def _quantize(point, tol):
    return (round(point[0] / tol), round(point[1] / tol))


def _components(view):
    """Connected components of visible edges (shared endpoints)."""
    tol = max(0.05, 0.001 * _view_diag(view))
    parent = {}

    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    members = {}
    for edge in view.edges:
        if edge.kind == "circle" and edge.closed:
            continue
        if edge.p0 is None or edge.p1 is None:
            continue
        k0 = _quantize(edge.p0, tol)
        k1 = _quantize(edge.p1, tol)
        parent.setdefault(k0, k0)
        parent.setdefault(k1, k1)
        union(k0, k1)
        root = find(k0)
        members.setdefault(root, []).append(edge)
    # Re-attach edges to the final roots.
    comps = {}
    for edge in view.edges:
        if edge.kind == "circle" and edge.closed:
            continue
        if edge.p0 is None or edge.p1 is None:
            continue
        root = find(_quantize(edge.p0, tol))
        comps.setdefault(root, []).append(edge)
    result = []
    for edges in comps.values():
        xs = []
        ys = []
        for edge in edges:
            # Use only the edge's endpoints: an arc's centre/radius can be
            # arbitrarily far away and would otherwise inflate the component
            # bbox (engraved-text arcs have huge radii).
            if edge.p0:
                xs.append(edge.p0[0])
                ys.append(edge.p0[1])
            if edge.p1:
                xs.append(edge.p1[0])
                ys.append(edge.p1[1])
        if not xs or not ys:
            continue
        diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
        result.append((diag, edges))
    return result


def _view_diag(view):
    pts = _geometry_points(view)
    if not pts:
        return 1.0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return max(1e-6, math.hypot(max(xs) - min(xs), max(ys) - min(ys)))


def _geometry_points(view):
    pts = []
    for edge in view.edges:
        if edge.kind == "circle" and edge.center and edge.radius:
            cx, cy = edge.center
            r = edge.radius
            pts.extend([(cx - r, cy - r), (cx + r, cy + r)])
            continue
        if edge.p0:
            pts.append(edge.p0)
        if edge.p1:
            pts.append(edge.p1)
    if not pts:
        pts = list(view.verts)
    return pts


def _find_vertex(view, point, tol=0.05):
    if point is None:
        return None
    best = None
    best_d = tol
    for index, vertex in enumerate(view.verts):
        d = math.hypot(vertex[0] - point[0], vertex[1] - point[1])
        if d <= best_d:
            best_d = d
            best = index
    return best


def _real_vertex_indices(view, edges=None):
    """Vertex list indexes that belong to visible geometry (no orphan points)."""
    tol = max(0.05, 0.002 * _view_diag(view))
    points = []
    for edge in (edges if edges is not None else view.edges):
        if edge.p0:
            points.append(edge.p0)
        if edge.p1:
            points.append(edge.p1)
    if not points:
        return list(range(len(view.verts)))
    indices = []
    for index, vertex in enumerate(view.verts):
        for point in points:
            if (abs(vertex[0] - point[0]) <= tol
                    and abs(vertex[1] - point[1]) <= tol):
                indices.append(index)
                break
    return indices or list(range(len(view.verts)))


def _extreme_vertex(view, indices, axis, want_max):
    best_index = None
    best_value = None
    for index in indices:
        value = view.verts[index][axis]
        if (best_value is None
                or (value > best_value if want_max else value < best_value)):
            best_value = value
            best_index = index
    return best_index, best_value


def _candidate_key(view, kind, refs=None, expected=None, span=None):
    payload = (
        f"{view.name}|{view.type}|{kind}|"
        f"{','.join(refs or [])}|"
        f"{expected if expected is None else round(float(expected), 3)}|"
        f"{'' if span is None else round(span[0], 2)}|"
        f"{'' if span is None else round(span[1], 2)}"
    )
    return hashlib.sha1(payload.encode()).hexdigest()[:12]


def build_dimension_spec(views, mode="full"):
    """Return the ordered list of DimensionCandidates for the orthographic views.

    ``views`` is a list of ViewGeom.  ``mode`` is ``full`` (all geometry-derived
    features), ``overall`` (overall extents + full-circle diameters, the legacy
    automatic set) or ``none``.
    """
    mode = parse_dimension_mode(mode, default="full")
    if mode == "none":
        return []
    candidates = []
    claimed_axes = {}
    for view in views:
        vtype = view.type
        if vtype in _ISO_VIEWS or vtype not in _ORTHO_VIEW_TYPES:
            continue
        axes = _VIEW_AXES.get(vtype)
        if axes is None:
            continue
        direction, x_axis = axes
        y_axis = _cross3(direction, x_axis)
        scale = view.scale if view.scale > 0 else 1.0
        pts = _geometry_points(view)
        if not pts:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)
        width = maxx - minx
        height = maxy - miny
        if width <= 1e-6 or height <= 1e-6:
            continue
        # --- significant components (ignore decorative detail) ---
        view_diag = math.hypot(width, height)
        significant_edges = set()
        for comp_diag, edges in _components(view):
            if comp_diag >= _COMPONENT_MIN_FRACTION * view_diag:
                for edge in edges:
                    significant_edges.add(edge.index)
        allowed_edges = [
            edge for edge in view.edges
            if edge.index in significant_edges
            or (edge.kind == "circle" and edge.closed)
        ]
        real_indices = _real_vertex_indices(view, allowed_edges)
        seen_spans = {
            ("DistanceX", round(minx, 2), round(maxx, 2)),
            ("DistanceY", round(miny, 2), round(maxy, 2)),
        }
        seq = {"DX": 0, "DY": 0, "CX": 0, "CY": 0}

        def add(kind, refs, expected, fmt, anchor, span, side, uid):
            key = _candidate_key(view, kind, refs, expected, span)
            geometry_spec = build_geometry_signature(
                view, kind, refs, expected)
            candidates.append(DimensionCandidate(
                key=key, view_name=view.name, view_type=vtype, kind=kind,
                refs=list(refs), expected=float(expected), fmt=fmt,
                anchor=anchor, span=span, side=side, uid=uid,
                geometry_spec=geometry_spec))

        # --- overall extents (one per model axis across ortho views) ---
        x_label = _axis_label(x_axis)
        y_label = _axis_label(y_axis)
        if x_label not in claimed_axes:
            left, min_x_value = _extreme_vertex(view, real_indices, 0, False)
            right, max_x_value = _extreme_vertex(view, real_indices, 0, True)
            if (left is not None and right is not None and left != right
                    and min_x_value is not None and max_x_value is not None
                    and max_x_value - min_x_value > 1e-6):
                expected = (max_x_value - min_x_value) / scale
                add("DistanceX", [f"Vertex{left}", f"Vertex{right}"],
                    expected, FMT_DIST,
                    ((min_x_value + max_x_value) / 2.0,
                     miny - max(2.5, 0.04 * max(width, height))),
                    (min_x_value, max_x_value), "x", "Width")
                claimed_axes[x_label] = view.name
                seen_spans.add(("DistanceX", round(min_x_value, 2),
                                round(max_x_value, 2)))
        if y_label not in claimed_axes:
            bottom, min_y_value = _extreme_vertex(view, real_indices, 1, False)
            top, max_y_value = _extreme_vertex(view, real_indices, 1, True)
            if (bottom is not None and top is not None and bottom != top
                    and min_y_value is not None and max_y_value is not None
                    and max_y_value - min_y_value > 1e-6):
                expected = (max_y_value - min_y_value) / scale
                add("DistanceY", [f"Vertex{bottom}", f"Vertex{top}"],
                    expected, FMT_DIST,
                    (maxx + max(2.5, 0.04 * max(width, height)),
                     (min_y_value + max_y_value) / 2.0),
                    (min_y_value, max_y_value), "y", "Height")
                claimed_axes[y_label] = view.name
                seen_spans.add(("DistanceY", round(min_y_value, 2),
                                round(max_y_value, 2)))

        if mode == "overall":
            # Legacy behaviour: only overall sizes and full-circle diameters.
            _add_full_circles(view, scale, add)
            continue

        # --- straight feature edges ---
        orient_tol = max(0.02, 0.001 * view_diag)
        len_thresh = max(1e-6, _MIN_LINE_FRACTION * max(width, height))
        for edge in view.edges:
            if edge.kind != "line" or edge.index not in significant_edges:
                continue
            if edge.p0 is None or edge.p1 is None:
                continue
            dx = edge.p1[0] - edge.p0[0]
            dy = edge.p1[1] - edge.p0[1]
            length = math.hypot(dx, dy)
            if length < len_thresh:
                continue
            if abs(dy) <= orient_tol and abs(dx) > 1e-6:
                kind = "DistanceX"
                lo, hi = sorted((edge.p0[0], edge.p1[0]))
                span = (lo, hi)
                axis = "x"
                anchor_y = miny - max(2.5, 0.04 * max(width, height))
                anchor = ((lo + hi) / 2.0, anchor_y)
                seq_key = "DX"
            elif abs(dx) <= orient_tol and abs(dy) > 1e-6:
                kind = "DistanceY"
                lo, hi = sorted((edge.p0[1], edge.p1[1]))
                span = (lo, hi)
                axis = "y"
                anchor_x = maxx + max(2.5, 0.04 * max(width, height))
                anchor = (anchor_x, (lo + hi) / 2.0)
                seq_key = "DY"
            else:
                continue
            span_key = (kind, round(span[0], 2), round(span[1], 2))
            if span_key in seen_spans:
                continue
            i0 = _find_vertex(view, edge.p0)
            i1 = _find_vertex(view, edge.p1)
            if i0 is None or i1 is None or i0 == i1:
                continue
            expected = (hi - lo) / scale
            if expected <= 1e-6:
                continue
            seen_spans.add(span_key)
            if kind == "DistanceX":
                seq["DX"] += 1
                uid = f"DX{seq['DX']}"
            else:
                seq["DY"] += 1
                uid = f"DY{seq['DY']}"
            add(kind, [f"Vertex{i0}", f"Vertex{i1}"], expected, FMT_DIST,
                anchor, span, axis, uid)

        # --- circles and arcs ---
        _add_full_circles(view, scale, add)
        arc_groups = {}
        for edge in view.edges:
            if edge.kind != "arc":
                continue
            if edge.index not in significant_edges:
                continue
            if edge.center is None or not edge.radius:
                continue
            if edge.sweep < _MIN_ARC_SWEEP:
                continue
            gkey = (round(edge.center[0], 1), round(edge.center[1], 1),
                    round(edge.radius, 2))
            arc_groups.setdefault(gkey, []).append(edge)
        radii_seen = set()
        circle_centres = []
        for edge in view.edges:
            if (edge.kind == "circle" and edge.closed and edge.center):
                circle_centres.append((edge.center[0], edge.center[1]))
        for gkey, edges in arc_groups.items():
            cx, cy, radius = gkey
            total_sweep = sum(abs(edge.sweep) for edge in edges)
            rep = max(edges, key=lambda e: abs(e.sweep))
            if total_sweep >= _FULL_CIRCLE_SWEEP:
                circle_centres.append((cx, cy))
                add("Diameter", [f"Edge{rep.index}"],
                    (2.0 * radius) / scale, FMT_DIA,
                    (cx, cy), None, "callout", f"Dia{rep.index}")
                continue
            if total_sweep <= 1e-6:
                continue
            # Sub-0.5%-of-view arcs are HLR tessellation/fillet slivers, not
            # feature radii.
            if radius < 0.005 * view_diag:
                continue
            dedupe_radius = round(radius / scale, 2)
            if dedupe_radius in radii_seen:
                continue
            radii_seen.add(dedupe_radius)
            add("Radius", [f"Edge{rep.index}"], radius / scale, FMT_RAD,
                (cx, cy), None, "callout", f"R{rep.index}")

        # --- centre positions for circle features ---
        left_index, left_value = _extreme_vertex(view, real_indices, 0, False)
        bottom_index, bottom_value = _extreme_vertex(view, real_indices, 1, False)
        seen_centres = set()
        for cx, cy in circle_centres:  # spec line: centre positions
            ckey = (round(cx, 1), round(cy, 1))
            if ckey in seen_centres:
                continue
            seen_centres.add(ckey)
            centre_index = _find_vertex(view, (cx, cy))
            if centre_index is None:
                continue
            # Use the referenced vertex coordinates, not the edge centre: the
            # dimension measures the referenced vertex, which can differ by a
            # fraction of a millimetre from the circle centre reported by HLR.
            ref_x, ref_y = view.verts[centre_index]
            if (left_index is not None and left_value is not None
                    and abs(ref_x - left_value) > 1e-6):
                span = (min(left_value, ref_x),
                        max(left_value, ref_x))
                if ("DistanceX", round(span[0], 2),
                        round(span[1], 2)) not in seen_spans:
                    seq["CX"] += 1
                    add("DistanceX", [f"Vertex{left_index}",
                                      f"Vertex{centre_index}"],
                        abs(ref_x - left_value) / scale, FMT_DIST,
                        ((left_value + ref_x) / 2.0,
                         miny - max(2.5, 0.04 * max(width, height))),
                        span, "x", f"CX{seq['CX']}")
                    seen_spans.add(("DistanceX", round(span[0], 2),
                                    round(span[1], 2)))
            if (bottom_index is not None and bottom_value is not None
                    and abs(ref_y - bottom_value) > 1e-6):
                span = (min(bottom_value, ref_y),
                        max(bottom_value, ref_y))
                if ("DistanceY", round(span[0], 2),
                        round(span[1], 2)) not in seen_spans:
                    seq["CY"] += 1
                    add("DistanceY", [f"Vertex{bottom_index}",
                                      f"Vertex{centre_index}"],
                        abs(ref_y - bottom_value) / scale, FMT_DIST,
                        (maxx + max(2.5, 0.04 * max(width, height)),
                         (bottom_value + ref_y) / 2.0),
                        span, "y", f"CY{seq['CY']}")
                    seen_spans.add(("DistanceY", round(span[0], 2),
                                    round(span[1], 2)))
    return candidates


def _add_full_circles(view, scale, add):
    seen = set()
    for edge in view.edges:
        if edge.kind != "circle" or not edge.closed:
            continue
        if edge.center is None or not edge.radius:
            continue
        cx, cy = edge.center
        key = (round(cx, 1), round(cy, 1), round(edge.radius, 2))
        if key in seen:
            continue
        seen.add(key)
        add("Diameter", [f"Edge{edge.index}"],
            (2.0 * edge.radius) / scale, FMT_DIA,
            (cx, cy), None, "callout", f"Dia{edge.index}")
