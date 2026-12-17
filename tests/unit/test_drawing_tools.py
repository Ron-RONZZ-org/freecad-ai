"""Tests for the native TechDraw drawing export tool."""

import sys
from types import ModuleType, SimpleNamespace

import pytest

from freecad_ai.tools import drawing_tools as dt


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
        assert required == ["format", "filename", "objects"]
        for name in ("template", "views", "scale",
                     "projection", "title_block", "page_name"):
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
    monkeypatch.setattr(dt, "_import_techdraw_gui", lambda: fake)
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

        def recompute(self):
            pass

    document = _Doc()
    monkeypatch.setattr(dt, "_with_undo",
                        lambda label, fn: fn(document))
    monkeypatch.setattr(dt, "_show_and_update_page", lambda page: None)
    monkeypatch.setattr(dt, "resolve_template_path",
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
        monkeypatch.setattr(dt, "_get_object",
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
