"""Coverage, value and overlap checks for TechDraw sheets."""

from .common import (
    DIMENSION_PREFIX,
    mm_value,
    parse_dimension_mode,
)
from .spec import build_dimension_spec, view_geometry_from_view
from .layout import _template_layout_rects

_TYPE_FAMILY = {
    "Distance": ("Distance",),
    "DistanceX": ("DistanceX",),
    "DistanceY": ("DistanceY",),
    "Diameter": ("Diameter",),
    "Radius": ("Radius",),
}

_FONT_DEFAULT = 5.0


_NO_VALUE = object()


def _dim_value(dim):
    method = getattr(dim, "getRawValue", None)
    if not callable(method):
        return _NO_VALUE
    try:
        return float(method())
    except Exception:
        return None


def _dim_refs(dim):
    try:
        refs = dim.References2D
        if refs and refs[0]:
            entry = refs[0]
            view = entry[0]
            subs = list(entry[1]) if len(entry) > 1 and entry[1] else []
            return str(getattr(view, "Name", "")), [str(s) for s in subs]
    except Exception:
        pass
    return "", []


def _values_close(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) <= max(0.05, 0.005 * abs(b))


def _dim_fontsize(dim):
    vo = getattr(dim, "ViewObject", None)
    if vo is not None:
        value = mm_value(getattr(vo, "Fontsize", None))
        if value:
            return value
    return _FONT_DEFAULT


def _dim_page_anchor(doc, page, dim, view):
    """Approximate dimension text anchor in page coordinates (mm)."""
    group = None
    gname = getattr(page, "FCAIGroupName", "")
    if gname:
        group = doc.getObject(gname) if hasattr(doc, "getObject") else None
    group_x = mm_value(getattr(group, "X", 0.0)) or 0.0 if group else 0.0
    group_y = mm_value(getattr(group, "Y", 0.0)) or 0.0 if group else 0.0
    view_x = mm_value(getattr(view, "X", 0.0)) or 0.0
    view_y = mm_value(getattr(view, "Y", 0.0)) or 0.0
    dim_x = mm_value(getattr(dim, "X", 0.0)) or 0.0
    dim_y = mm_value(getattr(dim, "Y", 0.0)) or 0.0
    return group_x + view_x + dim_x, group_y + view_y + dim_y


def _estimated_box(dim, value, anchor):
    font = _dim_fontsize(dim)
    text = f"{value:.2f}" if isinstance(value, (int, float)) else ""
    length = max(3.0, 0.62 * font * max(2, len(text)))
    # DistanceY dimension text is drawn rotated along the vertical
    # dimension line, so its extent is swapped.
    if str(getattr(dim, "Type", "")) == "DistanceY":
        width, height = font, length
    else:
        width, height = length, font
    x, y = anchor
    return (x - width / 2.0, y - height / 2.0,
            x + width / 2.0, y + height / 2.0)


def _boxes_overlap(a, b, tol=0.5):
    return (a[0] + tol < b[2] and b[0] + tol < a[2]
            and a[1] + tol < b[3] and b[1] + tol < a[3])


def _resolve_group(doc, page):
    gname = getattr(page, "FCAIGroupName", "")
    group = doc.getObject(gname) if gname and hasattr(doc, "getObject") else None
    if group is not None:
        return group
    for view in getattr(page, "Views", []) or []:
        if str(getattr(view, "TypeId", "")) == "TechDraw::DrawProjGroup":
            return view
    return None


