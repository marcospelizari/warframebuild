"""Damage events of one build over the fight (PLAN R1, steps 8b/8c).

Expected-value model: every shot of a build is the same, so procs per shot are expected
counts and debuff stacks are those counts over each debuff's window. Conditional effects come
resolved (`optimize.conditions`); the Galvanized bonus follows the target's status types.
An Incarnon Form whose charges run out goes on as its normal form (`optimize.revert`), a
second timeline that keeps the procs, debuffs, Heat burn, Blast stacks and sniper combo the
form left (`_pooled`).
"""

import math
from dataclasses import dataclass, field

from app.domain.class_mechanics import beam_level, sniper_combo_multiplier
from app.domain.combat import CAP_S, INDEX, TYPES, Event
from app.domain.debuffs import armor_kept
from app.domain.direct_bonus import DirectBonus
from app.domain.effects import DamageType, Faction
from app.domain.fire_rate import shot_times
from app.domain.headshot import Head
from app.domain.hit import ModdedHit, with_direct_bonus
from app.domain.status import blast_hits, blast_proc, dot_events, dot_seed, dot_tick, dot_ticks
from app.domain.status_rules import ONE_CLOCK, POOLED, SHARED_TICK, StatusRules
from app.gamedata.models import AOE
from app.optimize.conditions import Resolved
from app.optimize.head import head_args
from app.optimize.heat_burn import Heat, HeatHits, burns, joined, pooled_ticks, strip_at
from app.optimize.landed import TAU, TIME_EPS, Landed, at_cap, landed, mixed
from app.optimize.procs import Procs, missed_per_shot, part_procs
from app.optimize.revert import reverted
from app.optimize.shooter import Shooter

HEAT, BLAST = DamageType.HEAT, DamageType.BLAST


@dataclass(frozen=True)
class Debuffs:
    armor_kept: float  # share of armor left after strips
    viral: float  # health damage factor
    magnetic: float  # shield damage factor


