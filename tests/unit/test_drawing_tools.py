"""Tests for the native TechDraw drawing export tool."""

import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

from freecad_ai.tools import drawing_tools as dt
from freecad_ai.tools.drawing import export as dx
from freecad_ai.tools.drawing import layout as dl
from freecad_ai.tools.drawing import annotate as da
from freecad_ai.tools.drawing import check as dc


class TestToolDefinition:
    def test_registered_in_default_registry(self):
        from freecad_ai.tools.setup import create_default_registry

        registry = create_default_registry(include_mcp=False)
        tool = registry.get("export_drawing")
        assert tool is not None
        assert tool.category == "file"

    def test_parameters(self):
        names = [p.name for p in dt.EXPORT_DRAWING.parameters]
        required = [p.name for p in dt.EXPORT_DRAWING.parameters if p.required]
        assert required == ["filename", "objects"]
        for name in ("format", "formats", "template", "views", "scale",
                     "projection", "title_block", "page_name", "dimensions"):
            assert name in names
        fmt = next(p for p in dt.EXPORT_DRAWING.parameters if p.name == "format")
        assert fmt.enum == ["svg", "pdf"]
        projection = next(
            p for p in dt.EXPORT_DRAWING.parameters if p.name == "projection")
        assert projection.enum == ["First angle", "Third angle"]


class TestTemplateResolution:
    def test_absolute_existing_path_wins(self, tmp_path):
        template = tmp_path / "custom.svg"
        template.write_text("<svg/>")
        assert dt.resolve_template_path(str(template)) == str(template)

    def test_missing_explicit_path_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            dt.resolve_template_path(str(tmp_path / "nope.svg"))

    def test_default_is_iso_a4_landscape(self, tmp_path):
        root = tmp_path / "Mod" / "TechDraw" / "Templates"
        iso = root / "ISO"
        iso.mkdir(parents=True)
        target = iso / dt.DEFAULT_TEMPLATE
        target.write_text("<svg/>")
        assert dt.resolve_template_path("", str(tmp_path)) == str(target)

    def test_basename_lookup_is_recursive(self, tmp_path):
        root = tmp_path / "Mod" / "TechDraw" / "Templates"
        nested = root / "ANSI" / "localized"
        nested.mkdir(parents=True)
        target = nested / "MySheet.svg"
        target.write_text("<svg/>")
        assert dt.resolve_template_path("MySheet.svg", str(tmp_path)) == str(target)

    def test_unknown_template_lists_expected_location(self, tmp_path):
        root = tmp_path / "Mod" / "TechDraw" / "Templates"
        root.mkdir(parents=True)
        with pytest.raises(FileNotFoundError, match="not found under"):
            dt.resolve_template_path("missing.svg", str(tmp_path))


class TestTitleBlock:
    def _template(self):
        return SimpleNamespace(EditableTexts={
            "title": "Old",
            "drawing_number": "DN",
            "creator": "A. Nemesis",
        })

    def test_overrides_known_fields(self):
        template = self._template()
        dt._apply_title_block(template, {
            "title": "Flip Tab",
            "drawing_number": "WC-FLIPTAB-001",
        })
        assert template.EditableTexts == {
            "title": "Flip Tab",
            "drawing_number": "WC-FLIPTAB-001",
            "creator": "A. Nemesis",
        }

    def test_none_values_clear_fields(self):
        template = self._template()
        dt._apply_title_block(template, {"creator": None})
        assert template.EditableTexts["creator"] == ""

    def test_unknown_field_names_valid_fields(self):
        template = self._template()
        with pytest.raises(ValueError) as excinfo:
            dt._apply_title_block(template, {"bogus": "x"})
        msg = str(excinfo.value)
        assert "bogus" in msg
        assert "drawing_number" in msg and "creator" in msg

    def test_empty_is_noop(self):
        template = self._template()
        dt._apply_title_block(template, None)
        dt._apply_title_block(template, {})
        assert template.EditableTexts["title"] == "Old"


class TestGuiUnavailable:
    def test_missing_gui_gives_actionable_message(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "FreeCADGui", None)
        monkeypatch.setitem(sys.modules, "TechDrawGui", None)
        result = dt._handle_export_drawing("svg", "out.svg")
        assert result.success is False
        assert "FreeCADGui" in result.error
        assert "console" in result.error.lower()
        assert "Do NOT" in result.error
        assert "view geometry" in result.error

    def test_missing_techdraw_gui_gives_actionable_message(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "FreeCADGui", ModuleType("FreeCADGui"))
        monkeypatch.setitem(sys.modules, "TechDrawGui", None)
        result = dt._handle_export_drawing("pdf", "out.pdf")
        assert result.success is False
        assert "TechDrawGui" in result.error
        assert "Do NOT" in result.error


@pytest.fixture
def gui(monkeypatch):
    calls = []

    def export_svg(page, path):
        calls.append(("svg", page, path))
        with open(path, "w") as f:
            f.write('<svg id="DrawingContent"/>')

    def export_pdf(page, path):
        calls.append(("pdf", page, path))
        with open(path, "wb") as f:
            f.write(b"%PDF-1.7")

    fake = SimpleNamespace(exportPageAsSvg=export_svg,
                           exportPageAsPdf=export_pdf)
    monkeypatch.setattr(dx, "_import_techdraw_gui", lambda: fake)
    return calls

