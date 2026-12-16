"""Detect a running FreeCAD session whose loaded code and skills disagree.

FreeCAD keeps imported Python modules in memory for the life of the process,
while skills are read from disk on every request. After a workbench update
(e.g. ``git pull``) without restarting FreeCAD, the prompt and a skill can
advertise tools that the loaded registry does not contain — the model then
tries to work around the missing tool and can fall into a tool-call loop.
These helpers make that mixed-version state visible.
"""

import logging
import os

_log = logging.getLogger(__name__)


def package_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stale_code_warning(loaded_at: float | None = None,
                       root: str | None = None) -> str | None:
    """Return a warning if any package ``.py`` changed after it was loaded."""
    if loaded_at is None:
        from .. import LOADED_AT as loaded_at
    if not loaded_at or root is None:
        root = root or package_root()
    newest_path = None
    newest_mtime = loaded_at
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for filename in filenames:
            if not filename.endswith(".py"):
                continue
            path = os.path.join(dirpath, filename)
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if mtime > newest_mtime:
                newest_mtime = mtime
                newest_path = path
    if newest_path is None:
        return None
    rel = os.path.relpath(newest_path, root)
    return (
        "FreeCAD AI code changed on disk since this FreeCAD session loaded "
        f"it (newest: {rel}). Restart FreeCAD to load the new tools and rules."
    )


def _required_tools(frontmatter: dict) -> list[str]:
    raw = (frontmatter or {}).get("requires-tools",
                                  frontmatter.get("requires_tools", []))
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.replace(",", " ").split()]
    if not isinstance(raw, list):
        return []
    return [str(name).strip() for name in raw if str(name).strip()]


def missing_required_tool_warnings(registry, skills=None) -> list[str]:
    """Warnings for skills whose declared ``requires-tools`` are unregistered."""
    if registry is None:
        return []
    if skills is None:
        from ..extensions.skills import SkillsRegistry
        skills = SkillsRegistry().get_available()
    registered = {tool.name for tool in registry.list_tools()}
    warnings = []
    for skill in skills:
        missing = [name for name in _required_tools(skill.frontmatter)
                   if name not in registered]
        if missing:
            warnings.append(
                f"Skill '{skill.name}' requires tool(s) not registered in this "
                f"FreeCAD session: {', '.join(missing)}. Restart FreeCAD to "
                "load the updated workbench."
            )
    return warnings


def runtime_consistency_warnings(registry=None, loaded_at: float | None = None,
                                 root: str | None = None,
                                 skills=None) -> list[str]:
    """All consistency warnings for the send path, in a stable order."""
    warnings = []
    stale = stale_code_warning(loaded_at=loaded_at, root=root)
    if stale:
        warnings.append(stale)
    warnings.extend(missing_required_tool_warnings(registry, skills=skills))
    for warning in warnings:
        _log.warning(warning)
    return warnings
