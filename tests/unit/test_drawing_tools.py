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
        assert required == ["format", "filename"]
        for name in ("objects", "template", "views", "scale",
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


class TestDefaultSources:
    def test_skips_techdraw_hidden_and_shapeless(self):
        visible = SimpleNamespace(
            TypeId="PartDesign::Body", Shape=object(),
            ViewObject=SimpleNamespace(Visibility=True))
        hidden = SimpleNamespace(
            TypeId="Part::Box", Shape=object(),
            ViewObject=SimpleNamespace(Visibility=False))
        techdraw = SimpleNamespace(
            TypeId="TechDraw::DrawPage", Shape=object(),
            ViewObject=SimpleNamespace(Visibility=True))
        shapeless = SimpleNamespace(TypeId="App::DocumentObjectGroup")

        class _Doc:
            Objects = [visible, hidden, techdraw, shapeless]

        assert dt._default_sources(_Doc()) == [visible]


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


class TestHandler:
    @pytest.fixture
    def gui(self, monkeypatch):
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
    def doc(self, monkeypatch):
        created = []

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
                if name not in ("Front", "Top", "Right", "Iso"):
                    raise ValueError(f"bad view {name}")
                return name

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

            def recompute(self):
                pass

        document = _Doc()
        monkeypatch.setattr(dt, "_with_undo",
                            lambda label, fn: fn(document))
        monkeypatch.setattr(dt, "_show_and_update_page", lambda page: None)
        monkeypatch.setattr(dt, "resolve_template_path",
                            lambda template: "/fake/template.svg")
        return document

    def test_exports_svg_with_native_objects(self, gui, doc, tmp_path):
        target = tmp_path / "sheet.svg"
        result = dt._handle_export_drawing(
            "svg", str(target),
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
        result = dt._handle_export_drawing("PDF", str(target))
        assert result.success, result.error
        assert gui[0][0] == "pdf"
        assert target.read_bytes().startswith(b"%PDF")

    def test_rejects_bad_format_before_touching_doc(self, gui, doc):
        result = dt._handle_export_drawing("dxf", "x.dxf")
        assert result.success is False
        assert "Use: svg, pdf" in result.error

    def test_rejects_missing_filename(self, gui, doc):
        result = dt._handle_export_drawing("svg", "")
        assert result.success is False
        assert "filename" in result.error

    def test_rejects_bad_scale(self, gui, doc):
        for bad in (0, -1, "abc"):
            result = dt._handle_export_drawing("svg", "x.svg", scale=bad)
            assert result.success is False
            assert "scale" in result.error

    def test_unknown_object_is_reported(self, gui, doc, monkeypatch):
        monkeypatch.setattr(dt, "_get_object",
                            lambda d, name: None if name == "Nope" else d.box)
        result = dt._handle_export_drawing(
            "svg", "x.svg", objects=["Box", "Nope"])
        assert result.success is False
        assert "Nope" in result.error

    def test_empty_document_is_reported(self, gui, doc):
        doc.Objects = []
        result = dt._handle_export_drawing("svg", "x.svg")
        assert result.success is False
        assert "No visible shape objects" in result.error

    def test_unknown_projection_raises(self, gui, doc):
        with pytest.raises(ValueError, match="Unknown projection view"):
            dt._handle_export_drawing("svg", "x.svg", views=["Bogus"])
