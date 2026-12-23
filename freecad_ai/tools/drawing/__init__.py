"""Native TechDraw drawing package.

Submodules:
- ``common``   shared helpers/constants
- ``layout``   template areas, scale selection and view layout
- ``spec``     geometry-derived dimension candidates (pure, testable)
- ``refs``     stable geometry signatures and reference re-resolution
- ``footprint`` shared annotation text/footprint model for placement/checking
- ``segments`` page-space line collision primitives
- ``candidates`` placement candidate generation (leaders/extension lines)
- ``solver`` conflict-list simulated-annealing placement
- ``density`` sheet density escalation policy
- ``annotate`` dimension creation, styling, placement and reconciliation
- ``check``    coverage/value/overlap verification report
- ``export``   page creation, projection wait and SVG/PDF/preview export
- ``tools``    ToolDefinitions for the drawing tool family
"""

from .common import (
    DEFAULT_TEMPLATE,
    DEFAULT_VIEWS,
    DIMENSION_MODES,
    DIMENSION_PREFIX,
    GUI_UNAVAILABLE_MESSAGE,
    _GUI_UNAVAILABLE_MESSAGE,
    _ISO_VIEWS,
    _ORTHO_VIEW_TYPES,
    _VIEW_AXES,
    _VIEW_INDEX_FIRST,
    _VIEW_INDEX_THIRD,
    _axis_label,
    _cross3,
    _full_circle_center,
    _group_bbox,
    _import_techdraw_gui,
    _mm_value,
    _projection_is_ready,
    _view_has_geometry,
    _view_local_bbox,
    axis_label,
    cross3,
    full_circle_center,
    group_bbox,
    import_techdraw_gui,
    mm_value,
    parse_dimension_mode,
    projection_is_ready,
    view_has_geometry,
    view_local_bbox,
)

from .layout import (
    _DIMENSION_PADDING,
    _area_for_existing_projection,
    _candidate_layout_areas,
    _choose_page_scale,
    _format_scale_text,
    _layout_projection_page,
    _layout_view_centers,
    _plan_projection_layout,
    _plan_projection_layout_with_templates,
    _projected_view_sizes,
    _projection_sample_points,
    _scale_candidates,
    _set_template_scale_text,
    _spread_layout,
    _template_layout_rects,
)

from .spec import (
    DimensionCandidate,
    EdgeGeom,
    ViewGeom,
    build_dimension_spec,
    view_geometry_from_view,
)

from .annotate import (
    _DIMENSION_GAP,
    _apply_auto_dimensions,
    _make_auto_dimension,
    _remove_auto_dimensions,
    add_manual_dimension,
    apply_auto_dimensions,
    apply_dimensions,
    remove_auto_dimensions,
    style_dimension,
)

from .check import check_page_dimensions

from .export import (
    _PROJECTION_TIMEOUT_S,
    _TEMPLATE_PLACEHOLDERS,
    _add_views,
    _apply_title_block,
    _clear_template_placeholders,
    _export_key,
    _find_reusable_page,
    _handle_export_drawing,
    _output_targets,
    _set_export_marker,
    _show_and_update_page,
    _wait_for_projections,
    resolve_template_path,
)

from .preview import render_page_preview

from .tools import (
    ADD_DIMENSION,
    CHECK_DRAWING,
    DIMENSION_DRAWING,
    DRAWING_TOOLS,
    EXPORT_DRAWING,
    PREVIEW_DRAWING,
)

__all__ = [
    "ADD_DIMENSION", "CHECK_DRAWING", "DIMENSION_DRAWING", "DRAWING_TOOLS",
    "DEFAULT_TEMPLATE", "DEFAULT_VIEWS", "DIMENSION_MODES", "DIMENSION_PREFIX",
    "EXPORT_DRAWING", "GUI_UNAVAILABLE_MESSAGE", "PREVIEW_DRAWING",
    "DimensionCandidate", "EdgeGeom", "ViewGeom",
    "_DIMENSION_GAP", "_DIMENSION_PADDING", "_GUI_UNAVAILABLE_MESSAGE",
    "_ISO_VIEWS", "_ORTHO_VIEW_TYPES", "_PROJECTION_TIMEOUT_S",
    "_TEMPLATE_PLACEHOLDERS", "_VIEW_AXES", "_VIEW_INDEX_FIRST",
    "_VIEW_INDEX_THIRD", "_add_views", "_apply_auto_dimensions",
    "_apply_title_block", "_area_for_existing_projection", "_axis_label",
    "_candidate_layout_areas", "_choose_page_scale",
    "_clear_template_placeholders", "_cross3", "_export_key",
    "_find_reusable_page", "_format_scale_text", "_full_circle_center",
    "_group_bbox", "_handle_export_drawing", "_import_techdraw_gui",
    "_layout_projection_page", "_layout_view_centers", "_make_auto_dimension",
    "_mm_value", "_output_targets", "_plan_projection_layout",
    "_plan_projection_layout_with_templates",
    "_projected_view_sizes", "_projection_is_ready",
    "_projection_sample_points", "_remove_auto_dimensions",
    "_scale_candidates", "_set_export_marker", "_set_template_scale_text",
    "_show_and_update_page", "_spread_layout", "_template_layout_rects",
    "_view_has_geometry", "_view_local_bbox", "_wait_for_projections",
    "add_manual_dimension", "apply_auto_dimensions", "apply_dimensions",
    "axis_label", "build_dimension_spec", "check_page_dimensions",
    "cross3", "full_circle_center", "group_bbox", "import_techdraw_gui",
    "mm_value", "parse_dimension_mode", "projection_is_ready",
    "remove_auto_dimensions", "render_page_preview", "resolve_template_path",
    "style_dimension", "view_geometry_from_view", "view_has_geometry",
    "view_local_bbox",
]
