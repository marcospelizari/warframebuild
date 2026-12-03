"""Gun build objectives (PLAN G4): Max = damage per second on a neutral target (G80);
Recommended = combat score over every faction's representative enemies, faction builds over
one faction's (R1); Primer = the damage boost a burst gives follow-up hits (G49)."""

from collections.abc import Callable, Sequence

from app.domain.enemies.combat import neutral_dps
from app.domain.status.rules import StatusRules
from app.domain.weapons.headshot import Head
from app.gamedata.enemies import Enemy
from app.gamedata.store import GameData
from app.optimize.fight.combat import Combat, Horizon, combat
from app.optimize.fight.conditions import resolve
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.scoring.driver import cost_ranked, enemies_for
from app.optimize.scoring.primer import primed


def max_score(lo: Loadout, head: Head, rules: StatusRules) -> float:
    """Conditions held as mid-mission (G78); forms aimed at heads hit `head` (the reference
    head), body forms the body."""
    on_head = head if lo.mark is not None else None
    res = resolve(lo, on_head is not None)
    return neutral_dps(Timeline(lo, res, on_head, None, rules).events())


Objective = Callable[[Loadout], float]
RankedObjective = Callable[[Loadout], tuple[float, float]]  # objective, then its tie-break


def untied(objective: Objective) -> RankedObjective:
    """An objective with no tie-break of its own: ties go to the mod names (G16)."""
    return lambda lo: (objective(lo), 0.0)


def max_objective(data: GameData, enemies: Sequence[Enemy] = ()) -> Objective:
    """`enemies` unused: Max hits a neutral target (G80), no armor or shields to change."""
    ref = data.reference_head
    head = Head(ref.multiplier, critical=ref.critical)
    return lambda lo: max_score(lo, head, data.status_rules)


def combat_objective(data: GameData, faction: str | None = None) -> Objective:
    """1 / combat cost (higher is better) over every representative enemy, or `faction`'s."""
    ranked = combat_ranked(data, faction)
    return lambda lo: ranked(lo)[0]


def combat_ranked(data: GameData, faction: str | None = None) -> RankedObjective:
    return enemies_ranked(data, enemies_for(data, faction))


def enemies_objective(data: GameData, enemies: Sequence[Enemy]) -> Objective:
    """1 / combat cost over exactly `enemies`."""
    ranked = enemies_ranked(data, enemies)
    return lambda lo: ranked(lo)[0]


def enemies_ranked(data: GameData, enemies: Sequence[Enemy]) -> RankedObjective:
    """1 / combat cost over `enemies`; ties go to the target's overkill (G32)."""
    fought = list(enemies)
    horizon = Horizon()  # early stop: same outcomes, less timeline made
    return cost_ranked(lambda lo: combat_of(data, lo, fought, horizon), _overkill)


def _overkill(c: Combat) -> float:
    return c.overkill


def combat_of(
    data: GameData, lo: Loadout, enemies: list[Enemy], horizon: Horizon | None = None
) -> Combat:
    """The combat score's fights: over a crowd, one target on Single-target data (G100)."""
    if data.single_target:
        return combat(lo, enemies, data.factions, data.status_rules, horizon)
    return crowd_combat(lo, enemies, data.factions, data.status_rules, horizon)


def primer_objective(data: GameData, enemies: Sequence[Enemy] | None = None) -> Objective:
    """Extra follow-up damage the build's burst gives primed enemies (G49)."""
    fought = list(data.enemies if enemies is None else enemies)
    return lambda lo: primed(lo, fought, data.status_rules).score