def check_page_dimensions(doc, page, group=None, mode="full"):
    """Compare the page's dimensions with the geometry-derived spec.

    Returns a JSON-serialisable report.  ``ok`` is true when there are no
    missing/mismatched/corrupt dimensions; overlap and out-of-frame findings
    are warnings only.
    """
    mode = parse_dimension_mode(mode, default="full")
    page_name = str(getattr(page, "Name", ""))
    page_label = str(getattr(page, "Label", page_name))
    group = group or _resolve_group(doc, page)
    if group is None:
        return {
            "page": page_name, "label": page_label, "mode": mode,
            "ok": False, "errors": [{"kind": "no_projection",
                                     "message": "no DrawProjGroup on page"}],
            "missing": [], "mismatches": [], "warnings": [],
            "dimensions": [], "extras": [], "adopted": [],
            "candidate_count": 0, "dimension_count": 0,
        }
    try:
        group_scale = mm_value(getattr(group, "Scale", 1.0)) or 1.0
    except Exception:
        group_scale = 1.0
    geoms = [view_geometry_from_view(v, group_scale)
             for v in (getattr(group, "Views", []) or [])]
    view_names = {geom.name for geom in geoms}
    view_by_name = {str(getattr(v, "Name", "")): v
                    for v in (getattr(group, "Views", []) or [])}
    candidates = build_dimension_spec(geoms, mode)

    dims_on_page = [
        v for v in (getattr(page, "Views", []) or [])
        if str(getattr(v, "TypeId", "")).endswith("DrawViewDimension")
    ]
    dim_infos = []
    for dim in dims_on_page:
        view_name, refs = _dim_refs(dim)
        raw_value = _dim_value(dim)
        dim_infos.append({
            "dim": dim,
            "name": str(getattr(dim, "Name", "")),
            "view": view_name,
            "type": str(getattr(dim, "Type", "")),
            "refs": refs,
            "value": None if raw_value is _NO_VALUE else raw_value,
            "has_value_method": raw_value is not _NO_VALUE,
            "key": getattr(dim, "FCAIDimKey", None),
            "used": False,
            "status": "",
        })

    matched = {}
    for cand in candidates:
        match = None
        for info in dim_infos:
            if info["key"] and info["key"] == cand.key:
                match = info
                break
        if match is None:
            for info in dim_infos:
                if info["used"]:
                    continue
                if info["view"] != cand.view_name:
                    continue
                if (info["type"] in _TYPE_FAMILY.get(cand.kind, (cand.kind,))
                        and set(info["refs"]) == set(cand.refs)):
                    match = info
                    break
        if match is None:
            for info in dim_infos:
                if info["used"]:
                    continue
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
            matched[cand.key] = match
            value = match["value"]
            if not match["has_value_method"]:
                match["status"] = "unverified"
            elif value is None or (
                    abs(value) <= 1e-9 and abs(cand.expected) > 1e-6):
                match["status"] = "corrupt"
            elif not _values_close(value, cand.expected):
                match["status"] = "mismatch"
            else:
                match["status"] = "ok"

    missing = []
    mismatches = []
    errors = []
    adopted = []
    for cand in candidates:
        info = matched.get(cand.key)
        if info is None:
            entry = {
                "view": cand.view_name, "dimension_kind": cand.kind,
                "expected": round(cand.expected, 4),
                "refs": list(cand.refs), "uid": cand.uid,
                "key": cand.key,
            }
            missing.append(entry)
            errors.append({
                "kind": "missing",
                "description": f"{cand.view_type} {cand.kind} "
                               f"{cand.expected:.2f} ({', '.join(cand.refs)})",
                **entry,
            })
            continue
        if info["status"] == "mismatch":
            mismatches.append({
                "name": info["name"], "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "value": info["value"],
            })
            errors.append({
                "kind": "mismatch", "dimension": info["name"],
                "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "value": info["value"],
            })
        elif info["status"] == "corrupt":
            errors.append({
                "kind": "corrupt", "dimension": info["name"],
                "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "value": info["value"],
            })
        # Adopted = matched via value rather than by our own key.
        if not info["key"]:
            adopted.append({
                "name": info["name"], "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "value": info["value"],
            })

    extras = [
        {"name": info["name"], "view": info["view"],
         "type": info["type"], "value": info["value"]}
        for info in dim_infos
        if not info["used"] and info["view"] in view_names
    ]

    # --- warnings: overlap and out-of-frame (estimated text boxes) ---
    warnings = []
    boxes = []
    for info in dim_infos:
        if info["view"] not in view_by_name:
            continue
        view = view_by_name[info["view"]]
        anchor = _dim_page_anchor(doc, page, info["dim"], view)
        box = _estimated_box(info["dim"], info["value"], anchor)
        boxes.append((info["name"], box, anchor))
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if _boxes_overlap(boxes[i][1], boxes[j][1]):
                warnings.append({
                    "kind": "overlap",
                    "dims": [boxes[i][0], boxes[j][0]],
                    "boxes": [[round(c, 2) for c in boxes[i][1]],
                              [round(c, 2) for c in boxes[j][1]]],
                })
    try:
        frame, _title = _template_layout_rects(page)
    except Exception:
        frame = None
    if frame is not None:
        fx0, fy0, fw, fh = frame
        for name, box, anchor in boxes:
            if (box[0] < fx0 or box[1] < fy0
                    or box[2] > fx0 + fw or box[3] > fy0 + fh):
                warnings.append({
                    "kind": "out_of_frame", "dim": name,
                    "anchor": [round(anchor[0], 2), round(anchor[1], 2)],
                })

    dimensions = []
    for info in dim_infos:
        if info["view"] not in view_names:
            continue
        dimensions.append({
            "name": info["name"], "view": info["view"],
            "type": info["type"],
            "value": None if info["value"] is None else round(info["value"], 4),
            "status": info["status"] or "extra",
            "matched": info["used"],
        })

    return {
        "page": page_name,
        "label": page_label,
        "mode": mode,
        "ok": len(errors) == 0,
        "candidate_count": len(candidates),
        "dimension_count": len(dimensions),
        "dimensions": dimensions,
        "missing": missing,
        "mismatches": mismatches,
        "errors": errors,
        "warnings": warnings,
        "extras": extras,
        "adopted": adopted,
        "summary": (
            f"{len(candidates)} candidate(s), {len(dimensions)} dimension(s) "
            f"on sheet; {len(missing)} missing, {len(mismatches)} mismatch, "
            f"{len(errors)} error(s), {len(warnings)} warning(s)"
        ),
    }
