"""The build-search driver shared by guns and melee (PLAN G136). A weapon kind supplies only
what differs: its plan, its tasks, its loadout, its fight and its choice slots."""

from collections.abc import Callable, Generator, Sequence
from typing import Protocol

from app.domain.enemies.combat import combat_score
from app.gamedata.builds import SearchedBuild
from app.gamedata.enemies import Enemy
from app.gamedata.models import Arcane, Mod, Perk
from app.gamedata.store import GameData
from app.optimize.scoring import forma
from app.optimize.scoring.gate import settle
from app.optimize.search import Option, Result

Rank = tuple[float, float]  # objective, then its tie-break
Scorer = Callable[[list[Mod], Mod | None, tuple[Option, ...]], Rank]


def drive[T, F, R](plan: Generator[list[T], list[F], R], answer: Callable[[T], F]) -> R:
    """`plan`'s batches answered in order in this process; build-all answers the same batches
    in parallel."""
    batch = next(plan)
    while True:
        try:
            batch = plan.send([answer(t) for t in batch])
        except StopIteration as stop:
            done: R = stop.value
            return done


def enemies_for(data: GameData, faction: str | None) -> list[Enemy]:
    """Every representative enemy, or `faction`'s; none is an error."""
    enemies = [e for e in data.enemies if faction is None or e.faction == faction]
    if not enemies:
        raise ValueError(f"no representative enemies for {faction!r}")
    return enemies


class Fought(Protocol):
    @property
    def score(self) -> float: ...


def cost_ranked[L, C: Fought](
    fight: Callable[[L], C], tie: Callable[[C], float]
) -> Callable[[L], Rank]:
    """1 / combat cost; equal costs (kill times move in whole shots) go to the build that
    deals more damage at the killing events (`tie`, G32)."""

    def ranked(lo: L) -> Rank:
        c = fight(lo)
        return combat_score(c.score), tie(c)

    return ranked


def search_build(
    weapon: forma.Moddable,
    mods: Sequence[Mod],
    score: Scorer,
    budget: int,
    slots: Sequence[Sequence[Option]],
    starts: Sequence[Sequence[Mod]] = (),
    kept: SearchedBuild | None = None,
    seeds: Sequence[SearchedBuild] = (),
    changed: frozenset[str] = frozenset(),
) -> Result:
    """One build searched over `mods` and the choice `slots`; over capacity with any forma
    (Q6) scores 0, never chosen. `kept`: a stored build for the result gate (G108);
    `seeds`: builds to climb from first (G119); `changed`: put into the first seed (G170)."""

    def fitted(regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]) -> Rank:
        if not forma.fits(weapon, regular, exilus):
            return 0.0, 0.0
        return score(regular, exilus, picks)

    return settle(mods, fitted, budget, slots, starts, kept, seeds, changed)


def split_picks(picks: Sequence[Option]) -> tuple[Arcane | None, list[Perk]]:
    """Choice slots: the arcane, then one perk per EVO tier."""
    arcane = picks[0] if picks else None
    return (arcane if isinstance(arcane, Arcane) else None), [
        p for p in picks[1:] if isinstance(p, Perk)
    ]


def tier_options(perks: Sequence[Perk], keep: Callable[[Perk], bool]) -> list[list[Option]]:
    """One choice slot per EVO tier: none, or a perk `keep` accepts."""
    return [
        [None, *(p for p in perks if p.tier == tier and keep(p))]
        for tier in sorted({p.tier for p in perks})
    ]
