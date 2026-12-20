"""Real GUI test for geometry-derived full dimensioning on a holed plate.

Runs inside a xvfb GUI FreeCAD process: builds a plate with a through hole,
exports it with the default full dimensions mode, and verifies the manifest,
dimension check and preview image.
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


def test_full_dimensioning_with_hole(tmp_path, gui_runner):
    result_file = tmp_path / "result.json"
    svg_path = tmp_path / "sheet.svg"
    script = tmp_path / "run_dim.py"
    script.write_text(textwrap.dedent(f"""\
        import json, os, sys, traceback
        for _name in list(sys.modules):
            if _name == "freecad_ai" or _name.startswith("freecad_ai."):
                del sys.modules[_name]
        sys.path.insert(0, {PROJECT_ROOT!r})
        result = {{"ok": False, "error": ""}}
        try:
            import FreeCAD as App
            import FreeCADGui  # noqa: F401
            import TechDraw  # noqa: F401
            doc = App.newDocument("DimensioningGuiTest")
            box = doc.addObject("Part::Box", "Box")
            box.Length = 20
            box.Width = 10
            box.Height = 5
            cyl = doc.addObject("Part::Cylinder", "Hole")
            cyl.Radius = 2.5
            cyl.Height = 10
            cyl.Placement.Base = App.Vector(10, 5, -2)
            cut = doc.addObject("Part::Cut", "Plate")
            cut.Base = box
            cut.Tool = cyl
            doc.recompute()
            from freecad_ai.tools import drawing_tools as dt
            res = dt._handle_export_drawing(
                "svg", {str(svg_path)!r}, objects=["Plate"],
                views=["Front", "Top", "Right"],
                title_block={{"title": "Plate"}}, page_name="PlateSheet")
            result["success"] = res.success
            result["error_msg"] = res.error
            result["output"] = res.output
            if res.success:
                data = res.data
                manifest = data.get("dimensions") or {{}}
                check = data.get("dimension_check") or {{}}
                result["counts"] = manifest.get("counts")
                result["created_types"] = [
                    entry.get("type") for entry in manifest.get("created", [])]
                result["check_ok"] = check.get("ok")
                result["check_summary"] = check.get("summary")
                result["missing"] = len(check.get("missing", []))
                result["mismatches"] = len(check.get("mismatches", []))
                result["images"] = len(getattr(res, "images", []) or [])
                result["svg_size"] = os.path.getsize({str(svg_path)!r})
                ok = (
                    res.success
                    and manifest.get("counts", {{}}).get("created", 0) >= 5
                    and manifest.get("counts", {{}}).get("unresolved", 0) == 0
                    and "Diameter" in result["created_types"]
                    and check.get("ok") is True
                    and result["missing"] == 0
                    and result["mismatches"] == 0
                    and result["svg_size"] > 0
                )
                result["ok"] = bool(ok)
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
        capture_output=True, timeout=180,
        env={k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"},
    )
    if not result_file.exists():
        raise RuntimeError(
            "FreeCAD GUI did not produce results "
            f"(rc={proc.returncode}): "
            f"{proc.stderr.decode(errors='replace')[-1500:]}"
        )
    result = json.loads(result_file.read_text())
    assert result.get("ok"), result
    assert result["success"], result.get("error_msg")
    assert result["check_ok"] is True
    assert result["missing"] == 0 and result["mismatches"] == 0
    assert result["counts"]["unresolved"] == 0