@pytest.fixture
def doc(monkeypatch):
    created = []

    class _View:
        def __init__(self, name, project_type):
            self.Name = f"ProjItem_{name}"
            self.Label = name
            self.Type = project_type
            if project_type == "Front":
                self.X, self.Y = _Qty(0), _Qty(0)
            elif project_type == "Top":
                self.X, self.Y = _Qty(0), _Qty(-25)
            else:
                self.X, self.Y = _Qty(-25), _Qty(0)

        def getVisibleEdges(self):
            return ["edge"]

        def getVisibleVertexes(self):
            return []

    class _Qty:
        def __init__(self, value):
            self.Value = value

        def __str__(self):
            return f"{self.Value} mm"

    class _Obj:
        def __init__(self, type_id, name):
            self.TypeId = type_id
            self.Name = name
            self.Label = name
            self.Template = ""
            self.Source = []
            self.Views = []
            self.EditableTexts = {"title": "Old", "drawing_number": "DN"}
            self.ViewObject = SimpleNamespace(
                show=lambda: None, update=lambda: None)

        def addView(self, view):
            self.Views.append(view)

        def removeView(self, view):
            if view in self.Views:
                self.Views.remove(view)

        def addProjection(self, name):
            if name not in ("Front", "Top", "Right", "Iso",
                            "FrontTopRight"):
                raise ValueError(f"bad view {name}")
            view = _View(name, name)
            self.Views.append(view)
            return view

    class _Doc:
        def __init__(self):
            self.next_id = 1
            self.box = _Obj("Part::Box", "Box")
            self.box.Shape = object()
            self.box.ViewObject = SimpleNamespace(Visibility=True)
            self.Objects = [self.box]

        def addObject(self, type_id, name):
            obj = _Obj(type_id, f"{name}{self.next_id}")
            self.next_id += 1
            created.append(obj)
            self.Objects.append(obj)
            return obj

        def getObject(self, name):
            return next((o for o in self.Objects if o.Name == name), None)

        def removeObject(self, name):
            self.Objects = [o for o in self.Objects if o.Name != name]

        def recompute(self):
            pass

    document = _Doc()
    monkeypatch.setattr(dx, "_with_undo",
                        lambda label, fn: fn(document))
    monkeypatch.setattr(dx, "_show_and_update_page", lambda page: None)
    monkeypatch.setattr(dx, "resolve_template_path",
                        lambda template: "/fake/template.svg")
    return document



class TestHandler:
    def test_exports_svg_with_native_objects(self, gui, doc, tmp_path):
        target = tmp_path / "sheet.svg"
        result = dt._handle_export_drawing(
            "svg", str(target),
            objects=["Box"],
            views=["Front", "Top"],
            scale=2.0,
            title_block={"title": "Flip Tab"},
            page_name="FlipSheet",
        )
        assert result.success, result.error
        assert gui and gui[0][0] == "svg"
        assert target.read_text().startswith("<svg")
        page = result.data["page"]
        assert page.startswith("FlipSheet")
        template = next(o for o in doc.Objects
                        if o.TypeId == "TechDraw::DrawSVGTemplate")
        assert template.Template == "/fake/template.svg"
        assert template.EditableTexts["title"] == "Flip Tab"
        group = next(o for o in doc.Objects
                     if o.TypeId == "TechDraw::DrawProjGroup")
        assert group.Source == [doc.box]
        assert group.Scale == 2.0
        assert group.ProjectionType == "First angle"
        assert ["Front", "Top"] == result.data["views"]

    def test_exports_pdf(self, gui, doc, tmp_path):
        target = tmp_path / "sheet.pdf"
        result = dt._handle_export_drawing("PDF", str(target), objects=["Box"])
        assert result.success, result.error
        assert gui[0][0] == "pdf"
        assert target.read_bytes().startswith(b"%PDF")

    def test_rejects_bad_format_before_touching_doc(self, gui, doc):
        result = dt._handle_export_drawing("dxf", "x.dxf", objects=["Box"])
        assert result.success is False
        assert "Use: svg, pdf" in result.error

    def test_rejects_missing_filename(self, gui, doc):
        result = dt._handle_export_drawing("svg", "", objects=["Box"])
        assert result.success is False
        assert "filename" in result.error

    def test_rejects_bad_scale(self, gui, doc):
        for bad in (0, -1, "abc"):
            result = dt._handle_export_drawing(
                "svg", "x.svg", objects=["Box"], scale=bad)
            assert result.success is False
            assert "scale" in result.error

    def test_unknown_object_is_reported(self, gui, doc, monkeypatch):
        monkeypatch.setattr(dx, "_get_object",
                            lambda d, name: None if name == "Nope" else d.box)
        result = dt._handle_export_drawing(
            "svg", "x.svg", objects=["Box", "Nope"])
        assert result.success is False
        assert "Nope" in result.error

    def test_objects_are_required(self, gui, doc):
        for bad in (None, [], ""):
            result = dt._handle_export_drawing("svg", "x.svg", objects=bad)
            assert result.success is False
            assert "objects is required" in result.error

    def test_single_object_name_string_is_accepted(self, gui, doc, tmp_path):
        target = tmp_path / "one.svg"
        result = dt._handle_export_drawing(
            "svg", str(target), objects="Box")
        assert result.success, result.error
        assert result.data["objects"] == ["Box"]

    def test_unknown_projection_raises(self, gui, doc):
        with pytest.raises(ValueError, match="Unknown projection view"):
            dt._handle_export_drawing(
                "svg", "x.svg", objects=["Box"], views=["Bogus"])


