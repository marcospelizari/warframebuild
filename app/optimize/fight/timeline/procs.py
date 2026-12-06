"""Expected status procs of one shot part: its own, plus the forced procs of mods."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from app.domain.damage.crit import non_crit_chance
from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import ModdedHit
from app.domain.mods.effects import Effect, Stat, Trigger
from app.domain.status.procs import (
    boosted,
    chance_of_at_least_one,
    combined_chance,
    no_proc_chance,
    proc_shares,
)
from app.domain.status.split import COMBINED, split_chances
from app.domain.weapons.headshot import Head
from app.gamedata.models import Attack, Headshot
from app.optimize.fight.head import head_args
from app.optimize.fight.shot import Shot, own_procs


class Seeded(NamedTuple):
    """Expected procs of one type per shot part, seeded by `ratio` x the average hit."""

    type: DamageType
    procs: float
    ratio: float  # seed ratio: 1, or the crit ratio for crit-only procs


@dataclass(frozen=True)
class Procs:
    """Expected procs of one shot part per shot."""

    normal: dict[DamageType, float]  # seeded by the average hit
    on_crit: dict[DamageType, float]  # applied by crits only: seeded by the average crit
    crit_ratio: float  # average crit multiplier / average hit multiplier

    @property
    def total(self) -> dict[DamageType, float]:
        keys = sorted(self.normal.keys() | self.on_crit.keys())
        return {t: self.normal.get(t, 0.0) + self.on_crit.get(t, 0.0) for t in keys}

    def plus(self, normal: dict[DamageType, float]) -> "Procs":
        """These procs with `normal` ones added."""
        added = {t: self.normal.get(t, 0.0) + normal.get(t, 0.0) for t in self.normal | normal}
        return Procs(added, self.on_crit, self.crit_ratio)

    def seeded(self) -> list[Seeded]:
        """Every type with procs > 0."""
        out = [Seeded(t, p, 1.0) for t, p in self.normal.items() if p]
        return out + [Seeded(t, p, self.crit_ratio) for t, p in self.on_crit.items() if p]


def part_procs(
    hit: ModdedHit,
    attack: Attack | None,
    mark: Headshot | None,
    head: Head | None,
    shot: Shot,
    forced: Sequence[Effect],
) -> Procs:
    """Procs of one shot part: its own, plus the forced procs of mods (Hunter Munitions on
    crits, Internal Bleeding on Impact procs): sources of one type apply it at most once
    per projectile (checklist, Hunter Munitions + Internal Bleeding)."""
    normal = own_procs(hit, attack)
    args = head_args(attack, mark) if mark else None
    head = head if args is not None else None
    flat = bool(args and args.flat)
    f = shot.firing
    rate = f.fire_rate * shot.rate_factor if f.fire_rate else shot.rate
    shares = proc_shares(hit.damage)
    guaranteed = set((attack.forced_procs or []) if attack else [])
    crit: dict[DamageType, list[float]] = {}
    other: dict[DamageType, list[float]] = {}
    for e in forced:
        if e.damage_type is None or e.stat == Stat.SPLIT_PROC:  # `split_procs`
            continue
        value = boosted(e.value, e.fire_rate_boost, rate)
        if e.when.trigger == Trigger.ON_CRIT:
            p = value * (1 - non_crit_chance(hit.crit_chance(head, flat=flat)))
            crit.setdefault(e.damage_type, []).append(p)
            continue
        on = e.when.trigger_damage_type
        if on in guaranteed:
            met = 1.0
        else:
            share = shares.get(on, 0.0) if on else 1.0
            met = chance_of_at_least_one(hit.status_chance, share)
        other.setdefault(e.damage_type, []).append(value * met)
    on_crit: dict[DamageType, float] = {}
    for dt in sorted(crit.keys() | other.keys()):
        first = combined_chance(crit.get(dt, []))
        both = combined_chance(crit.get(dt, []) + other.get(dt, []))
        on_crit[dt] = first * hit.multishot
        normal[dt] = normal.get(dt, 0.0) + (both - first) * hit.multishot
    return Procs(normal, on_crit, hit.crit_only_ratio(head, flat=flat))


def split_procs(
    hit: ModdedHit, attack: Attack | None, forced: Sequence[Effect]
) -> dict[DamageType, Procs]:
    """Procs one shot part adds per shot for each combined element while the target holds
    `SPLIT_AT` stacks of it (Primary Debilitate): each projectile that procs the element draws
    once."""
    chances = [e.value for e in forced if e.stat == Stat.SPLIT_PROC]
    if not chances:
        return {}
    shares = proc_shares(hit.damage)
    guaranteed = set((attack.forced_procs or []) if attack else [])
    out: dict[DamageType, Procs] = {}
    for element in COMBINED:
        if element in guaranteed:
            met = 1.0
        else:
            met = chance_of_at_least_one(hit.status_chance, shares.get(element, 0.0))
        if not met:
            continue
        each = [split_chances(c, element) for c in chances]
        normal = {t: combined_chance([x[t] for x in each]) * met * hit.multishot for t in each[0]}
        out[element] = Procs(normal, {}, 1.0)
    return out


def split_missed(hits: Sequence[ModdedHit], owns: Sequence[Procs]) -> dict[DamageType, float]:
    """Chance a shot adds no split proc of each type: one draw per projectile."""
    out: dict[DamageType, float] = {}
    for hit, own in zip(hits, owns, strict=True):
        for dt, p in own.normal.items():
            miss = no_proc_chance(p, hit.multishot, status_chance=0.0, share=0.0)
            out[dt] = out.get(dt, 1.0) * miss
    return out


def per_shot(owns: Sequence[Procs]) -> dict[DamageType, float]:
    """Expected procs of each type per shot, over its parts."""
    out: dict[DamageType, float] = {}
    for own in owns:
        for dt, p in own.total.items():
            out[dt] = out.get(dt, 0.0) + p
    return out


def missed_per_shot(hits: Sequence[ModdedHit], owns: Sequence[Procs]) -> dict[DamageType, float]:
    """Chance a shot applies no proc of each type: every projectile of every part misses."""
    out: dict[DamageType, float] = {}
    for hit, own in zip(hits, owns, strict=True):
        shares = proc_shares(hit.damage)
        for dt, p in own.total.items():
            miss = no_proc_chance(
                p, hit.multishot, status_chance=hit.status_chance, share=shares.get(dt, 0.0)
            )
            out[dt] = out.get(dt, 1.0) * miss
    return out
