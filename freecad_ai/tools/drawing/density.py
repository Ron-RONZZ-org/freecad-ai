"""Sheet density policy for automatic dimension placement.

When the conflict-aware placer cannot fit every dimension without hard
overlaps, try a deterministic escalation ladder before falling back to a
best-effort placement with warnings:

1. use a larger standard ISO template when the caller did not pin one
   (initial layout planning also evaluates unpinned variants before HLR;
   every template switch re-plans scale, spacing and view positions),
2. reduce to the next smaller standard scale,
3. keep all candidates and report remaining conflicts (never truncate).

`dimension_drawing` is annotation-only and does not apply this ladder; it
never switches templates or rescales (regenerate with `export_drawing`).
"""

import os
import re

from .layout import _resolve_template_svg_path, _scale_candidates
from .solver import is_blockable_warning

DENSITY_POLICIES = ("auto", "fixed")
_TEMPLATE_RE = re.compile(r"(A[0-4])(?=[^A-Za-z0-9]|$)")
_TEMPLATE_ORDER = ("A4", "A3", "A2", "A1", "A0")


def parse_density_policy(value, default="auto"):
    text = str(value or default).strip().lower()
    if text not in DENSITY_POLICIES:
        raise ValueError(
            f"Unknown density_policy: {value!r}. Use: auto, fixed")
    return text


def template_escalation(template_path, allow_enlarge=True, limit=2):
    """Return the template path followed by larger ISO variants that exist."""
    variants = [template_path]
    if not allow_enlarge or not template_path:
        return variants
    basename = os.path.basename(template_path)
    match = _TEMPLATE_RE.search(basename)
    if not match:
        return variants
    current = match.group(1)
    if current not in _TEMPLATE_ORDER:
        return variants
    start = _TEMPLATE_ORDER.index(current)
    directory = os.path.dirname(template_path)
    added = 0
    for bigger in _TEMPLATE_ORDER[start + 1:]:
        if added >= limit:
            break
        candidate_name = basename[:match.start()] + bigger + \
            basename[match.end():]
        candidate = os.path.join(directory, candidate_name) if directory \
            else candidate_name
        resolved = _resolve_template_svg_path(candidate)
        if not resolved:
            alternate = candidate_name
            if "Portrait" in candidate_name:
                alternate = candidate_name.replace("Portrait", "Landscape")
            elif "Landscape" in candidate_name:
                alternate = candidate_name.replace("Landscape", "Portrait")
            if alternate != candidate_name:
                alt_path = (os.path.join(directory, alternate)
                            if directory else alternate)
                resolved = _resolve_template_svg_path(alt_path)
        if resolved and resolved not in variants:
            variants.append(resolved)
            added += 1
    return variants


def next_smaller_scale(current_scale, requested_scale=None):
    """Return the next standard scale below *current_scale* (or None)."""
    try:
        value = float(current_scale)
    except (TypeError, ValueError):
        return None
    standards = sorted(set(_scale_candidates(value) + [value]),
                       reverse=True)
    smaller = [s for s in standards if s < value - 1e-9]
    if not smaller:
        return None
    if requested_scale is not None:
        try:
            requested = float(requested_scale)
        except (TypeError, ValueError):
            requested = None
        if requested is not None:
            allowed = [s for s in smaller if s <= requested + 1e-9]
            if allowed:
                return allowed[0]
    return smaller[0]


def hard_overlap_warnings(manifest, report):
    """Collect blockable hard placement overlap warnings.

    Prefer the checker's geometry-derived warnings (it covers all dimensions
    on the sheet); fall back to the placer manifest when the checker has none.
    """
    report_found = [
        warning for warning in (report or {}).get("warnings") or []
        if is_blockable_warning(warning.get("kind"))
    ]
    if report_found:
        return report_found
    return [
        warning for warning in (manifest or {}).get("placement_warnings") or []
        if is_blockable_warning(warning.get("kind"))
        or warning.get("kind") == "unplaced"
    ]


def hard_overlap_count(manifest, report):
    seen = set()
    for warning in hard_overlap_warnings(manifest, report):
        key = (warning.get("kind"), warning.get("dim"),
               warning.get("key"), warning.get("view"),
               tuple(warning.get("dims") or ()))
        seen.add(key)
    return len(seen)


__all__ = [
    "DENSITY_POLICIES", "hard_overlap_count", "hard_overlap_warnings",
    "next_smaller_scale", "parse_density_policy", "template_escalation",
]