class TestMultiFormatAndReuse:
    def _count(self, doc, type_id):
        return sum(1 for o in doc.Objects if o.TypeId == type_id)

    def test_multiple_formats_export_from_one_page_and_group(
            self, gui, doc, tmp_path):
        target = tmp_path / "sheet.pdf"
        result = dt._handle_export_drawing(
            "", str(target), objects=["Box"], views=["Front", "Top"],
            formats=["pdf", "svg"], page_name="Multi")
        assert result.success, result.error
        assert result.data["formats"] == ["pdf", "svg"]
        assert result.data["reused"] is False
        assert (tmp_path / "sheet.pdf").is_file()
        assert (tmp_path / "sheet.svg").is_file()
        assert set(result.data["files"]) == {"pdf", "svg"}
        assert result.data["files"]["pdf"].endswith("sheet.pdf")
        assert result.data["files"]["svg"].endswith("sheet.svg")
        assert self._count(doc, "TechDraw::DrawPage") == 1
        assert self._count(doc, "TechDraw::DrawProjGroup") == 1
        assert len(gui) == 2
        assert gui[0][1] is gui[1][1]

    def test_second_identical_call_reuses_page_and_group(
            self, gui, doc, tmp_path):
        first = dt._handle_export_drawing(
            "pdf", str(tmp_path / "one.pdf"), objects=["Box"],
            views=["Front", "Top", "Right"], page_name="Reusable")
        assert first.success, first.error
        pages_before = self._count(doc, "TechDraw::DrawPage")
        groups_before = self._count(doc, "TechDraw::DrawProjGroup")
        second = dt._handle_export_drawing(
            "svg", str(tmp_path / "two.svg"), objects=["Box"],
            views=["Front", "Top", "Right"], page_name="Reusable")
        assert second.success, second.error
        assert second.data["reused"] is True
        assert self._count(doc, "TechDraw::DrawPage") == pages_before
        assert self._count(doc, "TechDraw::DrawProjGroup") == groups_before
        assert second.data["page"] == first.data["page"]
        assert second.data["proj_group"] == first.data["proj_group"]
        assert gui[0][1] is gui[1][1]

    def test_reuse_updates_title_block_without_reprojecting(
            self, gui, doc, tmp_path):
        first = dt._handle_export_drawing(
            "pdf", str(tmp_path / "one.pdf"), objects=["Box"],
            views=["Front"], title_block={"title": "Old"},
            page_name="TitleReuse")
        assert first.success, first.error
        template = next(o for o in doc.Objects
                        if o.TypeId == "TechDraw::DrawSVGTemplate")
        second = dt._handle_export_drawing(
            "svg", str(tmp_path / "two.svg"), objects=["Box"],
            views=["Front"], title_block={"title": "New"},
            page_name="TitleReuse")
        assert second.success, second.error
        assert second.data["reused"] is True
        assert template.EditableTexts["title"] == "New"
        assert self._count(doc, "TechDraw::DrawPage") == 1

    def test_different_scale_regenerates_same_page_name(
            self, gui, doc, tmp_path):
        first = dt._handle_export_drawing(
            "pdf", str(tmp_path / "one.pdf"), objects=["Box"],
            views=["Front"], scale=1.0, page_name="ScaleKey")
        assert first.success, first.error
        first_name = first.data["page"]
        second = dt._handle_export_drawing(
            "svg", str(tmp_path / "two.svg"), objects=["Box"],
            views=["Front"], scale=2.0, page_name="ScaleKey")
        assert second.success, second.error
        assert second.data["reused"] is False
        assert self._count(doc, "TechDraw::DrawPage") == 1
        assert self._count(doc, "TechDraw::DrawProjGroup") == 1
        assert self._count(doc, "TechDraw::DrawSVGTemplate") == 1
        assert doc.getObject(first_name) is None
        assert second.data["page"] != first_name
        assert second.data["scale"] == 2.0

    def test_stale_layout_scale_forces_regeneration(
            self, gui, doc, tmp_path):
        first = dt._handle_export_drawing(
            "pdf", str(tmp_path / "one.pdf"), objects=["Box"],
            views=["Front"], scale=1.0, page_name="StaleSheet")
        assert first.success, first.error
        page = doc.getObject(first.data["page"])
        group = doc.getObject(first.data["proj_group"])
        group.Scale = 0.2
        stale_name = page.Name
        second = dt._handle_export_drawing(
            "svg", str(tmp_path / "two.svg"), objects=["Box"],
            views=["Front"], scale=1.0, page_name="StaleSheet")
        assert second.success, second.error
        assert second.data["reused"] is False
        assert doc.getObject(stale_name) is None
        assert self._count(doc, "TechDraw::DrawPage") == 1
        assert doc.getObject(second.data["proj_group"]).Scale == 1.0

    def test_regeneration_refuses_page_with_user_dimension(
            self, gui, doc, tmp_path):
        first = dt._handle_export_drawing(
            "pdf", str(tmp_path / "one.pdf"), objects=["Box"],
            views=["Front"], scale=1.0, page_name="ManualSheet")
        assert first.success, first.error
        page = doc.getObject(first.data["page"])
        group = doc.getObject(first.data["proj_group"])
        group.Scale = 0.2
        manual = doc.addObject(
            "TechDraw::DrawViewDimension", "UserDim_Front_1")
        page.addView(manual)
        second = dt._handle_export_drawing(
            "svg", str(tmp_path / "two.svg"), objects=["Box"],
            views=["Front"], scale=1.0, page_name="ManualSheet")
        assert second.success is False
        assert "user-added object" in second.error
        assert doc.getObject(page.Name) is page

    def test_bad_format_in_formats_lists_choices(self, gui, doc, tmp_path):
        result = dt._handle_export_drawing(
            "", str(tmp_path / "x.pdf"), objects=["Box"],
            formats=["pdf", "dxf"])
        assert result.success is False
        assert "Use: svg, pdf" in result.error

    def test_export_removes_auto_suffixed_stale_page_duplicates(
            self, gui, doc, tmp_path):
        stale = doc.addObject("TechDraw::DrawPage", "StaleDup")
        stale.Name = "WaterCup_Assembly_Sheet_002"
        stale.Label = "WaterCup Assembly Sheet 002"
        stale.FCAIExportKey = json.dumps(
            {"page_name": "WaterCup Assembly Sheet 2"})
        stale.FCAIGroupName = ""
        stale.Views = []
        stale.Template = ""
        result = dt._handle_export_drawing(
            "pdf", str(tmp_path / "sheet.pdf"), objects=["Box"],
            views=["Front"], page_name="WaterCup Assembly Sheet 2")
        assert result.success, result.error
        assert doc.getObject("WaterCup_Assembly_Sheet_002") is None
        assert sum(1 for o in doc.Objects
                   if o.TypeId == "TechDraw::DrawPage") == 1


