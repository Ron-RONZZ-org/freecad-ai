"""Tool definitions for TechDraw drawing export, dimensioning and checks."""

from ..registry import ToolDefinition, ToolParam, ToolResult
from ..freecad_tools import _with_undo
from . import annotate as _annotate
from . import check as _check
from . import density as _density
from . import layout as _layout
from .export import _handle_export_drawing, _show_and_update_page
from .preview import decode_preview_png, render_page_preview


def _find_page(doc, name):
    if not name:
        return None
    getter = getattr(doc, "getObject", None)
    obj = getter(name) if callable(getter) else None
    if obj is not None and str(getattr(obj, "TypeId", "")) == "TechDraw::DrawPage":
        return obj
    for candidate in getattr(doc, "Objects", []) or []:
        if str(getattr(candidate, "TypeId", "")) != "TechDraw::DrawPage":
            continue
        if (str(getattr(candidate, "Name", "")) == name
                or str(getattr(candidate, "Label", "")) == name):
            return candidate
    return None


def _find_view(group, name):
    if group is None or not name:
        return None
    for view in getattr(group, "Views", []) or []:
        if str(getattr(view, "Name", "")) == name:
            return view
        if str(getattr(view, "Label", "")) == name:
            return view
        if str(getattr(view, "Type", "")) == name:
            return view
    return None


def _active_doc():
    import FreeCAD as App
    return App.ActiveDocument


def _handle_dimension_drawing(page, mode="full", density_policy="auto",
                              allow_overlap=True):
    def do(doc):
        page_obj = _find_page(doc, page)
        if page_obj is None:
            return ToolResult(
                success=False, output="",
                error=f"TechDraw page not found: {page!r}")
        group = _check._resolve_group(doc, page_obj)
        if group is None:
            return ToolResult(
                success=False, output="",
                error=f"No DrawProjGroup on page {page_obj.Name}: "
                      "export or create the projection first")
        try:
            policy = _density.parse_density_policy(density_policy)
        except ValueError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        allow_overlap_value = (allow_overlap
                               if isinstance(allow_overlap, bool)
                               else str(allow_overlap).strip().lower() not in (
                                   "0", "false", "no", "off", ""))
        template = str(getattr(
            getattr(page_obj, "Template", None), "Template", "") or "")
        variants = _density.template_escalation(
            template, allow_enlarge=(policy == "auto"))
        template_pos = 0
        attempts = []
        lines_extra = []
        manifest = {}
        report = {}
        while True:
            try:
                manifest, created = _annotate.apply_dimensions(
                    doc, page_obj, group, mode=mode)
            except ValueError as exc:
                return ToolResult(success=False, output="", error=str(exc))
            if created:
                try:
                    doc.recompute()
                except Exception:
                    pass
            report = _check.check_page_dimensions(
                doc, page_obj, group=group, mode=manifest.get("mode", mode))
            hard = _density.hard_overlap_warnings(manifest, report)
            attempts.append({
                "template": variants[template_pos] if variants else template,
                "hard_overlaps": len(hard),
            })
            if (hard and policy == "auto"
                    and template_pos + 1 < len(variants)):
                template_pos += 1
                next_template = variants[template_pos]
                lines_extra.append(
                    f"Escalating sheet density to "
                    f"{next_template.split('/')[-1]} ({len(hard)} overlap(s))")
                _annotate.remove_auto_dimensions(doc, page_obj)
                try:
                    page_obj.Template.Template = next_template
                    doc.recompute()
                    try:
                        _show_and_update_page(page_obj)
                    except Exception:
                        pass
                    _layout._layout_projection_page(doc, page_obj, group)
                    _layout._set_template_scale_text(
                        getattr(page_obj, "Template", None),
                        getattr(group, "Scale", 1.0))
                except Exception as exc:
                    return ToolResult(
                        success=False, output="",
                        error=f"Sheet density escalation failed: {exc}")
                continue
            break
        hard = _density.hard_overlap_warnings(manifest, report)
        if hard and not allow_overlap_value:
            kinds = ", ".join(sorted({
                str(w.get("kind") or "overlap") for w in hard}))
            return ToolResult(
                success=False, output="",
                error=(f"Dimension placement has {len(hard)} overlap(s) on "
                       f"{page_obj.Label} ({kinds}). Pass allow_overlap=true "
                       f"to allow hard overlaps."),
                data={"dimensions": manifest, "dimension_check": report,
                      "density": {"policy": policy, "attempts": attempts,
                                  "hard_overlaps": len(hard)}})
        counts = manifest.get("counts", {})
        lines = [
            f"Dimensioned {page_obj.Label}: {counts.get('created', 0)} created, "
            f"{counts.get('adopted', 0)} adopted, "
            f"{counts.get('unresolved', 0)} unresolved; "
            f"{report.get('summary', '')}"
        ]
        lines.extend(lines_extra)
        for item in report.get("missing", [])[:20]:
            lines.append(
                f"  MISSING {item['view']} {item.get('dimension_kind', '?')} "
                f"{item['expected']} ({', '.join(item['refs'])})")
        return ToolResult(
            success=True, output="\n".join(lines),
            data={"dimensions": manifest, "dimension_check": report,
                  "density": {"policy": policy, "attempts": attempts,
                              "hard_overlaps": len(hard)}})

    return _with_undo(f"Dimension drawing {page}", do)


