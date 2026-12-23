"""Global conflict-aware placement of dimension annotation candidates.

Uses precomputed candidate conflict tables and simulated annealing over the
cartographic label-placement model (candidate generation + scoring +
stochastic position selection), with a deterministic local polish pass.
Pure stdlib and deterministic for reproducible sheets/tests.
"""

from dataclasses import dataclass
import math
import random

from .footprint import (
    MIN_FRAME_GAP_MM,
    MIN_LABEL_GAP_MM,
    MIN_LINE_GAP_MM,
    MIN_VIEW_GAP_MM,
    boxes_overlap,
)
from .segments import (
    CORRIDOR,
    DIMENSION,
    EXTENSION,
    LEADER,
    box_intersects_box,
    segment_box_distance,
    segment_box_within,
    segment_distance,
    segment_intersects_box,
    segment_relation,
    segments_share_endpoint,
    segments_within,
)

HARD_WEIGHT = 1000.0
DEFAULT_SEED = 20261222
_LINE_CROSS_COST = 25.0
_LINE_OVERLAP_COST = 30.0
_LINE_NEAR_FACTOR = 2.0

_BLOCKABLE_KINDS = frozenset({
    "overlap",
    "overlap_view",
    "overlap_title_block",
    "out_of_frame",
    "leader_crosses_text",
    "line_crosses_text",
    "line_crosses_title_block",
    "line_crosses_view",
    "label_too_close",
    "label_line_too_close",
    "line_too_close",
    "view_too_close",
    "title_block_too_close",
    "frame_too_close",
})


