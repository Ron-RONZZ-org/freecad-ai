"""Native TechDraw drawing page creation and export."""

import json
import os
import re

from ..freecad_tools import _coerce_str_list, _get_object, _with_undo
from ..registry import ToolResult
from .common import (
    DEFAULT_TEMPLATE,
    DEFAULT_VIEWS,
    DIMENSION_PREFIX,
    GUI_UNAVAILABLE_MESSAGE,
    _import_techdraw_gui,
    _mm_value,
    _projection_is_ready,
    _view_has_geometry,
    mm_value,
    parse_dimension_mode,
    isolate_page_updates,
)
from . import annotate as _annotate
from . import check as _check
from . import density as _density
from . import layout as _layout
from .preview import render_page_preview

_PROJECTION_TIMEOUT_S = 240.0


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
    from ...ui.compat import QtWidgets
    QtWidgets.QApplication.processEvents()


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
        from ...ui.compat import QtWidgets
    except ImportError:
        QtWidgets = None
    from ..progress import report_progress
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


def _templates_equal(a, b):
    """Compare template paths tolerating stale AppImage mount paths."""
    if not a or not b:
        return False
    if str(a) == str(b):
        return True
    resolved_a = _layout._resolve_template_svg_path(str(a)) or str(a)
    resolved_b = _layout._resolve_template_svg_path(str(b)) or str(b)
    return resolved_a == resolved_b


def _template_variant_index(template_path, variants):
    for index, variant in enumerate(variants or ()):
        if _templates_equal(template_path, variant):
            return index
    return None


def _reusable_page_valid(page, group, sources, view_names, projection,
                         requested_scale, mode, template_variants):
    """True only when the page still matches a fresh layout plan."""
    current_template = str(
        getattr(getattr(page, "Template", None), "Template", "") or "")
    if not current_template:
        return False
    if not any(_templates_equal(current_template, variant)
               for variant in (template_variants or ())):
        return False
    try:
        plan_scale, plan_spacing, _area, plan_positions = \
            _layout._plan_projection_layout(
                page, sources, view_names, projection, requested_scale,
                dimensions=(mode != "none"))
    except Exception:
        return False
    current_scale = _mm_value(getattr(group, "Scale", None))
    if current_scale is None or abs(current_scale - plan_scale) > 1e-6:
        return False
    current_spacing = _mm_value(getattr(group, "spacingX", None))
    if current_spacing is None or abs(current_spacing - plan_spacing) > 0.1:
        return False
    try:
        views = list(getattr(group, "Views", []) or [])
        if [str(v.Type) for v in views] != list(view_names):
            return False
        for view in views:
            center = plan_positions.get(str(getattr(view, "Type", "")))
            if center is None:
                return False
            vx = _mm_value(getattr(view, "X", None))
            vy = _mm_value(getattr(view, "Y", None))
            if vx is None or vy is None:
                return False
            if (abs(vx - center[0]) > 0.1
                    or abs(vy - center[1]) > 0.1):
                return False
    except Exception:
        return False
    return True


def _generated_key_page_name(page):
    raw = getattr(page, "FCAIExportKey", None)
    if not raw:
        return ""
    try:
        payload = json.loads(str(raw))
    except (TypeError, ValueError):
        return ""
    return str(payload.get("page_name", "") or "")


def _find_generated_pages_by_name(doc, page_label):
    """Find all tool-generated pages for the same requested page name.

    Older versions embedded the AppImage mount path in the key, so each
    session created another page whose free object name got auto-suffixed
    (``...001``, ``...002``).  Match the key's stored page_name as well as
    the current label/name so those stale duplicates are cleaned up too.
    """
    label = str(page_label or "")
    if not label:
        return []
    matches = []
    for obj in getattr(doc, "Objects", []) or []:
        if getattr(obj, "TypeId", None) != "TechDraw::DrawPage":
            continue
        if not getattr(obj, "FCAIExportKey", None):
            continue
        names = {
            str(getattr(obj, "Label", "")),
            str(getattr(obj, "Name", "")),
            _generated_key_page_name(obj),
        }
        if label in names:
            matches.append(obj)
    return matches


