"""Shared dimension text footprints in page coordinates.

Placement and checking must agree on the space a dimension annotation
occupies.  Both modules use the helpers here so a dimension that the placer
believes is clear is also reported clear by the checker.
"""

from dataclasses import dataclass
import math
import re

from .common import mm_value
from .segments import Segment

FONT_SIZE_MM = 5.0
ARROW_SIZE_MM = 3.5
# Minimum legibility spacing between independent annotations.  The lane step
# must clear the text box half-extent plus the text-to-line offset (see
# candidates.TEXT_TO_LINE_OFFSET_MM) and leave the label gap between lanes.
MIN_LABEL_GAP_MM = 3.0
MIN_LINE_GAP_MM = 2.0
MIN_VIEW_GAP_MM = 3.0
MIN_FRAME_GAP_MM = 3.0
LANE_STEP_MM = 12.0
DIMENSION_GAP_MM = 8.0
TEXT_PADDING_MM = 0.75
CLEARANCE_MM = MIN_LABEL_GAP_MM
CALLOUT_STEP_MM = 12.0
MAX_LEADER_LENGTH_MM = 45.0
MAX_LINEAR_LANES = 12
MAX_CALLOUT_SLOTS = 4

TEXT_CHAR_WIDTH_FACTOR = 0.62

_DEFAULT_FORMATS = {
    "Diameter": "⌀%.2w",
    "Radius": "R%.2w",
}
_DEFAULT_FORMAT = "%.2w"

_NUMBER_TOKEN = re.compile(r"%[-+ 0#]*(\d+)?(?:\.(\d+))?([fweE]|[wW])")


def dimension_format(dim_type, fmt=None):
    if fmt:
        return str(fmt)
    return _DEFAULT_FORMATS.get(str(dim_type or ""), _DEFAULT_FORMAT)


def format_dimension_text(value, fmt="%.2w"):
    """Format a measured value like TechDraw's FormatSpec (``%.2w``)."""
    fmt = dimension_format("", fmt)
    number = None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        number = float(value)

    def replace(match):
        if number is None:
            return "?"
        precision = match.group(2)
        specifier = match.group(3)
        if precision is not None:
            text = f"{number:.{int(precision)}f}"
        else:
            text = f"{number:g}"
        if specifier in ("w", "W"):
            text = text.rstrip("0").rstrip(".")
        return text

    return _NUMBER_TOKEN.sub(replace, fmt)


def text_box_size(kind, value, fmt=None, fontsize=FONT_SIZE_MM,
                  padding=TEXT_PADDING_MM, vertical=None):
    """Return the (width, height) of an annotation text box in mm.

    ``vertical=None`` derives orientation from the type (``DistanceY`` is
    rotated).  Diameter/radius callouts take the leader direction; callers
    pass ``vertical=True`` when the leader is vertical and the text rotates
    along it.
    """
    text = format_dimension_text(value, dimension_format(kind, fmt))
    length = max(2.0, TEXT_CHAR_WIDTH_FACTOR * fontsize * len(text))
    width, height = length + 2.0 * padding, fontsize + 2.0 * padding
    if vertical is None:
        vertical = str(kind) == "DistanceY"
    if vertical:
        width, height = height, width
    return width, height


def text_box(kind, value, fmt, anchor, fontsize=FONT_SIZE_MM,
             padding=TEXT_PADDING_MM, vertical=None):
    """Axis-aligned text box (x0, y0, x1, y1) in page mm."""
    width, height = text_box_size(
        kind, value, fmt, fontsize, padding, vertical=vertical)
    x, y = anchor
    return (x - width / 2.0, y - height / 2.0,
            x + width / 2.0, y + height / 2.0)


def footprint_box(kind, value, fmt, anchor, span=None,
                  fontsize=FONT_SIZE_MM, padding=TEXT_PADDING_MM,
                  vertical=None):
    """Collision footprint including the dimension line along *span*.

    ``span`` is (lo, hi) on the measurement axis in page coordinates.  The
    text overhang is folded into the footprint because a short span's label
    is wider (or taller, for rotated ``DistanceY`` text) than the span itself.
    """
    box = text_box(kind, value, fmt, anchor, fontsize, padding,
                   vertical=vertical)
    if span is None:
        return box
    lo, hi = sorted((float(span[0]), float(span[1])))
    kind = str(kind)
    if kind == "DistanceX":
        return (min(box[0], lo), box[1], max(box[2], hi), box[3])
    if kind == "DistanceY":
        return (box[0], min(box[1], lo), box[2], max(box[3], hi))
    return box


def rotated_box_size(width, height, angle_rad):
    """Axis-aligned extent of a width x height box rotated by *angle_rad*."""
    c = abs(math.cos(angle_rad))
    s = abs(math.sin(angle_rad))
    return width * c + height * s, width * s + height * c


@dataclass(frozen=True)
class AnnotationGeometry:
    """Page-space footprint of one dimension annotation.

    ``label_box`` is the space reserved for the dimension text; ``segments``
    are the leader, extension and dimension lines rendered by TechDraw.
    Placement and checking share this model so both agree what is occupied.
    """
    label_box: tuple
    segments: tuple = ()
    kind: str = ""
    anchor: tuple = (0.0, 0.0)
    vertical: bool | None = None
    side: str = ""
    leader_length: float = 0.0


def boxes_overlap(a, b, clearance=0.0):
    """True when two axis-aligned boxes are closer than *clearance* mm."""
    return (a[0] - clearance < b[2] and b[0] - clearance < a[2]
            and a[1] - clearance < b[3] and b[1] - clearance < a[3])


def boxes_distance(a, b):
    """Shortest Euclidean gap between two axis-aligned boxes (0 if touching)."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def box_inside(box, rect):
    return (box[0] >= rect[0] and box[1] >= rect[1]
            and box[2] <= rect[0] + rect[2]
            and box[3] <= rect[1] + rect[3])


def box_inside_margin(box, rect, margin):
    """True when *box* stays at least *margin* mm inside *rect*."""
    return (box[0] >= rect[0] + margin
            and box[1] >= rect[1] + margin
            and box[2] <= rect[0] + rect[2] - margin
            and box[3] <= rect[1] + rect[3] - margin)


def dimension_fontsize(dim, default=FONT_SIZE_MM):
    vo = getattr(dim, "ViewObject", None)
    if vo is not None:
        value = mm_value(getattr(vo, "Fontsize", None))
        if value:
            return value
    return default


def view_page_origin(group, view):
    """Page coordinates of a projection view's local (0, 0)."""
    group_x = mm_value(getattr(group, "X", 0.0)) if group else None
    group_y = mm_value(getattr(group, "Y", 0.0)) if group else None
    view_x = mm_value(getattr(view, "X", 0.0))
    view_y = mm_value(getattr(view, "Y", 0.0))
    return ((group_x or 0.0) + (view_x or 0.0),
            (group_y or 0.0) + (view_y or 0.0))


def dimension_page_anchor(doc, page, dim, view, group=None):
    """Page-space anchor of a DrawViewDimension's X/Y view-local offset."""
    if group is None:
        gname = getattr(page, "FCAIGroupName", "")
        if gname and hasattr(doc, "getObject"):
            group = doc.getObject(gname)
    origin_x, origin_y = view_page_origin(group, view)
    dim_x = mm_value(getattr(dim, "X", 0.0)) or 0.0
    dim_y = mm_value(getattr(dim, "Y", 0.0)) or 0.0
    return origin_x + dim_x, origin_y + dim_y