class TestStaleGeneratedPageCleanup:
    def test_discovers_auto_suffixed_generated_duplicates(self):
        pages = [
            SimpleNamespace(
                TypeId="TechDraw::DrawPage",
                Name="WaterCup_Assembly_Sheet_2",
                Label="WaterCup Assembly Sheet 2",
                FCAIExportKey='{"page_name": "WaterCup Assembly Sheet 2"}'),
            SimpleNamespace(
                TypeId="TechDraw::DrawPage",
                Name="WaterCup_Assembly_Sheet_002",
                Label="WaterCup Assembly Sheet 002",
                FCAIExportKey='{"page_name": "WaterCup Assembly Sheet 2"}'),
            SimpleNamespace(
                TypeId="TechDraw::DrawPage",
                Name="UserSheet",
                Label="User Sheet",
                FCAIExportKey=""),
        ]
        doc = SimpleNamespace(Objects=pages)
        found = dx._find_generated_pages_by_name(
            doc, "WaterCup Assembly Sheet 2")
        assert [p.Name for p in found] == [
            "WaterCup_Assembly_Sheet_2",
            "WaterCup_Assembly_Sheet_002",
        ]

    def test_remove_generated_page_survives_group_cascading_deletion(self):
        class Obj:
            def __init__(self, name, type_id="App::FeaturePython"):
                self.Name = name
                self.Label = name
                self.TypeId = type_id

        class CascadeDoc:
            def __init__(self):
                self.objects = {}
                self._group = None

            def add(self, obj):
                self.objects[obj.Name] = obj
                return obj

            def removeObject(self, name):
                obj = self.objects.pop(name, None)
                if obj is self._group:
                    for child in list(getattr(obj, "Views", [])):
                        self.objects.pop(child.Name, None)

            def getObject(self, name):
                return self.objects.get(name)

        doc = CascadeDoc()
        template = doc.add(Obj("Template", "TechDraw::DrawSVGTemplate"))
        child = doc.add(Obj("ProjItem", "TechDraw::DrawProjGroupItem"))
        group = doc.add(Obj("ProjGroup", "TechDraw::DrawProjGroup"))
        group.Views = [child]
        doc._group = group
        dim = doc.add(Obj("FCAIDim_Front_Width005",
                          "TechDraw::DrawViewDimension"))
        page = doc.add(Obj("WaterCup_Assembly_Sheet_2", "TechDraw::DrawPage"))
        page.FCAIExportKey = '{"page_name": "WaterCup Assembly Sheet 2"}'
        page.FCAIGroupName = "ProjGroup"
        page.Template = template
        page.Views = [group, dim]

        dx._remove_generated_page(doc, page)
        assert doc.objects == {}


class TestPageLayoutMath:
    def test_choose_standard_scale_reduces_to_a_conventional_ratio(self):
        assert dt._choose_page_scale(0.65, 1.0) == 0.5
        assert dt._choose_page_scale(0.9, 1.0) == 0.5
        assert dt._choose_page_scale(0.12, 1.0) == 0.1
        assert dt._choose_page_scale(0.001, 1.0) == 0.001

    def test_scale_text(self):
        assert dt._format_scale_text(1.0) == "1 : 1"
        assert dt._format_scale_text(0.5) == "1 : 2"
        assert dt._format_scale_text(0.2) == "1 : 5"
        assert dt._format_scale_text(2.0) == "2 : 1"

    def test_template_rects_resolve_stale_appimage_mount_path(
            self, tmp_path, monkeypatch):
        from types import SimpleNamespace
        template_dir = tmp_path / "Mod" / "TechDraw" / "Templates" / "ISO"
        template_dir.mkdir(parents=True)
        svg = template_dir / "A4_Portrait_ISO5457_minimal.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<rect id="drawing_space_frame" x="20" y="10"'
            ' width="180" height="277"/>'
            '<rect id="title_block_frame" x="20" y="251"'
            ' width="180" height="36"/>'
            '</svg>')
        monkeypatch.setitem(
            sys.modules, "FreeCAD",
            SimpleNamespace(getResourceDir=lambda: str(tmp_path)))
        template = SimpleNamespace(
            Template="/tmp/.mount_GONE/usr/share/Mod/TechDraw/Templates/"
                     "ISO/A4_Portrait_ISO5457_minimal.svg",
            Width="210.0 mm", Height="297.0 mm")
        page = SimpleNamespace(Template=template,
                               PageWidth="210.0 mm",
                               PageHeight="297.0 mm")
        frame, title = dl._template_layout_rects(page)
        assert frame == pytest.approx((20.0, 10.0, 180.0, 277.0))
        assert title == pytest.approx((20.0, 10.0, 180.0, 36.0))

    def test_output_targets_replace_extension_for_multiple_formats(
            self, tmp_config_dir, tmp_path, monkeypatch):
        import freecad_ai.config as config_mod
        from freecad_ai.config import AppConfig
        monkeypatch.setattr(config_mod, "_config",
                            AppConfig(export_dir=str(tmp_path / "exports")))
        targets = dt._output_targets("sheet.pdf", ["pdf", "svg"])
        assert targets["pdf"].endswith("sheet.pdf")
        assert targets["svg"].endswith("sheet.svg")
        targets = dt._output_targets("my.sheet", ["pdf", "svg"])
        assert targets["pdf"].endswith("my.sheet.pdf")
        assert targets["svg"].endswith("my.sheet.svg")

    def test_layout_centres_without_rescaling_after_hlr(self, monkeypatch):
        from types import SimpleNamespace
        class _BBEdge:
            def __init__(self, xmin, ymin, xmax, ymax):
                self.BoundBox = SimpleNamespace(
                    XMin=xmin, YMin=ymin, XMax=xmax, YMax=ymax)
        view = SimpleNamespace(
            Type="Front", X=0.0, Y=0.0,
            getVisibleEdges=lambda: [_BBEdge(-38, -65, 38, 65)],
            getHiddenEdges=lambda: [])
        group = SimpleNamespace(
            Views=[view], X=148.5, Y=105.0, Scale=0.5, Name="G")
        template = SimpleNamespace(
            Width="297.0 mm", Height="210.0 mm",
            Template="", EditableTexts={"scale": "1 : 1"})
        page = SimpleNamespace(Template=template, PageWidth="297.0 mm",
                               PageHeight="210.0 mm")
        doc = SimpleNamespace(recompute=lambda: None)
        area = (20.0, 66.0, 267.0, 134.0)
        dt._layout_projection_page(doc, page, group, area)
        assert group.Scale == 0.5  # never rescaled after HLR
        assert template.EditableTexts["scale"] == "1 : 2"
        target_cx = area[0] + area[2] / 2.0
        target_cy = area[1] + area[3] / 2.0
        assert abs(group.X - target_cx) < 1e-6
        assert abs(group.Y - target_cy) < 1e-6

    def test_plan_layout_picks_standard_scale_before_hlr(self, monkeypatch):
        # Front 83x155, Top 83x80, Right 80x155, iso 79x166; spacing 8.
        sizes = {
            "Front": (83.0, 155.0), "Top": (83.0, 80.0),
            "Right": (80.0, 155.0), "FrontTopRight": (79.0, 166.0),
        }
        monkeypatch.setattr(dl, "_projected_view_sizes",
                            lambda sources, views: sizes)
        template = SimpleNamespace(Width="297.0 mm", Height="210.0 mm",
                                   Template="")
        page = SimpleNamespace(Template=template, PageWidth="297.0 mm",
                               PageHeight="210.0 mm")
        scale, spacing, area, positions = dt._plan_projection_layout(
            page, [], ["Front", "Top", "Right", "FrontTopRight"],
            "First angle", 1.0)
        assert scale in (0.5, 0.2)
        assert spacing in (14.0, 12.0, 10.0, 8.0, 5.0, 3.0)
        assert area in [(20.0, 66.0, 267.0, 134.0),
                        (20.0, 10.0, 87.0, 190.0),
                        (10.0, 10.0, 277.0, 190.0)]
        assert "FrontTopRight" in positions



    def test_layout_places_isometric_beside_front_to_use_wide_area(self):
        sizes = {
            "Front": (83.0, 155.0), "Top": (83.0, 80.0),
            "Right": (80.0, 155.0), "FrontTopRight": (79.0, 166.0),
        }
        positions, bbox = dt._layout_view_centers(
            sizes, ["Front", "Top", "Right", "FrontTopRight"],
            "First angle", spacing=8.0)
        assert positions["Front"] == (0.0, 0.0)
        assert positions["Right"][0] < 0 and positions["Top"][1] < 0
        assert positions["FrontTopRight"][0] > 0
        assert positions["FrontTopRight"][1] > positions["Top"][1]
        assert (bbox[2] - bbox[0]) >= (bbox[3] - bbox[1]) * 0.9
        assert positions["Top"][0] == 0.0



    def test_spread_layout_uses_width_between_ortho_and_iso_blocks(self):
        sizes = {
            "Front": (41.5, 77.5), "Top": (41.5, 40.0),
            "Right": (40.0, 77.5), "FrontTopRight": (39.5, 83.0),
        }
        area = (20.0, 66.0, 267.0, 134.0)
        positions, bbox = dt._spread_layout(
            sizes, ["Front", "Top", "Right", "FrontTopRight"],
            "First angle", 14.0, area)
        assert positions["Front"] == (0.0, 0.0)
        assert positions["Right"][0] < 0
        assert positions["Top"][0] == 0 and positions["Top"][1] < 0
        assert positions["FrontTopRight"][0] > positions["Top"][0]
        # The spread layout spans much more of the available width than the
        # compact block (which is only ~136 mm wide here).
        assert (bbox[2] - bbox[0]) > 180.0



