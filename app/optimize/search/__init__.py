"""Build search for one objective (PLAN G81, E3).

A build = a mod set plus one option per choice slot (the arcane, each Incarnon EVO tier).
Every legal build is scored when they all fit the evaluation budget (`optimal`); otherwise,
from the empty build, the best-improving move (add / remove / swap a mod, change one choice)
is taken until none helps or the budget ends (`best_found`): adds fill the slots greedily,
swaps then refine. Where no such move helps, joint moves are tried: one choice change with
one of the `JOINT_MOVES` best mod moves of that step, so an option that pays only beside a
mod it triggers on (Melee Influence and an Electricity mod) is reached in one step (G102).
`starts` adds climbs from given mod sets first, for objectives only a pair of mods raises
(the primer's Viral = Toxin + Cold); `held` adds climbs from given builds before them (old
winners, G108). Where joint moves fail too, pair moves apply two of those best mod moves at
once (Melee Influence: raw Electricity beside a Viral pair).
Option climbs follow (G107), so an option that wins early cannot hide a better one: each
other option of the first choice slot (the arcane), fixed, fills the empty build (adds
and other choices only) and climbs on, best fill first; a free climb then starts from the
best build. They use the budget the first climbs leave. A mod set is scored at its best
element pairing (`layout.orders`).

This package is the search's behaviour: its source hash is the release's search version,
and a change to it searches every weapon again (G108).
"""

from collections.abc import Sequence
from dataclasses import replace
from math import comb, prod

from app.gamedata.models import Mod
from app.optimize.search.climb import Budget, Climb
from app.optimize.search.model import (
    JOINT_MOVES,
    MAX_EVALUATIONS,
    MAX_ORDERS,
    REGULAR_SLOTS,
    Option,
    Result,
    Score,
    Start,
    rounded,
)

__all__ = [
    "JOINT_MOVES",
    "MAX_EVALUATIONS",
    "REGULAR_SLOTS",
    "Option",
    "Result",
    "Score",
    "Start",
    "rounded",
    "search",
]


def search(
    pool: Sequence[Mod],
    score: Score,
    budget: int = MAX_EVALUATIONS,
    choices: Sequence[Sequence[Option]] = (),
    starts: Sequence[Sequence[Mod]] = (),
    held: Sequence[Start] = (),
) -> Result:
    """`pool`: candidate mods (`candidates.pool`), each fitting the gun; `choices`: the
    options of each choice slot (include None when the slot may stay empty); `starts`: mod
    sets (from `pool`) the local search also climbs from, in order, before the empty build;
    `held`: builds (mods from `pool`, one option per slot) climbed from before `starts`."""
    s = Climb(list(pool), score, budget, [list(c) for c in choices])
    total = _legal_upper(s.pool) * prod(len(c) for c in s.choices) * MAX_ORDERS
    exhaustive = total <= budget
    capped = False
    try:
        if exhaustive:
            for state in s.all_states():
                s.consider(state)
        else:
            empty = tuple(0 for _ in s.choices)
            s.consider((frozenset(), empty))  # a result at any budget
            index = {m.unique_name: i for i, m in enumerate(s.pool)}
            for mods, picks in held:
                chosen = frozenset(index[m.unique_name] for m in mods)
                at = tuple(_at(c, p) for c, p in zip(s.choices, picks, strict=True))
                if s.legal(chosen):
                    s.improve((chosen, at))
            for start in starts:
                chosen = frozenset(index[m.unique_name] for m in start)
                if s.legal(chosen):
                    s.improve((chosen, empty))
            s.improve((frozenset(), empty))
            s.option_climbs()
    except Budget:
        exhaustive, capped = False, True
    return replace(s.result("optimal" if exhaustive else "best_found"), budget_capped=capped)


def _at(options: list[Option], picked: Option) -> int:
    """`picked`'s index among `options` (by name); 0 (the first) when it is not one of them."""
    name = None if picked is None else picked.name
    return next((i for i, o in enumerate(options) if (o and o.name) == name), 0)


def _legal_upper(pool: Sequence[Mod]) -> int:
    """Mod sets within the slots, families ignored (an upper bound on the legal ones)."""
    regular = sum(1 for m in pool if not m.exilus)
    exilus = len(pool) - regular
    return sum(
        comb(regular, a) * comb(exilus, b)
        for a in range(REGULAR_SLOTS + 1)
        for b in range(REGULAR_SLOTS + 2 - a)
    )
