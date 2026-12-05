"""Damage events of one build over the fight (PLAN R1, steps 8b/8c).

Expected-value model: every shot of a build is the same, so procs per shot are expected
counts and debuff stacks are those counts over each debuff's window. Conditional effects come
resolved (`fight.conditions`); the Galvanized bonus follows the target's status types.
An Incarnon gun switches between its normal form and its Incarnon Form (`timeline.cycle`):
one timeline per stretch in one form, chained by `before` and `after`, each keeping the
procs, debuffs, Heat burn, Blast stacks and sniper combo of the ones before it (`_pooled`).
Damage is summed per moment in a `timeline.table.Table`.
"""

import math
from dataclasses import dataclass, field, replace

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus, with_direct_bonus
from app.domain.damage.hit import ModdedHit
from app.domain.enemies.combat import CAP_S, Event
from app.domain.enemies.faction import Faction
from app.domain.status.blast import BlastStack, blast_proc
from app.domain.status.debuffs import Stacking, armor_kept
from app.domain.status.dot import Dot, DotProc, dot_seed, dot_tick, dot_ticks
from app.domain.status.rules import POOLED, StatusRules
from app.domain.weapons.class_mechanics import beam_level
from app.domain.weapons.fire_rate import shot_times
from app.domain.weapons.headshot import Head
from app.domain.weapons.kinds import ShotType
from app.optimize.fight.conditions import Resolved
from app.optimize.fight.head import head_args
from app.optimize.fight.shooter import Shooter, sniper_combo
from app.optimize.fight.shot import Shot
from app.optimize.fight.timeline.cycle import Stretch, cycle
from app.optimize.fight.timeline.heat_burn import (
    Burns,
    Heat,
    HeatHit,
    burns,
    burns_by_shot,
    joined,
    strip_at,
)
from app.optimize.fight.timeline.landed import (
    TAU,
    Landed,
    at_cap,
    landed,
    mixed,
)
from app.optimize.fight.timeline.pooled import pooled
from app.optimize.fight.timeline.procs import Procs, missed_per_shot, part_procs
from app.optimize.fight.timeline.split_plan import SplitPlan, split_plan
from app.optimize.fight.timeline.table import Debuffs, Table

HEAT, BLAST = DamageType.HEAT, DamageType.BLAST