def _box_inside_frame(box, frame, margin=0.0):
    """Check a label box against a frame given as (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = frame
    return (box[0] >= x0 + margin and box[1] >= y0 + margin
            and box[2] <= x1 - margin and box[3] <= y1 - margin)


def _segments_need_spacing(a, b):
    """Whether two segments must keep the annotation line clearance.

    Extension lines are drafting guides and regularly run close to dimension
    lines of stacked chains; shared endpoints are intentionally excluded.
    """
    if a is None or b is None:
        return False
    if a.kind == EXTENSION or b.kind == EXTENSION:
        return False
    if segments_share_endpoint(a, b):
        return False
    return True


@dataclass(frozen=True)
class StaticScene:
    frame: tuple          # (x0, y0, x1, y1)
    title_box: tuple | None
    view_boxes: tuple     # ((view_name, (x0, y0, x1, y1)), ...)
    fixed_geometries: tuple = ()  # AnnotationGeometry for manual/adopted dims


def _segment_label_kind(segment):
    return ("leader_crosses_text"
            if segment.kind in (LEADER, CORRIDOR) else "line_crosses_text")


def _notable_line_relation(a, b, relation):
    """Whether a segment/segment relation is worth reporting/costing.

    Shared extension lines (common baseline) and the normal crossing of a
    dimension line by a stacked extension line are accepted drafting
    conventions, not collisions.
    """
    if relation is None:
        return False
    if a.kind == EXTENSION and b.kind == EXTENSION:
        return False
    if relation == "cross" and {a.kind, b.kind} <= {EXTENSION, "dimension_line"}:
        return False
    return True


def _static_conflicts(geom, own_view, scene):
    """Return (hard_kind_list, soft_cost) for a candidate vs fixed scene."""
    hard = []
    if not _box_inside_frame(geom.label_box, scene.frame):
        hard.append("out_of_frame")
    elif not _box_inside_frame(
            geom.label_box, scene.frame, MIN_FRAME_GAP_MM):
        hard.append("frame_too_close")
    for name, view_box in scene.view_boxes:
        if boxes_overlap(geom.label_box, view_box, 0.0):
            hard.append("overlap_view")
            break
        if boxes_overlap(geom.label_box, view_box, MIN_VIEW_GAP_MM):
            hard.append("view_too_close")
            break
    if scene.title_box is not None:
        if boxes_overlap(geom.label_box, scene.title_box, 0.0):
            hard.append("overlap_title_block")
        elif boxes_overlap(
                geom.label_box, scene.title_box, MIN_FRAME_GAP_MM):
            hard.append("title_block_too_close")
    for fixed in scene.fixed_geometries:
        pair_hard, _soft = _pair_conflicts(geom, fixed)
        hard.extend(pair_hard)
    for seg in geom.segments:
        if scene.title_box is not None and segment_intersects_box(
                seg, scene.title_box):
            hard.append("line_crosses_title_block")
        for name, view_box in scene.view_boxes:
            if not segment_intersects_box(seg, view_box):
                continue
            # Extension lines legitimately start at the feature on their own
            # view, but the dimension line must stay clear of that view too.
            if name != own_view or seg.kind == DIMENSION:
                hard.append("line_crosses_view")
    return hard, 0.0


def _segment_pair_conflict(sea, seb):
    """Return (hard_kind, soft_cost) for one pair of annotation segments."""
    near_gap = MIN_LINE_GAP_MM * _LINE_NEAR_FACTOR
    if not box_intersects_box(sea.bounds(), seb.bounds(), near_gap):
        return None, 0.0
    relation = segment_relation(sea, seb)
    if _notable_line_relation(sea, seb, relation):
        return None, (_LINE_CROSS_COST if relation == "cross"
                      else _LINE_OVERLAP_COST)
    if not _segments_need_spacing(sea, seb):
        return None, 0.0
    if segments_within(sea, seb, MIN_LINE_GAP_MM):
        return "line_too_close", _LINE_CROSS_COST + _LINE_OVERLAP_COST
    distance = segment_distance(sea, seb)
    if distance < near_gap:
        return None, max(0.0, (near_gap - distance)) * 3.0
    return None, 0.0


def _pair_conflicts(ga, gb):
    """Return (hard_kind_list, soft_cost) between two annotation geometries."""
    hard = []
    soft = 0.0
    if boxes_overlap(ga.label_box, gb.label_box, 0.0):
        hard.append("overlap")
    elif boxes_overlap(ga.label_box, gb.label_box, MIN_LABEL_GAP_MM):
        hard.append("label_too_close")
    for seg in ga.segments:
        if not boxes_overlap(seg.bounds(), gb.label_box,
                             MIN_LINE_GAP_MM):
            continue
        if segment_intersects_box(seg, gb.label_box):
            hard.append(_segment_label_kind(seg))
        elif segment_box_within(seg, gb.label_box, MIN_LINE_GAP_MM):
            hard.append("label_line_too_close")
    for seg in gb.segments:
        if not boxes_overlap(seg.bounds(), ga.label_box,
                             MIN_LINE_GAP_MM):
            continue
        if segment_intersects_box(seg, ga.label_box):
            hard.append(_segment_label_kind(seg))
        elif segment_box_within(seg, ga.label_box, MIN_LINE_GAP_MM):
            hard.append("label_line_too_close")
    for sea in ga.segments:
        for seb in gb.segments:
            kind, cost = _segment_pair_conflict(sea, seb)
            if kind:
                hard.append(kind)
            else:
                soft += cost
    return hard, soft


def _option_static_energy(option, view_name, scene):
    hard, soft = _static_conflicts(option.geometry, view_name, scene)
    return len(hard) * HARD_WEIGHT + soft + option.unary_cost


def _energy(state, groups, static_cache, pair_tables):
    total = 0.0
    for i, ci in enumerate(state):
        total += static_cache[i][ci]
    for i in range(len(state)):
        for j in range(i + 1, len(state)):
            table = pair_tables[(i, j)]
            total += table[state[i]][state[j]]
    return total


def _polish(state, groups, static_cache, pair_tables):
    """Repeated best-response sweeps to remove residual conflicts."""
    n = len(state)
    for _ in range(6):
        changed = False
        for i in range(n):
            best_ci = state[i]
            best_delta = 0.0
            for ci in range(len(groups[i]["options"])):
                if ci == state[i]:
                    continue
                delta = static_cache[i][ci] - static_cache[i][state[i]]
                for j in range(n):
                    if j == i:
                        continue
                    if i < j:
                        table = pair_tables[(i, j)]
                        delta += (table[ci][state[j]]
                                  - table[state[i]][state[j]])
                    else:
                        table = pair_tables[(j, i)]
                        delta += (table[state[j]][ci]
                                  - table[state[j]][state[i]])
                if delta < best_delta - 1e-9:
                    best_delta = delta
                    best_ci = ci
            if best_ci != state[i]:
                state[i] = best_ci
                changed = True
        if not changed:
            break
    return state


def _precompute(groups, scene):
    n = len(groups)
    static_cache = []
    for i, group in enumerate(groups):
        own_view = group["view_name"]
        static_cache.append([
            _option_static_energy(opt, own_view, scene)
            for opt in group["options"]
        ])
    pair_tables = {}
    for i in range(n):
        opts_i = groups[i]["options"]
        for j in range(i + 1, n):
            opts_j = groups[j]["options"]
            table = []
            for oi in opts_i:
                row = []
                for oj in opts_j:
                    hard, soft = _pair_conflicts(
                        oi.geometry, oj.geometry)
                    row.append(len(hard) * HARD_WEIGHT + soft)
                table.append(row)
            pair_tables[(i, j)] = table
    return static_cache, pair_tables


def _pair_energy(i, ci, j, cj, pair_tables):
    if i < j:
        return pair_tables[(i, j)][ci][cj]
    return pair_tables[(j, i)][cj][ci]


def _greedy_state(groups, static_cache, pair_tables):
    """Sequential best-response initialisation."""
    n = len(groups)
    state = [None] * n
    order = sorted(range(n), key=lambda idx: len(groups[idx]["options"]))
    for i in order:
        best_ci = 0
        best_energy = float("inf")
        for ci in range(len(groups[i]["options"])):
            value = static_cache[i][ci]
            for j in range(n):
                if state[j] is None:
                    continue
                value += _pair_energy(i, ci, j, state[j], pair_tables)
            if value < best_energy - 1e-9:
                best_energy = value
                best_ci = ci
        state[i] = best_ci
    return state


def _solution_state(groups, pair_tables, static_cache, rng, restarts, steps):
    n = len(groups)
    best_state = None
    best_energy = float("inf")
    greedy = _greedy_state(groups, static_cache, pair_tables)
    for restart in range(restarts):
        if restart == 0:
            state = list(greedy)
        else:
            state = [rng.randrange(len(group["options"]))
                     for group in groups]
        current = _energy(state, groups, static_cache, pair_tables)
        if current < best_energy:
            best_energy = current
            best_state = list(state)
        temperature = 300.0 if current >= HARD_WEIGHT else 25.0
        cooling = (0.05 / temperature) ** (1.0 / max(1, steps))
        for _step in range(steps):
            i = rng.randrange(n)
            options_count = len(groups[i]["options"])
            if options_count <= 1:
                continue
            new_ci = rng.randrange(options_count)
            if new_ci == state[i]:
                continue
            old_ci = state[i]
            delta = static_cache[i][new_ci] - static_cache[i][old_ci]
            for j in range(n):
                if j == i:
                    continue
                delta += (_pair_energy(i, new_ci, j, state[j], pair_tables)
                          - _pair_energy(i, old_ci, j, state[j], pair_tables))
            if (delta <= 0.0
                    or rng.random() < math.exp(-delta / temperature)):
                state[i] = new_ci
                current += delta
                if current < best_energy:
                    best_energy = current
                    best_state = list(state)
            temperature *= cooling
        polished = _polish(list(state), groups, static_cache, pair_tables)
        energy = _energy(polished, groups, static_cache, pair_tables)
        if energy < best_energy:
            best_energy = energy
            best_state = polished
    if best_state is None:
        best_state = list(greedy)
    best_state = _polish(best_state, groups, static_cache, pair_tables)
    if _energy(best_state, groups, static_cache, pair_tables) >= HARD_WEIGHT:
        best_state = _repair_conflicts(
            best_state, groups, static_cache, pair_tables, rng)
    return best_state


def _hard_indices(state, sc, pt):
    n = len(state)
    bad = set()
    for i in range(n):
        if sc[i][state[i]] >= HARD_WEIGHT - 1e-9:
            bad.add(i)
    for i in range(n):
        for j in range(i + 1, n):
            if pt[(i, j)][state[i]][state[j]] >= HARD_WEIGHT - 1e-9:
                bad.add(i)
                bad.add(j)
    return bad


def _repair_conflicts(state, groups, sc, pt, rng, max_steps=80):
    """Conflict-directed single/pair moves to escape hard local minima."""
    n = len(state)
    best = list(state)
    best_e = _energy(best, groups, sc, pt)
    tabu = {}
    stagnant = 0
    for step in range(max_steps):
        if best_e < HARD_WEIGHT - 1e-9:
            break
        bad = _hard_indices(state, sc, pt)
        if not bad:
            break
        best_move = None
        best_delta = 0.0
        # Single-variable moves first.
        for i in sorted(bad):
            for ci in range(len(groups[i]["options"])):
                if ci == state[i] or tabu.get((i, ci), -1) > step:
                    continue
                delta = sc[i][ci] - sc[i][state[i]]
                for j in range(n):
                    if j == i:
                        continue
                    delta += (_pair_energy(i, ci, j, state[j], pt)
                              - _pair_energy(i, state[i], j, state[j], pt))
                if delta < best_delta - 1e-9:
                    best_delta = delta
                    best_move = ("single", i, ci)
        # If no profitable single move, try joint moves on conflicting pairs.
        if best_move is None:
            pairs = set()
            for i in range(n):
                for j in range(i + 1, n):
                    if pt[(i, j)][state[i]][state[j]] >= HARD_WEIGHT - 1e-9:
                        pairs.add((i, j))
            for i, j in sorted(pairs):
                si, sj = state[i], state[j]
                for ci in range(len(groups[i]["options"])):
                    if ci == si and tabu.get((i, ci), -1) > step:
                        continue
                    for cj in range(len(groups[j]["options"])):
                        if cj == sj and tabu.get((j, cj), -1) > step:
                            continue
                        old = (sc[i][si] + sc[j][sj]
                               + _pair_energy(i, si, j, sj, pt))
                        new = (sc[i][ci] + sc[j][cj]
                               + _pair_energy(i, ci, j, cj, pt))
                        for k in range(n):
                            if k in (i, j):
                                continue
                            old += (_pair_energy(i, si, k, state[k], pt)
                                    + _pair_energy(j, sj, k, state[k], pt))
                            new += (_pair_energy(i, ci, k, state[k], pt)
                                    + _pair_energy(j, cj, k, state[k], pt))
                        delta = new - old
                        if delta < best_delta - 1e-9:
                            best_delta = delta
                            best_move = ("pair", i, ci, j, cj)
        if best_move is not None:
            if best_move[0] == "single":
                _, i, ci = best_move
                tabu[(i, state[i])] = step + 8
                state[i] = ci
            else:
                _, i, ci, j, cj = best_move
                tabu[(i, state[i])] = step + 8
                tabu[(j, state[j])] = step + 8
                state[i] = ci
                state[j] = cj
        else:
            # No improving move: perturb a conflicting variable and continue.
            i = rng.choice(sorted(bad))
            choices = [ci for ci in range(len(groups[i]["options"]))
                       if ci != state[i] and tabu.get((i, ci), -1) <= step]
            if not choices:
                break
            ci = rng.choice(choices)
            tabu[(i, state[i])] = step + 6
            state[i] = ci
        energy = _energy(state, groups, sc, pt)
        improved = energy < best_e - 1e-9
        if improved:
            best_e = energy
            best = list(state)
        state = _polish(list(state), groups, sc, pt)
        energy = _energy(state, groups, sc, pt)
        if energy < best_e - 1e-9:
            best_e = energy
            best = list(state)
            improved = True
        stagnant = 0 if improved else stagnant + 1
        if stagnant >= 12:
            break
    return _polish(best, groups, sc, pt)


def _diagnose(chosen, groups, scene):
    warnings = []
    for i, group in enumerate(groups):
        option = group["options"][chosen[i]]
        hard, _soft = _static_conflicts(
            option.geometry, group["view_name"], scene)
        for kind in sorted(set(hard)):
            warnings.append({
                "view": group["view_name"],
                "key": group["candidate"].key,
                "kind": kind,
                "message": f"{kind} with fixed sheet geometry",
            })
    for i in range(len(groups)):
        oi = groups[i]["options"][chosen[i]]
        for j in range(i + 1, len(groups)):
            oj = groups[j]["options"][chosen[j]]
            hard, _soft = _pair_conflicts(oi.geometry, oj.geometry)
            for kind in sorted(set(hard)):
                warnings.append({
                    "view": groups[i]["view_name"],
                    "key": groups[i]["candidate"].key,
                    "other_key": groups[j]["candidate"].key,
                    "kind": kind,
                    "message": f"{kind} between dimension annotations",
                })
    return warnings


def _prune_static_conflicts(groups, scene):
    """Discard statically blocked options when a clear option exists."""
    pruned = []
    for group in groups:
        scored = []
        for option in group["options"]:
            hard, _soft = _static_conflicts(
                option.geometry, group["view_name"], scene)
            scored.append((len(hard), option))
        if not scored:
            continue
        best_hard = min(h for h, _opt in scored)
        kept = [opt for h, opt in scored if h == best_hard]
        new_group = dict(group)
        new_group["options"] = kept
        pruned.append(new_group)
    return pruned


def plan_placements(groups, scene, seed=DEFAULT_SEED):
    """Choose one option per dimension group, returning placements+warnings.

    ``groups`` is an ordered list of dicts with keys ``candidate``,
    ``view_name`` and ``options`` (list of PlacementOption).  Returns
    ``(placements, warnings)`` where placements maps candidate key to
    ``(local_anchor, AnnotationGeometry)``.
    """
    if not groups:
        return {}, []
    # Drop dimensions with no options? build_candidates always adds fallback.
    groups = [g for g in groups if g.get("options")]
    if not groups:
        return {}, []
    groups = _prune_static_conflicts(groups, scene)
    if not groups:
        return {}, []
    static_cache, pair_tables = _precompute(groups, scene)
    candidate_count = sum(len(g["options"]) for g in groups)
    steps = max(3000, min(30000, 60 * candidate_count))
    restarts = 3
    rng = random.Random(seed)
    chosen = _solution_state(
        groups, pair_tables, static_cache, rng, restarts, steps)
    placements = {}
    for i, group in enumerate(groups):
        option = group["options"][chosen[i]]
        placements[group["candidate"].key] = (
            option.local_anchor, option.geometry)
    warnings = _diagnose(chosen, groups, scene)
    return placements, warnings


def is_blockable_warning(kind):
    return str(kind) in _BLOCKABLE_KINDS


def hard_warning_count(warnings):
    return sum(1 for warning in warnings
               if is_blockable_warning(warning.get("kind")))
