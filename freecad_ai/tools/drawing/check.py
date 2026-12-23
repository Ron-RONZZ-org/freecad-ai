"""Coverage, value and overlap checks for TechDraw sheets."""

from .common import (
    DIMENSION_PREFIX,
    mm_value,
    parse_dimension_mode,
)
from .footprint import (
    MIN_FRAME_GAP_MM,
    MIN_LABEL_GAP_MM,
    MIN_LINE_GAP_MM,
    MIN_VIEW_GAP_MM,
    box_inside,
    box_inside_margin,
    boxes_distance,
    boxes_overlap,
    dimension_fontsize,
    dimension_format,
    dimension_page_anchor,
    text_box,
    view_page_origin,
)
from .candidates import geometry_for_dimension
from .refs import is_dimension_invalid, resolve_dim_references
from .segments import (
    DIMENSION,
    EXTENSION,
    segment_box_distance,
    segment_distance,
    segment_intersects_box,
    segment_relation,
)
from .solver import _notable_line_relation, _segments_need_spacing
from .spec import (
    build_dimension_spec,
    view_geometry_from_view,
    _geometry_points,
)
from .layout import _template_layout_rects

_TYPE_FAMILY = {
    "Distance": ("Distance",),
    "DistanceX": ("DistanceX",),
    "DistanceY": ("DistanceY",),
    "Diameter": ("Diameter",),
    "Radius": ("Radius",),
}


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
    return dimension_fontsize(dim)


def _dim_page_anchor(doc, page, dim, view, group=None):
    """Approximate dimension text anchor in page coordinates (mm)."""
    return dimension_page_anchor(doc, page, dim, view, group=group)


def _estimated_box(dim, value, anchor, vertical=None):
    kind = str(getattr(dim, "Type", ""))
    fmt = dimension_format(kind, getattr(dim, "FormatSpec", None))
    return text_box(kind, value, fmt, anchor,
                    fontsize=_dim_fontsize(dim), vertical=vertical)


def _callout_text_vertical(kind, refs, view, geom, anchor, group):
    """Infer rotated callout text orientation from leader direction."""
    if kind not in ("Diameter", "Radius"):
        return None
    if geom is not None:
        for ref in refs or []:
            if not ref.startswith("Edge"):
                continue
            try:
                index = int(ref[4:])
            except ValueError:
                continue
            for edge in geom.edges:
                if edge.index != index or not edge.center:
                    continue
                ox, oy = view_page_origin(group, view)
                cx = ox + edge.center[0]
                cy = oy + edge.center[1]
                dx = anchor[0] - cx
                dy = anchor[1] - cy
                if abs(dx) > 1e-6 or abs(dy) > 1e-6:
                    return abs(dy) > abs(dx)
        vbox = _geom_page_bbox(geom, view, group)
        if vbox is not None:
            if anchor[0] < vbox[0] or anchor[0] > vbox[2]:
                return False
            if anchor[1] < vbox[1] or anchor[1] > vbox[3]:
                return True
    return False


def _boxes_overlap(a, b, tol=0.0):
    return boxes_overlap(a, b, clearance=-tol)