@dataclass
class Timeline:
    lo: Shooter
    res: Resolved
    head: Head | None
    bane: Faction | None
    rules: StatusRules
    until: float = CAP_S  # last shot time; a primer stops early (G49)
    shots: tuple[float, ...] | None = None  # shot times to use instead of the loadout's
    before: "Timeline | None" = None  # the stretch in the other form just before this one
    table: Table = field(default_factory=Table)  # damage per moment
    # Set from the fields above in `__post_init__`:
    shot: Shot = field(init=False)
    window: dict[DamageType, float] = field(init=False)  # base status duration per type, s
    dots: dict[DamageType, Dot] = field(init=False)
    times: list[float] = field(init=False)  # shot times
    own: list[Procs] = field(init=False)  # each shot part's own procs per shot
    duration: float = field(init=False)  # status duration factor
    landed: Landed = field(init=False)  # procs on the target
    split: SplitPlan | None = field(init=False, default=None)  # split procs (`status.split`)
    procs: dict[DamageType, float] = field(init=False)
    burns: Burns = field(init=False)
    debuff_rules: tuple[Stacking, ...] = field(init=False)  # Corrosive, Viral, Magnetic
    after: "Timeline | None" = field(init=False, repr=False, compare=False)  # the next stretch
    # Set by `events`:
    heat: Heat = field(init=False, default_factory=list)
    ticking: dict[DamageType, list[DotProc]] = field(init=False, default_factory=dict)
    blast_stacks: list[BlastStack] = field(init=False, default_factory=list)
    blast_fuses: list[float] = field(init=False, default_factory=list)  # s, each stack's
    blast_cap: int = field(init=False)
    combo_hits: float = field(init=False, default=0.0)  # sniper combo hits so far

    def __post_init__(self) -> None:
        self.shot, rules = self.res.shot, self.rules
        if self.shot.hits:
            self.rules = self.rules.with_extra_stacks(self.shot.hits[0].stack_cap_bonus)
        self.window = {t: r.duration_s for t, r in self.rules.types.items()}  # base, s
        self.dots = {t: r.dot for t, r in self.rules.types.items() if r.dot is not None}
        plan = None if self.shots is not None else cycle(self.lo, self.res, self.until, self.head)
        f, own = self.shot, self.shots if plan is None else plan.form
        self.times = shot_times(f.firing, f.rate_factor, self.until) if own is None else list(own)
        if plan and plan.lead_in:  # normal-form shots that fill the gauge first
            self.before = self._stretch(plan.lead_in, rules, None)
            self.before.after = self
        self.own = self._own(self.shot.hits)
        self.duration = 1 + self.shot.hits[0].status_duration if self.shot.hits else 1.0
        self.landed = self._landed()
        self.procs = self.landed.procs
        heat = self._split()
        life = self.window[HEAT] * self.duration
        if heat is None:
            self.burns = burns(self.times, self.procs.get(HEAT, 0.0), life, self.duration)
        else:
            self.burns = burns_by_shot(self.times, heat, life, self.duration)
        if self.before is not None:
            self.burns = joined(self.before.burns, self.burns)
        self.blast_cap = self.rules.blast.cap
        stacking = self.rules.stacking
        self.debuff_rules = tuple(
            stacking(t) for t in (DamageType.CORROSIVE, DamageType.VIRAL, DamageType.MAGNETIC)
        )
        self.after, prev = None, self
        for stretch in plan.after if plan else ():
            prev.after = self._stretch(stretch, rules, prev)
            prev = prev.after

    def _own(self, hits: list[ModdedHit]) -> list[Procs]:
        parts = zip(hits, self.lo.parts, strict=True)
        return [
            part_procs(h, a, self.lo.mark, self.head, self.shot, self.res.forced)
            for h, (_, a) in parts
        ]

    def _landed(self) -> Landed:
        """Procs on the target, with Tau's boost when this or an earlier stretch applies Tau."""
        b, hits = self.before, self.shot.hits
        missed = missed_per_shot(hits, self.own)
        tau = self.rules.stacking(TAU), self.window[TAU] * self.duration
        if not (any(o.total.get(TAU) for o in self.own) or (b and b.landed.bonus)):
            return landed(self.times, self.own, None, (missed, {}), tau, None)
        top = self._own([at_cap(h) for h in hits])
        stacks = (lambda t: b.stacks(TAU, t)) if b else None
        return landed(self.times, self.own, top, (missed, missed_per_shot(hits, top)), tau, stacks)

    def _split(self) -> list[float] | None:
        """Adds split procs to `landed`; each shot's Heat procs when split procs add Heat."""
        plan = split_plan(self.shot.hits, self.lo.parts, self.res.forced, self.times, self.stacks)
        if plan is None:
            return None
        self.split = plan
        self.landed = replace(self.landed, split=plan.split)
        return plan.heat(self.procs.get(HEAT, 0.0))

    def _stretch(self, s: Stretch, rules: StatusRules, before: "Timeline | None") -> "Timeline":
        return type(self)(s.lo, s.res, s.head, self.bane, rules, self.until, s.times, before=before)

    def chain(self) -> "list[Timeline]":
        """The fight's stretches in time order, this one among them."""
        first = self
        while first.before is not None:
            first = first.before
        out = [first]
        while out[-1].after is not None:
            out.append(out[-1].after)
        return out

    @property
    def last_shot(self) -> float:
        """The fight's last shot, in whichever form fired it."""
        return max(p.times[-1] for p in self.chain() if p.times)

    def events(self) -> list[Event]:
        parts = [p for p in self.chain() if p.times]
        if not parts:  # never fires (fire-rate factor at or below 0): no damage
            return []
        for p in parts:  # in time order: each carries on from the one before
            p._fill()
            if p is not self:
                self.table.merge(p.table)
        pooled(self, parts)
        return self.table.events(self.debuffs_at)

    def _fill(self) -> None:
        hits, parts = self.shot.hits, self.lo.parts
        first = self.lo.parts[0].attack
        ramp = first.beam_ramp_start if first else self.lo.beam_ramp_start
        level, last = ramp or 1.0, 0.0  # beam damage share; time of the previous shot
        interval = 1 / self.shot.rate
        rules = self.rules
        puncture, cold = rules.stacking(DamageType.PUNCTURE), rules.stacking(DamageType.COLD)
        heat: Heat = []
        blast: list[BlastStack] = []
        combo_hits = self.before.combo_hits if self.before else 0.0  # the gun's (Sniper_Rifle:37)
        top = self._own([at_cap(h) for h in hits]) if self.landed.bonus else None
        for i, t in enumerate(self.times):
            owns = (
                [mixed(o, h, self.landed.bonus[i]) for o, h in zip(self.own, top, strict=True)]
                if top
                else self.own
            )
            if self.split and self.split.on[i]:
                extra = self.split.owns[self.split.on[i]]
                owns = [o.plus(x.normal) for o, x in zip(owns, extra, strict=True)]
            if ramp is not None:  # on target while firing; reloads are time off it
                off = max(0.0, t - last - interval)
                level = beam_level(ramp, level, t - last - off, off)
                last = t
            punct = self.stacks(DamageType.PUNCTURE, t)
            chill = self.stacks(DamageType.COLD, t)
            types = self.status_types_at(t) if self.res.direct else 0.0
            for base, (_, attack), own in zip(hits, parts, owns, strict=True):
                args = head_args(attack, self.lo.mark) if self.lo.mark else None
                direct = attack is None or attack.shot_type != ShotType.AOE
                behaviour = attack.direct_bonus if attack else DirectBonus.ADDING
                hit = with_direct_bonus(base, behaviour, self.res.direct * types) if types else base
                if direct:
                    combo_hits += hit.multishot
                on_head = self.head if args is not None else None
                target_add, target = hit.target_bonus(chill)
                factor = (sniper_combo(self.lo, combo_hits) if direct else 1.0) * hit.hit_factor(
                    self.bane,
                    on_head,
                    flat=bool(args and args.flat),
                    extra_bonus=args.extra_bonus if args else 0.0,
                    extra_factor=args.extra_factor if args else 0.0,
                    chance_add=puncture.value(punct) if direct else 0.0,
                    damage_add=(cold.value(chill) if direct else 0.0) + target_add,
                )
                if ramp is not None:
                    factor *= level  # one target from the first tick (V10)
                for dt, v in hit.damage.items():  # the target factor scales the hit, not DoT
                    self._add(t, dt, v * hit.multishot * factor * target, cinematic=hit.cinematic)
                seed = dot_seed(hit.modded_base, factor)  # Bane already in `factor`
                bane = hit.faction_multiplier.get(self.bane, 1.0) if self.bane else 1.0
                for dt, p, ratio in own.seeded():
                    if (dot := self.dots.get(dt)) is None:
                        continue
                    s = seed * ratio
                    bonus = hit.element_bonus.get(dt, 0.0)
                    status = hit.status_damage + hit.type_status_damage.get(dt, 0.0)
                    tick = dot_tick(dot, s, dt, bonus, bane, status)
                    if dt in POOLED:
                        heat.append(HeatHit(t, p * s, p, tick / (s + 1)))
                        continue
                    n, f = dot_ticks(dot, self.window[dt], hit.status_duration), tick / (s + 1)
                    self.ticking.setdefault(dt, []).append(DotProc(t, p * s * f, p, p * f, n))
                if own.total.get(DamageType.BLAST):
                    stack = blast_proc(
                        rules.blast, hit.modded_base, factor, bane, hit.status_damage
                    )
                    blast.append(BlastStack(t, own.total[DamageType.BLAST], stack))
        self.heat, self.combo_hits = heat, combo_hits
        self.blast_stacks = blast  # per shot part

    def stacks(self, dt: DamageType, t: float) -> float:
        """Expected live procs of `dt` on the target at `t`, earlier stretches' included."""
        own = self.landed.live(dt, t, self.window[dt] * self.duration)
        b = self.before  # procs the stretch before left on the target
        return own if b is None else own + b.stacks(dt, t)

    def status_types_at(self, t: float) -> float:
        """Expected status types on the target for Galvanized-style bonuses: each type counts
        with the chance at least one proc of it is live; the bonus applies on the hits after
        the one that procs (Galvanized_Aptitude:42)."""
        return math.fsum(1 - miss for miss in self._missed_at(t).values())

    def _missed_at(self, t: float) -> dict[DamageType, float]:
        """Chance no proc of each type is live at `t`, earlier stretches' shots included."""
        out = {
            dt: self.landed.missed_at(dt, t, self.window[dt] * self.duration)
            for dt in self.landed.types
        }
        for dt, miss in self.before._missed_at(t).items() if self.before else ():
            out[dt] = out.get(dt, 1.0) * miss
        return out

    def _add(
        self, t: float, dt: DamageType, v: float, *, slash: bool = False, cinematic: bool = False
    ) -> None:
        if t > CAP_S or not v:
            return
        unarmored = cinematic or (slash and dt == DamageType.SLASH)  # bleed: Cinematic damage
        self.table.add(t, dt, v, unarmored)

    def debuffs_at(self, t: float) -> Debuffs:
        """The target's debuffs at `t` from the shots of this stretch and those before it; the
        last stretch counts them all."""
        if self.after is not None:
            return self.after.debuffs_at(t)
        corrosive, viral, magnetic = self.debuff_rules
        c = self.stacks(DamageType.CORROSIVE, t)
        v = self.stacks(DamageType.VIRAL, t)
        m = self.stacks(DamageType.MAGNETIC, t)
        return Debuffs(
            armor_kept(corrosive, c, self._heat_strip(t)),
            1 + viral.value(v),
            1 + magnetic.value(m),
        )

    def _heat_strip(self, t: float) -> float:
        own = strip_at(self.burns, self.rules.heat_strip, t) if self.burns.starts else 0.0
        b = self.before
        return own if b is None else max(own, b._heat_strip(t))
