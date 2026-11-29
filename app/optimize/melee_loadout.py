"""A checked melee build, ready to swing (PLAN G96): normal attacks, no stance, one hit per
attack at the modded attack speed. Same build rules, bonuses and hit model as guns.

Effects per combo multiplier (Blood Rush, Weeping Wounds) count value x (multiplier - 1) in
the pool of the other crit / status mods (Blood_Rush:45-49, Weeping_Wounds:33-36), at the
multiplier the caller gives: the max for normal attacks (G96 Q3), the slam's own for slams.
Melee arcanes (G97) act on the modded hit (`melee_arcanes`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from app.domain.conditions import KILL
from app.domain.effects import DamageType, Stat, Trigger
from app.domain.fire_rate import Firing, effective_fire_rate
from app.domain.hit import AttackStats, Bonus, modded_hit
from app.domain.melee import enemies_hit, follow_through_total, swing_area
from app.domain.stats import modded
from app.gamedata.melee import MeleeWeapon
from app.gamedata.melee_rules import MeleeArcaneRules
from app.gamedata.models import Arcane, Attack, Effects, Headshot, Mod, ModSet
from app.optimize.loadout import bonuses, check, set_entries
from app.optimize.melee_arcanes import (
    armed,
    spread_effect,
    spread_hits,
    spread_types,
    spreads,
)
from app.optimize.melee_incarnon import FINISHER_ATTACK, Finisher, converted, finisher, finisher_hit
from app.optimize.primer import DENSITY, MAX_PRIMED
from app.optimize.shot import Shot

NORMAL_ATTACK = "Normal Attack"  # `Effect.class_values` key of a normal hit (none set one)
MELEE_KILLS = KILL | {Trigger.ON_MELEE_KILL}  # its kills are melee kills (Berserker Fury)


@dataclass(frozen=True)
class MeleeLoadout:
    weapon: MeleeWeapon
    named: list[tuple[str, Effects]]  # mods + arcane + set bonuses, per-combo at `combo`
    parts: list[tuple[AttackStats, Attack | None]]  # the normal hit, then `spread` parts
    bonus_element: tuple[DamageType, float] | None
    combo: float  # combo multiplier the per-combo effects count at
    arcanes: MeleeArcaneRules | None = None
    spread: tuple[DamageType, ...] = ()  # types Melee Influence spreads, one part each
    finisher: Finisher | None = None  # the Obex finisher loop: the last part
    spread_only: bool = False  # scored target is in Influence range, not struck
    kills_held: bool = True  # False: kill stacks at 0 (Start of a fight, G109)

    @property
    def mark(self) -> Headshot | None:
        return None  # swings are not aimed at heads

    @property
    def value_class(self) -> str:
        return NORMAL_ATTACK

    @property
    def kill_triggers(self) -> frozenset[Trigger]:
        return MELEE_KILLS if self.kills_held else frozenset()

    @property
    def fight_start(self) -> bool:
        return not self.kills_held

    @property
    def beam_ramp_start(self) -> float | None:
        return None

    @property
    def sniper_combo_min(self) -> int | None:
        return None

    def aimed(self) -> list[tuple[str, Effects]]:
        return self.named

    def body_bonuses(self) -> list[Bonus]:
        """Unconditional bonuses: what the arsenal shows."""
        return bonuses(self.value_class, [e for _, e in self.named])

    def shot(self, b: list[Bonus]) -> Shot:
        """One normal hit (melee arcanes applied), then the Melee Influence spread parts and
        the finishers; attack speed mods scale the weapon's attacks per second, finisher
        animations slow the swings. `spread_only` with Influence active in `b`: the direct
        hits and finishers deal nothing, the spread comes from every struck enemy; without
        it (the first resolve pass) the struck swing, so trigger rates are the struck
        build's (procs from direct strikes only, Melee_Influence:45)."""
        struck = self.parts[: self.spread_at().start]
        plain = [modded_hit(s, b, self.bonus_element) for s, _ in struck]
        hits = [armed(h, b) for h in plain]
        firing = Firing(
            fire_rate=self.weapon.attack_speed,
            charge_time=None,
            burst_count=None,
            burst_delay=None,
            bow=False,
            magazine=None,
            ammo_cost=0.0,
            reload_time=0.0,
            no_reload=True,
            reload_replaces_shot=False,
        )
        factor = modded(1.0, Stat.FIRE_RATE, b)
        rate = effective_fire_rate(firing, factor)
        crowd = swing(self.weapon, modded(self.weapon.range, Stat.RANGE, b))
        last = []
        if self.finisher and rate > 0:
            part, rate = finisher_hit(self.finisher, self.weapon, plain[0], crowd, rate, factor)
            firing = replace(firing, fire_rate=rate / factor)
            last.append(part)
        elif self.finisher:
            last.append(replace(plain[0], damage={}, multishot=0.0))
        only, spread = self.spread_only and spread_effect(b) is not None, []
        if self.spread and self.arcanes:
            n, share = crowd
            others = share if only else share - 1
            spread = spread_hits(hits[0], None, b, self.spread, self.arcanes, rate, n, others)
        if only:
            hits = [replace(h, multishot=0.0) for h in hits]
            last = [replace(h, multishot=0.0) for h in last]
        return Shot(hits + spread + last, rate, factor, None, firing, False)

    def spread_at(self) -> slice:
        """Positions of the Melee Influence spread parts in `parts` and in a shot's hits."""
        end = len(self.parts) - (self.finisher is not None)
        return slice(end - len(self.spread), end)


