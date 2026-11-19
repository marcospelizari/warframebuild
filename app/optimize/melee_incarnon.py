"""Incarnon melee builds (PLAN G99): always in Incarnon Form (Q3, steady state; entering it is
not counted). The form's EVO1 stats (the common part, Q2) and one perk per EVO tier, best or
none (G83), count as named entries beside the mods. Perks for the normal form only never act.
The weapon's own mechanic (reference/melee_incarnon.json) adds shot parts: the Obex finisher
loop on normal attacks, the Furax slam field, and Ruvox's damage conversion.
"""

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from app.domain.direct_bonus import DirectBonus
from app.domain.effects import DamageType, Support
from app.domain.hit import AttackStats, Bonus, ModdedHit, modded_hit
from app.domain.melee import disc_area, enemies_hit
from app.gamedata.melee import FinisherLoop, FormMechanic, MeleeWeapon, SlamField
from app.gamedata.models import Attack, Effects, Perk
from app.optimize.head import AOE
from app.optimize.loadout import BuildError
from app.optimize.primer import DENSITY, MAX_PRIMED
from app.optimize.search import Option

FORM = "Incarnon Form"  # entry name of the form's own stats


def perk_options(weapon: MeleeWeapon) -> list[list[Option]]:
    """One choice slot per EVO tier: none, or a fully modelled perk with effects (R6)."""
    ev = weapon.evolutions
    if ev is None:
        return []
    return [
        [None, *(p for p in ev.perks if p.tier == tier and _counted(p))]
        for tier in sorted({p.tier for p in ev.perks})
    ]


def chosen(weapon: MeleeWeapon, names: Sequence[str]) -> list[Perk]:
    """The named perks of `weapon`, at most one per EVO tier."""
    by_name = {p.name: p for p in weapon.evolutions.perks} if weapon.evolutions else {}
    out: list[Perk] = []
    for i, name in enumerate(names):
        perk = by_name.get(name)
        if perk is None:
            raise BuildError("unknown_perk", f"no perk {name!r}", f"perks[{i}]")
        if any(p.tier == perk.tier for p in out):
            raise BuildError("perk_tier_clash", f"two perks in EVO{perk.tier}", f"perks[{i}]")
        out.append(perk)
    return out


def form_entries(weapon: MeleeWeapon, perks: Sequence[Perk]) -> list[tuple[str, Effects]]:
    """The form's stats, then the perks that act in it; nothing for other weapons."""
    if weapon.evolutions is None:
        return []
    acting = [(p.name, p.effects) for p in perks if p.form != "normal"]
    return [(FORM, weapon.evolutions.form), *acting]


def _counted(p: Perk) -> bool:
    return p.form != "normal" and p.effects.support == Support.FULL and bool(p.effects.effects)


def mechanic(weapon: MeleeWeapon) -> FormMechanic | None:
    return weapon.evolutions.mechanic if weapon.evolutions else None


def converted(weapon: MeleeWeapon) -> dict[DamageType, float]:
    """Weapon damage per normal hit after the form's type conversion (Ruvox:54)."""
    m = mechanic(weapon)
    if m is None or not m.converts:
        return dict(weapon.damage)
    out: dict[DamageType, float] = {}
    for t, v in weapon.damage.items():
        to = m.converts.get(t, t)
        out[to] = out.get(to, 0.0) + v
    return out


@dataclass(frozen=True)
class Finisher:
    """The finisher loop of a build whose chosen perks include the stun perk (G99 Q4/Q7)."""

    loop: FinisherLoop
    bonus: float  # finisher damage bonus of the chosen perks


def finisher(weapon: MeleeWeapon, names: Collection[str]) -> Finisher | None:
    """`names`: the build's entry names (perks among them)."""
    m = mechanic(weapon)
    loop = m.finisher if m else None
    if loop is None or loop.stun_perk not in names:
        return None
    return Finisher(loop, math.fsum(v for p, v in loop.damage_perks.items() if p in names))


# Shot parts of form mechanics: area damage, no combo count, no Galvanized-style bonus.
FINISHER_ATTACK = Attack(
    name="Incarnon Finisher",
    fire_rate=1.0,
    critical_chance=0.0,
    critical_multiplier=1.0,
    status_chance=0.0,
    shot_type=AOE,
    damage={},
    direct_bonus=DirectBonus.NONE,
)
FIELD_ATTACK = FINISHER_ATTACK.model_copy(update={"name": "Incarnon Slam Field"})


def finisher_hit(
    f: Finisher,
    weapon: MeleeWeapon,
    hit: ModdedHit,
    swing: tuple[float, float],
    rate: float,
    speed: float,
) -> tuple[ModdedHit, float]:
    """(the finishers of one swing as one part, the swing rate with their animations).

    Every enemy hit is stunned at the stun chance and takes one finisher, dealt to every
    enemy in the radius (Incarnon_Evolutions:2778, :2786); in first-enemy units of the swing
    (`swing`: enemies hit, follow-through total). One finisher: modded weapon damage with
    elemental and physical mods at their kept share, x the class multiplier x (1 + stealth
    bonus + crit chance x crit multiplier) x (1 + finisher bonus) (Finisher:102, :109-112,
    :219, :229), as Finisher damage (no armor, Damage:363). Its animation speeds up with
    attack speed mods up to the cap (Finisher:14)."""
    loop = f.loop
    enemies, share = swing
    per_swing = loop.stun_chance * enemies
    base = hit.modded_base
    mods = hit.projectile_damage / base - 1 if base > 0 else 0.0
    weapon_damage = base * (1 + loop.element_share * mods)
    stealth = 1 + loop.stealth_per_rank * weapon.max_rank  # Finisher:102
    crit = hit.critical_chance * hit.critical_multiplier
    one = weapon_damage * loop.multiplier * (1 + stealth + crit) * (1 + f.bonus)
    crowd = enemies_hit(DENSITY, disc_area(loop.radius), MAX_PRIMED)
    stats = AttackStats(
        damage={DamageType.IMPACT: one * crowd / share},
        critical_chance=0.0,
        critical_multiplier=1.0,
        status_chance=0.0,
        multishot=per_swing,
    )
    part = replace(modded_hit(stats, []), cinematic=True)
    animation = loop.time_s / min(speed, loop.attack_speed_cap)
    return part, 1 / (1 / rate + per_swing * animation)


def field_hit(field: SlamField, cycle_s: float, crowd: float, b: list[Bonus]) -> ModdedHit:
    """The slam field over one slam cycle, one field at a time, in first-enemy units of the
    slam (`crowd`: field enemies / slam enemies): melee damage, elemental and faction mods
    apply; crit chance 0 and its own status chance (Incarnon_Evolutions:1705-1710)."""
    stats = AttackStats(
        damage={field.damage_type: field.damage_per_s * min(cycle_s, field.duration_s) * crowd},
        critical_chance=0.0,
        critical_multiplier=1.0,
        status_chance=field.status_chance,
        multishot=1.0,
    )
    hit = modded_hit(stats, b)
    return replace(
        hit,
        critical_chance=0.0,
        head_critical_chance=0.0,
        crit_upgrade_chance=0.0,
        critical_multiplier=1.0,
        status_chance=field.status_chance,
    )


def field_crowd(field: SlamField, slam_enemies: float) -> float:
    """Enemies in the field's disc per enemy the slam hits."""
    return enemies_hit(DENSITY, disc_area(field.radius), MAX_PRIMED) / slam_enemies
