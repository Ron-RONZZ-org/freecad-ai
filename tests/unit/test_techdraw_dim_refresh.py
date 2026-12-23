"""Tests for refreshing saved TechDraw auto-dimensions after reload."""

from types import SimpleNamespace

from freecad_ai.ui import techdraw_dim_refresh as tdr


class _View:
    def __init__(self, geometry):
        self._geometry = geometry

    def getVisibleEdges(self):
        return [object()] * self._geometry


class _Dim:
    def __init__(self, name, value, view):
        self.Name = name
        self.TypeId = "TechDraw::DrawViewDimension"
        self.References2D = [(view, ("Vertex0", "Vertex1"))]
        self._value = value
        self.recomputed = 0

    def getRawValue(self):
        return self._value

    def enforceRecompute(self):
        self.recomputed += 1


class _Doc:
    def __init__(self, objects):
        self.Objects = objects
        self.recomputes = []

    def recompute(self, objs=None):
        self.recomputes.append(None if objs is None else list(objs))


def test_dims_needing_refresh_only_targets_ready_zero_fcaidim():
    ready_view = _View(2)
    empty_view = _View(0)
    zero_ready = _Dim("FCAIDim_Front_Width", 0.0, ready_view)
    zero_waiting = _Dim("FCAIDim_Top_Height", 0.0, empty_view)
    ok_dim = _Dim("FCAIDim_Right_Width", 9.0, ready_view)
    other = SimpleNamespace(Name="UserDim", TypeId="TechDraw::DrawViewDimension",
                            References2D=[(ready_view, ("Vertex0",))],
                            getRawValue=lambda: 0.0)
    doc = _Doc([zero_ready, zero_waiting, ok_dim, other])
    assert tdr.dims_needing_refresh(doc) == [zero_ready]


def test_refresh_doc_enforces_then_recomputes_only_those_dims():
    view = _View(1)
    d = _Dim("FCAIDim_Front_Height", 0.0, view)
    doc = _Doc([d])
    tdr._refresh_doc(doc)
    assert d.recomputed == 1
    assert doc.recomputes and doc.recomputes[0] == [d]


def test_refresh_doc_noop_when_no_dims_ready():
    d = _Dim("FCAIDim_Front_Height", 0.0, _View(0))
    doc = _Doc([d])
    tdr._refresh_doc(doc)
    assert d.recomputed == 0
    assert doc.recomputes == []


class _StatefulDim(_Dim):
    def __init__(self, name, value, view, state=None):
        super().__init__(name, value, view)
        self.State = list(state or [])


def test_invalid_dims_are_skipped_by_refresh():
    view = _View(2)
    invalid = _StatefulDim("FCAIDim_Front_Dia2", 0.0, view,
                           state=["Touched", "Invalid"])
    doc = _Doc([invalid])
    assert tdr.dims_needing_refresh(doc) == []
    assert tdr._has_unresolved_dims(doc) is False


def test_same_view_token_is_attempted_only_once():
    view = _View(2)
    dim = _StatefulDim("FCAIDim_Front_Height", 0.0, view)
    doc = _Doc([dim])
    tdr._refresh_doc(doc)
    tdr._refresh_doc(doc)
    assert dim.recomputed == 1
    assert tdr._has_unresolved_dims(doc) is False


def test_invalid_state_clears_pending_wait():
    view = _View(2)
    dim = _StatefulDim("FCAIDim_Front_Dia2", 0.0, view,
                       state=["Invalid"])
    doc = _Doc([dim])
    tdr._refresh_doc(doc)
    assert dim.recomputed == 0
    assert tdr._has_unresolved_dims(doc) is False


def test_unresolved_signature_is_not_recomputed():
    view = _View(2)
    dim = _StatefulDim("FCAIDim_Front_Height", 0.0, view)
    dim.FCAIGeomSpec = '{"kind":"DistanceX","points":[[0,0],[1,1]]}'
    doc = _Doc([dim])
    tdr._refresh_doc(doc)
    assert dim.recomputed == 0
    assert tdr._has_unresolved_dims(doc) is False
