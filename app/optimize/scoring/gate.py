"""Result gate (PLAN G108): a stored build is kept when the new code finds no better build
around it, else searched again with it as a start. Seeds (G119): stored builds a full
search climbs from first, so it never ends below them. Changed items: `placed` (G170).

Probes, all from the stored build with the current pool and choices: the moves the search's
climb stops on (`Climb.stages`: single, joint and pair moves), every pair of primary-element
mods (two that combine, Toxin + Cold = Viral) and every other arcane beside each
primary-element mod; added mods take the place of the fewest needed of the build's element
mods and its two least useful mods. A probe beats the build only when strictly better after
the search's rounding (`rank`). The probes share the search's budget; running out searches.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from itertools import combinations

from app.domain.damage.elements import PRIMARY
from app.domain.mods.effects import Stat
from app.gamedata.builds import BEST_FOUND, OPTIMAL, SearchedBuild
from app.gamedata.models import Arcane, Mod, Perk
from app.optimize.search import Option, Result, Score, Start, rounded, search
from app.optimize.search.climb import Budget, Climb, Moves, rank
from app.optimize.search.model import State


def settle(
    pool: Sequence[Mod],
    score: Score,
    budget: int,
    choices: Sequence[Sequence[Option]] = (),
    starts: Sequence[Sequence[Mod]] = (),
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> Result:
    """`search`; with `kept`: the kept build re-scored (`Result.kept`) when no probe beats
    it, else a search that climbs first from the probe that beat it, then from it.
    `seeds`: builds every search here climbs from first, after the gate's; `changed`: mods
    and arcanes put into the first seed, climbed from before it (`placed`).
    `Result.probes`: the gate's evaluations."""
    held = seeded(pool, choices, seeds)
    if changed and seeds:
        held = [*placed(pool, score, budget, choices, seeds[0], changed), *held]
    if kept is None:
        return _floor(
            search(pool, score, budget, choices, starts, held), pool, score, choices, seeds
        )
    found, again, spent = gate(pool, score, budget, choices, kept)
    if found is not None:
        return found
    result = replace(search(pool, score, budget, choices, starts, [*again, *held]), probes=spent)
    return _floor(result, pool, score, choices, seeds)


def _floor(
    found: Result,
    pool: Sequence[Mod],
    score: Score,
    choices: Sequence[Sequence[Option]],
    seeds: Sequence[SearchedBuild],
) -> Result:
    """`found`, or a legal seed that scores higher (after rounding) with every mod and option
    it has still offered: a search cut short by its budget never ends below its seeds."""
    best = found
    for mods, exilus, options in restored(pool, choices, seeds):
        value = score(mods, exilus, options)[0]
        if rounded(value) > rounded(best.score):
            best = replace(
                found, mods=mods, exilus=exilus, picks=options, score=value, status=BEST_FOUND
            )
    return best


Restored = tuple[list[Mod], Mod | None, tuple[Option, ...]]


def restored(
    pool: Sequence[Mod], choices: Sequence[Sequence[Option]], builds: Sequence[SearchedBuild]
) -> Iterator[Restored]:
    """Each of `builds` as the search makes it (regular mods, exilus, choice options), when
    every mod and option is still offered and its mods are legal together (slots,
    families); the others are left out."""
    index = {m.unique_name: m for m in pool}
    slots = [list(c) for c in choices]
    rules = Climb(list(pool), _unscored, 0, slots)  # its slot and family check only
    at = {m.unique_name: i for i, m in enumerate(rules.pool)}
    for b in builds:
        picks = _picks(slots, b)
        names = [*b.mods, *([b.exilus] if b.exilus else [])]
        if picks is None or any(n not in index for n in names):
            continue
        if not rules.legal(frozenset(at[n] for n in names)):
            continue
        options = tuple(o[i] for o, i in zip(slots, picks, strict=True))
        yield [index[n] for n in b.mods], index[b.exilus] if b.exilus else None, options