def swing(weapon: MeleeWeapon, reach: float) -> tuple[float, float]:
    """(enemies hit, follow-through damage total) of one normal swing of `reach` m."""
    n = enemies_hit(DENSITY, swing_area(reach), MAX_PRIMED)
    return n, follow_through_total(weapon.follow_through, n)


def melee_loadout(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    bonus: DamageType | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    *,
    combo: float,
    arcanes: MeleeArcaneRules | None = None,
    incarnon: Sequence[tuple[str, Effects]] = (),
) -> MeleeLoadout:
    """`sets`: every mod set of `mods` by uniqueName; `exilus`: the mod in the exilus slot;
    `combo`: the combo multiplier (the max for normal attacks, `MeleeRules.combo`);
    `arcanes`: the melee arcane rules (needed by Doughty, Careen and Influence);
    `incarnon`: Incarnon Form and perk entries (`melee_incarnon.form_entries`)."""
    entries = melee_entries(weapon, mods, bonus, arcane, sets, exilus, incarnon)
    stats = AttackStats(
        damage=converted(weapon),
        critical_chance=weapon.critical_chance,
        critical_multiplier=weapon.critical_multiplier,
        status_chance=weapon.status_chance,
        multishot=1.0,
    )
    named, element = at_combo(entries, combo), bonus_element(weapon, bonus)
    spread = spread_parts(named, stats, NORMAL_ATTACK, element, arcanes)
    loop = finisher(weapon, [n for n, _ in incarnon])
    return MeleeLoadout(
        weapon=weapon,
        named=named,
        parts=[(stats, None)] * (1 + len(spread)) + ([(stats, FINISHER_ATTACK)] if loop else []),
        bonus_element=element,
        combo=combo,
        arcanes=arcanes,
        spread=spread,
        finisher=loop,
    )


def spread_parts(
    named: list[tuple[str, Effects]],
    stats: AttackStats,
    value_class: str,
    element: tuple[DamageType, float] | None,
    arcanes: MeleeArcaneRules | None,
) -> tuple[DamageType, ...]:
    """Types Melee Influence spreads from the unconditional hit; none without it."""
    if not spreads(named):
        return ()
    hit = modded_hit(stats, bonuses(value_class, [e for _, e in named]), element)
    return spread_types(hit, arcanes)


def melee_entries(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    bonus: DamageType | None,
    arcane: Arcane | None,
    sets: Mapping[str, ModSet] | None,
    exilus: Mod | None,
    incarnon: Sequence[tuple[str, Effects]] = (),
) -> list[tuple[str, Effects]]:
    """Checked entries in slot order: mods, exilus, Incarnon entries, arcane, set bonuses
    (gun build rules)."""
    check(weapon, mods, bonus, arcane, exilus)
    mods = [*mods, *([exilus] if exilus else [])]
    return (
        [(m.name, m.effects) for m in mods]
        + list(incarnon)
        + ([(arcane.name, arcane.effects)] if arcane else [])
        + set_entries(mods, sets or {})
    )


def bonus_element(weapon: MeleeWeapon, bonus: DamageType | None) -> tuple[DamageType, float] | None:
    share = weapon.bonus_element.max_share if bonus and weapon.bonus_element else None
    return (bonus, share) if bonus is not None and share is not None else None


def at_combo(entries: list[tuple[str, Effects]], combo: float) -> list[tuple[str, Effects]]:
    """Per-combo effects as plain ones worth value x (combo - 1) (Blood_Rush:47)."""
    return [(n, _at_combo(e, combo)) for n, e in entries]


def _at_combo(entry: Effects, combo: float) -> Effects:
    if not any(e.per.combo for e in entry.effects):
        return entry
    plain = {"combo": False}
    effects = [
        e.model_copy(update={"value": e.value * (combo - 1), "per": e.per.model_copy(update=plain)})
        if e.per.combo
        else e
        for e in entry.effects
    ]
    return entry.model_copy(update={"effects": effects})