def _write_template_svg(path, width_mm, height_mm, frame, title_block):
    frame_x, frame_y, frame_w, frame_h = frame
    title_x, title_y, title_w, title_h = title_block
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width_mm}mm" height="{height_mm}mm">'
        f'<rect id="drawing_space_frame" x="{frame_x}" y="{frame_y}" '
        f'width="{frame_w}" height="{frame_h}"/>'
        f'<rect id="title_block_frame" x="{title_x}" y="{title_y}" '
        f'width="{title_w}" height="{title_h}"/>'
        '</svg>')


class TestTemplateAwareLayout:
    def test_initial_layout_escalates_template_for_larger_scale(
            self, tmp_path, monkeypatch):
        a4 = tmp_path / "A4_Portrait_ISO5457_minimal.svg"
        a3 = tmp_path / "A3_Landscape_ISO5457_minimal.svg"
        _write_template_svg(
            a4, 210, 297, (20, 10, 180, 277), (20, 251, 180, 36))
        _write_template_svg(
            a3, 420, 297, (20, 10, 390, 277), (230, 251, 180, 36))
        monkeypatch.setattr(
            dl, "_projected_view_sizes",
            lambda sources, views: {"Front": (400.0, 200.0)})
        template = SimpleNamespace(
            Template=str(a4), Width="210.0 mm", Height="297.0 mm")
        page = SimpleNamespace(
            Template=template, PageWidth="210.0 mm",
            PageHeight="297.0 mm")
        index, scale, spacing, area, positions = \
            dt._plan_projection_layout_with_templates(
                page, [], ["Front"], "First angle", 1.0,
                [str(a4), str(a3)], dimensions=False)
        assert index == 1
        assert scale == pytest.approx(0.5)
        assert "Front" in positions

    def test_export_auto_selects_larger_template_before_hlr(
            self, gui, doc, tmp_path, monkeypatch):
        a4 = tmp_path / "A4_Portrait_ISO5457_minimal.svg"
        a3 = tmp_path / "A3_Landscape_ISO5457_minimal.svg"
        _write_template_svg(
            a4, 210, 297, (20, 10, 180, 277), (20, 251, 180, 36))
        _write_template_svg(
            a3, 420, 297, (20, 10, 390, 277), (230, 251, 180, 36))
        monkeypatch.setattr(dx, "resolve_template_path", lambda t: str(a4))
        monkeypatch.setattr(
            dl, "_projected_view_sizes",
            lambda sources, views: {"Front": (400.0, 200.0)})
        result = dt._handle_export_drawing(
            "svg", str(tmp_path / "auto.svg"), objects=["Box"],
            views=["Front"], density_policy="auto", page_name="AutoSheet")
        assert result.success, result.error
        assert result.data["template"] == str(a3)
        assert result.data["scale"] == pytest.approx(0.5)
        template = next(o for o in doc.Objects
                        if o.TypeId == "TechDraw::DrawSVGTemplate")
        assert template.Template == str(a3)

    def test_template_escalation_replans_scale_and_layout(
            self, gui, doc, tmp_path, monkeypatch):
        calls = {"apply": 0}
        manifest_bad = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [{"kind": "overlap", "key": "k"}],
        }
        manifest_good = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [],
        }
        report_bad = {"ok": True, "errors": [], "warnings": [
            {"kind": "overlap", "dims": ["D1", "D2"]}]}
        report_good = {"ok": True, "errors": [], "warnings": []}

        def apply_dims(*args, **kwargs):
            calls["apply"] += 1
            return ((manifest_bad, []) if calls["apply"] == 1
                    else (manifest_good, []))

        def fake_plan(page, *args, **kwargs):
            path = kwargs.get("template_path") or getattr(
                getattr(page, "Template", None), "Template", "")
            new_scale = 0.5 if "A3" in str(path) else 1.0
            return (new_scale, 12.0, (10.0, 10.0, 100.0, 100.0),
                    {"Front": (0.0, 0.0), "Top": (0.0, -25.0),
                     "Right": (-25.0, 0.0)})

        monkeypatch.setattr(da, "apply_dimensions", apply_dims)
        monkeypatch.setattr(
            dc, "check_page_dimensions",
            lambda *a, **k: report_bad if calls["apply"] == 1 else report_good)
        monkeypatch.setattr(
            dx._density, "template_escalation",
            lambda path, allow_enlarge=True, limit=2:
                [path, "/fake/A3_sheet.svg"])
        monkeypatch.setattr(dx._layout, "_plan_projection_layout", fake_plan)
        result = dt._handle_export_drawing(
            "svg", str(tmp_path / "replan.svg"), objects=["Box"],
            density_policy="auto", page_name="ReplanSheet")
        assert result.success, result.error
        group = next(o for o in doc.Objects
                     if o.TypeId == "TechDraw::DrawProjGroup")
        assert group.Scale == pytest.approx(0.5)
        assert result.data["density"]["attempts"][1]["layout_scale"] == \
            pytest.approx(0.5)
        assert result.data["template"] == "/fake/A3_sheet.svg"


