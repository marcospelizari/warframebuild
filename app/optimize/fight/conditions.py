"""Conditional effects of a build resolved to bonuses (PLAN R2, G78).

Two passes: the first shot counts what needs no rate (unconditional, aiming, kill stacks,
headshot hit stacks at max on a head); its steady-state trigger rates (reloads included)
then set the stacks of the hit-, status-, reload- and first-shot-triggered effects. Rates
are not re-derived from the second pass (stated in /calc). Kill stacks follow the
fight's kill times (G154), at max without them.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from app.domain.damage.crit import non_crit_chance
from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import Bonus
from app.domain.mods.conditions import (
    CAST,
    HEAD_HIT,
    NEVER,
    FightState,
    applies,
    first_shot_share,
    magazine_stacks,
    reload_uptime,
    steady_stacks,
    value_at,
)
from app.domain.mods.effects import HEAD_KILL, Effect, Operation, Stat, Trigger
from app.domain.mods.stats import value_for
from app.domain.weapons.fire_rate import reload_cycle, shooting_share, shots_per_magazine
from app.gamedata.models import Effects
from app.optimize.fight.head import head_args
from app.optimize.fight.shooter import Shooter
from app.optimize.fight.shot import Shot, own_procs

_PROCS = frozenset({Stat.FORCED_PROC, Stat.SPLIT_PROC})  # procs the timeline adds per shot


@dataclass(frozen=True)
class Rates:
    """Triggers per second in steady state."""

    shots: float
    hits: float
    crits: float
    plain: float  # hits that neither crit nor proc a status
    procs: dict[DamageType, float]
    reload_cycle: float | None
    first_shot: float  # share of shots that open a magazine
    magazine: int | None  # shots per magazine; None: never reloads

    def of(self, e: Effect) -> float:
        w = e.when
        if w.trigger == Trigger.ON_FIRE:
            return self.shots
        if w.trigger == Trigger.ON_HIT:
            return self.hits
        if w.trigger == Trigger.ON_CRIT:
            return self.crits
        if w.trigger == Trigger.ON_NONCRIT_NO_STATUS:
            return self.plain
        if w.trigger == Trigger.ON_STATUS:
            if w.trigger_damage_type is None:
                return math.fsum(self.procs.values())
            return self.procs.get(w.trigger_damage_type, 0.0)
        return 0.0


class Held(NamedTuple):
    """An entry whose stacks are held at their expected count in a fight."""

    entry: str
    stacks: float  # expected
    max_stacks: int


@dataclass(frozen=True)
class Resolved:
    shot: Shot
    bonuses: tuple[Bonus, ...]  # the second pass's, conditional ones at their stacks
    direct: float  # Galvanized-style bonus per status type on the target
    # Forced and split procs of mods (Hunter Munitions, Internal Bleeding, Primary Debilitate)
    forced: tuple[Effect, ...]
    needs_kills: tuple[str, ...]  # entries counted at max kill stacks (no kill rate)
    needs_casts: tuple[str, ...]  # entries counted at max ability-cast stacks
    held: tuple[Held, ...]
    inactive: tuple[str, ...]  # entries with an effect whose condition a fight never meets


def resolve(lo: Shooter, on_head: bool, weakness: DamageType | None = None) -> Resolved:
    """`on_head`: the shots land on a headshot spot (forms aimed at heads only); `weakness`:
    the target faction's weakness element (`Stat.WEAKNESS_ELEMENT`; None: left out)."""
    on_head = on_head and lo.mark is not None
    entries = lo.aimed() if lo.mark else lo.named
    first = _Pass(lo, on_head, None, entries, weakness)
    rates = _rates(lo, lo.shot(first.bonuses), on_head)
    full = _Pass(lo, on_head, rates, entries, weakness)
    return Resolved(
        shot=lo.shot(full.bonuses),
        bonuses=tuple(full.bonuses),
        direct=math.fsum(full.direct),
        forced=tuple(full.forced),
        needs_kills=tuple(full.needs_kills),
        needs_casts=tuple(full.needs_casts),
        held=tuple(full.held),
        inactive=tuple(full.inactive),
    )