def _handle_check_drawing(page, mode="full"):
    try:
        doc = _active_doc()
        if doc is None:
            return ToolResult(success=False, output="",
                              error="No active document")
        page_obj = _find_page(doc, page)
        if page_obj is None:
            return ToolResult(
                success=False, output="",
                error=f"TechDraw page not found: {page!r}")
        report = _check.check_page_dimensions(doc, page_obj, mode=mode)
    except ValueError as exc:
        return ToolResult(success=False, output="", error=str(exc))
    except Exception as exc:
        return ToolResult(success=False, output="", error=str(exc))
    lines = [report.get("summary", "")]
    if report.get("errors"):
        lines.append("Errors:")
        for error in report["errors"][:30]:
            if error.get("kind") == "missing":
                lines.append(
                    f"  missing {error.get('view')} {error.get('kind')} "
                    f"{error.get('expected')} ({', '.join(error.get('refs', []))})")
            else:
                lines.append("  " + str(error))
    if report.get("warnings"):
        lines.append(f"Warnings ({len(report['warnings'])}, non-blocking):")
        for warning in report["warnings"][:15]:
            lines.append("  " + str(warning))
    return ToolResult(success=True, output="\n".join(lines), data=report)


def _handle_add_dimension(page, view, dim_type="DistanceX",
                          references=None, x=None, y=None, format=None):
    def do(doc):
        page_obj = _find_page(doc, page)
        if page_obj is None:
            return ToolResult(
                success=False, output="",
                error=f"TechDraw page not found: {page!r}")
        group = _check._resolve_group(doc, page_obj)
        view_obj = _find_view(group, view)
        if view_obj is None:
            return ToolResult(
                success=False, output="",
                error=f"View {view!r} not found on page {page_obj.Name}")
        refs = references
        if isinstance(refs, str):
            refs = [refs]
        try:
            dim = _annotate.add_manual_dimension(
                doc, page_obj, view_obj, dim_type, refs or [],
                x=x, y=y, fmt=format)
        except ValueError as exc:
            return ToolResult(success=False, output="", error=str(exc))
        try:
            value = float(dim.getRawValue())
        except Exception:
            value = None
        return ToolResult(
            success=True,
            output=(f"Added {dim_type} dimension {dim.Name} on "
                    f"{getattr(view_obj, 'Label', view)}: "
                    f"value={value}"),
            data={"name": str(getattr(dim, "Name", "")),
                  "view": str(getattr(view_obj, "Name", "")),
                  "type": dim_type, "references": list(refs or []),
                  "value": value})

    return _with_undo(f"Add dimension on {page}", do)


def _handle_preview_drawing(page, width=1400, filename=""):
    try:
        doc = _active_doc()
        if doc is None:
            return ToolResult(success=False, output="",
                              error="No active document")
        page_obj = _find_page(doc, page)
        if page_obj is None:
            return ToolResult(
                success=False, output="",
                error=f"TechDraw page not found: {page!r}")
        data_b64 = render_page_preview(page_obj, width=width)
        data = {"page": str(getattr(page_obj, "Name", "")),
                "width": int(width), "preview": True}
        if filename:
            png = decode_preview_png(data_b64)
            with open(filename, "wb") as handle:
                handle.write(png)
            data["filename"] = filename
    except Exception as exc:
        return ToolResult(success=False, output="", error=str(exc))
    return ToolResult(
        success=True,
        output=f"Rendered preview of {page_obj.Label}"
               + (f" to {filename}" if filename else ""),
        data=data,
        images=[{"mimeType": "image/png", "data": data_b64}])