def _unscored(
    regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
) -> tuple[float, float]:
    return 0.0, 0.0


def seeded(
    pool: Sequence[Mod], choices: Sequence[Sequence[Option]], seeds: Sequence[SearchedBuild]
) -> list[Start]:
    """Each distinct seed as a search start: its mods still in `pool`, its arcane and perks
    where offered (else each slot's first option); a seed with none of its mods left adds
    nothing."""
    index = {m.unique_name: m for m in pool}
    slots = [list(c) for c in choices]
    out: list[Start] = []
    for b in seeds:
        mods = [
            index[n] for n in sorted({*b.mods, *([b.exilus] if b.exilus else [])}) if n in index
        ]
        picks = _picks(slots, b) or tuple(0 for _ in slots)
        start = (mods, tuple(o[i] for o, i in zip(slots, picks, strict=True)))
        if mods and start not in out:
            out.append(start)
    return out


def placed(
    pool: Sequence[Mod],
    score: Score,
    budget: int,
    choices: Sequence[Sequence[Option]],
    build: SearchedBuild,
    changed: frozenset[str],
) -> list[Start]:
    """`build` with each of `changed` put in, best first: a mod as probes add one (`_placed`, the
    best), an arcane for its arcane. None when `build` is not legal with the pool and choices."""
    c = Climb(list(pool), score, budget, [list(x) for x in choices])
    index = {m.unique_name: i for i, m in enumerate(c.pool)}
    names = [*build.mods, *([build.exilus] if build.exilus else [])]
    chosen = frozenset(index[n] for n in names if n in index)
    picks = _picks(c.choices, build)
    if len(chosen) != len(names) or picks is None or not c.legal(chosen):
        return []
    arcanes = {_arcane(o): k for k, o in enumerate(c.choices[0])} if c.choices else {}
    found: list[State] = []
    try:
        room = _room(c, (chosen, picks), [i for i, m in enumerate(c.pool) if _element(m)])
        for name in sorted(changed):
            j, k = index.get(name), arcanes.get(name)
            if j is not None and j not in chosen:
                fits = _placed(c, chosen, frozenset({j}), room, picks)
                found += sorted(fits, key=lambda s: rank(c.value(s)))[-1:]
            if k is not None and k != picks[0]:
                found.append((chosen, (k, *picks[1:])))
                c.value(found[-1])
    except Budget:
        found = [s for s in found if s in c.cache]
    found.sort(key=lambda s: rank(c.value(s)), reverse=True)  # scored above: cached
    return [_start(c, s) for s in found]


def gate(
    pool: Sequence[Mod],
    score: Score,
    budget: int,
    choices: Sequence[Sequence[Option]],
    kept: SearchedBuild,
) -> tuple[Result | None, list[Start], int]:
    """The kept build re-scored, or None to search; the builds to climb from first (the
    probe that beat it, the kept build's mods still in the pool with its choices);
    evaluations spent. `optimal` builds are always searched again."""
    c = Climb(list(pool), score, budget, [list(x) for x in choices])
    index = {m.unique_name: i for i, m in enumerate(c.pool)}
    names = [*kept.mods, *([kept.exilus] if kept.exilus else [])]
    chosen = frozenset(index[n] for n in names if n in index)
    picks = _picks(c.choices, kept)
    at = picks or tuple(0 for _ in c.choices)
    state = (chosen, at)
    starts = [_start(c, state)] if chosen else []
    whole = len(chosen) == len(names) and picks is not None and c.legal(chosen)
    if not whole or kept.status == OPTIMAL:
        return None, starts, 0
    try:
        beaten = _beaten(c, state)
    except Budget:
        return None, starts, c.evaluations
    if beaten is not None:
        return None, [_start(c, beaten), *starts], c.evaluations
    found = c.result(BEST_FOUND, state)
    return (
        replace(
            found,
            evaluations=kept.evaluations,
            budget_capped=kept.budget_capped,
            kept=True,
            probes=c.evaluations,
        ),
        starts,
        c.evaluations,
    )


