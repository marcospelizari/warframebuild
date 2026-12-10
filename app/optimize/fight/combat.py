"""Combat score of one build against the representative enemies (PLAN R1, step 8b).

One timeline per (head, Bane faction) is shared by the enemies that have them;
`domain.combat.fight` then plays it against each enemy. A form aimed at heads hits each
enemy's own head spot (the body if it has none) with its head bonuses at max hit stacks, as
/calc ranks head DPS (G70); headshot-triggered bonuses only where there is a headshot spot.

With a `Horizon` (the search) a Bane faction no hit has a multiplier for shares the plain
timeline, and a timeline is first made to a shorter last shot: its events up to that shot
are the full one's, so a kill by then is the same outcome; the others are fought on longer
ones, the last the full timeline.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import NamedTuple

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import CAP_S, TYPES, Event, Outcome, Target, fight, geometric_mean
from app.domain.enemies.faction import Faction
from app.domain.mods.conditions import KillTimes
from app.domain.status.rules import StatusRules
from app.domain.weapons.headshot import Head
from app.gamedata.enemies import Enemy, FactionModifiers
from app.optimize.fight.conditions import Resolved, resolve
from app.optimize.fight.shooter import Shooter
from app.optimize.fight.timeline import Timeline


@dataclass(frozen=True)
class EnemyResult:
    enemy: Enemy
    outcome: Outcome  # the target's own fight
    crowd: float | None = None  # cost with area damage on the enemies around; None: one target
    around: tuple[tuple[float, float], ...] = ()  # (enemies, cost) of each group around it

    @property
    def cost(self) -> float:
        return self.outcome.cost if self.crowd is None else self.crowd


@dataclass(frozen=True)
class Combat:
    enemies: list[EnemyResult]
    factions: dict[str, float]  # mean cost per faction (G156)
    score: float  # geometric mean over the factions
    conditions: Resolved  # how conditional effects counted (on heads for aimed forms)
    kill_times: KillTimes | None = None  # kills from 0 stacks (`kill_stacks.clumped`)
    aimed: frozenset[str] = frozenset()  # factions whose kept fights aim at heads (G166)

    @property
    def overkill(self) -> float:
        """Mean overkill share at the kills: breaks ties at equal kill times (G32)."""
        return math.fsum(r.outcome.overkill for r in self.enemies) / max(1, len(self.enemies))


def timeline(lo: Shooter, enemy: Enemy, rules: StatusRules) -> list[Event]:
    """Damage events of `lo` against `enemy` (before its faction modifiers and defences)."""
    head, bane = group_key(lo, enemy)
    return Timeline(lo, resolve(lo, head is not None), head, bane, rules).events()


class Key(NamedTuple):
    """Enemies that share one timeline: the same head (None: body shots) and bane."""

    head: Head | None
    bane: Faction | None


def group_key(lo: Shooter, enemy: Enemy) -> Key:
    head = enemy.head if lo.mark is not None or lo.head_fill else None
    return Key(Head(head.multiplier, head.critical) if head else None, enemy.bane)


FULL_FROM = 8.0  # s: a first horizon this long goes straight to the full timeline
GROWTH = 3.0  # each retry's horizon over the last


@dataclass
class Horizon:
    """Early-stop state of one objective: the slowest kill of each timeline group at its last
    evaluation. It only decides how much work is wasted, never an outcome."""

    slowest: dict[Key, float] = field(default_factory=dict)  # s
    form: "Horizon | None" = None  # the form-start fights' own (G165)
    normal: "Horizon | None" = None  # the never-transmuting fights' own (G166)

    def first(self, key: Key) -> float:
        return 1.25 * self.slowest.get(key, CAP_S) + 0.3

    def of(self, form_start: bool) -> "Horizon":
        """A fight's: one from the Incarnon form's start keeps its own slowest kills."""
        if not form_start:
            return self
        if self.form is None:
            self.form = Horizon()
        return self.form

    def normal_only(self) -> "Horizon":
        """The fights of a gauge gun that never transmutes keep their own slowest kills."""
        if self.normal is None:
            self.normal = Horizon()
        return self.normal


def combat(
    lo: Shooter,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> Combat:
    modifiers = {f.faction: f.modifiers for f in factions}
    resolved: dict[bool, Resolved] = {}
    groups: dict[Key, list[int]] = {}
    for i, e in enumerate(enemies):
        key = group_key(lo, e)
        on_head = key[0] is not None
        if on_head not in resolved:
            resolved[on_head] = resolve(lo, on_head)
        bane = key[1]
        if (
            horizon
            and bane
            and all(bane not in h.faction_multiplier for h in resolved[on_head].shot.hits)
        ):
            key = Key(key.head, None)  # Bane enters only through these multipliers: same timeline
        groups.setdefault(key, []).append(i)
    outcomes: dict[int, Outcome] = {}
    for key, members in groups.items():
        targets = {i: fight_target(enemies[i], modifiers[enemies[i].faction]) for i in members}

        def make(until: float, key: Key = key) -> Timeline:
            return Timeline(lo, resolved[key.head is not None], *key, rules, until=until)

        found = _fight(make, targets, horizon.first(key) if horizon else CAP_S)
        if horizon:
            horizon.slowest[key] = max(
                o.ttk if o.ttk is not None else CAP_S for o in found.values()
            )
        outcomes |= found
    results = [EnemyResult(e, outcomes[i]) for i, e in enumerate(enemies)]
    aimed = lo.mark is not None
    return combined(results, resolved.get(aimed) or resolve(lo, aimed))


def combined(results: list[EnemyResult], conditions: Resolved) -> Combat:
    """Mean cost per faction, so the slowest kills weigh most (G156); geometric mean over
    the factions."""
    by_faction: dict[str, list[float]] = {}
    for r in results:
        by_faction.setdefault(r.enemy.faction, []).append(r.cost)
    scores = {f: math.fsum(c) / len(c) for f, c in sorted(by_faction.items())}
    return Combat(
        results, scores, geometric_mean(list(scores.values())) if scores else 0.0, conditions
    )


def _fight(
    make: Callable[[float], Timeline], targets: dict[int, Target], until: float
) -> dict[int, Outcome]:
    """Each target's outcome on the full timeline. A shorter timeline's events up to its last
    shot are the full one's (shots before a time decide everything at it), so a kill by then
    is kept; the Heat burn needs two shots to tell continuous from sparse."""
    out: dict[int, Outcome] = {}
    alive = list(targets)
    while until < FULL_FROM and alive:
        short = make(until)
        if len(short.times) < 2:
            break
        events, last = short.events(), short.last_shot
        rest = []
        for i in alive:
            o = fight(events, targets[i])
            if o.ttk is not None and o.ttk <= last:
                out[i] = o
            else:
                rest.append(i)
        alive, until = rest, until * GROWTH
    if alive:
        events = make(CAP_S).events()
        out |= {i: fight(events, targets[i]) for i in alive}
    return out


def fight_target(e: Enemy, mods: dict[DamageType, float]) -> Target:
    return Target(
        health=e.health,
        shield=e.shield,
        armor=e.armor,
        modifiers=tuple(mods.get(t, 1.0) for t in TYPES),
        toxin_bypasses_shield=e.toxin_bypasses_shield,
    )
