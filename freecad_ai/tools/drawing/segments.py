"""Page-space line-segment collision primitives for dimension annotations.

The segment/rectangle and segment/segment tests are adapted from
TechDraw Studio's ``rt_kolizje_linii.py`` (Copyright (c) 2026 SQ2KRR,
MIT License); see ``THIRD_PARTY_NOTICES.md`` in this directory.  The API
here works on plain page-mm tuples and is shared by placement and checking.
"""

from dataclasses import dataclass
import math

EPS = 1e-7

# Roles that can appear in an annotation footprint.
EXTENSION = "extension"
DIMENSION = "dimension_line"
LEADER = "leader"
CORRIDOR = "corridor"


@dataclass(frozen=True)
class Segment:
    """One rendered line segment in page millimetres."""
    a: tuple
    b: tuple
    kind: str = DIMENSION

    def length(self):
        return math.hypot(self.b[0] - self.a[0], self.b[1] - self.a[1])

    def bounds(self):
        return (min(self.a[0], self.b[0]), min(self.a[1], self.b[1]),
                max(self.a[0], self.b[0]), max(self.a[1], self.b[1]))

    def reversed(self):
        return Segment(self.b, self.a, self.kind)


def _valid_point(point):
    return (isinstance(point, (tuple, list)) and len(point) == 2
            and all(isinstance(v, (int, float)) and math.isfinite(v)
                    for v in point))


def normalize_segment(a, b, kind=DIMENSION):
    """Build a valid non-degenerate Segment or return None."""
    if not _valid_point(a) or not _valid_point(b):
        return None
    seg = Segment((float(a[0]), float(a[1])), (float(b[0]), float(b[1])),
                  str(kind or DIMENSION))
    if seg.length() <= EPS:
        return None
    return seg


def segment_intersects_box(seg, box, eps=EPS):
    """True when the open interior of *seg* passes through *box*.

    ``box`` is (x0, y0, x1, y1).  A segment that merely touches the box
    boundary is not a collision; this keeps a leader ending at its own
    label edge from counting against itself.
    """
    if seg is None or box is None:
        return False
    p0, p1 = seg.a, seg.b
    x0, y0, x1, y1 = box
    lo, hi = 0.0, 1.0
    for axis in (0, 1):
        low = (x0 if axis == 0 else y0) + eps
        high = (x1 if axis == 0 else y1) - eps
        if low >= high:
            return False
        d = p1[axis] - p0[axis]
        if abs(d) <= EPS:
            if not low < p0[axis] < high:
                return False
            continue
        u, v = sorted(((low - p0[axis]) / d,
                       (high - p0[axis]) / d))
        lo = max(lo, u)
        hi = min(hi, v)
        if hi - lo <= EPS:
            return False
    return True


def segment_relation(a, b):
    """Return ``"cross"``, ``"overlap"`` or ``None`` for two segments.

    Intersections limited to a shared endpoint are ignored so adjacent
    extension lines from the same feature do not create false conflicts.
    """
    if a is None or b is None:
        return None
    p, q = a.a, a.b
    r, s = b.a, b.b
    ux, uy = q[0] - p[0], q[1] - p[1]
    vx, vy = s[0] - r[0], s[1] - r[1]
    du = math.hypot(ux, uy)
    dv = math.hypot(vx, vy)
    if min(du, dv) <= EPS:
        return None
    dx, dy = r[0] - p[0], r[1] - p[1]
    det = ux * vy - uy * vx
    if abs(det) <= EPS * du * dv:
        if abs(dx * uy - dy * ux) > EPS * du:
            return None
        t0 = (dx * ux + dy * uy) / du
        t1 = ((s[0] - p[0]) * ux + (s[1] - p[1]) * uy) / du
        overlap = min(du, max(t0, t1)) - max(0.0, min(t0, t1))
        return "overlap" if overlap > EPS else None
    t = (dx * vy - dy * vx) / det
    u = (dx * uy - dy * ux) / det
    eps_t = EPS / du
    eps_u = EPS / dv
    if -eps_t <= t <= 1 + eps_t and -eps_u <= u <= 1 + eps_u:
        if eps_t < t < 1 - eps_t or eps_u < u < 1 - eps_u:
            return "cross"
    return None


def segment_crosses_segments(seg, segments):
    """True when *seg* crosses or overlaps any other segment."""
    for other in segments:
        if segment_relation(seg, other) is not None:
            return True
    return False


def point_to_segment_distance(point, seg):
    """Shortest distance from *point* to a finite segment."""
    px, py = point
    ax, ay = seg.a
    bx, by = seg.b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 <= EPS:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / length2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def segment_distance(a, b):
    """Shortest distance between two finite segments (0 when intersecting)."""
    if a is None or b is None:
        return float("inf")
    if segment_relation(a, b) is not None:
        return 0.0
    return min(
        point_to_segment_distance(a.a, b),
        point_to_segment_distance(a.b, b),
        point_to_segment_distance(b.a, a),
        point_to_segment_distance(b.b, a),
    )


def _segment_box_edges(box):
    x0, y0, x1, y1 = box
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    edges = []
    for index in range(4):
        edge = normalize_segment(
            corners[index], corners[(index + 1) % 4], DIMENSION)
        if edge is not None:
            edges.append(edge)
    return edges


def segment_box_distance(seg, box):
    """Shortest distance between a segment and an axis-aligned box."""
    if seg is None or box is None:
        return float("inf")
    if segment_intersects_box(seg, box):
        return 0.0
    return min(
        [segment_distance(seg, edge)
         for edge in _segment_box_edges(box)]
        or [float("inf")])


def segment_box_within(seg, box, gap):
    """True when *seg* is closer than *gap* to *box* (fast bounds reject)."""
    if seg is None or box is None:
        return False
    if not box_intersects_box(seg.bounds(), box, gap):
        return False
    return segment_box_distance(seg, box) < gap


def segments_within(a, b, gap):
    """True when two segments are closer than *gap* (fast bounds reject)."""
    if a is None or b is None:
        return False
    if not box_intersects_box(a.bounds(), b.bounds(), gap):
        return False
    return segment_distance(a, b) < gap


def segments_share_endpoint(a, b, eps=EPS):
    """True when two segments meet at a common endpoint."""
    if a is None or b is None:
        return False
    for pa in (a.a, a.b):
        for pb in (b.a, b.b):
            if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) <= eps:
                return True
    return False


def box_intersects_box(a, b, clearance=0.0):
    """Inclusive box overlap helper used by placement/checking."""
    return (a[0] - clearance < b[2] and b[0] - clearance < a[2]
            and a[1] - clearance < b[3] and b[1] - clearance < a[3])


def box_is_inside(box, rect):
    return (box[0] >= rect[0] and box[1] >= rect[1]
            and box[2] <= rect[0] + rect[2]
            and box[3] <= rect[1] + rect[3])


def point_in_box(point, box, eps=EPS):
    return (box[0] - eps <= point[0] <= box[2] + eps
            and box[1] - eps <= point[1] <= box[3] + eps)
