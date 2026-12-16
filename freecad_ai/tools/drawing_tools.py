"""Native TechDraw drawing export.

A drawing sheet must be a real ``TechDraw::DrawPage`` built with a template and
projected views, then exported by ``TechDrawGui``.  Hand-rendering a sheet from
view geometry loses the template, the title block and collision-free layout.

``TechDrawGui`` is only available in a GUI-enabled FreeCAD process (desktop
FreeCAD or the freecad-mcp service under xvfb), never in ``freecadcmd`` /
``freecad -c``.  The error message says so instead of silently falling back.
"""

import json
import os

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


def _default_sources(doc):
    """Visible non-TechDraw objects that have a Shape, in document order."""
    sources = []
    for obj in doc.Objects:
        if obj.TypeId.startswith("TechDraw::") or not hasattr(obj, "Shape"):
            continue
        view_object = getattr(obj, "ViewObject", None)
        if view_object is not None and not getattr(view_object, "Visibility", True):
            continue
        sources.append(obj)
    return sources


def _apply_title_block(template, title_block: dict | None):
    """Override template EditableTexts; reject unknown keys with the valid list."""
    if not title_block:
        return
    if not isinstance(title_block, dict):
        raise ValueError("title_block must be an object mapping template fields to text")
    texts = dict(template.EditableTexts)
    unknown = sorted(set(title_block) - set(texts))
    if unknown:
        raise ValueError(
            "Unknown title_block field(s): "
            f"{', '.join(unknown)}. Valid fields: {', '.join(sorted(texts))}"
        )
    for key, value in title_block.items():
        texts[key] = "" if value is None else str(value)
    template.EditableTexts = texts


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


def _add_views(doc, page, sources, views, projection, scale):
    """Create the DrawProjGroup and its projections, returning the group."""
    group = doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
    group.Source = list(sources)
    if projection:
        group.ProjectionType = projection
    group.ScaleType = "Custom"
    group.Scale = float(scale)
    group.AutoDistribute = True
    page.addView(group)
    for view_name in views:
        try:
            group.addProjection(view_name)
        except Exception as exc:
            raise ValueError(
                f"Unknown projection view {view_name!r} for TechDraw "
                f"DrawProjGroup: {exc}"
            ) from exc
    return group


def _handle_export_drawing(
    format: str,
    filename: str,
    objects: list | None = None,
    template: str = "",
    views: list | None = None,
    scale: float = 1.0,
    projection: str = "First angle",
    title_block: dict | None = None,
    page_name: str = "Drawing",
) -> ToolResult:
    """Create a native TechDraw page and export it as SVG or PDF."""
    try:
        techdraw_gui = _import_techdraw_gui()
    except RuntimeError as exc:
        return ToolResult(success=False, output="", error=str(exc))

    fmt = (format or "").lower()
    if fmt not in ("svg", "pdf"):
        return ToolResult(
            success=False, output="",
            error=f"Unknown drawing format: {format}. Use: svg, pdf",
        )
    if not filename:
        return ToolResult(success=False, output="", error="filename is required")
    objects = _coerce_str_list(objects)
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

    def do(doc):
        if objects:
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
        else:
            sources = _default_sources(doc)
        if not sources:
            return ToolResult(
                success=False, output="",
                error="No visible shape objects to draw. Pass `objects` or create geometry first.",
            )

        template_path = resolve_template_path(template)

        page = doc.addObject("TechDraw::DrawPage", page_name or "Drawing")
        page.Label = page_name or "Drawing"
        tmpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        tmpl.Template = template_path
        _apply_title_block(tmpl, title_block)
        page.Template = tmpl

        group = _add_views(doc, page, sources, view_names, projection, scale)
        doc.recompute()

        _show_and_update_page(page)

        target = os.path.abspath(os.path.expanduser(filename))
        if fmt == "svg":
            techdraw_gui.exportPageAsSvg(page, target)
        else:
            techdraw_gui.exportPageAsPdf(page, target)

        if not os.path.isfile(target) or os.path.getsize(target) == 0:
            raise RuntimeError(
                f"TechDraw exported an empty/missing {fmt.upper()} file: {target}"
            )

        return ToolResult(
            success=True,
            output=(
                f"Exported native TechDraw drawing {page.Name} "
                f"({len(sources)} object(s), views: {', '.join(view_names)}) "
                f"to {target} ({fmt.upper()}, {os.path.getsize(target)} bytes)"
            ),
            data={
                "filename": target,
                "format": fmt,
                "page": page.Name,
                "views": view_names,
                "objects": [obj.Name for obj in sources],
                "scale": float(scale),
                "template": template_path,
                "proj_group": group.Name,
            },
        )

    return _with_undo("Export drawing", do)


EXPORT_DRAWING = ToolDefinition(
    name="export_drawing",
    description=(
        "Create a native TechDraw drawing page (DrawPage + DrawSVGTemplate + "
        "projected views) and export it as SVG or PDF with TechDrawGui. "
        "Use this for A4 plans, blueprints, technical drawings and sheet "
        "exports. This is a GUI-only tool: it fails loudly in the console "
        "binary because TechDrawGui cannot load there — never emulate a sheet "
        "by drawing view geometry yourself."
    ),
    category="file",
    parameters=[
        ToolParam("format", "string", "Export format", enum=["svg", "pdf"]),
        ToolParam("filename", "string", "Output file path"),
        ToolParam("objects", "array",
                  "Object names to project (default: all visible shape objects)",
                  required=False, items={"type": "string"}),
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
                  '{"title": "Flip Tab", "drawing_number": "WC-FLIPTAB-001"}',
                  required=False),
        ToolParam("page_name", "string", "Label for the created TechDraw page",
                  required=False, default="Drawing"),
    ],
    handler=_handle_export_drawing,
)

DRAWING_TOOLS = [EXPORT_DRAWING]
