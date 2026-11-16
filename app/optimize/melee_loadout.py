"""A checked melee build, ready to swing (PLAN G96): normal attacks, no stance, one hit per
attack at the modded attack speed. Same build rules, bonuses and hit model as guns.

Effects per combo multiplier (Blood Rush, Weeping Wounds) count value x (multiplier - 1) in
the pool of the other crit / status mods (Blood_Rush:45-49, Weeping_Wounds:33-36), at the
multiplier the caller gives: the max for normal attacks (G96 Q3), the slam's own for slams.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.domain.conditions import KILL
from app.domain.effects import DamageType, Stat, Trigger
from app.domain.fire_rate import Firing, effective_fire_rate
from app.domain.hit import AttackStats, Bonus, modded_hit
from app.domain.stats import modded
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Arcane, Attack, Effects, Headshot, Mod, ModSet
from app.optimize.loadout import bonuses, check, set_entries
from app.optimize.shot import Shot

NORMAL_ATTACK = "Normal Attack"  # `Effect.class_values` key of a normal hit (none set one)
MELEE_KILLS = KILL | {Trigger.ON_MELEE_KILL}  # its kills are melee kills (Berserker Fury)


@dataclass(frozen=True)
class MeleeLoadout:
    weapon: MeleeWeapon
    named: list[tuple[str, Effects]]  # mods + arcane + set bonuses, per-combo at `combo`
    parts: list[tuple[AttackStats, Attack | None]]  # the normal hit
    bonus_element: tuple[DamageType, float] | None
    combo: float  # combo multiplier the per-combo effects count at

    @property
    def mark(self) -> Headshot | None:
        return None  # swings are not aimed at heads

    @property
    def value_class(self) -> str:
        return NORMAL_ATTACK

    @property
    def kill_triggers(self) -> frozenset[Trigger]:
        return MELEE_KILLS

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
        """One normal hit; attack speed mods scale the weapon's attacks per second."""
        hits = [modded_hit(stats, b, self.bonus_element) for stats, _ in self.parts]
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
        return Shot(hits, effective_fire_rate(firing, factor), factor, None, firing, False)


def melee_loadout(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    bonus: DamageType | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    *,
    combo: float,
) -> MeleeLoadout:
    """`sets`: every mod set of `mods` by uniqueName; `exilus`: the mod in the exilus slot;
    `combo`: the combo multiplier (the max for normal attacks, `MeleeRules.combo`)."""
    entries = melee_entries(weapon, mods, bonus, arcane, sets, exilus)
    stats = AttackStats(
        damage=weapon.damage,
        critical_chance=weapon.critical_chance,
        critical_multiplier=weapon.critical_multiplier,
        status_chance=weapon.status_chance,
        multishot=1.0,
    )
    return MeleeLoadout(
        weapon=weapon,
        named=at_combo(entries, combo),
        parts=[(stats, None)],
        bonus_element=bonus_element(weapon, bonus),
        combo=combo,
    )


def melee_entries(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    bonus: DamageType | None,
    arcane: Arcane | None,
    sets: Mapping[str, ModSet] | None,
    exilus: Mod | None,
) -> list[tuple[str, Effects]]:
    """Checked entries in slot order: mods, exilus, arcane, set bonuses (gun build rules)."""
    check(weapon, mods, bonus, arcane, exilus)
    mods = [*mods, *([exilus] if exilus else [])]
    return (
        [(m.name, m.effects) for m in mods]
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
    if not any(e.per_combo for e in entry.effects):
        return entry
    effects = [
        e.model_copy(update={"value": e.value * (combo - 1), "per_combo": False})
        if e.per_combo
        else e
        for e in entry.effects
    ]
    return entry.model_copy(update={"effects": effects})
