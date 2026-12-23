"""Unit tests for version-stable TechDraw dimension reference signatures."""

import json
from types import SimpleNamespace

from freecad_ai.tools.drawing import refs
from freecad_ai.tools.drawing import spec as ds


def _circle_edge(index, cx, cy, r):
    import math
    return ds.EdgeGeom(
        index=index, kind="circle", p0=(cx + r, cy), p1=(cx + r, cy),
        center=(cx, cy), radius=r, closed=True, sweep=2 * math.pi,
        length=2 * math.pi * r)


def _line_edge(index, p0, p1):
    return ds.EdgeGeom(index=index, kind="line", p0=p0, p1=p1,
                       length=((p1[0] - p0[0]) ** 2
                               + (p1[1] - p0[1]) ** 2) ** 0.5)


def _view(edges, verts):
    return ds.ViewGeom(name="ProjItem", type="Front", scale=1.0,
                       verts=list(verts), edges=list(edges))


def _dim(kind, type_id="TechDraw::DrawViewDimension"):
    return SimpleNamespace(Type=kind, TypeId=type_id, State=[],
                           References2D=[], FCAIGeomSpec=None)


class TestBuildSignature:
    def test_circle_signature_records_center_and_radius(self):
        geom = _view([_circle_edge(2, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        sig = refs.build_geometry_signature(geom, "Diameter", ["Edge2"], 8.0)
        assert sig["view"] == "ProjItem"
        assert sig["kind"] == "Diameter"
        assert sig["curve"] == "circle"
        assert sig["center"] == [10.0, -5.0]
        assert sig["radius"] == 4.0
        assert sig["expected"] == 8.0

    def test_linear_signature_records_vertex_points(self):
        geom = _view([_line_edge(0, (0.0, 0.0), (10.0, 0.0))],
                     [(0.0, 0.0), (10.0, 0.0)])
        sig = refs.build_geometry_signature(
            geom, "DistanceX", ["Vertex0", "Vertex1"], 10.0)
        assert sig["points"] == [[0.0, 0.0], [10.0, 0.0]]
        assert sig["refs"] == ["Vertex0", "Vertex1"]


class TestResolveReferences:
    def test_circle_is_found_after_edge_reindexing(self):
        old = _view([_circle_edge(2, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        signature = refs.build_geometry_signature(
            old, "Diameter", ["Edge2"], 8.0)
        new = _view([_line_edge(0, (0.0, 0.0), (1.0, 0.0)),
                     _line_edge(1, (1.0, 0.0), (1.0, 1.0)),
                     _circle_edge(7, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        assert refs.resolve_references(new, "Diameter", signature) == ["Edge7"]

    def test_diameter_rejects_line_at_same_index(self):
        old = _view([_circle_edge(2, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        signature = refs.build_geometry_signature(
            old, "Diameter", ["Edge2"], 8.0)
        new = _view([_line_edge(0, (0.0, 0.0), (1.0, 0.0)),
                     _line_edge(1, (1.0, 0.0), (1.0, 1.0)),
                     _line_edge(2, (0.0, 0.0), (5.0, 0.0))],
                    [(0.0, 0.0), (10.0, 0.0)])
        assert refs.resolve_references(new, "Diameter", signature) is None

    def test_vertices_are_found_after_vertex_reindexing(self):
        old = _view([], [(0.0, 0.0), (10.0, 0.0)])
        signature = refs.build_geometry_signature(
            old, "DistanceX", ["Vertex0", "Vertex1"], 10.0)
        new = _view([], [(50.0, 50.0), (10.0, 0.0), (0.0, 0.0)])
        assert refs.resolve_references(new, "DistanceX", signature) == [
            "Vertex2", "Vertex1"]

    def test_missing_geometry_returns_none(self):
        old = _view([_circle_edge(2, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        signature = refs.build_geometry_signature(
            old, "Diameter", ["Edge2"], 8.0)
        new = _view([_line_edge(2, (0.0, 0.0), (5.0, 0.0))],
                    [(0.0, 0.0), (5.0, 0.0)])
        assert refs.resolve_references(new, "Diameter", signature) is None


class TestResolveDimReferences:
    def test_legacy_dim_keeps_compatible_refs(self):
        geom = _view([_line_edge(0, (0.0, 0.0), (10.0, 0.0))],
                     [(0.0, 0.0), (10.0, 0.0)])
        dim = _dim("DistanceX")
        view = object()
        dim.References2D = [(view, ["Vertex0", "Vertex1"])]
        assert refs.resolve_dim_references(dim, geom) == [
            "Vertex0", "Vertex1"]

    def test_legacy_diameter_with_line_reference_is_rejected(self):
        geom = _view([_line_edge(2, (0.0, 0.0), (10.0, 0.0))],
                     [(0.0, 0.0), (10.0, 0.0)])
        dim = _dim("Diameter")
        dim.References2D = [(object(), ["Edge2"])]
        assert refs.resolve_dim_references(dim, geom) is None

    def test_signature_resolves_stale_dimension(self):
        old = _view([_circle_edge(2, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        signature = refs.build_geometry_signature(
            old, "Diameter", ["Edge2"], 8.0)
        new = _view([_circle_edge(9, 10.0, -5.0, 4.0)], [(14.0, -5.0)])
        dim = _dim("Diameter")
        dim.References2D = [(object(), ["Edge2"])]
        dim.FCAIGeomSpec = json.dumps(signature)
        assert refs.resolve_dim_references(dim, new) == ["Edge9"]


def test_is_dimension_invalid_reads_state():
    assert refs.is_dimension_invalid(SimpleNamespace(State=["Invalid"]))
    assert not refs.is_dimension_invalid(SimpleNamespace(State=["Touched"]))
    assert not refs.is_dimension_invalid(SimpleNamespace())
