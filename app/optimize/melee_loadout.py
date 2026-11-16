"""A checked melee build, ready to swing (PLAN G96): normal attacks, no stance, one hit per
attack at the modded attack speed. Same build rules, bonuses and hit model as guns.

Not counted yet: effects per combo multiplier (Blood Rush, Weeping Wounds) wait for the
combo model, so `per_combo` effects are left out and their entries listed in `combo_only`.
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
    named: list[tuple[str, Effects]]  # mods + arcane + set bonuses, per-combo effects left out
    parts: list[tuple[AttackStats, Attack | None]]  # the normal hit
    bonus_element: tuple[DamageType, float] | None
    combo_only: list[str]  # entries with effects per combo multiplier, not counted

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
) -> MeleeLoadout:
    """`sets`: every mod set of `mods` by uniqueName; `exilus`: the mod in the exilus slot."""
    check(weapon, mods, bonus, arcane, exilus)
    mods = [*mods, *([exilus] if exilus else [])]
    entries = (
        [(m.name, m.effects) for m in mods]
        + ([(arcane.name, arcane.effects)] if arcane else [])
        + set_entries(mods, sets or {})
    )
    share = weapon.bonus_element.max_share if bonus and weapon.bonus_element else None
    stats = AttackStats(
        damage=weapon.damage,
        critical_chance=weapon.critical_chance,
        critical_multiplier=weapon.critical_multiplier,
        status_chance=weapon.status_chance,
        multishot=1.0,
    )
    return MeleeLoadout(
        weapon=weapon,
        named=[(n, _without_combo(e)) for n, e in entries],
        parts=[(stats, None)],
        bonus_element=(bonus, share) if bonus is not None and share is not None else None,
        combo_only=[n for n, e in entries if any(x.per_combo for x in e.effects)],
    )


def _without_combo(entry: Effects) -> Effects:
    if not any(e.per_combo for e in entry.effects):
        return entry
    return entry.model_copy(update={"effects": [e for e in entry.effects if not e.per_combo]})