def _find_generated_page_by_name(doc, page_label):
    """Find one tool-generated page for the same requested page name."""
    pages = _find_generated_pages_by_name(doc, page_label)
    return pages[0] if pages else None


def _detach_page_view(page, obj):
    remover = getattr(page, "removeView", None)
    if callable(remover):
        try:
            remover(obj)
        except Exception:
            pass


def _remove_doc_object(doc, obj):
    name = str(getattr(obj, "Name", "") or "")
    if not name:
        return
    remover = getattr(doc, "removeObject", None)
    if callable(remover):
        try:
            remover(name)
        except Exception:
            pass


def _remove_generated_page(doc, page):
    """Delete a tool-generated page and the objects it owns.

    Refuses to delete pages that carry user-added objects (manual dimensions
    or extra views) rather than silently discarding user work.
    """
    if not getattr(page, "FCAIExportKey", None):
        raise ValueError(
            f"Refusing to delete hand-authored page "
            f"{getattr(page, 'Label', getattr(page, 'Name', '?'))}: "
            "it was not created by export_drawing.")
    group_name = str(getattr(page, "FCAIGroupName", "") or "")
    group = (doc.getObject(group_name)
             if group_name and hasattr(doc, "getObject") else None)
    page_views = list(getattr(page, "Views", []) or [])
    owned_dims = []
    for view in page_views:
        if view is group:
            continue
        name = str(getattr(view, "Name", "") or "")
        type_id = str(getattr(view, "TypeId", "") or "")
        if (type_id.endswith("DrawViewDimension")
                and name.startswith(DIMENSION_PREFIX + "_")):
            owned_dims.append(view)
            continue
        raise ValueError(
            f"Cannot regenerate page "
            f"{getattr(page, 'Label', getattr(page, 'Name', '?'))}: "
            f"it contains user-added object {name or type_id or view!r}; "
            "remove it first or use a different page_name.")
    for dim in owned_dims:
        _detach_page_view(page, dim)
        _remove_doc_object(doc, dim)
    if group is not None:
        child_names = [
            str(getattr(child, "Name", "") or "")
            for child in list(getattr(group, "Views", []) or [])
        ]
        _detach_page_view(page, group)
        # Delete the group before its child projection items so TechDraw does
        # not report the group's Anchor link as dangling while deleting.  The
        # child objects may be removed as a side effect, so keep names only.
        _remove_doc_object(doc, group)
        for child_name in child_names:
            if not child_name:
                continue
            getter = getattr(doc, "getObject", None)
            child = getter(child_name) if callable(getter) else None
            if child is None:
                continue
            _detach_page_view(page, child)
            _remove_doc_object(doc, child)
    template = getattr(page, "Template", None)
    template_name = str(getattr(template, "Name", "") or "")
    _remove_doc_object(doc, page)
    if template is not None and template is not page:
        getter = getattr(doc, "getObject", None)
        current = getter(template_name) if callable(getter) else template
        if current is not None:
            _remove_doc_object(doc, current)


def _output_targets(filename: str, formats: list) -> dict:
    """Resolve one output path per requested format."""
    from ...config import resolve_export_path
    if len(formats) == 1:
        return {formats[0]: resolve_export_path(filename)}
    raw = filename.strip()
    base = raw[:-4] if raw.lower().endswith((".pdf", ".svg")) else raw
    return {fmt: resolve_export_path(f"{base}.{fmt}") for fmt in formats}



