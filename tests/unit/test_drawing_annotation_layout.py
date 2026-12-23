"""Unit tests for annotation geometry, placement solver and density policy."""

from types import SimpleNamespace
import math
import sys

import pytest

from freecad_ai.tools.drawing import candidates as dcand
from freecad_ai.tools.drawing import common as dcommon
from freecad_ai.tools.drawing import density as dense
from freecad_ai.tools.drawing import footprint as dfp
from freecad_ai.tools.drawing import layout as dl
from freecad_ai.tools.drawing import segments as dseg
from freecad_ai.tools.drawing import solver
from freecad_ai.tools.drawing.spec import EdgeGeom, ViewGeom


class TestSegments:
    def test_segment_intersects_box_uses_page_y_coordinate(self):
        seg = dseg.normalize_segment((5, 20), (5, -5), dseg.LEADER)
        box = (0, 0, 10, 5)
        assert dseg.segment_intersects_box(seg, box) is True
        # Regression: y used to be compared against x extents.
        wrong_axis = dseg.normalize_segment((50, 2), (60, 2), dseg.LEADER)
        assert dseg.segment_intersects_box(wrong_axis, box) is False

    def test_touching_edge_is_not_an_interior_collision(self):
        seg = dseg.normalize_segment((0, 0), (0, 5), dseg.LEADER)
        assert dseg.segment_intersects_box(seg, (0, 0, 10, 5)) is False
        seg2 = dseg.normalize_segment((-5, 2), (0, 2), dseg.LEADER)
        assert dseg.segment_intersects_box(seg2, (0, 0, 10, 5)) is False

    def test_segment_relation_cross_overlap_and_shared_endpoint(self):
        a = dseg.normalize_segment((0, 0), (10, 0), dseg.LEADER)
        b = dseg.normalize_segment((5, -5), (5, 5), dseg.LEADER)
        assert dseg.segment_relation(a, b) == "cross"
        c = dseg.normalize_segment((2, 0), (8, 0), dseg.EXTENSION)
        assert dseg.segment_relation(a, c) == "overlap"
        shared = dseg.normalize_segment((10, 0), (10, 5), dseg.EXTENSION)
        assert dseg.segment_relation(a, shared) is None

    def test_segment_distance_helpers_reject_far_pairs(self):
        a = dseg.normalize_segment((10, 0), (10, 10), dseg.LEADER)
        box = (0, 0, 9, 10)
        assert dseg.segment_box_within(a, box, 1.5) is True
        assert dseg.segment_box_within(a, box, 0.5) is False
        b = dseg.normalize_segment((11, 0), (11, 10), dseg.DIMENSION)
        assert dseg.segments_within(a, b, 1.5) is True
        assert dseg.segments_within(a, b, 0.5) is False


class TestFormatting:
    def test_w_format_trims_trailing_zeros(self):
        assert dfp.format_dimension_text(70.5, "%.2w") == "70.5"
        assert dfp.format_dimension_text(100.0, "%.2w") == "100"
        assert dfp.format_dimension_text(3.0436, "%.2w") == "3.04"
        assert dfp.format_dimension_text(80.0, "⌀%.2w") == "⌀80"
        assert dfp.format_dimension_text(3.0, "R%.2w") == "R3"


class TestSpacingContract:
    def test_drawing_lane_step_clears_text_and_line_band(self):
        label_half = (
            dfp.FONT_SIZE_MM + 2.0 * dfp.TEXT_PADDING_MM) / 2.0
        required = (label_half + dcand.TEXT_TO_LINE_OFFSET_MM
                    + dfp.MIN_LABEL_GAP_MM)
        assert dfp.LANE_STEP_MM >= required
        assert dfp.DIMENSION_GAP_MM >= 7.0
        assert dfp.CALLOUT_STEP_MM >= 10.0
        assert dfp.MIN_LABEL_GAP_MM >= 3.0
        assert dfp.MIN_LINE_GAP_MM >= 2.0

    def test_annotation_margin_grows_with_view_count(self):
        assert dl._annotation_margin_for_views(["Front"]) == pytest.approx(8.0)
        assert dl._annotation_margin_for_views(
            ["Front", "Top", "Right", "FrontTopRight"]) == pytest.approx(12.5)

    def test_boxes_distance_returns_gap_between_boxes(self):
        assert dfp.boxes_distance((0, 0, 10, 5), (13, 0, 20, 5)) == \
            pytest.approx(3.0)
        assert dfp.boxes_distance((0, 0, 10, 5), (10, 0, 20, 5)) == 0.0