class _Pass:
    def __init__(
        self,
        lo: Shooter,
        on_head: bool,
        rates: Rates | None,
        entries: Sequence[tuple[str, Effects]],
        weakness: DamageType | None = None,
    ) -> None:
        self.lo, self.on_head, self.rates = lo, on_head, rates
        self.weakness = weakness
        self.kills = lo.kill_triggers
        self.kill_times = lo.kill_times
        self.state = fight_state(
            lo.kill_triggers,
            lo.mark is not None,
            on_head,
            rates is not None,
            lo.kill_times is not None,
        )
        self.bonuses: list[Bonus] = []
        self.direct: list[float] = []
        self.forced: list[Effect] = []
        self.needs_kills: list[str] = []
        self.needs_casts: list[str] = []
        self.held: list[Held] = []
        self.inactive: list[str] = []
        for name, entry in entries:
            for e in entry.effects:
                self._add(name, e)

    def _add(self, name: str, e: Effect) -> None:
        if e.when.while_aiming and not self.state.aiming:
            return
        if e.stat == Stat.WEAKNESS_ELEMENT:
            if self.weakness is None:
                return
            e = e.model_copy(update={"damage_type": self.weakness})
        if e.stat in _PROCS and e.when.trigger != Trigger.ALWAYS:
            if applies(e, self.state):
                self.forced.append(e)
            return
        stacks = self._stacks(e)
        self._note(name, e, stacks)
        if stacks <= 0:
            return
        value = value_at(value_for(e, self.lo.value_class), e.operation, stacks)
        if e.stat == Stat.DIRECT_DAMAGE:
            self.direct.append(value)
        else:
            self.bonuses.append(Bonus(e, value))

    def _stacks(self, e: Effect) -> float:
        w, top = e.when, e.per.max_stacks
        if not applies(e, self.state):
            return 0.0
        if w.trigger == Trigger.ALWAYS:
            return 1.0
        if w.trigger in self.state.full:
            return float(top)
        if w.trigger in self.kills:
            assert self.kill_times is not None  # timed kill trigger
            return self.kill_times.stacks(w.duration_s, top, w.chance, w.trigger in HEAD_KILL)
        assert self.rates is not None  # a rated trigger
        if w.trigger == Trigger.FIRST_SHOT:
            return self.rates.first_shot
        if w.trigger == Trigger.ON_RELOAD:
            # A buff with no duration lasts the mission: every reload adds a stack (Fresh
            # Havoc); none yet at the Start of a fight (owner, 2026-11-29).
            if w.duration_s is None and self.lo.fight_start:
                return 0.0
            up = reload_uptime(w.duration_s, self.rates.reload_cycle)
            return up * top if w.duration_s is None else up
        if w.trigger == Trigger.ON_NONCRIT:
            # Only the non-crit branch itself is modelled: value = the expected factor there.
            instant = w.duration_s is None and e.stat == Stat.DAMAGE
            return w.chance if instant and e.operation == Operation.MULTIPLY else 0.0
        r = self.rates
        if w.resets_on_reload and w.duration_s is None and r.magazine and r.shots > 0:
            return magazine_stacks(r.of(e) * w.chance / r.shots, r.magazine, top)
        return steady_stacks(r.of(e), w.duration_s, top, w.chance)

    def _note(self, name: str, e: Effect, stacks: float) -> None:
        t = e.when.trigger
        if t == Trigger.ALWAYS or self.rates is None:
            return
        if t in self.kills and self.kill_times is None and stacks > 0:
            _once(self.needs_kills, name)
        elif t in CAST and stacks > 0:
            _once(self.needs_casts, name)
        elif not applies(e, self.state):
            _once(self.inactive, name)
        elif (
            t in self.state.rated
            and t != Trigger.ON_NONCRIT
            and all(n != name for n, _, _ in self.held)
        ):
            self.held.append(Held(name, stacks, e.per.max_stacks))


def met_kills(kills: frozenset[Trigger], aiming: bool) -> frozenset[Trigger]:
    """The kill triggers a shooter's kills meet: head kills only when aimed at heads."""
    return frozenset(t for t in kills if t not in HEAD_KILL or aiming)


def adapts(lo: Shooter) -> bool:
    """The build has an element that follows the target's weakness (`Stat.WEAKNESS_ELEMENT`)."""
    return any(e.stat == Stat.WEAKNESS_ELEMENT for _, x in lo.named for e in x.effects)


def kill_triggered(entries: Iterable[Effects], kills: frozenset[Trigger]) -> bool:
    """An entry has an effect one of `kills` triggers."""
    return any(e.when.trigger in kills for x in entries for e in x.effects)


def fight_state(
    kills: frozenset[Trigger],
    aiming: bool,
    on_head: bool,
    rated: bool,
    timed: bool = False,
) -> FightState:
    """Kill triggers the shooter's kills meet (head kills only when aimed at heads) follow
    the fight's kill times in both passes (`timed`), at max without them; ability casts at
    max (G106), head-hit triggers only on a head; every other trigger but `NEVER` follows
    the trigger rates once they are known (`rated`)."""
    met = met_kills(kills, aiming)
    full = (frozenset() if timed else met) | CAST
    full |= HEAD_HIT if on_head else frozenset()
    off = {Trigger.ALWAYS} | NEVER | HEAD_HIT | kills | CAST
    others = frozenset(t for t in Trigger if t not in off) if rated else frozenset()
    return FightState(
        aiming=aiming,
        full=full,
        rated=others | (met if timed else frozenset()),
    )


def _once(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)


def _rates(lo: Shooter, shot: Shot, on_head: bool) -> Rates:
    shots = shot.rate * shooting_share(shot.firing, shot.rate)
    hits, crits, plain = [], [], []
    procs: dict[DamageType, float] = {}
    for hit, (_, attack) in zip(shot.hits, lo.parts, strict=True):
        args = head_args(attack, lo.mark) if lo.mark and on_head else None
        weak_point = args is not None and not args.flat
        miss = non_crit_chance(hit.head_critical_chance if weak_point else hit.critical_chance)
        n = shots * hit.multishot
        hits.append(n)
        crits.append(n * (1 - miss))
        if not (attack and attack.forced_procs):
            plain.append(n * miss * max(0.0, 1 - hit.status_chance))
        for dt, p in own_procs(hit, attack).items():
            procs[dt] = procs.get(dt, 0.0) + shots * p
    return Rates(
        shots=shots,
        hits=math.fsum(hits),
        crits=math.fsum(crits),
        plain=math.fsum(plain),
        procs=procs,
        reload_cycle=reload_cycle(shot.firing, shot.rate),
        first_shot=first_shot_share(shots_per_magazine(shot.firing)),
        magazine=shots_per_magazine(shot.firing),
    )