class TestDimensionDrawingAnnotationOnly:
    def _page(self, doc, monkeypatch, manifest, report):
        from freecad_ai.tools.drawing import tools as dtools
        page = doc.addObject("TechDraw::DrawPage", "Existing")
        page.Label = "Existing"
        page.Template = SimpleNamespace(
            Template="/fake/page.svg", EditableTexts={"scale": "1 : 5"})
        group = doc.addObject("TechDraw::DrawProjGroup", "ProjGroup")
        group.Views = []
        group.Scale = 0.2
        page.FCAIGroupName = group.Name
        page.Views = [group]
        monkeypatch.setattr(
            dtools, "_with_undo", lambda label, fn: fn(doc))
        monkeypatch.setattr(
            dtools._annotate, "apply_dimensions",
            lambda *a, **k: (manifest, []))
        monkeypatch.setattr(
            dtools._check, "check_page_dimensions",
            lambda *a, **k: report)
        return dtools, page, group

    def test_dimension_drawing_never_switches_template_or_scale(
            self, doc, monkeypatch):
        manifest = {
            "counts": {"created": 1, "adopted": 0, "unresolved": 0},
            "placement_warnings": [],
        }
        report = {"ok": True, "errors": [], "warnings": [],
                  "summary": "ok"}
        dtools, page, group = self._page(
            doc, monkeypatch, manifest, report)
        result = dtools._handle_dimension_drawing("Existing")
        assert result.success, result.error
        assert page.Template.Template == "/fake/page.svg"
        assert group.Scale == 0.2
        assert result.data["hard_overlaps"] == 0

    def test_dimension_drawing_overlap_error_points_to_regenerate(
            self, doc, monkeypatch):
        manifest = {
            "counts": {"created": 1, "adopted": 0, "unresolved": 0},
            "placement_warnings": [],
        }
        report = {"ok": True, "errors": [],
                  "warnings": [{"kind": "overlap", "dims": ["D1", "D2"]}],
                  "summary": "overlap"}
        dtools, page, group = self._page(
            doc, monkeypatch, manifest, report)
        result = dtools._handle_dimension_drawing(
            "Existing", allow_overlap=False)
        assert result.success is False
        assert "regenerate" in result.error
        assert page.Template.Template == "/fake/page.svg"
        assert group.Scale == 0.2