@dataclass
class Timeline:
    lo: Shooter
    res: Resolved
    head: Head | None
    bane: Faction | None
    rules: StatusRules
    until: float = CAP_S  # last shot time; a primer stops early (G49)
    shots: tuple[float, ...] | None = None  # shot times to use instead of the loadout's
    before: "Timeline | None" = None  # the Incarnon Form this normal form reverted from
    armored: dict[int, list[float]] = field(default_factory=dict)
    unarmored: dict[int, list[float]] = field(default_factory=dict)
    exact: dict[int, float] = field(default_factory=dict)  # merge key -> first event time

    def __post_init__(self) -> None:
        self.shot, rules = self.res.shot, self.rules
        if self.shot.hits:
            self.rules = self.rules.with_extra_stacks(self.shot.hits[0].stack_cap_bonus)
        self.window = {t: r.duration_s for t, r in self.rules.types.items()}  # base, s
        self.dots = {t: r.dot for t, r in self.rules.types.items() if r.dot is not None}
        self.times = (
            list(self.shots)
            if self.shots is not None
            else shot_times(self.shot.firing, self.shot.rate_factor, self.until)
        )
        self.own = self._own(self.shot.hits)
        self.duration = 1 + self.shot.hits[0].status_duration if self.shot.hits else 1.0
        self.landed = self._landed()
        self.procs = self.landed.procs
        life = self.window[HEAT] * self.duration
        self.burns = burns(self.times, self.procs.get(HEAT, 0.0), life, self.duration)
        if self.before is not None:
            self.burns = joined(self.before.burns, self.burns)
        self.heat: Heat = []  # set by `events`, with the Blast stacks and the sniper combo
        self.ticking: dict[DamageType, list[tuple[float, float, float, float, int]]] = {}
        self.blast_stacks: list[tuple[float, float, float]] = []
        self.blast_fuses: list[float] = []  # s, each stack's
        self.blast_cap, self.combo_hits = self.rules.blast.cap, 0.0
        stacking = self.rules.stacking
        self.debuff_rules = tuple(
            stacking(t) for t in (DamageType.CORROSIVE, DamageType.VIRAL, DamageType.MAGNETIC)
        )
        after = None if self.shots is not None else self._reverted(rules)
        self.after: Timeline | None = after  # normal form after the last charge

    def _own(self, hits: list[ModdedHit]) -> list[Procs]:
        parts = zip(hits, self.lo.parts, strict=True)
        return [
            part_procs(h, a, self.lo.mark, self.head, self.shot, self.res.forced)
            for h, (_, a) in parts
        ]

    def _landed(self) -> Landed:
        """Procs on the target, with Tau's boost when this or the reverted form applies Tau."""
        b, hits = self.before, self.shot.hits
        missed = missed_per_shot(hits, self.own)
        tau = self.rules.stacking(TAU), self.window[TAU] * self.duration
        if not (any(o.total.get(TAU) for o in self.own) or (b and b.landed.bonus)):
            return landed(self.times, self.own, None, (missed, {}), tau, None)
        top = self._own([at_cap(h) for h in hits])
        stacks = (lambda t: b._stacks(TAU, t)) if b else None
        return landed(self.times, self.own, top, (missed, missed_per_shot(hits, top)), tau, stacks)

    def _reverted(self, rules: StatusRules) -> "Timeline | None":
        r = reverted(self.lo, self.shot, self.times, self.until, self.head)
        if r is None:
            return None
        return type(self)(r.lo, r.res, r.head, self.bane, rules, self.until, r.times, before=self)

    @property
    def last_shot(self) -> float:
        """The fight's last shot, the reverted normal form's when it fired."""
        return self.after.times[-1] if self.after and self.after.times else self.times[-1]

    def events(self) -> list[Event]:
        if not self.times:  # never fires (fire-rate factor at or below 0): no damage
            return []
        self._fill()
        parts = [self]
        if self.after is not None and self.after.times:
            self.after._fill()
            self._merge(self.after)
            parts.append(self.after)
        self._pooled(parts)
        return self._with_debuffs()

    def _pooled(self, parts: "list[Timeline]") -> None:
        """DoT ticks and Blast hits over the form and the normal form after it: one Heat burn,
        one Gas/Electricity tick per moment, both forms' stacks to the cap (Blast_Damage:23)."""
        hits = [HeatHits(p.heat, p.times, p.window[HEAT] * p.duration) for p in parts]
        if any(h.heat for h in hits):
            for tick, v in pooled_ticks(hits, self.dots[HEAT].first_tick_s, CAP_S):
                self._add(tick, HEAT, v)
        for dt in sorted({dt for p in parts for dt in p.ticking}):
            procs = [x for p in parts for x in p.ticking.get(dt, ())]
            kinds = dt in SHARED_TICK, dt in ONE_CLOCK  # one tick per moment; Gas's one clock
            for at, v in dot_events(procs, self.dots[dt].first_tick_s, TIME_EPS, *kinds):
                self._add(at, dt, v, slash=True)
        fuses = [p.window[BLAST] * p.duration for p in parts for _ in p.blast_stacks]
        self.blast_stacks, self.blast_fuses = [s for p in parts for s in p.blast_stacks], fuses
        self.blast_cap = max(p.rules.blast.cap for p in parts)
        for at, v in blast_hits(self.blast_stacks, self.blast_fuses, self.blast_cap):
            self._add(at, BLAST, v)

    def _merge(self, other: "Timeline") -> None:
        """`other`'s damage and Blast stacks joined to this timeline's."""
        for mine, theirs in ((self.armored, other.armored), (self.unarmored, other.unarmored)):
            for key, row in theirs.items():
                self.exact.setdefault(key, other.exact[key])
                into = mine.setdefault(key, [0.0] * len(TYPES))
                for i, v in enumerate(row):
                    into[i] += v

    def _fill(self) -> None:
        hits, parts = self.shot.hits, self.lo.parts
        first = self.lo.parts[0][1]
        ramp = first.beam_ramp_start if first else self.lo.beam_ramp_start
        level, last = ramp or 1.0, 0.0  # beam damage share; time of the previous shot
        interval = 1 / self.shot.rate
        rules = self.rules
        puncture, cold = rules.stacking(DamageType.PUNCTURE), rules.stacking(DamageType.COLD)
        heat: Heat = []
        blast: list[tuple[float, float, float]] = []  # time, expected stacks, one stack
        combo_hits = self.before.combo_hits if self.before else 0.0  # the gun's (Sniper_Rifle:37)
        top = self._own([at_cap(h) for h in hits]) if self.landed.bonus else None
        for i, t in enumerate(self.times):
            owns = (
                [mixed(o, h, self.landed.bonus[i]) for o, h in zip(self.own, top, strict=True)]
                if top
                else self.own
            )
            if ramp is not None:  # on target while firing; reloads are time off it
                off = max(0.0, t - last - interval)
                level = beam_level(ramp, level, t - last - off, off)
                last = t
            punct = self._stacks(DamageType.PUNCTURE, t)
            chill = self._stacks(DamageType.COLD, t)
            types = self.status_types_at(t) if self.res.direct else 0.0
            for base, (_, attack), own in zip(hits, parts, owns, strict=True):
                args = head_args(attack, self.lo.mark) if self.lo.mark else None
                direct = attack is None or attack.shot_type != AOE
                behaviour = attack.direct_bonus if attack else DirectBonus.ADDING
                hit = with_direct_bonus(base, behaviour, self.res.direct * types) if types else base
                if direct:
                    combo_hits += hit.multishot
                on_head = self.head if args is not None else None
                target_add, target = hit.target_bonus(chill)
                factor = (self._combo(combo_hits) if direct else 1.0) * hit.hit_factor(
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
                        heat.append((t, p * s, p, tick / (s + 1)))
                        continue
                    n, f = dot_ticks(dot, self.window[dt], hit.status_duration), tick / (s + 1)
                    self.ticking.setdefault(dt, []).append((t, p * s * f, p, p * f, n))
                if own.total.get(DamageType.BLAST):
                    stack = blast_proc(
                        rules.blast, hit.modded_base, factor, bane, hit.status_damage
                    )
                    blast.append((t, own.total[DamageType.BLAST], stack))
        self.heat, self.combo_hits = heat, combo_hits
        self.blast_stacks = blast  # (time, expected stacks, one stack's hit) per shot part

    def _combo(self, hits: float) -> float:
        minimum = self.lo.sniper_combo_min
        if not minimum or self.lo.mark is None:
            return 1.0  # sniper combo builds only while scoped (Sniper_Rifle)
        return sniper_combo_multiplier(math.floor(hits + 1e-9), minimum)

    def _stacks(self, dt: DamageType, t: float) -> float:
        own = self.landed.live(dt, t, self.window[dt] * self.duration)
        b = self.before  # procs the Incarnon Form left on the target
        return own if b is None else own + b._stacks(dt, t)

    def status_types_at(self, t: float) -> float:
        """Expected status types on the target for Galvanized-style bonuses: each type counts
        with the chance at least one proc of it is live; the bonus applies on the hits after
        the one that procs (Galvanized_Aptitude:42)."""
        return math.fsum(1 - miss for miss in self._missed_at(t).values())

    def _missed_at(self, t: float) -> dict[DamageType, float]:
        """Chance no proc of each type is live at `t`, the Incarnon Form's shots included."""
        out = {
            dt: self.landed.missed_at(dt, t, self.window[dt] * self.duration)
            for dt in self.landed.missed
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
        table = self.unarmored if unarmored else self.armored
        key = round(t / TIME_EPS)  # events this close are one (float drift in sums)
        self.exact.setdefault(key, t)
        row = table.setdefault(key, [0.0] * len(TYPES))
        row[INDEX[dt]] += v

    def _with_debuffs(self) -> list[Event]:
        zero = [0.0] * len(TYPES)
        out = []
        for key in sorted(self.armored.keys() | self.unarmored.keys()):
            t = self.exact[key]
            state = self.debuffs_at(t)
            out.append(
                Event(
                    time=t,
                    armored=self.armored.get(key, zero),
                    unarmored=self.unarmored.get(key, zero),
                    armor_kept=state.armor_kept,
                    viral=state.viral,
                    magnetic=state.magnetic,
                )
            )
        return out

    def debuffs_at(self, t: float) -> Debuffs:
        """The target's debuffs at `t` from the shots in `self.times` (and the reverted
        normal form's)."""
        if self.after is not None:
            return self.after.debuffs_at(t)
        corrosive, viral, magnetic = self.debuff_rules
        c = self._stacks(DamageType.CORROSIVE, t)
        v = self._stacks(DamageType.VIRAL, t)
        m = self._stacks(DamageType.MAGNETIC, t)
        return Debuffs(
            armor_kept(corrosive, c, self._heat_strip(t)),
            1 + viral.value(v),
            1 + magnetic.value(m),
        )

    def _heat_strip(self, t: float) -> float:
        own = strip_at(self.burns, self.rules.heat_strip, t) if self.burns.starts else 0.0
        b = self.before
        return own if b is None else max(own, b._heat_strip(t))