def _beaten(c: Climb, state: State) -> State | None:
    """The first probe strictly better than `state` after rounding, in probe order."""
    here = rank(c.value(state))
    stages: list[Moves] = [*c.stages(state), lambda: element_probes(c, state)]
    for stage in stages:
        for s in stage():
            if c.legal(s[0]) and rank(c.value(s)) > here:
                return s
    return None


def _start(c: Climb, state: State) -> Start:
    chosen, picks = state
    options = tuple(o[i] for o, i in zip(c.choices, picks, strict=True))
    return [c.pool[i] for i in sorted(chosen)], options


def element_probes(c: Climb, state: State) -> Iterator[State]:
    """Every pair of primary-element mods not in the build, then every other arcane (slot 0)
    beside each such mod, placed by `_placed`."""
    chosen, picks = state
    elements = [i for i, m in enumerate(c.pool) if _element(m)]
    outside = [i for i in elements if i not in chosen]
    room = _room(c, state, elements)
    for pair in combinations(outside, 2):
        yield from _placed(c, chosen, frozenset(pair), room, picks)
    for k in range(len(c.choices[0]) if c.choices else 0):
        if k != picks[0]:
            for j in outside:
                yield from _placed(c, chosen, frozenset({j}), room, (k, *picks[1:]))


def _room(c: Climb, state: State, elements: list[int]) -> list[int]:
    """The build's element mods and its two least useful mods (removing them costs least)."""
    chosen, picks = state

    def loss(i: int) -> tuple[float, float]:
        left, tie = rank(c.value((chosen - {i}, picks)))
        return -left, -tie

    useless = sorted(sorted(chosen), key=loss)
    return sorted({i for i in chosen if i in elements} | set(useless[:2]))


def _placed(
    c: Climb, chosen: frozenset[int], added: frozenset[int], room: list[int], picks: tuple[int, ...]
) -> Iterator[State]:
    """`added` in the build, each legal way of removing the fewest mods of `room`."""
    for size in range(len(added) + 1):
        fits = [(chosen - set(d)) | added for d in combinations(room, size)]
        legal = [f for f in fits if c.legal(f)]
        if legal:
            yield from ((f, picks) for f in legal)
            return


def _element(m: Mod) -> bool:
    return any(e.stat == Stat.ELEMENT and e.damage_type in PRIMARY for e in m.effects.effects)


def _picks(choices: list[list[Option]], kept: SearchedBuild) -> tuple[int, ...] | None:
    """The kept arcane (slot 0) and perks as option indices; None when one is not offered."""
    wanted = list(kept.perks)
    out: list[int] = []
    for slot, options in enumerate(choices):
        if slot == 0:
            k = _first(options, lambda o: _arcane(o) == kept.arcane)
        else:
            k = _first(options, lambda o: o is not None and o.name in wanted)
            k = _first(options, lambda o: o is None) if k is None else k
            if k is not None and (o := options[k]) is not None:
                wanted.remove(o.name)
        if k is None:
            return None
        out.append(k)
    if wanted or (kept.arcane is not None and not choices):
        return None
    return tuple(out)


def _arcane(o: Option) -> str | None:
    return o.unique_name if isinstance(o, Arcane) else None


def _first(options: list[Option], match: Callable[[Option], bool]) -> int | None:
    return next((i for i, o in enumerate(options) if match(o)), None)


def searched(r: Result) -> SearchedBuild:
    """`r` as the gate reads it back from a release."""
    arcane = r.picks[0] if r.picks else None
    return SearchedBuild(
        mods=[m.unique_name for m in r.mods],
        exilus=r.exilus.unique_name if r.exilus else None,
        arcane=arcane.unique_name if isinstance(arcane, Arcane) else None,
        perks=[p.name for p in r.picks[1:] if isinstance(p, Perk)],
        status=r.status,
        evaluations=r.evaluations,
        budget_capped=r.budget_capped,
    )