class TestGeometryModel:
    def test_view_geometry_normalises_techdraw_y_to_page_frame(self):
        from freecad_ai.tools.drawing.spec import view_geometry_from_view
        point = SimpleNamespace(x=10.0, y=3.0)
        view = SimpleNamespace(
            Name="ProjItem006", Type="Right",
            getVisibleVertexes=lambda: [point],
            getVisibleEdges=lambda: [])
        geom = view_geometry_from_view(view, 2.0)
        assert geom.verts == [(10.0, -3.0)]

    def test_linear_options_keep_dimension_line_clear_on_all_sides(self):
        geom = ViewGeom(
            name="ProjItem", type="Front", scale=1.0,
            verts=[(-10, 0), (10, 0)], edges=[])
        cand = SimpleNamespace(
            key="k", view_name="ProjItem", view_type="Front",
            kind="DistanceX", refs=["Vertex0", "Vertex1"],
            expected=20.0, fmt="%.2w", anchor=(0.0, -3.0),
            span=(-10.0, 10.0), side="x", uid="DX1")
        options = dcand.generate_options(
            cand, (100.0, 100.0), (90.0, 90.0, 110.0, 110.0), geom)
        above = next(o for o in options
                     if o.side == "above" and o.lane == 0)
        below = next(o for o in options
                     if o.side == "below" and o.lane == 0)
        above_line = next(s for s in above.geometry.segments
                          if s.kind == dseg.DIMENSION)
        below_line = next(s for s in below.geometry.segments
                          if s.kind == dseg.DIMENSION)
        assert above_line.a[1] == pytest.approx(118.0)
        assert above.geometry.label_box[1] > 110.0
        assert below_line.a[1] == pytest.approx(77.1062, abs=1e-3)
        assert below.geometry.label_box[3] < 90.0

    def test_vertical_options_keep_dimension_line_clear_on_left(self):
        geom = ViewGeom(
            name="ProjItem", type="Front", scale=1.0,
            verts=[(0, -10), (0, 10)], edges=[])
        cand = SimpleNamespace(
            key="k", view_name="ProjItem", view_type="Front",
            kind="DistanceY", refs=["Vertex0", "Vertex1"],
            expected=20.0, fmt="%.2w", anchor=(-3.0, 0.0),
            span=(-10.0, 10.0), side="y", uid="DY1")
        options = dcand.generate_options(
            cand, (100.0, 100.0), (90.0, 90.0, 110.0, 110.0), geom)
        left = next(o for o in options
                    if o.side == "left" and o.lane == 0)
        right = next(o for o in options
                     if o.side == "right" and o.lane == 0)
        left_line = next(s for s in left.geometry.segments
                         if s.kind == dseg.DIMENSION)
        right_line = next(s for s in right.geometry.segments
                          if s.kind == dseg.DIMENSION)
        assert left_line.a[0] == pytest.approx(82.0)
        assert left.geometry.label_box[2] < 90.0
        assert right_line.a[0] == pytest.approx(122.8938, abs=1e-3)
        assert right.geometry.label_box[0] > 110.0

    def test_linear_geometry_offsets_dimension_line_from_text_anchor(self):
        geom = ViewGeom(
            name="ProjItem", type="Front", scale=1.0,
            verts=[(-20, 0), (20, 0), (20, 10), (-20, 10)], edges=[])
        annotation = dcand.geometry_for_dimension(
            "DistanceX", ["Vertex0", "Vertex1"], 40.0, "%.2w",
            (0.0, 20.0), (100.0, 100.0), geom)
        cx = (annotation.label_box[0] + annotation.label_box[2]) / 2.0
        cy = (annotation.label_box[1] + annotation.label_box[3]) / 2.0
        assert cx == pytest.approx(100.0)
        assert cy == pytest.approx(120.0)
        line = next(s for s in annotation.segments
                    if s.kind == dseg.DIMENSION)
        assert line.a[1] == pytest.approx(
            120.0 - dcand.TEXT_TO_LINE_OFFSET_MM)
        assert line.a[0] == pytest.approx(80.0)
        assert line.b[0] == pytest.approx(120.0)
        extensions = [s for s in annotation.segments
                      if s.kind == dseg.EXTENSION]
        assert len(extensions) == 2
        assert all(s.b[1] == pytest.approx(line.a[1]) for s in extensions)

    def test_diameter_callout_has_leader_through_center(self):
        edge = EdgeGeom(index=0, kind="circle", center=(0.0, 0.0),
                        radius=5.0, closed=True, sweep=2 * math.pi,
                        length=2 * math.pi * 5.0)
        geom = ViewGeom(name="ProjItem", type="Top", scale=1.0,
                        verts=[], edges=[edge])
        annotation = dcand.geometry_for_dimension(
            "Diameter", ["Edge0"], 10.0, "⌀%.2w",
            (15.0, 0.0), (100.0, 100.0), geom)
        assert annotation.segments
        leader = annotation.segments[0]
        assert leader.kind == dseg.LEADER
        # Diameter corridor starts at the opposite circle edge.
        assert leader.a[0] == pytest.approx(95.0)
        assert leader.a[1] == pytest.approx(100.0)

    def test_callout_option_generation_respects_leader_cap(self):
        edge = EdgeGeom(index=0, kind="circle", center=(0.0, 0.0),
                        radius=5.0, closed=True, sweep=2 * math.pi,
                        length=2 * math.pi * 5.0)
        geom = ViewGeom(name="ProjItem", type="Top", scale=1.0,
                        verts=[], edges=[edge])
        cand = SimpleNamespace(
            key="k", view_name="ProjItem", view_type="Top",
            kind="Diameter", refs=["Edge0"], expected=10.0, fmt="⌀%.2w",
            anchor=(0.0, 0.0), span=None, side="callout", uid="D0")
        options = dcand.generate_options(
            cand, (100.0, 100.0), (90.0, 90.0, 110.0, 110.0), geom)
        assert options
        assert all(o.geometry.leader_length <=
                   dfp.MAX_LEADER_LENGTH_MM + 1e-6 for o in options)


