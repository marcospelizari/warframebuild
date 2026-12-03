"""Melee arcanes on a modded melee hit (PLAN G97).

- Melee Duplicate: a base (tier-1) crit strikes a second time, a separate hit that rerolls
  status and crit tier, the weapon's forced procs included (Melee_Duplicate:2, :28-32); only
  tier-1 crits trigger it (the page's best crit chance formula, :34-35, holds only so).
  Expected value: hits x (1 + value x chance of a tier-1 crit).
- `Effect.after_hit` effects (overrides.json: Melee Doughty, Melee Careen): a critical
  multiplier per the modded hit's status chance of one type (`per.status_chance`), and
  bonuses only against some targets (`when.target_cold_stacks`), which the timeline checks.
- Melee Influence: `spread_hits`.
"""

import math
from collections.abc import Sequence
from dataclasses import replace

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import Bonus, ModdedHit, TargetBonus
from app.domain.mods.effects import Effect, Per, Stat, When
from app.domain.status.procs import chance_of_at_least_one, proc_shares
from app.gamedata.melee.rules import MeleeArcaneRules
from app.gamedata.models import Attack, Effects
from app.optimize.fight.shot import own_procs


def tier_one_chance(critical_chance: float) -> float:
    """Chance a hit is exactly a tier-1 crit."""
    if critical_chance <= 0:
        return 0.0
    return critical_chance if critical_chance < 1 else max(0.0, 2 - critical_chance)


def status_scaled(value: float, share: float, status_chance: float, per: Per) -> float:
    """`value` x the type's status chance (share x chance), rounded and capped as `per` says."""
    x = value * share * status_chance
    if per.decimals is not None:
        x = round(x, per.decimals)
    x = max(0.0, x)
    return min(per.cap, x) if per.cap is not None else x


def armed(hit: ModdedHit, b: Sequence[Bonus]) -> ModdedHit:
    """`hit` with the Duplicate effects and the `Effect.after_hit` effects among `b`."""
    changes: dict[str, object] = {}
    extra = math.fsum(v for e, v in b if e.stat == Stat.EXTRA_HIT)
    if extra:
        share = min(1.0, extra) * tier_one_chance(hit.critical_chance)
        changes["multishot"] = hit.multishot * (1 + share)
    per_status = [x for x in b if x.effect.per.status_chance is not None]
    on_target = [x for x in b if x.effect.when.target_cold_stacks is not None]
    if per_status:
        shares = proc_shares(hit.damage)
        added = math.fsum(
            status_scaled(v, shares.get(e.per.status_chance, 0.0), hit.status_chance, e.per)
            for e, v in per_status
            if e.per.status_chance is not None
        )
        changes["critical_multiplier"] = hit.critical_multiplier + added
    if on_target:
        changes["target"] = _target_bonus(on_target)
    return replace(hit, **changes) if changes else hit  # type: ignore[arg-type]


def _target_bonus(b: Sequence[Bonus]) -> TargetBonus:
    """One bonus per target state: the rest of each `when` was met to be in `b`."""
    stacks = {e.when.target_cold_stacks for e, _ in b}
    if len(stacks) != 1:
        raise ValueError(f"bonuses against targets at different Cold stacks: {stacks}")
    return TargetBonus(
        factor=math.prod(v for e, v in b if e.stat == Stat.DAMAGE),
        critical_damage=math.fsum(v for e, v in b if e.stat == Stat.CRITICAL_DAMAGE),
        when=When(target_cold_stacks=stacks.pop()),
    )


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
    procs, on = own_procs(hit, attack), effect.when.trigger_damage_type
    per_swing = procs.get(on, 0.0) if on else math.fsum(procs.values())
    grants = swings_per_s * crowd * per_swing * effect.when.chance
    count = uptime(grants, effect.when.duration_s or 0.0) * max(0.0, others)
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
