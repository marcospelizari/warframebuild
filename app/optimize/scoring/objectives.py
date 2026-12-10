"""Gun build objectives (PLAN G4): Max = damage per second on a neutral target (G80);
Recommended = combat score over every faction's representative enemies, faction builds over
one faction's (R1); Primer = the damage boost a burst gives follow-up hits (G49)."""

from collections.abc import Callable, Sequence
from dataclasses import replace

from app.domain.enemies.combat import neutral_dps
from app.domain.mods.conditions import KillTimes
from app.domain.status.rules import StatusRules
from app.domain.weapons.headshot import Head
from app.gamedata.enemies import Enemy
from app.gamedata.store import GameData
from app.optimize.fight.combat import Combat, Horizon, combat
from app.optimize.fight.conditions import resolve
from app.optimize.fight.crowd import crowd_combat
from app.optimize.fight.kill_stacks import Fight, clumped, kill_stacked, off_clock, per_faction
from app.optimize.fight.loadout import Loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.fight.timeline.cycle import form_share, never_transmuting
from app.optimize.scoring.driver import cost_ranked, enemies_for
from app.optimize.scoring.primer import primed


def max_score(lo: Loadout, head: Head, rules: StatusRules) -> float:
    """Conditions held as mid-mission (G78); forms aimed at heads hit `head` (the reference
    head), body forms the body; weak-point gauge fills hit `head` too."""
    on_head = head if lo.mark is not None or lo.head_fill else None
    res = resolve(lo, on_head is not None)
    return neutral_dps(Timeline(lo, res, on_head, None, rules).events())


Objective = Callable[[Loadout], float]
RankedObjective = Callable[[Loadout], tuple[float, float]]  # objective, then its tie-break


def untied(objective: Objective) -> RankedObjective:
    """An objective with no tie-break of its own: ties go to the mod names (G16)."""
    return lambda lo: (objective(lo), 0.0)


def max_objective(data: GameData, enemies: Sequence[Enemy] = ()) -> Objective:
    """`enemies` unused: Max hits a neutral target (G80), no armor or shields to change.
    Kill stacks at the Recommended crowd's kill times, unless `lo` sets them (G154)."""
    run = _max_run(data)
    return lambda lo: run(lo, False)[0]


def _max_run(data: GameData) -> Callable[[Loadout, bool], tuple[float, KillTimes | None]]:
    """Max and the kill times it scored at; with `schedule`, `lo`'s kill times from 0 stacks
    even when no kill-stack effect needs them (None when `lo` sets them)."""
    ref = data.reference_head
    head = Head(ref.multiplier, critical=ref.critical)
    every = enemies_for(data, None)

    def run(lo: Loadout, schedule: bool) -> tuple[float, KillTimes | None]:
        stacked = lo.kill_times is None and kill_stacked(lo)
        own = lo.kill_times is None and (stacked or schedule)
        times = kill_schedule(data, lo, every) if own else None
        scored = replace(lo, kill_times=times) if stacked else lo
        return max_score(scored, head, data.status_rules), times

    return run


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
    run = _combat_run(data, enemies)
    return lambda lo: run(lo)[0]


def _combat_run(
    data: GameData, enemies: Sequence[Enemy]
) -> Callable[[Loadout], tuple[tuple[float, float], Combat]]:
    """`enemies_ranked`'s rank and the fights it came from."""
    fought = list(enemies)
    horizon = Horizon()  # early stop: same outcomes, less timeline made
    ranked = cost_ranked(lambda c: c, _overkill)

    def run(lo: Loadout) -> tuple[tuple[float, float], Combat]:
        c = combat_of(data, lo, fought, horizon)
        return ranked(c), c

    return run


def _overkill(c: Combat) -> float:
    return c.overkill


def combat_of(
    data: GameData, lo: Loadout, enemies: list[Enemy], horizon: Horizon | None = None
) -> Combat:
    """The combat score's fights: over a crowd, one target on Single-target data (G100).
    Kill stacks at `lo`'s kill times; without them, over its own kills from 0 stacks
    (`clumped`, G155); off the clock, an Incarnon gauge form's cycle average (G165).
    Transmuting is the player's choice: a gauge gun's fights are also fought in the normal
    form alone, aimed as its gauge-filling shots, and each faction keeps its lower cost
    (`per_faction`, G166)."""

    def fights(track: Horizon | None) -> Fight:
        def fight(x: Loadout, fought: list[Enemy]) -> Combat:
            h = track.of(x.form_start) if track is not None else None
            if data.single_target:
                return combat(x, fought, data.factions, data.status_rules, h)
            return crowd_combat(x, fought, data.factions, data.status_rules, h)

        return fight

    def run(x: Loadout, fight: Fight) -> Combat:
        if x.kill_times is not None:
            return off_clock(x, enemies, fight)
        return clumped(x, enemies, fight)

    def aimed(x: Loadout, c: Combat) -> Combat:
        return replace(c, aimed=frozenset(c.factions) if x.mark is not None else frozenset())

    cycled = aimed(lo, run(lo, fights(horizon)))
    if form_share(lo) is None:
        return cycled
    alone = never_transmuting(lo)
    track = horizon.normal_only() if horizon is not None else None
    return per_faction(cycled, aimed(alone, run(alone, fights(track))))


# A build's rank and the kill times from 0 stacks its fights made, from one run (G155)
Scheduled = Callable[[Loadout], tuple[tuple[float, float], KillTimes]]


def max_scheduled(data: GameData) -> Scheduled:
    """`untied(max_objective(data))` (the same `_max_run`) with its schedule, made once."""
    run = _max_run(data)

    def scheduled(lo: Loadout) -> tuple[tuple[float, float], KillTimes]:
        score, times = run(replace(lo, kill_times=None), True)
        assert times is not None  # scheduled: `lo` sets none
        return (score, 0.0), times

    return scheduled


def combat_scheduled(data: GameData, faction: str | None = None) -> Scheduled:
    """`combat_ranked(data, faction)` (the same `_combat_run`) with its fights' kill times:
    one `clumped` run."""
    run = _combat_run(data, enemies_for(data, faction))

    def scheduled(lo: Loadout) -> tuple[tuple[float, float], KillTimes]:
        rank, c = run(replace(lo, kill_times=None))
        assert c.kill_times is not None  # set by `clumped`
        return rank, c.kill_times

    return scheduled


def kill_schedule(data: GameData, lo: Loadout, enemies: Sequence[Enemy]) -> KillTimes:
    """`lo`'s kill times over `enemies` from 0 stacks."""
    times = combat_of(data, replace(lo, kill_times=None), list(enemies)).kill_times
    assert times is not None  # set by `clumped`
    return times


def primer_objective(data: GameData, enemies: Sequence[Enemy] | None = None) -> Objective:
    """Extra follow-up damage the build's burst gives primed enemies (G49)."""
    fought = list(data.enemies if enemies is None else enemies)
    return lambda lo: primed(lo, fought, data.status_rules).score