def _option(key, box, cost=0.0, segments=()):
    geom = dfp.AnnotationGeometry(label_box=box, segments=segments)
    return dcand.PlacementOption(
        dimension_key=key, local_anchor=(0.0, 0.0), geometry=geom,
        unary_cost=cost)


def _group(key, view_name, options):
    cand = SimpleNamespace(key=key, view_name=view_name)
    return {"view_name": view_name, "candidate": cand, "options": options}


class TestSolver:
    def _scene(self):
        return solver.StaticScene(
            frame=(-10.0, -10.0, 210.0, 210.0), title_box=None,
            view_boxes=())

    def test_solver_avoids_overlapping_text_box(self):
        a = _group("a", "Front", [
            _option("a", (0, 0, 10, 5), 0.0),
            _option("a", (40, 0, 50, 5), 5.0),
        ])
        b = _group("b", "Front", [
            _option("b", (2, 1, 12, 6), 0.0),
            _option("b", (60, 0, 70, 5), 1.0),
        ])
        placements, warnings = solver.plan_placements(
            [a, b], self._scene(), seed=7)
        assert warnings == []
        # Unary preference wins only if it is feasible: a at 0 and b at 1.
        assert placements["a"][1].label_box == (0, 0, 10, 5)
        assert placements["b"][1].label_box == (60, 0, 70, 5)

    def test_solver_reports_leader_through_text_when_unavoidable(self):
        leader = dseg.normalize_segment((5, 20), (5, -5), dseg.LEADER)
        a = _group("a", "Front", [
            _option("a", (0, 0, 10, 5), 0.0, segments=(leader,)),
        ])
        b = _group("b", "Front", [
            _option("b", (20, 0, 30, 5), 0.0),
        ])
        # Move b's label into the leader path.
        b["options"][0] = _option(
            "b", (2, 6, 12, 11), 0.0)
        _placements, warnings = solver.plan_placements(
            [a, b], self._scene(), seed=1)
        assert any(w["kind"] == "leader_crosses_text" for w in warnings)

    def test_dimension_line_crossing_own_view_is_a_hard_conflict(self):
        scene = solver.StaticScene(
            frame=(0.0, 0.0, 200.0, 200.0), title_box=None,
            view_boxes=(("Front", (40.0, 40.0, 60.0, 60.0)),))
        line = dseg.normalize_segment(
            (30.0, 50.0), (70.0, 50.0), dseg.DIMENSION)
        group = _group("a", "Front", [
            _option("a", (0, 0, 5, 5), 0.0, segments=(line,)),
        ])
        _placements, warnings = solver.plan_placements(
            [group], scene, seed=1)
        assert any(w["kind"] == "line_crosses_view" for w in warnings)

    def test_solver_enforces_minimum_label_spacing(self):
        a = _group("a", "Front", [
            _option("a", (0, 0, 10, 5), 5.0),
            _option("a", (40, 0, 50, 5), 0.0),
        ])
        b = _group("b", "Front", [
            _option("b", (11, 0, 21, 5), 0.0),
            _option("b", (60, 0, 70, 5), 3.0),
        ])
        placements, warnings = solver.plan_placements(
            [a, b], self._scene(), seed=1)
        assert warnings == []
        assert placements["a"][1].label_box == (40, 0, 50, 5)
        assert placements["b"][1].label_box == (11, 0, 21, 5)

    def test_solver_reports_forced_label_spacing_violation(self):
        a = _group("a", "Front", [_option("a", (0, 0, 10, 5), 0.0)])
        b = _group("b", "Front", [_option("b", (11, 0, 21, 5), 0.0)])
        _placements, warnings = solver.plan_placements(
            [a, b], self._scene(), seed=1)
        assert any(w["kind"] == "label_too_close" for w in warnings)

    def test_solver_enforces_label_line_and_line_line_spacing(self):
        line = dseg.normalize_segment((10, 20), (10, 30), dseg.LEADER)
        a = _group("a", "Front", [
            _option("a", (0, 0, 10, 5), 0.0, segments=(line,)),
        ])
        near_box = _group("b", "Front", [
            _option("b", (11, 25, 21, 30), 0.0),
        ])
        _placements, warnings = solver.plan_placements(
            [a, near_box], self._scene(), seed=1)
        assert any(w["kind"] == "label_line_too_close" for w in warnings)
        other_line = dseg.normalize_segment((10, 21), (10, 31), dseg.DIMENSION)
        c = _group("c", "Front", [
            _option("c", (60, 20, 70, 25), 0.0, segments=(other_line,)),
        ])
        d = _group("d", "Front", [
            _option("d", (80, 20, 90, 25), 0.0,
                    segments=(dseg.normalize_segment(
                        (11, 20), (11, 30), dseg.DIMENSION),)),
        ])
        _placements, warnings = solver.plan_placements(
            [c, d], self._scene(), seed=1)
        assert any(w["kind"] == "line_too_close" for w in warnings)

    def test_solver_is_deterministic(self):
        groups = [
            _group("a", "Front", [
                _option("a", (0, 0, 10, 5), 0.0),
                _option("a", (40, 0, 50, 5), 1.0),
            ]),
            _group("b", "Front", [
                _option("b", (2, 1, 12, 6), 0.0),
                _option("b", (60, 0, 70, 5), 0.0),
            ]),
        ]
        first, _ = solver.plan_placements(groups, self._scene(), seed=3)
        second, _ = solver.plan_placements(groups, self._scene(), seed=3)
        assert first["a"][1].label_box == second["a"][1].label_box
        assert first["b"][1].label_box == second["b"][1].label_box


