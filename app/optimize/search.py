"""Build search for one objective (PLAN G81, E3).

A build = a mod set plus one option per choice slot (the arcane, each Incarnon EVO tier).
Every legal build is scored when they all fit the evaluation budget (`optimal`); otherwise,
from the empty build, the best-improving move (add / remove / swap a mod, change one choice)
is taken until none helps or the budget ends (`best_found`): adds fill the slots greedily,
swaps then refine. Where no such move helps, joint moves are tried: one choice change with
one of the `JOINT_MOVES` best mod moves of that step, so an option that pays only beside a
mod it triggers on (Melee Influence and an Electricity mod) is reached in one step (G102).
`starts` adds climbs from given mod sets first, for objectives only a pair of mods raises
(the primer's Viral = Toxin + Cold). Where joint moves fail too, pair moves apply two of
those best mod moves at once (Melee Influence: raw Electricity beside a Viral pair).
Option climbs follow (G107), so an option that wins early cannot hide a better one: each
other option of the first choice slot (the arcane), fixed, fills the empty build (adds
and other choices only) and climbs on, best fill first; a free climb then starts from the
best build. They use the budget the first climbs leave. A mod set is scored at its best
element pairing (`layout.orders`).
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations, product
from math import comb, prod
from typing import Literal, Protocol

from app.domain import families
from app.gamedata.models import Mod
from app.optimize.layout import orders

MAX_EVALUATIONS = 20_000  # per build (E3, G64)
REGULAR_SLOTS = 8
MAX_ORDERS = 3  # distinct pairings of up to four primary elements
JOINT_MOVES = 24  # best-scoring mod moves a joint or pair move is built from


class Named(Protocol):
    @property
    def name(self) -> str: ...


Option = Named | None  # None: nothing chosen in that slot
# Regular mods in slot order, the exilus mod, one option per choice slot.
# Returns (score, tie-break): both higher is better.
Score = Callable[[list[Mod], Mod | None, tuple[Option, ...]], tuple[float, float]]
State = tuple[frozenset[int], tuple[int, ...]]  # pool indices, option index per slot


@dataclass(frozen=True)
class Result:
    mods: list[Mod]  # regular slots, slot order
    exilus: Mod | None
    picks: tuple[Option, ...]  # one per choice slot
    score: float
    status: Literal["optimal", "best_found"]
    evaluations: int


class _Budget(Exception):
    pass


def search(
    pool: Sequence[Mod],
    score: Score,
    budget: int = MAX_EVALUATIONS,
    choices: Sequence[Sequence[Option]] = (),
    starts: Sequence[Sequence[Mod]] = (),
) -> Result:
    """`pool`: candidate mods (`candidates.pool`), each fitting the gun; `choices`: the
    options of each choice slot (include None when the slot may stay empty); `starts`: mod
    sets (from `pool`) the local search also climbs from, in order, before the empty build."""
    s = _Search(list(pool), score, budget, [list(c) for c in choices])
    total = _legal_upper(s.pool) * prod(len(c) for c in s.choices) * MAX_ORDERS
    exhaustive = total <= budget
    try:
        if exhaustive:
            for state in s.all_states():
                s.consider(state)
        else:
            empty = tuple(0 for _ in s.choices)
            s.consider((frozenset(), empty))  # a result at any budget
            index = {m.unique_name: i for i, m in enumerate(s.pool)}
            for start in starts:
                chosen = frozenset(index[m.unique_name] for m in start)
                if s.legal(chosen):
                    s.improve((chosen, empty))
            s.improve((frozenset(), empty))
            s.option_climbs()
    except _Budget:
        exhaustive = False
    return s.result("optimal" if exhaustive else "best_found")


def rounded(score: float) -> float:
    """Scores compare after rounding to 9 significant digits (G16)."""
    return float(f"{score:.9g}")


def _legal_upper(pool: Sequence[Mod]) -> int:
    """Mod sets within the slots, families ignored (an upper bound on the legal ones)."""
    regular = sum(1 for m in pool if not m.exilus)
    exilus = len(pool) - regular
    return sum(
        comb(regular, a) * comb(exilus, b)
        for a in range(REGULAR_SLOTS + 1)
        for b in range(REGULAR_SLOTS + 2 - a)
    )


Key = tuple[tuple[float, float], tuple[str, ...], State]


class _Search:
    def __init__(
        self, pool: list[Mod], score: Score, budget: int, choices: list[list[Option]]
    ) -> None:
        if any(not c for c in choices):
            raise ValueError("every choice slot needs an option")
        self.pool = sorted(pool, key=lambda m: m.unique_name)
        self.score, self.budget, self.choices = score, budget, choices
        self.evaluations = 0
        self.cache: dict[State, tuple[tuple[float, float], list[Mod], Mod | None]] = {}
        self.best: Key | None = None

    def all_states(self) -> Iterator[State]:
        picks = list(product(*(range(len(c)) for c in self.choices)))
        for size in range(REGULAR_SLOTS + 2):
            for chosen in combinations(range(len(self.pool)), size):
                if self.legal(frozenset(chosen)):
                    for p in picks:
                        yield frozenset(chosen), p

    def legal(self, chosen: frozenset[int]) -> bool:
        mods = [self.pool[i] for i in chosen]
        if len(mods) > REGULAR_SLOTS + 1 or sum(not m.exilus for m in mods) > REGULAR_SLOTS:
            return False
        return not families.clashes((m.unique_name, m.family) for m in mods)

    def consider(self, state: State) -> None:
        key = self.key(state)
        if self.best is None or _better(key, self.best):
            self.best = key

    def key(self, state: State) -> Key:
        return (_rank(self.value(state)), self._names(state), state)

    def value(self, state: State) -> tuple[float, float]:
        if state in self.cache:
            return self.cache[state][0]
        chosen, picks = state
        mods = [self.pool[i] for i in sorted(chosen)]
        exilus = None
        if len(mods) > REGULAR_SLOTS:  # one exilus-capable mod moves to the exilus slot
            exilus = max((m for m in mods if m.exilus), key=lambda m: m.unique_name)
            mods = [m for m in mods if m is not exilus]
        options = tuple(c[i] for c, i in zip(self.choices, picks, strict=True))
        best: tuple[tuple[float, float], list[Mod]] | None = None
        for order in orders(mods):
            if self.evaluations >= self.budget:
                raise _Budget
            self.evaluations += 1
            v = self.score(order, exilus, options)
            if best is None or _rank(v) > _rank(best[0]):
                best = (v, order)
        assert best is not None
        self.cache[state] = (best[0], best[1], exilus)
        return best[0]

    def moves(self, state: State, fixed: int = 0, swaps: bool = True) -> Iterator[State]:
        """`fixed`: leading choice slots kept; `swaps`: False yields adds and choices only."""
        chosen, picks = state
        others = [j for j in range(len(self.pool)) if j not in chosen]
        for j in others:
            yield chosen | {j}, picks
        if swaps:
            for i in sorted(chosen):
                yield chosen - {i}, picks
            for i in sorted(chosen):
                for j in others:
                    yield (chosen - {i}) | {j}, picks
        yield from ((chosen, p) for p in self.changes(picks, fixed))

    def changes(self, picks: tuple[int, ...], fixed: int) -> Iterator[tuple[int, ...]]:
        """`picks` with one choice slot past the first `fixed` changed."""
        for slot in range(fixed, len(self.choices)):
            for k in range(len(self.choices[slot])):
                if k != picks[slot]:
                    yield (*picks[:slot], k, *picks[slot + 1 :])

    def best_mod_moves(self, state: State) -> list[frozenset[int]]:
        """The `JOINT_MOVES` best mod moves from `state` (already scored)."""
        moves = [s for s in self.moves(state, len(self.choices)) if self.legal(s[0])]
        return [m for m, _ in sorted(moves, key=lambda s: _order(self.key(s)))[:JOINT_MOVES]]

    def joint_moves(self, state: State, fixed: int) -> Iterator[State]:
        """A choice change with one of the best mod moves."""
        best = self.best_mod_moves(state)
        for changed in self.changes(state[1], fixed):
            yield from ((mods, changed) for mods in best)

    def pair_moves(self, state: State) -> Iterator[State]:
        """Two of the best mod moves at once (an element mod that pays only beside another)."""
        chosen, picks = state
        for a, b in combinations(self.best_mod_moves(state), 2):
            if not (chosen - a) & (chosen - b) and not (a - chosen) & (b - chosen):
                yield (a & b) | (a - chosen) | (b - chosen), picks

    def improve(self, current: State, fixed: int = 0, swaps: bool = True) -> State:
        """Climbs from `current` to where no move helps; returns that state."""
        self.consider(current)
        while True:
            here = self.key(current)
            step = self.step(here, self.moves(current, fixed, swaps))
            if step is here and swaps:
                step = self.step(here, self.joint_moves(current, fixed))
            if step is here and swaps:
                step = self.step(here, self.pair_moves(current))
            if step is here:
                return current
            current = step[2]

    def option_climbs(self) -> None:
        """G107: each other option of the first choice slot, fixed: a fill from the empty
        build, then a climb, best fill first; last, a free climb from the best build."""
        assert self.best is not None
        free = self.best[2]
        fills = [
            self.key(self.improve((frozenset(), (k, *free[1][1:])), fixed=1, swaps=False))
            for k in range(len(self.choices[0]) if self.choices else 0)
            if k != free[1][0]
        ]
        for key in sorted(fills, key=_order):
            self.improve(key[2], fixed=1)
        if self.best[2] != free:
            self.improve(self.best[2])

    def step(self, here: Key, states: Iterator[State]) -> Key:
        """The best of `states` if it beats `here`, else `here` itself."""
        step = here
        for state in states:
            if not self.legal(state[0]):
                continue
            self.consider(state)
            key = self.key(state)
            if _better(key, step):
                step = key
        return step

    def result(self, status: Literal["optimal", "best_found"]) -> Result:
        assert self.best is not None
        state = self.best[2]
        value, order, exilus = self.cache[state]
        picks = tuple(c[i] for c, i in zip(self.choices, state[1], strict=True))
        return Result(order, exilus, picks, value[0], status, self.evaluations)

    def _names(self, state: State) -> tuple[str, ...]:
        chosen, picks = state
        mods = sorted(self.pool[i].unique_name for i in chosen)
        options = [
            (o.name if (o := c[i]) is not None else "")
            for c, i in zip(self.choices, picks, strict=True)
        ]
        return (*mods, "|", *options)


def _rank(value: tuple[float, float]) -> tuple[float, float]:
    return rounded(value[0]), rounded(value[1])


def _order(key: Key) -> tuple[tuple[float, float], tuple[str, ...]]:
    """Sort key: best first, in `_better`'s order."""
    (score, tie), names, _ = key
    return (-score, -tie), names


def _better(a: Key, b: Key) -> bool:
    """Higher rounded score, then higher tie-break (G32); then the sorted uniqueNames, then
    the choices (G16)."""
    return a[0] > b[0] or (a[0] == b[0] and a[1] < b[1])