def _coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _wait_for_scale_update(doc, group, before_boxes, factor, timeout=60.0):
    """Wait for TechDraw HLR geometry to reflect a view-scale change."""
    if not before_boxes or abs(factor - 1.0) <= 1e-9:
        return
    if not any(box is not None for box in before_boxes.values()):
        return
    import time
    try:
        from ...ui.compat import QtWidgets
    except ImportError:
        QtWidgets = None
    from .common import view_local_bbox
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if QtWidgets is not None:
            QtWidgets.QApplication.processEvents()
        ready = True
        for view in (getattr(group, "Views", []) or []):
            before = before_boxes.get(getattr(view, "Name", ""))
            current = view_local_bbox(view)
            if before is None or current is None:
                ready = False
                break
            tw = (before[2] - before[0]) * abs(factor)
            th = (before[3] - before[1]) * abs(factor)
            cw = current[2] - current[0]
            ch = current[3] - current[1]
            if (abs(cw - tw) > max(0.1, abs(tw) * 0.03)
                    or abs(ch - th) > max(0.1, abs(th) * 0.03)):
                ready = False
                break
        if ready:
            return
        time.sleep(0.05)
        doc.recompute()


def _apply_group_layout(doc, page, group, new_scale, new_spacing,
                        new_positions, new_area):
    """Apply a planned (scale, spacing, positions) layout to *group*."""
    from .common import view_local_bbox
    old_scale = _mm_value(getattr(group, "Scale", 1.0)) or 1.0
    before_boxes = {
        str(getattr(view, "Name", "")): view_local_bbox(view)
        for view in (getattr(group, "Views", []) or [])
    }
    group.Scale = float(new_scale)
    try:
        group.spacingX = float(new_spacing)
        group.spacingY = float(new_spacing)
    except Exception:
        pass
    for view in (getattr(group, "Views", []) or []):
        center = new_positions.get(str(getattr(view, "Type", "")))
        if center is not None:
            try:
                view.X = float(center[0])
                view.Y = float(center[1])
            except Exception:
                pass
        try:
            view.touch()
        except Exception:
            pass
    doc.recompute()
    _wait_for_scale_update(
        doc, group, before_boxes, float(new_scale) / old_scale)
    _show_and_update_page(page)
    _layout._layout_projection_page(doc, page, group, new_area)
    _layout._set_template_scale_text(
        getattr(page, "Template", None), float(new_scale))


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
    dimensions="full",
    allow_incomplete: bool = False,
    allow_overlap: bool = True,
    density_policy: str = "auto",
    preview: bool = True,
) -> ToolResult:
    """Create a native TechDraw page, dimension it and export it."""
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
    try:
        mode = parse_dimension_mode(dimensions)
    except ValueError as exc:
        return ToolResult(success=False, output="", error=str(exc))
    try:
        density_policy = _density.parse_density_policy(density_policy)
    except ValueError as exc:
        return ToolResult(success=False, output="", error=str(exc))
    allow_incomplete = _coerce_bool(allow_incomplete, False)
    allow_overlap = _coerce_bool(allow_overlap, True)
    preview = _coerce_bool(preview, True)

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
        from ..progress import report_progress

        template_pinned = bool((template or "").strip())
        template_variants = _density.template_escalation(
            template_path,
            allow_enlarge=(density_policy == "auto"
                           and not template_pinned))
        reused = _find_reusable_page(doc, key, sources, view_names)
        if reused is not None:
            page_candidate, group_candidate = reused
            if not _reusable_page_valid(
                    page_candidate, group_candidate, sources, view_names,
                    projection, scale, mode, template_variants):
                try:
                    _remove_generated_page(doc, page_candidate)
                except ValueError as exc:
                    return ToolResult(
                        success=False, output="", error=str(exc))
                reused = None
        if reused is None:
            stale_pages = _find_generated_pages_by_name(doc, page_label)
            for stale in stale_pages:
                try:
                    _remove_generated_page(doc, stale)
                except ValueError as exc:
                    return ToolResult(
                        success=False, output="", error=str(exc))

        final_template_path = template_path
        attempts_used = []
        dimension_manifest = None
        dimension_report = None
        layout_scale = float(scale)
        dim_spacing = 14.0
        template_pos = 0
        current_template = template_variants[0] if template_variants else template_path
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
            if not views_ready:
                try:
                    page.touch()
                    group.touch()
                except Exception:
                    pass
                for view in (getattr(group, "Views", []) or []):
                    try:
                        view.touch()
                    except Exception:
                        pass
            if doc_touched or not views_ready:
                doc.recompute()
                _show_and_update_page(page)
                _wait_for_projections(group)
            _layout._layout_projection_page(doc, page, group)
            dim_spacing = _mm_value(getattr(group, "spacingX", 14.0)) or 14.0
            layout_scale = _mm_value(getattr(group, "Scale", scale)) or scale
            actual_template = str(getattr(
                getattr(page, "Template", None), "Template", "") or "")
            matched_index = _template_variant_index(
                actual_template, template_variants)
            if matched_index is not None:
                template_pos = matched_index
                current_template = template_variants[matched_index]
            else:
                current_template = actual_template or current_template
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

            if (density_policy == "auto" and not template_pinned
                    and len(template_variants) > 1):
                template_pos, layout_scale, spacing, area, positions = \
                    _layout._plan_projection_layout_with_templates(
                        page, sources, view_names, projection, scale,
                        template_variants, dimensions=(mode != "none"))
                chosen_template = template_variants[template_pos]
                if not _templates_equal(template_path, chosen_template):
                    tmpl.Template = chosen_template
                    _apply_title_block(tmpl, title_block)
                    _clear_template_placeholders(
                        tmpl,
                        title_block.keys()
                        if isinstance(title_block, dict) else (),
                        page_label)
                current_template = chosen_template
            else:
                layout_scale, spacing, area, positions = \
                    _layout._plan_projection_layout(
                        page, sources, view_names, projection, scale,
                        dimensions=(mode != "none"))
                template_pos = 0
                current_template = template_variants[0] if template_variants else template_path
            if abs(layout_scale - scale) > 1e-9:
                report_progress(
                    f"Fitting drawing to page at "
                    f"{_layout._format_scale_text(layout_scale)}...")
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
            _layout._layout_projection_page(doc, page, group, area)
            dim_spacing = spacing

        current_requested_scale = float(scale)
        scale_round = 0
        while True:
            dimension_manifest = None
            dimension_report = None
            if mode != "none":
                dimension_manifest, created_dims = _annotate.apply_dimensions(
                    doc, page, group, mode=mode, spacing=dim_spacing)
                if created_dims:
                    doc.recompute()
                dimension_report = _check.check_page_dimensions(
                    doc, page, group=group, mode=mode)
            hard_warnings = _density.hard_overlap_warnings(
                dimension_manifest, dimension_report)
            attempt = {
                "template": current_template,
                "requested_scale": float(current_requested_scale),
                "layout_scale": float(layout_scale),
                "hard_overlaps": len(hard_warnings),
            }
            if reused is not None:
                attempt["reused"] = True
            attempts_used.append(attempt)
            if not (mode != "none" and density_policy == "auto"
                    and hard_warnings and len(attempts_used) < 5):
                final_template_path = current_template
                break
            can_template = template_pos + 1 < len(template_variants)
            smaller = None if can_template else _density.next_smaller_scale(
                layout_scale, current_requested_scale)
            if not can_template and (smaller is None or scale_round >= 2):
                final_template_path = current_template
                break
            report_progress(
                f"Escalating sheet density: {len(hard_warnings)} overlap(s); "
                + (f"trying {os.path.basename(template_variants[template_pos + 1])}"
                   if can_template
                   else f"reducing scale to "
                        f"{_layout._format_scale_text(smaller)}")
                + "...")
            if mode != "none":
                _annotate.remove_auto_dimensions(doc, page)
            if can_template:
                template_pos += 1
                next_template = template_variants[template_pos]
                page.Template.Template = next_template
                _apply_title_block(page.Template, title_block)
                _clear_template_placeholders(
                    page.Template,
                    title_block.keys() if isinstance(title_block, dict) else (),
                    page_label)
                doc.recompute()
                _show_and_update_page(page)
                new_scale, new_spacing, new_area, new_positions = \
                    _layout._plan_projection_layout(
                        page, sources, view_names, projection, scale,
                        dimensions=(mode != "none"))
                _apply_group_layout(
                    doc, page, group, new_scale, new_spacing,
                    new_positions, new_area)
                layout_scale = new_scale
                dim_spacing = new_spacing
                current_template = next_template
                current_requested_scale = float(scale)
            else:
                scale_round += 1
                new_scale, new_spacing, new_area, new_positions = \
                    _layout._plan_projection_layout(
                        page, sources, view_names, projection, smaller,
                        dimensions=(mode != "none"))
                _apply_group_layout(
                    doc, page, group, new_scale, new_spacing,
                    new_positions, new_area)
                layout_scale = new_scale
                dim_spacing = new_spacing
                current_requested_scale = float(smaller)

        hard_overlaps = _density.hard_overlap_warnings(
            dimension_manifest, dimension_report)
        if dimension_report is not None and not dimension_report.get("ok") \
                and not allow_incomplete:
            errors = dimension_report.get("errors", [])
            detail = "; ".join(
                str(e.get("description") or e.get("kind") or "?")
                for e in errors[:8])
            return ToolResult(
                success=False, output="",
                error=(
                    f"Dimension check failed for {page.Label}: "
                    f"{len(errors)} issue(s): {detail}. Pass "
                    f"allow_incomplete=true to export anyway."
                ),
                data={"dimension_check": dimension_report,
                      "dimensions": dimension_manifest},
            )
        if hard_overlaps and not allow_overlap:
            kinds = ", ".join(sorted({
                str(w.get("kind") or "overlap") for w in hard_overlaps}))
            return ToolResult(
                success=False, output="",
                error=(
                    f"Dimension placement has {len(hard_overlaps)} "
                    f"overlap(s) on {page.Label} ({kinds}). Pass "
                    f"allow_overlap=true to export anyway."
                ),
                data={"dimension_check": dimension_report,
                      "dimensions": dimension_manifest,
                      "density": {
                          "policy": density_policy,
                          "attempts": attempts_used,
                          "hard_overlaps": len(hard_overlaps),
                      }},
            )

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
            "template": final_template_path,
            "proj_group": group.Name,
            "reused": reused is not None,
            "files": {fmt_name: info["filename"]
                      for fmt_name, info in files.items()},
            "sizes": {fmt_name: info["size"]
                      for fmt_name, info in files.items()},
            "dimensions_mode": mode,
            "density": {
                "policy": density_policy,
                "attempts": attempts_used,
                "hard_overlaps": len(hard_overlaps),
            },
        }
        if dimension_manifest is not None:
            data["dimensions"] = dimension_manifest
        if dimension_report is not None:
            data["dimension_check"] = dimension_report
        if len(selected_formats) > 1:
            data["formats"] = selected_formats
        dim_note = ""
        if dimension_report is not None:
            counts = dimension_manifest.get("counts", {}) if dimension_manifest else {}
            dim_note = (
                f" | dimensions: {counts.get('created', 0)} created, "
                f"{counts.get('adopted', 0)} adopted; "
                f"{dimension_report.get('summary', '')}")
        if len(selected_formats) == 1:
            fmt_name = selected_formats[0]
            output = (
                f"Exported native TechDraw drawing {page.Name} "
                f"({len(sources)} object(s), views: {', '.join(view_names)}) "
                f"to {targets[fmt_name]} ({fmt_name.upper()}, "
                f"{files[fmt_name]['size']} bytes){dim_note}"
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
                f"to " + "; ".join(parts) + dim_note
            )
        images = []
        if preview:
            try:
                preview_b64 = render_page_preview(
                    page, width=1400, techdraw_gui=techdraw_gui)
                if preview_b64:
                    images = [{"mimeType": "image/png", "data": preview_b64}]
            except Exception:
                images = []
        return ToolResult(success=True, output=output, data=data,
                          images=images)

    with isolate_page_updates([page_name or "Drawing"]):
        return _with_undo("Export drawing", do)