class TestDensityPolicy:
    def test_policy_defaults_auto_and_rejects_bad_value(self):
        assert dense.parse_density_policy(None) == "auto"
        assert dense.parse_density_policy("fixed") == "fixed"
        with pytest.raises(ValueError):
            dense.parse_density_policy("bogus")

    def test_template_escalation_finds_larger_iso_variants(self, tmp_path):
        for name in ("A4_Landscape_ISO5457_minimal.svg",
                     "A3_Landscape_ISO5457_minimal.svg",
                     "A2_Landscape_ISO5457_minimal.svg"):
            (tmp_path / name).write_text("<svg/>")
        start = str(tmp_path / "A4_Landscape_ISO5457_minimal.svg")
        variants = dense.template_escalation(start, allow_enlarge=True, limit=2)
        assert [v.split("/")[-1] for v in variants] == [
            "A4_Landscape_ISO5457_minimal.svg",
            "A3_Landscape_ISO5457_minimal.svg",
            "A2_Landscape_ISO5457_minimal.svg",
        ]
        assert dense.template_escalation(start, allow_enlarge=False) == [start]

    def test_next_smaller_scale_and_hard_warning_count(self):
        assert dense.next_smaller_scale(0.5) == pytest.approx(0.2)
        assert dense.next_smaller_scale(1.0) == pytest.approx(0.5)
        manifest = {"placement_warnings": [
            {"kind": "leader_crosses_text"},
            {"kind": "line_crosses_line"},
        ]}
        report = {"warnings": [{"kind": "overlap"}]}
        assert dense.hard_overlap_count(manifest, report) == 1
        assert dense.hard_overlap_count(manifest, {"warnings": []}) == 1
        spacing = {"placement_warnings": [{"kind": "label_too_close"}]}
        assert dense.hard_overlap_count(spacing, {"warnings": []}) == 1