EXPORT_DRAWING = ToolDefinition(
    name="export_drawing",
    description=(
        "Create a native TechDraw drawing page (DrawPage + DrawSVGTemplate + "
        "projected views), dimension it and export it as SVG and/or PDF with "
        "TechDrawGui. Pass `formats` (e.g. [\"pdf\", \"svg\"]) to export "
        "several formats from one projection pass; an existing compatible "
        "sheet is reused so repeated exports do not recompute projections. "
        "`objects` is required: pass the explicit object names to project. "
        "This is a GUI-only tool: it fails loudly in the console binary "
        "because TechDrawGui cannot load there — never emulate a sheet by "
        "drawing view geometry yourself. `dimensions` defaults to \"full\": "
        "geometry-derived dimension annotations are generated for the "
        "orthographic views (overall extents, feature spans, diameters, radii "
        "and circle centre positions; no candidate cap) and the sheet is "
        "checked for missing/mismatched dimensions before export. "
        "`dimensions=\"overall\"` adds only overall sizes + full-circle "
        "diameters; `\"none\"` adds none. The conflict-aware placer checks "
        "text boxes, leaders, extension lines and dimension lines; with "
        "`density_policy=\"auto\"` (default) an unpinned default template may "
        "escalate to a larger ISO sheet or smaller standard scale when hard "
        "overlaps remain. Missing/mismatched dimensions block export unless "
        "`allow_incomplete=true`; hard overlaps are reported as warnings and "
        "block export only when `allow_overlap=false` (default true). The "
        "result data carries `dimensions` (manifest), `dimension_check` (full "
        "report) and `density` (escalation log); a page preview PNG is "
        "returned by default. Pass model-specific title_block fields such as "
        "part_material, title and drawing_number; stock template sample values "
        "are cleared."
    ),
    category="file",
    parameters=[
        ToolParam("format", "string",
                  "Export format (svg or pdf); optional when formats is given",
                  required=False, default="", enum=["svg", "pdf"]),
        ToolParam("formats", "array",
                  "Export formats to write from one projection pass "
                  "(e.g. [\"pdf\", \"svg\"])",
                  required=False, items={"type": "string", "enum": ["svg", "pdf"]}),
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
        ToolParam("dimensions", "string",
                  "Dimension mode: full (default; geometry-derived annotations "
                  "for all orthographic views: overall sizes, feature spans, "
                  "diameters, radii, circle centres), overall (overall sizes "
                  "and full-circle diameters only) or none. Booleans are still "
                  "accepted (true=full, false=none).",
                  required=False, default="full"),
        ToolParam("allow_incomplete", "boolean",
                  "Export even when the dimension check reports missing or "
                  "mismatched dimensions (default false).",
                  required=False, default=False),
        ToolParam("allow_overlap", "boolean",
                  "Export even when dimension placement reports hard "
                  "annotation overlaps (default true). Set false to block "
                  "export on text/leader/line collisions.",
                  required=False, default=True),
        ToolParam("density_policy", "string",
                  "Sheet density policy: auto (default; escalate to a larger "
                  "unpinned ISO template or smaller standard scale when hard "
                  "overlaps remain) or fixed (stay on the requested sheet).",
                  required=False, default="auto",
                  enum=["auto", "fixed"]),
        ToolParam("preview", "boolean",
                  "Return a PNG preview of the sheet in the tool images "
                  "(default true).",
                  required=False, default=True),
    ],
    handler=_handle_export_drawing,
)

