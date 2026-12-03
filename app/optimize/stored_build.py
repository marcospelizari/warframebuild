"""A searched build as stored (G18): mods, forma layout, combat costs, F8 `without`, and the
shard and aura advice beside it (G91)."""

from collections.abc import Sequence
from functools import partial
from typing import Literal

from app.domain.effects import DamageType
from app.gamedata.builds import Build
from app.gamedata.enemies import Enemy
from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize.advice import auras, shards
from app.optimize.scoring.forma import forma_layout, stored_forma
from app.optimize.scoring.objectives import Objective, combat_of, enemies_objective, max_objective
from app.optimize.scoring.searches import build_loadout
from app.optimize.search import Option, Result, rounded

Status = Literal["optimal", "best_found", "what_if"]


def stored_build(
    data: GameData,
    weapon: Weapon,
    r: Result,
    bonus: DamageType | None,
    enemies: Sequence[Enemy] | None,
    scope: list[str],
    status: Status | None = None,
    against: auras.Against | None = None,
    aura: bool = True,
) -> Build:
    """`enemies`: the combat build's scored enemies; None for Max and Primer. `against`: the
    build's objective over given enemies, what `without`, shards and auras re-score
    (default Max's, which ignores them, or the combat build's). `aura` False: none advised
    (Primer: an aura weakens enemies for every weapon, not through this gun's burst)."""
    costs: dict[str, float] = {}
    lo = build_loadout(data, weapon, r.mods, r.exilus, r.picks, bonus)
    scored = list(data.enemies if enemies is None else enemies)
    against = against or partial(max_objective, data)
    if enemies is not None:
        fought = combat_of(data, lo, scored).enemies
        costs = {x.enemy.unique_name: rounded(x.cost) for x in fought}
        against = partial(enemies_objective, data)
    objective = against(scored)
    arcane = r.picks[0] if r.picks else None
    return Build(
        mods=[m.unique_name for m in r.mods],
        exilus=r.exilus.unique_name if r.exilus else None,
        arcane=arcane.unique_name if isinstance(arcane, Arcane) else None,
        perks=[p.name for p in r.picks[1:] if isinstance(p, Perk)],
        score=rounded(r.score),
        status=status or r.status,
        search_scope=scope,
        evaluations=r.evaluations,
        forma=stored_forma(forma_layout(weapon, r.mods, r.exilus)),
        costs=costs,
        without=_without(data, weapon, r, bonus, objective),
        shards=shards.advice(lo, data.archon_shards, data.status_rules, objective),
        auras=auras.advice(lo, data.auras, scored, against) if aura else [],
        budget_capped=r.budget_capped,
    )


def _without(
    data: GameData, weapon: Weapon, r: Result, bonus: DamageType | None, objective: Objective
) -> dict[str, float]:
    """F8: the score with each mod, the exilus and the arcane removed, the rest kept."""

    def score(mods: Sequence[Mod], exilus: Mod | None, picks: tuple[Option, ...]) -> float:
        return rounded(objective(build_loadout(data, weapon, list(mods), exilus, picks, bonus)))

    out = {
        m.unique_name: score([x for x in r.mods if x is not m], r.exilus, r.picks) for m in r.mods
    }
    if r.exilus:
        out[r.exilus.unique_name] = score(r.mods, None, r.picks)
    if r.picks and isinstance(r.picks[0], Arcane):
        out[r.picks[0].unique_name] = score(r.mods, r.exilus, (None, *r.picks[1:]))
    return out