class _FakePrefs:
    def __init__(self, values):
        self.values = dict(values)

    def GetBool(self, name, default=False):
        return bool(self.values.get(name, default))

    def SetBool(self, name, value):
        self.values[name] = bool(value)


class _FakePageObject:
    def __init__(self, name, label, keep=True):
        self.TypeId = "TechDraw::DrawPage"
        self.Name = name
        self.Label = label
        self.KeepUpdated = keep
        self.Template = None
        self.Views = []
        self.purged = 0

    def purgeTouched(self):
        self.purged += 1


class _FakeChild:
    def __init__(self, name, views=()):
        self.Name = name
        self.Views = list(views)
        self.purged = 0

    def purgeTouched(self):
        self.purged += 1


class _FakePageApp:
    def __init__(self, doc, prefs):
        self.ActiveDocument = doc
        self._prefs = prefs

    def ParamGet(self, path):
        return self._prefs


class TestPageUpdateIsolation:
    def _doc(self):
        target = _FakePageObject("Target", "Target Page")
        other = _FakePageObject("Other", "Other Page")
        child = _FakeChild("Child")
        view = _FakeChild("View", [child])
        template = _FakeChild("Template")
        other.Views = [view]
        other.Template = template
        doc = SimpleNamespace(Objects=[target, other],
                              getObject=lambda name: {
                                  "Other": other, "Target": target
                              }.get(name))
        return doc, target, other, child, view, template

    def test_isolate_page_updates_suppresses_and_restores(self, monkeypatch):
        doc, target, other, child, view, template = self._doc()
        prefs = _FakePrefs({"GlobalUpdateDrawings": True,
                            "AllowPageOverride": False})
        monkeypatch.setitem(
            sys.modules, "FreeCAD", _FakePageApp(doc, prefs))
        with dcommon.isolate_page_updates(["Target Page"]):
            assert target.KeepUpdated is True
            assert other.KeepUpdated is False
            assert prefs.values["GlobalUpdateDrawings"] is True
            assert other.purged == 1
            assert view.purged == 1 and child.purged == 1
            assert template.purged == 1
        assert other.KeepUpdated is True
        assert prefs.values["GlobalUpdateDrawings"] is True
        assert prefs.values["AllowPageOverride"] is False

    def test_suspend_document_page_updates_restores_preferences(
            self, monkeypatch):
        doc = SimpleNamespace(Objects=[])
        prefs = _FakePrefs({"GlobalUpdateDrawings": True,
                            "AllowPageOverride": True})
        monkeypatch.setitem(
            sys.modules, "FreeCAD", _FakePageApp(doc, prefs))
        with dcommon.suspend_document_page_updates():
            assert prefs.values["GlobalUpdateDrawings"] is False
            assert prefs.values["AllowPageOverride"] is False
        assert prefs.values["GlobalUpdateDrawings"] is True
        assert prefs.values["AllowPageOverride"] is True


class TestToolParameters:
    def test_export_has_overlap_and_density_controls(self):
        from freecad_ai.tools.drawing.tools import EXPORT_DRAWING
        params = {p.name: p for p in EXPORT_DRAWING.parameters}
        assert params["density_policy"].default == "auto"
        assert params["allow_overlap"].default is True
        assert params["density_policy"].enum == ["auto", "fixed"]

    def test_dimension_drawing_is_annotation_only(self):
        from freecad_ai.tools.drawing.tools import DIMENSION_DRAWING
        names = [p.name for p in DIMENSION_DRAWING.parameters]
        assert "page" in names
        assert "allow_overlap" in names
        assert "density_policy" not in names
        assert "never changes the page template" in \
            DIMENSION_DRAWING.description