class TestTitleBlockPlaceholders:
    def _template(self):
        from types import SimpleNamespace
        return SimpleNamespace(EditableTexts={
            "title": "ISO 5457 template",
            "drawing_number": "DN",
            "revision_index": "AAA",
            "approval_person": "B. Hecate",
            "creator": "A. Nemesis",
            "part_material": "Stainless steel Mat.No. 1.4301",
            "document_type": "Component Drawing",
            "scale": "1 : 1",
            "sheet_number": "X / Y",
        })

    def test_sample_material_and_names_are_cleared(self):
        tmpl = self._template()
        dt._apply_title_block(tmpl, {"title": "Water Cup Assembly"})
        changed = dt._clear_template_placeholders(
            tmpl, {"title": "Water Cup Assembly"}, "Water Cup Assembly")
        assert changed is True
        assert tmpl.EditableTexts["part_material"] == ""
        assert tmpl.EditableTexts["approval_person"] == ""
        assert tmpl.EditableTexts["creator"] == ""
        assert tmpl.EditableTexts["drawing_number"] == ""
        assert tmpl.EditableTexts["title"] == "Water Cup Assembly"
        assert tmpl.EditableTexts["document_type"] == "Component Drawing"

    def test_sheet_number_placeholder_defaults_to_one_of_one(self):
        tmpl = self._template()
        dt._apply_title_block(tmpl, {})
        dt._clear_template_placeholders(tmpl, {}, "Cup")
        assert tmpl.EditableTexts["sheet_number"] == "1 / 1"

    def test_supplied_sheet_number_is_kept(self):
        tmpl = self._template()
        dt._apply_title_block(tmpl, {"sheet_number": "2 / 2"})
        dt._clear_template_placeholders(
            tmpl, {"sheet_number": "2 / 2"}, "Cup")
        assert tmpl.EditableTexts["sheet_number"] == "2 / 2"

    def test_supplied_material_is_kept(self):
        tmpl = self._template()
        dt._apply_title_block(
            tmpl, {"part_material": "Wood cup body, plastic lid"})
        dt._clear_template_placeholders(
            tmpl, {"part_material": "Wood cup body, plastic lid"}, "Cup")
        assert tmpl.EditableTexts["part_material"] == "Wood cup body, plastic lid"
        assert tmpl.EditableTexts["title"] == "Cup"

    def test_export_clears_placeholder_material_when_not_given(
            self, gui, doc, tmp_path):
        result = dt._handle_export_drawing(
            "pdf", str(tmp_path / "sheet.pdf"), objects=["Box"],
            title_block={"title": "Box"}, page_name="BoxSheet")
        assert result.success, result.error
        template = next(o for o in doc.Objects
                        if o.TypeId == "TechDraw::DrawSVGTemplate")
        assert template.EditableTexts["title"] == "Box"
        assert template.EditableTexts.get("part_material", "") == ""



class _Vec:
    def __init__(self, x, y, z=0.0):
        self.x = x
        self.y = y
        self.z = z


class _FakeEdge:
    def __init__(self, curve_type, center=None):
        self.Curve = SimpleNamespace(
            TypeId=curve_type, Center=center or _Vec(0, 0), Radius=5.0)
        self.Vertexes = []


class _FakeView:
    def __init__(self, name, view_type, verts, edges=()):
        self.Name = name
        self.Type = view_type
        self.X = 0.0
        self.Y = 0.0
        self._verts = verts
        self._edges = list(edges)

    def getVisibleVertexes(self):
        return self._verts

    def getVisibleEdges(self):
        return self._edges


class _FakePage:
    def __init__(self):
        self.Views = []

    def addView(self, view):
        self.Views.append(view)

    def removeView(self, view):
        if view in self.Views:
            self.Views.remove(view)


class _FakeDoc:
    def __init__(self):
        self.objects = {}

    def addObject(self, type_id, name):
        obj = SimpleNamespace(Name=name, TypeId=type_id, Label=name)
        self.objects[name] = obj
        return obj

    def removeObject(self, name):
        self.objects.pop(name, None)


class TestAutoDimensions:
    def _group(self):
        front = _FakeView(
            "Front", "Front",
            [_Vec(-70.5, 9), _Vec(70.5, 9), _Vec(-70.5, -9), _Vec(70.5, -9)])
        top = _FakeView(
            "Top", "Top",
            [_Vec(-70.5, 14), _Vec(70.5, 14), _Vec(-70.5, -14),
             _Vec(70.5, -14)],
            edges=[_FakeEdge("Part::GeomCircle", _Vec(-44.5, 0))])
        right = _FakeView(
            "Right", "Right",
            [_Vec(-14, 9), _Vec(14, 9), _Vec(-14, -9), _Vec(14, -9)])
        return SimpleNamespace(Views=[front, top, right])

    def test_adds_one_dimension_per_model_axis_and_diameters(self):
        doc = _FakeDoc()
        page = _FakePage()
        group = self._group()
        added = dt._apply_auto_dimensions(doc, page, group, True, 14.0)
        names = [d.Name for d in added]
        assert names == [
            "FCAIDim_Front_Width", "FCAIDim_Front_Height",
            "FCAIDim_Top_Height", "FCAIDim_Top_Dia0",
        ]
        by_name = {d.Name: d for d in added}
        assert by_name["FCAIDim_Front_Width"].Type == "DistanceX"
        assert by_name["FCAIDim_Front_Height"].Type == "DistanceY"
        assert by_name["FCAIDim_Top_Height"].Type == "DistanceY"
        dia = by_name["FCAIDim_Top_Dia0"]
        assert dia.Type == "Diameter"
        assert dia.References2D[0][1] == ["Edge0"]
        # Isometric views are ignored.
        iso = _FakeView("Iso", "FrontTopRight",
                        [_Vec(-10, 10), _Vec(10, -10)])
        group.Views.append(iso)
        added2 = dt._apply_auto_dimensions(doc, page, group, True, 14.0)
        assert len(added2) == 4

    def test_disabled_removes_previously_added_dimensions(self):
        doc = _FakeDoc()
        page = _FakePage()
        group = self._group()
        dt._apply_auto_dimensions(doc, page, group, True, 14.0)
        assert any(v.Name.startswith("FCAIDim") for v in page.Views)
        added = dt._apply_auto_dimensions(doc, page, group, False, 14.0)
        assert added == []
        assert not any(v.Name.startswith("FCAIDim") for v in page.Views)

    def test_reapplying_does_not_duplicate_dimensions(self):
        doc = _FakeDoc()
        page = _FakePage()
        group = self._group()
        dt._apply_auto_dimensions(doc, page, group, True, 14.0)
        dt._apply_auto_dimensions(doc, page, group, True, 14.0)
        names = [v.Name for v in page.Views if v.Name.startswith("FCAIDim")]
        assert len(names) == 4



