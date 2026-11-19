"""Melee arcanes on a modded melee hit (PLAN G97).

- Melee Duplicate: a base (tier-1) crit strikes a second time, a separate hit that rerolls
  status and crit tier, the weapon's forced procs included (Melee_Duplicate:2, :28-32); only
  tier-1 crits trigger it (the page's best crit chance formula, :34-35, holds only so).
  Expected value: hits x (1 + value x chance of a tier-1 crit).
- Melee Doughty: + round(Puncture share of the modded damage x modded status chance x value
  per 1.0 chance), capped, added to the critical multiplier (Melee_Doughty:33-39).
- Melee Careen: damage factor and critical multiplier against frozen targets, from the Cold
  stacks the timeline tracks (`ModdedHit.frozen`).
- Melee Influence: `spread_hits`.
"""

import math
from collections.abc import Sequence
from dataclasses import replace

from app.domain.effects import DamageType, Effect, Stat
from app.domain.hit import Bonus, Frozen, ModdedHit
from app.domain.status import chance_of_at_least_one, proc_shares
from app.gamedata.melee_rules import MeleeArcaneRules
from app.gamedata.models import Attack, Effects
from app.optimize.shot import own_procs


def tier_one_chance(critical_chance: float) -> float:
    """Chance a hit is exactly a tier-1 crit."""
    if critical_chance <= 0:
        return 0.0
    return critical_chance if critical_chance < 1 else max(0.0, 2 - critical_chance)


def doughty_bonus(
    per: float, share: float, status_chance: float, cap: float, decimals: int
) -> float:
    """Critical multiplier added: `per` x the type's status chance (share x chance), rounded."""
    return min(cap, max(0.0, round(per * share * status_chance, decimals)))


def armed(hit: ModdedHit, b: Sequence[Bonus], rules: MeleeArcaneRules | None) -> ModdedHit:
    """`hit` with the Duplicate, Doughty and Careen effects among `b`."""
    changes: dict[str, object] = {}
    extra = math.fsum(v for e, v in b if e.stat == Stat.EXTRA_HIT)
    if extra:
        share = min(1.0, extra) * tier_one_chance(hit.critical_chance)
        changes["multishot"] = hit.multishot * (1 + share)
    per_status = [(e, v) for e, v in b if e.stat == Stat.CRITICAL_DAMAGE_PER_STATUS]
    frozen = [(e, v) for e, v in b if e.stat in (Stat.FROZEN_DAMAGE, Stat.FROZEN_CRITICAL_DAMAGE)]
    if (per_status or frozen) and rules is None:
        raise ValueError("melee arcane rules needed for this arcane")
    if per_status and rules is not None:
        shares = proc_shares(hit.damage)
        added = math.fsum(
            doughty_bonus(
                v,
                shares.get(e.damage_type, 0.0) if e.damage_type else 0.0,
                hit.status_chance,
                rules.doughty_cap,
                rules.doughty_decimals,
            )
            for e, v in per_status
        )
        changes["critical_multiplier"] = hit.critical_multiplier + added
    if frozen and rules is not None:
        changes["frozen"] = Frozen(
            factor=math.prod(v for e, v in frozen if e.stat == Stat.FROZEN_DAMAGE),
            critical_damage=math.fsum(
                v for e, v in frozen if e.stat == Stat.FROZEN_CRITICAL_DAMAGE
            ),
            stacks=rules.frozen_stacks,
        )
    return replace(hit, **changes) if changes else hit  # type: ignore[arg-type]


def spread_effect(b: Sequence[Bonus]) -> Effect | None:
    """The active Melee Influence effect among `b`, if any."""
    return next((e for e, _ in b if e.stat == Stat.STATUS_SPREAD), None)


def spreads(entries: Sequence[tuple[str, Effects]]) -> bool:
    return any(e.stat == Stat.STATUS_SPREAD for _, x in entries for e in x.effects)


def spread_radius(entries: Sequence[tuple[str, Effects]]) -> float:
    """Melee Influence's range in m (0 without it): the spread reaches every enemy within it
    of the enemy hit (Melee_Influence:13-23, :44)."""
    return max(
        (e.value for _, x in entries for e in x.effects if e.stat == Stat.STATUS_SPREAD),
        default=0.0,
    )


def spread_types(hit: ModdedHit, rules: MeleeArcaneRules | None) -> tuple[DamageType, ...]:
    """The hit's damage types Melee Influence spreads, in the rules' order."""
    if rules is None:
        raise ValueError("melee arcane rules needed for Melee Influence")
    return tuple(t for t in rules.spread_types if hit.damage.get(t, 0.0) > 0)


def uptime(triggers_per_s: float, duration_s: float) -> float:
    """Share of time a buff that cannot refresh while active is up: each cycle is one
    duration up, then a wait of 1 / rate on average for the next grant (Melee_Influence:2)."""
    held = triggers_per_s * duration_s
    return held / (1 + held) if held > 0 else 0.0


def spread_hits(
    hit: ModdedHit,
    attack: Attack | None,
    b: Sequence[Bonus],
    types: Sequence[DamageType],
    rules: MeleeArcaneRules,
    swings_per_s: float,
    crowd: float,
    others: float,
) -> list[ModdedHit]:
    """One hit per spread type `types` that the scored target takes from the swings on the
    other struck enemies (Melee Influence), as an expected value:

    - uptime u from the grants per second: swings/s x `crowd` enemies x the struck hit's procs
      of the trigger type x the effect's chance (`uptime`);
    - `others`: the struck enemies' damage in first-enemy units, the scored one left out
      when it is struck (follow-through total - 1) and counted when it is only in range;
    - per type t, P_t = chance the struck hit procs t: the scored target takes t's damage of
      that hit (after quantization, its crit and Condition Overload, Melee_Influence:39-42)
      and a t proc seeded like the struck hit's, u x others x P_t times per swing;
    - the faction factor counts `spread_faction_hits` times on that damage and once more on
      its procs (:51).
    """
    effect = spread_effect(b)
    if effect is None or not types:
        return [replace(hit, multishot=0.0) for _ in types]
    procs, on = own_procs(hit, attack), effect.trigger_damage_type
    per_swing = procs.get(on, 0.0) if on else math.fsum(procs.values())
    grants = swings_per_s * crowd * per_swing * effect.chance
    count = uptime(grants, effect.duration_s or 0.0) * max(0.0, others)
    shares = proc_shares(hit.damage)
    out = []
    for t in types:
        forced = attack is not None and t in (attack.forced_procs or [])
        p = 1.0 if forced else chance_of_at_least_one(hit.status_chance, shares.get(t, 0.0))
        out.append(
            replace(
                hit,
                damage={t: hit.damage.get(t, 0.0) * p},
                unscaled={t: hit.unscaled.get(t, 0.0) * p},
                status_chance=p,
                multishot=count,
                faction_hits=rules.spread_faction_hits,
            )
        )
    return out