def _geom_page_bbox(geom, view, group):
    pts = _geometry_points(geom)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ox, oy = view_page_origin(group, view)
    return (ox + min(xs), oy + min(ys), ox + max(xs), oy + max(ys))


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
    geom_by_name = {geom.name: geom for geom in geoms}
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
        geom = geom_by_name.get(view_name)
        refs_valid = (resolve_dim_references(dim, geom) is not None
                      if geom is not None else None)
        dim_infos.append({
            "dim": dim,
            "name": str(getattr(dim, "Name", "")),
            "view": view_name,
            "type": str(getattr(dim, "Type", "")),
            "refs": refs,
            "value": None if raw_value is _NO_VALUE else raw_value,
            "has_value_method": raw_value is not _NO_VALUE,
            "key": getattr(dim, "FCAIDimKey", None),
            "invalid_state": is_dimension_invalid(dim),
            "refs_valid": refs_valid,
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
            elif match.get("invalid_state"):
                match["status"] = "invalid_state"
            elif match.get("refs_valid") is False:
                match["status"] = "invalid_reference"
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
        elif info["status"] == "invalid_state":
            errors.append({
                "kind": "invalid_state", "dimension": info["name"],
                "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "value": info["value"],
            })
        elif info["status"] == "invalid_reference":
            errors.append({
                "kind": "invalid_reference", "dimension": info["name"],
                "view": cand.view_name,
                "expected": round(cand.expected, 4),
                "refs": list(info.get("refs") or ()),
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

    # --- warnings: shared annotation geometry (labels + line segments) ---
    warnings = []
    boxes = []
    geometries = []
    for info in dim_infos:
        if info["view"] not in view_by_name:
            continue
        view = view_by_name[info["view"]]
        geom = geom_by_name.get(info["view"])
        anchor = _dim_page_anchor(doc, page, info["dim"], view, group=group)
        vertical = _callout_text_vertical(
            info["type"], info["refs"], view, geom, anchor, group)
        origin = view_page_origin(group, view)
        dim_x = mm_value(getattr(info["dim"], "X", 0.0)) or 0.0
        dim_y = mm_value(getattr(info["dim"], "Y", 0.0)) or 0.0
        dim_type = str(getattr(info["dim"], "Type", "") or info["type"])
        fmt = dimension_format(dim_type,
                               getattr(info["dim"], "FormatSpec", None))
        annotation = geometry_for_dimension(
            dim_type, info["refs"], info["value"], fmt,
            (dim_x, dim_y), origin, geom, vertical=vertical)
        box = annotation.label_box
        boxes.append((info["name"], info["view"], box, anchor))
        geometries.append((info["name"], info["view"], annotation))
    for i in range(len(geometries)):
        gi = geometries[i][2]
        for j in range(i + 1, len(geometries)):
            gj = geometries[j][2]
            if _boxes_overlap(gi.label_box, gj.label_box):
                warnings.append({
                    "kind": "overlap",
                    "dims": [geometries[i][0], geometries[j][0]],
                    "boxes": [[round(c, 2) for c in gi.label_box],
                              [round(c, 2) for c in gj.label_box]],
                })
            elif boxes_overlap(
                    gi.label_box, gj.label_box, MIN_LABEL_GAP_MM):
                warnings.append({
                    "kind": "label_too_close",
                    "dims": [geometries[i][0], geometries[j][0]],
                    "gap": round(boxes_distance(
                        gi.label_box, gj.label_box), 2),
                    "min_gap": MIN_LABEL_GAP_MM,
                })
            for seg in gi.segments:
                if segment_intersects_box(seg, gj.label_box):
                    warnings.append({
                        "kind": ("leader_crosses_text"
                                 if seg.kind in ("leader", "corridor")
                                 else "line_crosses_text"),
                        "dims": [geometries[i][0], geometries[j][0]],
                    })
                elif segment_box_distance(
                        seg, gj.label_box) < MIN_LINE_GAP_MM:
                    warnings.append({
                        "kind": "label_line_too_close",
                        "dims": [geometries[i][0], geometries[j][0]],
                        "gap": round(segment_box_distance(
                            seg, gj.label_box), 2),
                        "min_gap": MIN_LINE_GAP_MM,
                    })
            for seg in gj.segments:
                if segment_intersects_box(seg, gi.label_box):
                    warnings.append({
                        "kind": ("leader_crosses_text"
                                 if seg.kind in ("leader", "corridor")
                                 else "line_crosses_text"),
                        "dims": [geometries[j][0], geometries[i][0]],
                    })
                elif segment_box_distance(
                        seg, gi.label_box) < MIN_LINE_GAP_MM:
                    warnings.append({
                        "kind": "label_line_too_close",
                        "dims": [geometries[j][0], geometries[i][0]],
                        "gap": round(segment_box_distance(
                            seg, gi.label_box), 2),
                        "min_gap": MIN_LINE_GAP_MM,
                    })
            for sea in gi.segments:
                for seb in gj.segments:
                    relation = segment_relation(sea, seb)
                    if _notable_line_relation(sea, seb, relation):
                        warnings.append({
                            "kind": "line_crosses_line",
                            "dims": [geometries[i][0], geometries[j][0]],
                            "relation": relation,
                        })
                        continue
                    if not _segments_need_spacing(sea, seb):
                        continue
                    distance = segment_distance(sea, seb)
                    if distance < MIN_LINE_GAP_MM:
                        warnings.append({
                            "kind": "line_too_close",
                            "dims": [geometries[i][0], geometries[j][0]],
                            "gap": round(distance, 2),
                            "min_gap": MIN_LINE_GAP_MM,
                        })

    view_boxes = []
    for geom in geoms:
        view = view_by_name.get(geom.name)
        if view is None:
            continue
        vbox = _geom_page_bbox(geom, view, group)
        if vbox is not None:
            view_boxes.append((geom.name, vbox))
    for name, _dim_view, box, _anchor in boxes:
        for view_name, vbox in view_boxes:
            if _boxes_overlap(box, vbox):
                warnings.append({
                    "kind": "overlap_view",
                    "dim": name, "view": view_name,
                    "box": [round(c, 2) for c in box],
                    "view_box": [round(c, 2) for c in vbox],
                })
                break
            if boxes_overlap(box, vbox, MIN_VIEW_GAP_MM):
                warnings.append({
                    "kind": "view_too_close",
                    "dim": name, "view": view_name,
                    "gap": round(boxes_distance(box, vbox), 2),
                    "min_gap": MIN_VIEW_GAP_MM,
                })
                break
    for dim_name, own_view, annotation in geometries:
        for view_name, vbox in view_boxes:
            for seg in annotation.segments:
                if view_name == own_view and seg.kind != DIMENSION:
                    continue
                if segment_intersects_box(seg, vbox):
                    warnings.append({
                        "kind": "line_crosses_view",
                        "dim": dim_name, "view": view_name,
                    })
                    break
            else:
                continue
            break

    try:
        frame, title = _template_layout_rects(page)
    except Exception:
        frame, title = None, None
    if frame is not None and title is not None:
        tx, ty, tw, th = title
        band_top = min(frame[1] + frame[3], ty + th + 20.0)
        title_box = (tx, ty, tx + tw, max(ty + th, band_top))
        for name, _dim_view, box, _anchor in boxes:
            if _boxes_overlap(box, title_box):
                warnings.append({
                    "kind": "overlap_title_block", "dim": name,
                    "box": [round(c, 2) for c in box],
                })
            elif boxes_overlap(box, title_box, MIN_FRAME_GAP_MM):
                warnings.append({
                    "kind": "title_block_too_close", "dim": name,
                    "gap": round(boxes_distance(box, title_box), 2),
                    "min_gap": MIN_FRAME_GAP_MM,
                })
    if frame is not None:
        for name, _dim_view, box, anchor in boxes:
            if not box_inside(box, frame):
                warnings.append({
                    "kind": "out_of_frame", "dim": name,
                    "anchor": [round(anchor[0], 2), round(anchor[1], 2)],
                })
            elif not box_inside_margin(box, frame, MIN_FRAME_GAP_MM):
                warnings.append({
                    "kind": "frame_too_close", "dim": name,
                    "box": [round(c, 2) for c in box],
                    "min_gap": MIN_FRAME_GAP_MM,
                })

    seen_warnings = set()
    deduped = []
    for warning in warnings:
        key = (
            warning.get("kind"),
            tuple(warning.get("dims") or ()),
            warning.get("dim"),
            warning.get("view"),
            warning.get("relation"),
            tuple(tuple(box) for box in (warning.get("boxes") or ())),
        )
        if key in seen_warnings:
            continue
        seen_warnings.add(key)
        deduped.append(warning)
    warnings = deduped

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