class TestExportPathResolution:
    def test_relative_filename_uses_configured_export_dir(
            self, gui, doc, tmp_path, tmp_config_dir, monkeypatch):
        from freecad_ai.config import AppConfig
        import freecad_ai.config as config_mod
        out = tmp_path / "exports"
        monkeypatch.setattr(config_mod, "_config",
                            AppConfig(export_dir=str(out)))
        target = "nested/sheet.svg"
        result = dt._handle_export_drawing(
            "svg", target, objects=["Box"])
        assert result.success, result.error
        expected = str(out / "nested" / "sheet.svg")
        assert result.data["filename"] == expected
        assert (out / "nested" / "sheet.svg").is_file()

    def test_absolute_filename_stays_absolute(
            self, gui, doc, tmp_path, tmp_config_dir, monkeypatch):
        from freecad_ai.config import AppConfig
        import freecad_ai.config as config_mod
        monkeypatch.setattr(config_mod, "_config",
                            AppConfig(export_dir=str(tmp_path / "exports")))
        target = tmp_path / "explicit.svg"
        result = dt._handle_export_drawing(
            "svg", str(target), objects=["Box"])
        assert result.success, result.error
        assert result.data["filename"] == str(target)
        assert target.is_file()


class _QtyZero:
    Value = 0.0

    def __str__(self):
        return "0.0 mm"


class TestProjectionWait:
    def test_reports_progress_until_ready(self, monkeypatch):
        reported = []
        import freecad_ai.tools.progress as progress
        monkeypatch.setattr(progress, "report_progress",
                            lambda msg: reported.append(msg))

        class _Ready:
            Name = "ProjItem"
            Label = "Front"
            Type = "Front"
            X = _QtyZero()
            Y = _QtyZero()

            def getVisibleEdges(self):
                return ["edge"]

        group = SimpleNamespace(Views=[_Ready()])
        dt._wait_for_projections(group, timeout=1.0)
        assert any("Computing TechDraw projections" in m for m in reported)
        assert any("views ready" in m for m in reported)
        assert any("writing sheet" in m for m in reported)

    def test_times_out_with_actionable_error(self):
        class _NeverReady:
            Name = "ProjItem"
            Label = "Top"
            Type = "Top"
            X = _QtyZero()
            Y = _QtyZero()

            def getVisibleEdges(self):
                return []

            def getVisibleVertexes(self):
                return []

            def getHiddenEdges(self):
                return []

            def getHiddenVertexes(self):
                return []

        group = SimpleNamespace(Views=[_NeverReady()])
        with pytest.raises(RuntimeError, match="did not finish"):
            dt._wait_for_projections(group, timeout=0.05)

class TestOverlapBlocking:
    def test_hard_overlap_blocks_only_when_allow_overlap_false(
            self, gui, doc, tmp_path, monkeypatch):
        manifest = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [
                {"kind": "leader_crosses_text", "view": "Front",
                 "key": "abc"},
            ],
        }
        report = {
            "ok": True, "errors": [], "warnings": [
                {"kind": "leader_crosses_text", "dims": ["D1", "D2"]},
            ],
            "summary": "1 overlap warning",
        }
        monkeypatch.setattr(da, "apply_dimensions",
                            lambda *a, **k: (manifest, []))
        monkeypatch.setattr(dc, "check_page_dimensions",
                            lambda *a, **k: report)
        blocked = dt._handle_export_drawing(
            "svg", str(tmp_path / "blocked.svg"), objects=["Box"],
            allow_overlap=False, density_policy="fixed")
        assert blocked.success is False
        assert "overlap" in blocked.error
        assert "allow_overlap=true" in blocked.error
        allowed = dt._handle_export_drawing(
            "svg", str(tmp_path / "allowed.svg"), objects=["Box"],
            allow_overlap=True, density_policy="fixed")
        assert allowed.success, allowed.error

class TestDensityEscalation:
    def test_auto_escalates_template_on_hard_overlap(
            self, gui, doc, tmp_path, monkeypatch):
        calls = {"apply": 0}
        manifest_bad = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [{"kind": "overlap", "key": "k"}],
        }
        manifest_good = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [],
        }
        report_bad = {"ok": True, "errors": [], "warnings": [
            {"kind": "overlap", "dims": ["D1", "D2"]}]}
        report_good = {"ok": True, "errors": [], "warnings": []}

        def apply_dims(*args, **kwargs):
            calls["apply"] += 1
            return ((manifest_bad, []) if calls["apply"] == 1
                    else (manifest_good, []))

        monkeypatch.setattr(da, "apply_dimensions", apply_dims)
        monkeypatch.setattr(
            dc, "check_page_dimensions",
            lambda *a, **k: report_bad if calls["apply"] == 1 else report_good)
        monkeypatch.setattr(
            dx._density, "template_escalation",
            lambda path, allow_enlarge=True, limit=2:
                [path, "/fake/A3_sheet.svg"])
        result = dt._handle_export_drawing(
            "svg", str(tmp_path / "escalated.svg"), objects=["Box"],
            density_policy="auto", page_name="DensitySheet")
        assert result.success, result.error
        assert calls["apply"] == 2
        assert result.data["density"]["attempts"][0]["hard_overlaps"] == 1
        assert result.data["density"]["attempts"][1]["hard_overlaps"] == 0
        assert result.data["template"] == "/fake/A3_sheet.svg"
        template = next(o for o in doc.Objects
                        if o.TypeId == "TechDraw::DrawSVGTemplate")
        assert template.Template == "/fake/A3_sheet.svg"

    def test_fixed_policy_does_not_escalate(
            self, gui, doc, tmp_path, monkeypatch):
        manifest = {
            "counts": {"created": 1, "adopted": 0},
            "placement_warnings": [{"kind": "overlap", "key": "k"}],
        }
        report = {"ok": True, "errors": [], "warnings": [
            {"kind": "overlap", "dims": ["D1", "D2"]}]}
        monkeypatch.setattr(da, "apply_dimensions",
                            lambda *a, **k: (manifest, []))
        monkeypatch.setattr(dc, "check_page_dimensions",
                            lambda *a, **k: report)
        result = dt._handle_export_drawing(
            "svg", str(tmp_path / "fixed.svg"), objects=["Box"],
            density_policy="fixed", page_name="FixedSheet")
        assert result.success, result.error
        assert len(result.data["density"]["attempts"]) == 1
        assert result.data["density"]["hard_overlaps"] == 1