DIMENSION_DRAWING = ToolDefinition(
    name="dimension_drawing",
    description=(
        "Generate or refresh the full geometry-derived dimension set on an "
        "existing TechDraw page's projection views (overall extents, feature "
        "spans, diameters, radii, circle centre positions; no candidate cap). "
        "Existing manual dimensions with the same measurement are adopted "
        "rather than duplicated; previously generated FCAIDim_* dimensions "
        "are replaced. Returns the created/adopted manifest and the "
        "dimension check report. Placement checks text boxes, leaders and "
        "extension/dimension lines; with density_policy=auto (default) an "
        "overlapping existing sheet may escalate to a larger ISO template. "
        "Hard overlaps block only when allow_overlap=false. Use "
        "check_drawing to inspect without modifying."
    ),
    category="modeling",
    parameters=[
        ToolParam("page", "string",
                  "TechDraw page object name or label"),
        ToolParam("mode", "string",
                  "full (default) or overall (overall sizes + full-circle "
                  "diameters only)",
                  required=False, default="full"),
        ToolParam("density_policy", "string",
                  "Sheet density policy: auto (default; escalate to a larger "
                  "ISO template when hard overlaps remain) or fixed.",
                  required=False, default="auto",
                  enum=["auto", "fixed"]),
        ToolParam("allow_overlap", "boolean",
                  "Allow hard annotation overlaps to remain (default true); "
                  "set false to fail on overlaps.",
                  required=False, default=True),
    ],
    handler=_handle_dimension_drawing,
)

ADD_DIMENSION = ToolDefinition(
    name="add_dimension",
    description=(
        "Add one explicit dimension annotation to a TechDraw page, referencing "
        "a projection view's subelements (e.g. references=[\"Vertex0\", "
        "\"Vertex1\"] for DistanceX/DistanceY/Distance, or [\"Edge0\"] for "
        "Diameter/Radius/Angle). Applies the sheet's ISO dimension style "
        "(font 5 mm, arrow 3.5 mm, ISO oriented) and returns the measured "
        "value. Prefer this over writing DrawViewDimension objects in "
        "execute_code; dimension_drawing generates the complete automatic set."
    ),
    category="modeling",
    parameters=[
        ToolParam("page", "string", "TechDraw page object name or label"),
        ToolParam("view", "string",
                  "Projection view name, label, or type (e.g. ProjItem, Front)"),
        ToolParam("type", "string",
                  "Dimension type",
                  required=False, default="DistanceX",
                  enum=["DistanceX", "DistanceY", "Distance",
                        "Diameter", "Radius", "Angle"]),
        ToolParam("references", "array",
                  "Subelement references on the view, e.g. [\"Vertex0\", \"Vertex1\"] "
                  "or [\"Edge0\"]",
                  required=True, items={"type": "string"}),
        ToolParam("x", "number",
                  "View-local x offset of the dimension text (optional)",
                  required=False, default=None),
        ToolParam("y", "number",
                  "View-local y offset of the dimension text (optional)",
                  required=False, default=None),
        ToolParam("format", "string",
                  "FormatSpec override, e.g. \"⌀%.2w\" or \"R%.2w\" (optional)",
                  required=False, default=""),
    ],
    handler=_handle_add_dimension,
)

CHECK_DRAWING = ToolDefinition(
    name="check_drawing",
    description=(
        "Read-only verification of a TechDraw page's dimensions against the "
        "geometry-derived candidate set for its projection views. Reports "
        "missing dimensions, value mismatches, corrupt dimensions, adopted "
        "manual dimensions, extra dimensions, and non-blocking overlap / "
        "out-of-frame warnings. `ok` is true when no dimensions are missing "
        "or mismatched; overlaps are warnings only."
    ),
    category="general",
    parameters=[
        ToolParam("page", "string",
                  "TechDraw page object name or label"),
        ToolParam("mode", "string",
                  "Dimension mode to check against: full (default) or overall",
                  required=False, default="full"),
    ],
    handler=_handle_check_drawing,
)

PREVIEW_DRAWING = ToolDefinition(
    name="preview_drawing",
    description=(
        "Render a TechDraw page to a PNG preview image (server-side SVG "
        "export → raster) for visual inspection of the sheet, dimension "
        "placement and overlaps. Returns the image in the tool result; "
        "optionally writes it to `filename`."
    ),
    category="general",
    parameters=[
        ToolParam("page", "string",
                  "TechDraw page object name or label"),
        ToolParam("width", "integer",
                  "Output image width in pixels (default 1400)",
                  required=False, default=1400),
        ToolParam("filename", "string",
                  "Optional path to write the PNG to",
                  required=False, default=""),
    ],
    handler=_handle_preview_drawing,
)

DRAWING_TOOLS = [
    EXPORT_DRAWING,
    DIMENSION_DRAWING,
    ADD_DIMENSION,
    CHECK_DRAWING,
    PREVIEW_DRAWING,
]
