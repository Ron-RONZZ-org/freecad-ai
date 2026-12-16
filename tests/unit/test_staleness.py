"""Runtime consistency warnings: stale code and missing skill tools."""

import os
import time
from types import SimpleNamespace

from freecad_ai.core.staleness import (
    missing_required_tool_warnings,
    runtime_consistency_warnings,
    stale_code_warning,
)


class TestStaleCodeWarning:
    def test_newer_source_file_warns(self, tmp_path):
        src = tmp_path / "freecad_ai" / "drawing_tools.py"
        src.parent.mkdir()
        src.write_text("pass\n")
        mtime = time.time()
        os.utime(src, (mtime, mtime))
        warning = stale_code_warning(loaded_at=mtime - 100, root=str(tmp_path))
        assert warning is not None
        assert "drawing_tools.py" in warning
        assert "Restart FreeCAD" in warning

    def test_unchanged_tree_does_not_warn(self, tmp_path):
        src = tmp_path / "freecad_ai" / "drawing_tools.py"
        src.parent.mkdir()
        src.write_text("pass\n")
        mtime = time.time()
        os.utime(src, (mtime, mtime))
        assert stale_code_warning(loaded_at=mtime + 100, root=str(tmp_path)) is None


class TestMissingRequiredTools:
    def _registry(self, names):
        return SimpleNamespace(
            list_tools=lambda: [SimpleNamespace(name=n) for n in names])

    def _skill(self, name, required):
        return SimpleNamespace(
            name=name, frontmatter={"requires-tools": list(required)})

    def test_reports_only_missing_tools(self):
        warnings = missing_required_tool_warnings(
            self._registry(["export_drawing"]),
            skills=[self._skill("technical-drawing",
                                ["export_drawing", "new_tool"])],
        )
        assert len(warnings) == 1
        assert "technical-drawing" in warnings[0]
        assert "new_tool" in warnings[0]
        assert "export_drawing" not in warnings[0]

    def test_no_warning_when_all_present(self):
        warnings = missing_required_tool_warnings(
            self._registry(["export_drawing"]),
            skills=[self._skill("technical-drawing", ["export_drawing"])],
        )
        assert warnings == []

    def test_scalar_frontmatter_is_understood(self):
        skill = SimpleNamespace(
            name="s", frontmatter={"requires_tools": "a, b"})
        warnings = missing_required_tool_warnings(
            self._registry(["a"]), skills=[skill])
        assert len(warnings) == 1 and "b" in warnings[0]


def test_technical_drawing_skill_declares_export_drawing():
    from freecad_ai.extensions.skills import SkillsRegistry
    from freecad_ai.tools.setup import create_default_registry

    skill = SkillsRegistry().get_skill("technical-drawing")
    assert skill is not None
    assert "export_drawing" in (skill.frontmatter.get("requires-tools") or [])
    assert create_default_registry(include_mcp=False).get("export_drawing") is not None


def test_runtime_consistency_combines_warnings(tmp_path):
    src = tmp_path / "a.py"
    src.write_text("pass\n")
    mtime = time.time()
    os.utime(src, (mtime, mtime))
    registry = SimpleNamespace(
        list_tools=lambda: [SimpleNamespace(name="other")])
    skill = SimpleNamespace(
        name="s", frontmatter={"requires-tools": ["export_drawing"]})
    warnings = runtime_consistency_warnings(
        registry, loaded_at=mtime - 10, root=str(tmp_path), skills=[skill])
    assert len(warnings) == 2
