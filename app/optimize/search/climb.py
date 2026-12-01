"""The local climb over builds and the moves it stops on (PLAN G81, G102, G107, G108)."""

from collections.abc import Callable, Iterator, Sequence
from itertools import combinations, product
from typing import Literal

from app.domain import families
from app.gamedata.models import Mod
from app.optimize.layout import orders
from app.optimize.search.model import (
    JOINT_MOVES,
    REGULAR_SLOTS,
    Option,
    Result,
    Score,
    State,
    rounded,
)

Key = tuple[tuple[float, float], tuple[str, ...], State]
Moves = Callable[[], Iterator[State]]


class Budget(Exception):
    """The evaluation budget is spent."""


class Climb:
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
        return legal([self.pool[i] for i in chosen])

    def consider(self, state: State) -> None:
        key = self.key(state)
        if self.best is None or better(key, self.best):
            self.best = key

    def key(self, state: State) -> Key:
        return (rank(self.value(state)), self._names(state), state)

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
        for slots in orders(mods):
            if self.evaluations >= self.budget:
                raise Budget
            self.evaluations += 1
            v = self.score(slots, exilus, options)
            if best is None or rank(v) > rank(best[0]):
                best = (v, slots)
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
        return [m for m, _ in sorted(moves, key=lambda s: order(self.key(s)))[:JOINT_MOVES]]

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

    def stages(self, state: State, fixed: int = 0, swaps: bool = True) -> list[Moves]:
        """The moves a climb stops on, in the order tried: single moves, then (with `swaps`)
        joint moves, then pair moves. A state none of them beats ends the climb."""
        out: list[Moves] = [lambda: self.moves(state, fixed, swaps)]
        if swaps:
            out += [lambda: self.joint_moves(state, fixed), lambda: self.pair_moves(state)]
        return out

    def improve(self, current: State, fixed: int = 0, swaps: bool = True) -> State:
        """Climbs from `current` to where no move helps; returns that state."""
        self.consider(current)
        while True:
            here = step = self.key(current)
            for stage in self.stages(current, fixed, swaps):
                step = self.step(here, stage())
                if step is not here:
                    break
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
        for key in sorted(fills, key=order):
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
            if better(key, step):
                step = key
        return step

    def result(
        self, status: Literal["optimal", "best_found"], state: State | None = None
    ) -> Result:
        """The best build, or `state` (already scored)."""
        if state is None:
            assert self.best is not None
            state = self.best[2]
        value, slots, exilus = self.cache[state]
        picks = tuple(c[i] for c, i in zip(self.choices, state[1], strict=True))
        return Result(slots, exilus, picks, value[0], status, self.evaluations)

    def _names(self, state: State) -> tuple[str, ...]:
        chosen, picks = state
        mods = sorted(self.pool[i].unique_name for i in chosen)
        options = [
            (o.name if (o := c[i]) is not None else "")
            for c, i in zip(self.choices, picks, strict=True)
        ]
        return (*mods, "|", *options)


def legal(mods: Sequence[Mod]) -> bool:
    """Fits the regular slots plus one exilus-capable mod, with no two of one family."""
    if len(mods) > REGULAR_SLOTS + 1 or sum(not m.exilus for m in mods) > REGULAR_SLOTS:
        return False
    return not families.clashes((m.unique_name, m.family) for m in mods)


def rank(value: tuple[float, float]) -> tuple[float, float]:
    return rounded(value[0]), rounded(value[1])


def order(key: Key) -> tuple[tuple[float, float], tuple[str, ...]]:
    """Sort key: best first, in `better`'s order."""
    (score, tie), names, _ = key
    return (-score, -tie), names


def better(a: Key, b: Key) -> bool:
    """Higher rounded score, then higher tie-break (G32); then the sorted uniqueNames, then
    the choices (G16)."""
    return a[0] > b[0] or (a[0] == b[0] and a[1] < b[1])
