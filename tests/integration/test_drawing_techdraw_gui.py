"""Real TechDraw GUI export under xvfb (not a mocked TechDrawGui).

The unit tests for drawing_tools stub every FreeCAD object; only a real
GUI-enabled FreeCAD process proves that DrawPage / DrawSVGTemplate /
DrawProjGroup and TechDrawGui.exportPageAsSvg/Pdf work together.
"""

import glob
import json
import os
import shutil
import subprocess
import textwrap

import pytest

pytestmark = pytest.mark.integration

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _freecad_gui_appimage():
    for candidate in sorted(
            glob.glob(os.path.expanduser("~/bin/FreeCAD*.AppImage")),
            reverse=True):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


@pytest.fixture(scope="module")
def gui_runner():
    if not shutil.which("xvfb-run"):
        pytest.skip("xvfb-run not available for GUI TechDraw test")
    appimage = _freecad_gui_appimage()
    if not appimage:
        pytest.skip("No FreeCAD AppImage available for GUI TechDraw test")
    return appimage


def test_export_drawing_creates_real_svg_and_pdf(tmp_path, gui_runner):
    result_file = tmp_path / "result.json"
    svg_path = tmp_path / "sheet.svg"
    pdf_path = tmp_path / "sheet.pdf"
    dim_path = tmp_path / "dim.pdf"
    script = tmp_path / "run_drawing.py"
    script.write_text(textwrap.dedent(f"""\
        import json, os, sys, traceback
        for _name in list(sys.modules):
            if _name == "freecad_ai" or _name.startswith("freecad_ai."):
                del sys.modules[_name]
        sys.path.insert(0, {PROJECT_ROOT!r})
        result = {{"ok": False, "error": ""}}
        try:
            import FreeCAD as App
            import FreeCADGui  # noqa: F401  # must be a GUI process
            import TechDraw      # noqa: F401
            doc = App.newDocument("TechDrawGuiTest")
            box = doc.addObject("Part::Box", "Box")
            box.Length = box.Width = box.Height = 10
            doc.recompute()
            from freecad_ai.tools import drawing_tools as dt
            svg = dt._handle_export_drawing(
                "svg", {str(svg_path)!r}, objects=["Box"],
                views=["Front", "Top", "Right"], dimensions="none",
                title_block={{"title": "TechnDraw Test"}},
                page_name="TestSheet")
            pdf = dt._handle_export_drawing(
                "pdf", {str(pdf_path)!r}, objects=["Box"],
                views=["Front", "Top"], dimensions="none",
                page_name="TestPdf")
            dim = dt._handle_export_drawing(
                "pdf", {str(dim_path)!r}, objects=["Box"],
                views=["Front", "Top", "Right"],
                title_block={{"title": "Dimensioned Box"}},
                page_name="DimSheet")
            dim_names = []
            dim_sheet_number = ""
            dim_check_ok = None
            dim_manifest = None
            if dim.success and dim.data:
                dim_page = doc.getObject(dim.data["page"])
                dim_names = [v.Name for v in dim_page.Views
                             if str(v.Name).startswith("FCAIDim")]
                dim_sheet_number = dim_page.Template.EditableTexts.get(
                    "sheet_number", "")
                dim_check_ok = (dim.data.get("dimension_check") or {{}}).get("ok")
                dim_manifest = (dim.data.get("dimensions") or {{}}).get("counts")
            result.update({{
                "svg_success": svg.success, "svg_error": svg.error,
                "svg_output": svg.output, "svg_data": svg.data,
                "pdf_success": pdf.success, "pdf_error": pdf.error,
                "pdf_output": pdf.output,
                "dim_success": dim.success, "dim_error": dim.error,
                "dim_names": dim_names,
                "dim_sheet_number": dim_sheet_number,
                "dim_check_ok": dim_check_ok,
                "dim_manifest": dim_manifest,
            }})
            ok = bool(svg.success and pdf.success and dim.success)
            if ok:
                with open({str(svg_path)!r}, encoding="utf-8") as f:
                    svg_text = f.read()
                with open({str(pdf_path)!r}, "rb") as f:
                    pdf_bytes = f.read()
                result["svg_size"] = os.path.getsize({str(svg_path)!r})
                result["pdf_size"] = os.path.getsize({str(pdf_path)!r})
                result["svg_has_root"] = "<svg" in svg_text
                result["pdf_has_header"] = pdf_bytes.startswith(b"%PDF")
                # The projections must actually be laid out and visible:
                # a blank sheet or a single misplaced view used to pass the
                # old size-only check.
                group = doc.getObject(svg.data["proj_group"])
                views = []
                for v in group.Views:
                    x = v.X.Value if hasattr(v.X, "Value") else float(str(v.X).split()[0])
                    y = v.Y.Value if hasattr(v.Y, "Value") else float(str(v.Y).split()[0])
                    visible = 0
                    for method_name in ("getVisibleEdges", "getVisibleVertexes"):
                        method = getattr(v, method_name, None)
                        if method is not None:
                            try:
                                visible += len(method())
                            except Exception:
                                pass
                    views.append({{"type": str(v.Type), "x": x, "y": y,
                                   "geometry": visible}})
                result["views"] = views
                result["svg_drawing_paths"] = svg_text.count("<path")
                ok = (result["svg_size"] > 0 and result["pdf_size"] > 0
                      and result["svg_has_root"] and result["pdf_has_header"]
                      and len(views) == 3
                      and all(v["geometry"] > 0 for v in views)
                      and result["svg_drawing_paths"] > 23
                      and len(dim_names) == 3
                      and dim_sheet_number == "1 / 1"
                      and os.path.getsize({str(dim_path)!r}) > 0)
            result["ok"] = ok
        except Exception:
            result["error"] = traceback.format_exc()
        finally:
            with open({str(result_file)!r}, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, default=str)
            sys.stderr.flush()
            os._exit(0)
    """))
    proc = subprocess.run(
        ["xvfb-run", "-a", gui_runner, str(script)],
        capture_output=True, timeout=120,
        env={k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"},
    )
    if not result_file.exists():
        raise RuntimeError(
            "FreeCAD GUI did not produce results "
            f"(rc={proc.returncode}): {proc.stderr.decode(errors='replace')[-1500:]}"
        )
    result = json.loads(result_file.read_text())
    assert result.get("ok"), result
    assert result["svg_success"] and result["pdf_success"]
    assert result["dim_success"], result.get("dim_error")
    assert result["svg_has_root"] and result["pdf_has_header"]
    views = {v["type"]: v for v in result["views"]}
    assert set(views) == {"Front", "Top", "Right"}
    assert abs(views["Front"]["x"]) < 1e-6 and abs(views["Front"]["y"]) < 1e-6
    assert views["Top"]["y"] < 0          # first-angle: top below front
    assert views["Right"]["x"] < 0        # first-angle: right left of front
    assert result["svg_drawing_paths"] > 23
    assert result["dim_names"] == [
        "FCAIDim_Front_Width", "FCAIDim_Front_Height",
        "FCAIDim_Top_Height",
    ]
    assert result["dim_sheet_number"] == "1 / 1"
    assert result["dim_check_ok"] is True
    assert result["dim_manifest"]["created"] == 3
    assert result["dim_manifest"]["unresolved"] == 0


def test_capture_viewport_works_on_techdraw_sheet(tmp_path, gui_runner):
    """The TechDraw MDI page has no saveImage; capture must grab the sheet."""
    result_file = tmp_path / "capture_result.json"
    png_path = tmp_path / "sheet.png"
    svg_path = tmp_path / "sheet.svg"
    script = tmp_path / "run_capture.py"
    script.write_text(textwrap.dedent(f"""\
        import json, os, sys, time, traceback
        for _name in list(sys.modules):
            if _name == "freecad_ai" or _name.startswith("freecad_ai."):
                del sys.modules[_name]
        sys.path.insert(0, {PROJECT_ROOT!r})
        result = {{"ok": False, "error": ""}}
        try:
            import FreeCAD as App
            import FreeCADGui as Gui
            import TechDraw  # noqa: F401
            doc = App.newDocument("CaptureSheetTest")
            box = doc.addObject("Part::Box", "Box")
            box.Length = box.Width = box.Height = 10
            doc.recompute()
            from freecad_ai.tools import drawing_tools as dt
            svg = dt._handle_export_drawing(
                "svg", {str(svg_path)!r}, objects=["Box"],
                views=["Front", "Top"], page_name="CaptureSheet")
            if not svg.success:
                raise RuntimeError(svg.error)
            for _ in range(5):
                Gui.updateGui()
                time.sleep(0.02)
            active = Gui.ActiveDocument.ActiveView
            from freecad_ai.utils.viewport import capture_viewport_image
            image = capture_viewport_image(400, 300)
            result.update({{
                "active_type": type(active).__name__,
                "has_save_image": hasattr(active, "saveImage"),
                "image_bytes": len(image) if image else 0,
                "png_header": bool(
                    image and image[:8] == b"\\x89PNG\\r\\n\\x1a\\n"),
            }})
            if image:
                with open({str(png_path)!r}, "wb") as f:
                    f.write(image)
            result["ok"] = (
                not result["has_save_image"]
                and result["image_bytes"] > 0
                and result["png_header"])
        except Exception:
            result["error"] = traceback.format_exc()
        finally:
            with open({str(result_file)!r}, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, default=str)
            sys.stderr.flush()
            os._exit(0)
    """))
    proc = subprocess.run(
        ["xvfb-run", "-a", gui_runner, str(script)],
        capture_output=True, timeout=120,
        env={k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"},
    )
    if not result_file.exists():
        raise RuntimeError(
            "FreeCAD GUI did not produce results "
            f"(rc={proc.returncode}): {proc.stderr.decode(errors='replace')[-1500:]}"
        )
    result = json.loads(result_file.read_text())
    assert result.get("ok"), result
    assert result["has_save_image"] is False
    assert result["image_bytes"] > 0
    assert png_path.stat().st_size == result["image_bytes"]
