"""Unit tests for geometry-derived dimensioning, annotation and checks."""

from types import SimpleNamespace

import pytest

from freecad_ai.tools.drawing import annotate as da
from freecad_ai.tools.drawing import check as dc
from freecad_ai.tools.drawing import footprint as dfp
from freecad_ai.tools.drawing import spec as ds
from freecad_ai.tools.drawing.common import parse_dimension_mode
from freecad_ai.tools.drawing.tools import (
    ADD_DIMENSION, CHECK_DRAWING, DIMENSION_DRAWING, DRAWING_TOOLS,
    EXPORT_DRAWING, PREVIEW_DRAWING,
)


def _rect_edges(x0, y0, x1, y1, start=0):
    points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    edges = []
    for i, idx in enumerate(range(4)):
        p0 = points[idx]
        p1 = points[(idx + 1) % 4]
        edges.append(ds.EdgeGeom(
            index=start + i, kind="line", p0=p0, p1=p1,
            length=((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5))
    return edges


def _rect_view(name, vtype, x0, y0, x1, y1, scale=1.0):
    verts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return ds.ViewGeom(name=name, type=vtype, scale=scale, verts=verts,
                       edges=_rect_edges(x0, y0, x1, y1))


def _circle_edge(index, cx, cy, r, sweep=None, closed=True):
    import math
    if closed:
        sweep = 2 * math.pi
        p0 = (cx + r, cy)
        p1 = p0
    else:
        sweep = sweep or math.pi / 2
        p0 = (cx + r, cy)
        p1 = (cx, cy + r)
    return ds.EdgeGeom(
        index=index, kind="circle" if closed else "arc",
        p0=p0, p1=p1, center=(cx, cy), radius=r, closed=closed,
        sweep=sweep, length=(sweep * r))


class TestParseMode:
    def test_modes(self):
        assert parse_dimension_mode(None) == "full"
        assert parse_dimension_mode(True) == "full"
        assert parse_dimension_mode(False) == "none"
        assert parse_dimension_mode("overall") == "overall"
        assert parse_dimension_mode("auto") == "full"
        assert parse_dimension_mode("none") == "none"
        with pytest.raises(ValueError):
            parse_dimension_mode("bogus")


class TestFootprint:
    def test_vertical_callout_text_swaps_extent(self):
        horizontal = dfp.text_box_size(
            "Diameter", 80.0, "⌀%.2w", vertical=False)
        vertical = dfp.text_box_size(
            "Diameter", 80.0, "⌀%.2w", vertical=True)
        assert vertical == (horizontal[1], horizontal[0])
        assert vertical[1] > vertical[0]


class TestSpec:
    def test_box_three_views_gives_three_overall_dimensions(self):
        views = [
            _rect_view("ProjItem", "Front", -50, -25, 50, 25),
            _rect_view("ProjItem001", "Top", -50, -20, 50, 20),
            _rect_view("ProjItem002", "Right", -20, -25, 20, 25),
        ]
        cands = ds.build_dimension_spec(views, "full")
        kinds = sorted((c.view_type, c.kind) for c in cands)
        assert kinds == [("Front", "DistanceX"), ("Front", "DistanceY"),
                         ("Top", "DistanceY")]
        values = {c.view_type + c.kind: c.expected for c in cands}
        assert values["FrontDistanceX"] == 100.0
        assert values["FrontDistanceY"] == 50.0
        assert values["TopDistanceY"] == 40.0

    def test_expected_values_are_divided_by_scale(self):
        views = [_rect_view("ProjItem", "Front", -100, -50, 100, 50,
                            scale=2.0)]
        cands = ds.build_dimension_spec(views, "full")
        by_kind = {c.kind: c for c in cands}
        assert by_kind["DistanceX"].expected == pytest.approx(100.0)
        assert by_kind["DistanceY"].expected == pytest.approx(50.0)

    def test_full_mode_has_no_candidate_cap_and_dedupes_identical_spans(self):
        # A stepped profile: several distinct x and y spans plus duplicate
        # edges of the same span must each yield one dimension.
        verts = [(0, 0), (10, 0), (10, 4), (30, 4), (30, 10), (0, 10)]
        edges = []
        pts = verts + [verts[0]]
        for i in range(len(verts)):
            p0, p1 = pts[i], pts[i + 1]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            edges.append(ds.EdgeGeom(
                index=i, kind="line", p0=p0, p1=p1,
                length=(dx * dx + dy * dy) ** 0.5))
        view = ds.ViewGeom(name="ProjItem", type="Front", scale=1.0,
                           verts=verts, edges=edges)
        cands = ds.build_dimension_spec([view], "full")
        spans = {(c.kind, tuple(round(v, 2) for v in c.span))
                 for c in cands if c.span}
        # overall 30 and 10; feature spans 10, 20 (x) and 4, 6 (y)
        assert ("DistanceX", (0.0, 30.0)) in spans
        assert ("DistanceY", (0.0, 10.0)) in spans
        assert ("DistanceX", (0.0, 10.0)) in spans
        assert ("DistanceX", (10.0, 30.0)) in spans
        assert ("DistanceY", (0.0, 4.0)) in spans
        assert ("DistanceY", (4.0, 10.0)) in spans
        assert len(cands) >= 6

    def test_small_decorative_component_is_ignored(self):
        big = _rect_view("ProjItem", "Front", -50, -30, 50, 30)
        # A tiny isolated "engraved glyph" component near the centre.
        glyph_edges = [
            ds.EdgeGeom(index=10, kind="line", p0=(-1, 0), p1=(1, 0),
                        length=2.0),
            ds.EdgeGeom(index=11, kind="line", p0=(1, 0), p1=(1, 1),
                        length=1.0),
        ]
        big.edges.extend(glyph_edges)
        big.verts.extend([(-1, 0), (1, 0), (1, 1)])
        cands = ds.build_dimension_spec([big], "full")
        refs = [r for c in cands for r in c.refs]
        assert "Vertex4" not in refs
        assert "Vertex5" not in refs
        # tiny glyph spans are not dimensioned
        assert not any(c.span and abs(c.span[1] - c.span[0]) <= 2.0
                       for c in cands)

    def test_full_circle_and_split_arc_group_become_diameters(self):
        import math
        view = _rect_view("ProjItem", "Front", -50, -30, 50, 30)
        view.edges.append(_circle_edge(10, 10, 5, 4))
        # A circle interrupted into two large arcs by another feature.
        view.edges.append(_circle_edge(11, -10, 5, 20, sweep=math.pi,
                                       closed=False))
        view.edges.append(_circle_edge(12, -10, 5, 20, sweep=math.pi,
                                       closed=False))
        view.verts.extend([(10, 5), (-10, 5)])
        cands = ds.build_dimension_spec([view], "full")
        dias = [c for c in cands if c.kind == "Diameter"]
        assert {round(c.expected, 1) for c in dias} == {8.0, 40.0}
        # centre-position dimensions reference the centre vertex
        centre_dims = [c for c in cands
                       if c.kind in ("DistanceX", "DistanceY")
                       and c.uid.startswith("C")]
        assert centre_dims
        assert any("Vertex4" in c.refs for c in centre_dims)

    def test_fillet_arc_gives_one_radius_per_radius_value(self):
        view = _rect_view("ProjItem", "Front", -25, -25, 25, 25)
        view.edges.append(_circle_edge(10, -14, -14, 10, sweep=1.57,
                                       closed=False))
        view.edges.append(_circle_edge(11, 14, -14, 10, sweep=1.57,
                                       closed=False))
        cands = ds.build_dimension_spec([view], "full")
        radii = [c for c in cands if c.kind == "Radius"]
        assert len(radii) == 1
        assert radii[0].expected == pytest.approx(10.0)

    def test_near_straight_hlr_arc_is_not_a_radius_candidate(self):
        view = _rect_view("ProjItem", "Front", -25, -25, 25, 25)
        # 26.3 HLR fits near-straight curves as giant-radius arcs.
        view.edges.append(_circle_edge(10, -50, 0, 60, sweep=0.02,
                                       closed=False))
        cands = ds.build_dimension_spec([view], "full")
        assert not [c for c in cands if c.kind == "Radius"]

    def test_far_arc_center_does_not_poison_overall_extents(self):
        view = _rect_view("ProjItem", "Front", -25, -25, 25, 25)
        view.edges.append(ds.EdgeGeom(
            index=10, kind="arc", p0=(-1, 25), p1=(1, 25),
            center=(-500, 0), radius=500, sweep=0.5, length=250.0))
        # 26.3 exposes the centre of every projected arc as a visible vertex.
        view.verts.extend([(-1, 25), (1, 25), (-500, 0)])
        cands = ds.build_dimension_spec([view], "full")
        by_kind = {c.kind: c for c in cands}
        assert by_kind["DistanceX"].expected == pytest.approx(50.0)
        assert by_kind["DistanceY"].expected == pytest.approx(50.0)

    def test_centre_position_uses_referenced_vertex_coordinates(self):
        view = _rect_view("ProjItem", "Front", -50, -30, 50, 30)
        view.edges.append(_circle_edge(10, 10, 5, 4))
        # Nearest visible vertex to the circle centre is slightly off-centre.
        view.verts.append((10.03, 5.02))
        cands = ds.build_dimension_spec([view], "full")
        cy = next(c for c in cands if c.uid == "CY1")
        cx = next(c for c in cands if c.uid == "CX1")
        assert cy.expected == pytest.approx(35.02)
        assert cx.expected == pytest.approx(60.03)

    def test_orphan_vertex_does_not_poison_overall_extent(self):
        view = _rect_view("ProjItem", "Front", -50, -25, 50, 25)
        view.verts.append((500, 500))
        cands = ds.build_dimension_spec([view], "full")
        by_kind = {c.kind: c for c in cands}
        assert by_kind["DistanceX"].expected == pytest.approx(100.0)
        assert by_kind["DistanceY"].expected == pytest.approx(50.0)

    def test_overall_mode_has_only_extents_and_full_circle_diameters(self):
        view = _rect_view("ProjItem", "Front", -50, -30, 50, 30)
        view.edges.append(_circle_edge(10, 10, 5, 4))
        cands = ds.build_dimension_spec([view], "overall")
        kinds = [c.kind for c in cands]
        assert kinds.count("Diameter") == 1
        assert "Radius" not in kinds
        assert not any(c.uid.startswith(("DX", "DY", "CX", "CY"))
                       for c in cands)

    def test_none_mode_empty(self):
        view = _rect_view("ProjItem", "Front", -50, -30, 50, 30)
        assert ds.build_dimension_spec([view], "none") == []


class _Vec:
    def __init__(self, x, y):
        self.x = x
        self.y = y


class _ViewObj:
    def __init__(self, name, vtype, verts, edges, x=0.0, y=0.0):
        self.Name = name
        self.Label = name
        self.Type = vtype
        self.TypeId = "TechDraw::DrawProjGroupItem"
        self.X = x
        self.Y = y
        self._verts = [_Vec(px, py) for px, py in verts]
        self._edges = edges

    def getVisibleVertexes(self):
        return self._verts

    def getVisibleEdges(self):
        return self._edges


class _CircleEdge:
    def __init__(self, cx, cy, r, closed=True):
        self.Curve = SimpleNamespace(
            TypeId="Part::GeomCircle",
            Center=_Vec(cx, cy), Radius=r)
        import math
        self.Length = (2 * math.pi if closed else math.pi / 2) * r
        self.Vertexes = [] if closed else [
            SimpleNamespace(Point=_Vec(cx + r, cy)),
            SimpleNamespace(Point=_Vec(cx, cy + r)),
        ]


class _LineEdge:
    def __init__(self, p0, p1):
        self.Curve = SimpleNamespace(TypeId="Part::GeomLine")
        self.Length = ((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5
        self.Vertexes = [
            SimpleNamespace(Point=_Vec(*p0)),
            SimpleNamespace(Point=_Vec(*p1)),
        ]


def _make_line_view(name, vtype, x0, y0, x1, y1, scale=1.0,
                    extra_edges=(), extra_verts=()):
    verts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), *extra_verts]
    edges = [
        _LineEdge((x0, y0), (x1, y0)),
        _LineEdge((x1, y0), (x1, y1)),
        _LineEdge((x1, y1), (x0, y1)),
        _LineEdge((x0, y1), (x0, y0)),
        *extra_edges,
    ]
    view = _ViewObj(name, vtype, verts, edges)
    return view


class _DimObj:
    _counter = 0

    def __init__(self, name, type_id):
        _DimObj._counter += 1
        self.Name = f"{name}{_DimObj._counter}"
        self.Label = self.Name
        self.TypeId = type_id
        self.ViewObject = SimpleNamespace(
            Fontsize=None, Arrowsize=None, ArrowStyle=None,
            StandardAndStyle=None)
        self._raw = None
        self._props = {}

    def addProperty(self, ptype, pname, group="", doc=""):
        self._props[pname] = None

    def getRawValue(self):
        return self._raw


class _PageObj:
    def __init__(self):
        self.Name = "Page"
        self.Label = "Page"
        self.TypeId = "TechDraw::DrawPage"
        self.Views = []
        self.FCAIGroupName = "G"
        self.Template = None

    def addView(self, view):
        self.Views.append(view)

    def removeView(self, view):
        if view in self.Views:
            self.Views.remove(view)


class _GroupObj:
    def __init__(self, views, scale=1.0):
        self.Name = "G"
        self.Label = "G"
        self.TypeId = "TechDraw::DrawProjGroup"
        self.Views = list(views)
        self.Scale = scale
        self.Source = []
        self.X = 100.0
        self.Y = 100.0
        self.spacingX = 14.0


class _Doc:
    def __init__(self):
        self.Objects = []

    def addObject(self, type_id, name):
        obj = _DimObj(name, type_id)
        self.Objects.append(obj)
        return obj

    def removeObject(self, name):
        self.Objects = [o for o in self.Objects if o.Name != name]

    def getObject(self, name):
        return next((o for o in self.Objects if o.Name == name), None)

    def recompute(self):
        pass


def _front_rect_view():
    return _make_line_view("ProjItem", "Front", -50, -25, 50, 25)


class TestAnnotate:
    def _setup(self):
        doc = _Doc()
        page = _PageObj()
        view = _front_rect_view()
        group = _GroupObj([view], scale=1.0)
        page.Views.append(group)
        return doc, page, group, view

    def test_creates_dimensions_with_style_and_marker_key(self):
        doc, page, group, view = self._setup()
        manifest, created = da.apply_dimensions(doc, page, group, "full")
        assert manifest["counts"]["created"] == len(created) == 2
        names = sorted(d.Name for d in created)
        assert names[0].startswith("FCAIDim_Front_")
        for dim in created:
            assert dim.Type in ("DistanceX", "DistanceY")
            assert dim.MeasureType == "Projected"
            assert dim.ScaleType == "Page"
            assert dim.FormatSpec == "%.2w"
            assert dim.References2D[0][0] is view
            assert dim.ViewObject.Fontsize == da.FONT_SIZE_MM
            assert dim.ViewObject.Arrowsize == da.ARROW_SIZE_MM
            assert dim.ViewObject.ArrowStyle == "Filled arrow"
            assert dim.FCAIDimKey
            assert dim.FCAIGeomSpec

    def test_reapply_replaces_without_duplicating(self):
        doc, page, group, view = self._setup()
        da.apply_dimensions(doc, page, group, "full")
        first = len([v for v in page.Views
                     if v.TypeId.endswith("DrawViewDimension")])
        da.apply_dimensions(doc, page, group, "full")
        second = len([v for v in page.Views
                      if v.TypeId.endswith("DrawViewDimension")])
        assert first == second == 2

    def test_adopts_existing_manual_dimension_with_same_measurement(self):
        doc, page, group, view = self._setup()
        manual = doc.addObject("TechDraw::DrawViewDimension", "UserDim_Front_1")
        manual.Type = "DistanceX"
        manual.References2D = [(view, ["Vertex0", "Vertex1"])]
        manual.X = 0.0
        manual.Y = -30.0
        manual._raw = 100.0
        page.addView(manual)
        manifest, created = da.apply_dimensions(doc, page, group, "full")
        assert manifest["counts"]["adopted"] == 1
        assert manifest["counts"]["created"] == 1
        assert any(a["name"] == manual.Name for a in manifest["adopted"])

    def test_manual_dimension_validation(self):
        doc, page, group, view = self._setup()
        with pytest.raises(ValueError):
            da.add_manual_dimension(doc, page, view, "Bogus", ["Vertex0"])
        with pytest.raises(ValueError):
            da.add_manual_dimension(doc, page, view, "DistanceX", [])
        dim = da.add_manual_dimension(
            doc, page, view, "DistanceX", ["Vertex0", "Vertex1"])
        assert dim.Name.startswith("UserDim_")
        assert dim.References2D[0][1] == ["Vertex0", "Vertex1"]
        assert dim.FormatSpec == "%.2w"

    def test_callout_columns_are_spaced_by_text_width(self):
        doc = _Doc()
        page = _PageObj()
        view = _make_line_view(
            "ProjItem", "Front", -40, -25, 40, 25,
            extra_edges=[_CircleEdge(20, 2, 4), _CircleEdge(12, 2, 3)])
        group = _GroupObj([view], scale=1.0)
        page.Views.append(group)
        manifest, _created = da.apply_dimensions(doc, page, group, "full")
        assert manifest["placement_warnings"] == []
        for entry in manifest["created"]:
            doc.getObject(entry["name"])._raw = entry["value"]
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert not [w for w in report["warnings"] if w["kind"] == "overlap"]

    def test_rotated_y_text_extent_prevents_short_span_collision(self):
        doc = _Doc()
        page = _PageObj()
        view = _make_line_view(
            "ProjItem", "Front", 0, 0, 100, 60,
            extra_edges=[
                _LineEdge((10, 6), (40, 6)),
                _LineEdge((10, 6), (10, 10)),
                _LineEdge((10, 16), (40, 16)),
                _LineEdge((10, 16), (10, 19)),
            ],
            extra_verts=[(10, 6), (40, 6), (10, 10),
                         (10, 16), (40, 16), (10, 19)])
        group = _GroupObj([view], scale=1.0)
        page.Views.append(group)
        manifest, _created = da.apply_dimensions(doc, page, group, "full")
        assert manifest["counts"]["created"] >= 4
        assert manifest["placement_warnings"] == []
        for entry in manifest["created"]:
            doc.getObject(entry["name"])._raw = entry["value"]
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert not [w for w in report["warnings"] if w["kind"] == "overlap"]

    def test_existing_manual_dimension_is_a_placement_obstacle(self):
        doc, page, group, view = self._setup()
        manual = doc.addObject("TechDraw::DrawViewDimension", "UserDim_Front_1")
        manual.Type = "DistanceX"
        manual.References2D = [(view, ["Vertex0", "Vertex2"])]
        manual.FormatSpec = "%.2w"
        manual.X = 62.0
        manual.Y = 0.0
        manual._raw = 123.45
        page.addView(manual)
        manifest, _created = da.apply_dimensions(doc, page, group, "full")
        assert manifest["placement_warnings"] == []
        for entry in manifest["created"]:
            doc.getObject(entry["name"])._raw = entry["value"]
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert not [w for w in report["warnings"] if w["kind"] == "overlap"]


class TestCheck:
    def _setup(self):
        doc = _Doc()
        page = _PageObj()
        view = _front_rect_view()
        group = _GroupObj([view], scale=1.0)
        page.Views.append(group)
        manifest, created = da.apply_dimensions(doc, page, group, "full")
        for entry in manifest["created"]:
            dim = doc.getObject(entry["name"])
            assert dim is not None
            dim._raw = entry["value"]
        return doc, page, group, manifest

    def test_complete_sheet_is_ok(self):
        doc, page, group, manifest = self._setup()
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is True
        assert report["errors"] == []
        assert report["candidate_count"] == manifest["candidates"]
        assert report["dimension_count"] == manifest["counts"]["created"]

    def test_missing_dimension_is_an_error(self):
        doc, page, group, manifest = self._setup()
        victim = doc.getObject(manifest["created"][0]["name"])
        page.removeView(victim)
        doc.removeObject(victim.Name)
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is False
        assert len(report["missing"]) == 1
        assert report["errors"][0]["kind"] == "missing"

    def test_mismatched_value_is_an_error(self):
        doc, page, group, manifest = self._setup()
        dim = doc.getObject(manifest["created"][0]["name"])
        dim._raw = 999.0
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is False
        assert any(e["kind"] == "mismatch" for e in report["errors"])

    def test_corrupt_zero_value_is_an_error(self):
        doc, page, group, manifest = self._setup()
        dim = doc.getObject(manifest["created"][0]["name"])
        dim._raw = 0.0
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is False
        assert any(e["kind"] == "corrupt" for e in report["errors"])

    def test_invalid_state_is_an_error(self):
        doc, page, group, manifest = self._setup()
        dim = doc.getObject(manifest["created"][0]["name"])
        dim.State = ["Touched", "Invalid"]
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is False
        assert any(e["kind"] == "invalid_state" for e in report["errors"])

    def test_stale_reference_is_an_error(self):
        doc, page, group, manifest = self._setup()
        dim = doc.getObject(manifest["created"][0]["name"])
        dim.FCAIGeomSpec = ""
        dim.References2D = [(group.Views[0], ["Vertex999"])]
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is False
        assert any(e["kind"] in ("invalid_reference", "missing")
                   for e in report["errors"])

    def test_overlap_is_a_warning_not_an_error(self):
        doc, page, group, manifest = self._setup()
        dims = [doc.getObject(e["name"]) for e in manifest["created"]]
        # Force both dimensions onto the same spot.
        for dim in dims:
            dim.X = 0.0
            dim.Y = -40.0
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is True
        assert any(w["kind"] == "overlap" for w in report["warnings"])
        assert report["errors"] == []

    def test_dimension_over_a_view_is_a_warning(self):
        doc, page, group, manifest = self._setup()
        dim = doc.getObject(manifest["created"][0]["name"])
        dim.X = 0.0
        dim.Y = 0.0
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert report["ok"] is True
        assert any(w["kind"] == "overlap_view" for w in report["warnings"])

    def test_close_labels_and_view_clearance_are_warnings(self):
        doc, page, group, manifest = self._setup()
        for entry in manifest["created"]:
            doc.getObject(entry["name"])._raw = entry["value"]
        first = doc.getObject(manifest["created"][0]["name"])
        first.Type = "DistanceX"
        first.References2D = [(group.Views[0], ["Vertex0", "Vertex1"])]
        first.FormatSpec = "%.2w"
        first.X, first.Y = 0.0, -30.0
        second = doc.addObject("TechDraw::DrawViewDimension", "FCAIDim_Test")
        second.Type = "DistanceX"
        second.References2D = [(group.Views[0], ["Vertex0", "Vertex1"])]
        second.FormatSpec = "%.2w"
        second.X, second.Y = 11.8, -30.0
        second._raw = 100.0
        page.addView(second)
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert any(w["kind"] == "label_too_close"
                   for w in report["warnings"])
        # Move the label close to the view edge; it must report clearance too.
        second.X, second.Y = 0.0, -29.0
        first.X, first.Y = 40.0, -29.0
        report = dc.check_page_dimensions(doc, page, group=group, mode="full")
        assert any(w["kind"] == "view_too_close"
                   for w in report["warnings"])


class TestToolDefinitions:
    def test_all_drawing_tools_registered(self):
        from freecad_ai.tools.setup import create_default_registry
        registry = create_default_registry(include_mcp=False)
        for tool in (EXPORT_DRAWING, DIMENSION_DRAWING, ADD_DIMENSION,
                     CHECK_DRAWING, PREVIEW_DRAWING):
            assert registry.get(tool.name) is not None
        assert [t.name for t in DRAWING_TOOLS] == [
            "export_drawing", "dimension_drawing", "add_dimension",
            "check_drawing", "preview_drawing"]

    def test_export_default_dimension_mode_is_full(self):
        param = next(p for p in EXPORT_DRAWING.parameters
                     if p.name == "dimensions")
        assert param.default == "full"
        names = [p.name for p in EXPORT_DRAWING.parameters]
        assert "allow_incomplete" in names
        assert "preview" in names
