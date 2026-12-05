"""A melee slam build (PLAN G96): one heavy slam per reference cycle, scored over its crowd.

Each slam hit: the weapon's heavy slam damage (DE `heavySlamRadialDamage`, 3x weapon damage,
Melee:686) as a single-element Blast base (Melee:65), modded like a heavy attack:
[base x (1 + damage mods) x (1 + elemental mods)] x combo multiplier (Melee:641-648), times
the separate Slam Damage multiplier (Melee:179). Heavy-attack crit values count ("x2 for Heavy
Attacks", `HEAVY_ATTACK`). Attack speed does not change the cycle; slams have no wind-up
(Melee:709).

Combo at each slam: Initial Combo regenerates at 40 points/s after a heavy attack spends it
(Melee_Combo:135), Heavy Attack Efficiency keeps its share (Melee_Combo:192), so in steady
state c = min(IC, 40 x cycle / (1 - e)) points, as a multiplier by the combo table (1x below
the first tier, Melee_Combo:59-92); per-combo effects count at that multiplier.

Incarnon Form slam mechanics (`melee.incarnon`, G99): the form's Heavy Attack Efficiency on
slams joins the mods'; a slam field (Furax) is one more part per slam, over its own disc.

Crowd: the full circle of the base heavy slam radius (small jump: no height bonus, Melee:688)
x the Primer's density, 1 to its cap; damage falls linearly to 70% at the edge (Melee:688),
0.8 on average over the disc (`domain.melee.disc_falloff_average`), applied to every hit;
follow-through does not apply to slams (Melee:35, :817). Score = single-target score at that
average falloff / N enemies (lower is better).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus
from app.domain.damage.hit import AttackStats, Bonus, modded_hit
from app.domain.enemies.crowd import DENSITY, MAX_PRIMED
from app.domain.mods.conditions import KillTimes
from app.domain.mods.effects import HEAVY_ATTACK, Effect, Operation, Stat, Trigger
from app.domain.mods.stats import modded
from app.domain.status.rules import StatusRules
from app.domain.weapons.fire_rate import Firing, effective_fire_rate
from app.domain.weapons.kinds import ShotType
from app.domain.weapons.melee import (
    combo_multiplier,
    disc_area,
    disc_falloff_average,
    enemies_hit,
    slam_combo,
)
from app.gamedata.enemies import Enemy, FactionModifiers
from app.gamedata.melee.rules import MeleeRules
from app.gamedata.melee.weapons import MeleeWeapon, SlamField
from app.gamedata.models import Arcane, Attack, Effects, Headshot, Mod, ModSet
from app.optimize.fight.combat import Combat, Horizon, combat
from app.optimize.fight.loadout import bonuses
from app.optimize.fight.shot import Part, Shot, stats_of
from app.optimize.melee.arcanes import armed
from app.optimize.melee.incarnon import FIELD_ATTACK, field_crowd, field_hit, mechanic
from app.optimize.melee.loadout import MELEE_KILLS, at_combo, bonus_element, melee_entries


@dataclass(frozen=True)
class SlamLoadout:
    weapon: MeleeWeapon
    named: list[tuple[str, Effects]]  # per-combo effects at `combo`
    parts: list[Part]  # the heavy slam hit
    bonus_element: tuple[DamageType, float] | None
    combo_points: float  # at each slam, steady state
    combo: float  # its multiplier
    cycle_s: float  # one slam per cycle
    falloff: float  # average damage share over the slam's disc
    field: SlamField | None = None  # the form's slam field: the last part

    @property
    def mark(self) -> Headshot | None:
        return None

    @property
    def value_class(self) -> str:
        return HEAVY_ATTACK

    @property
    def kill_triggers(self) -> frozenset[Trigger]:
        return MELEE_KILLS

    @property
    def fight_start(self) -> bool:
        return False

    @property
    def kill_times(self) -> KillTimes | None:
        return None

    @property
    def beam_ramp_start(self) -> float | None:
        return None

    @property
    def sniper_combo_min(self) -> int | None:
        return None

    def aimed(self) -> list[tuple[str, Effects]]:
        return self.named

    def body_bonuses(self) -> list[Bonus]:
        return bonuses(self.value_class, [e for _, e in self.named])

    def shot(self, b: list[Bonus]) -> Shot:
        """One heavy slam: the base scaled by Slam Damage x combo x falloff, then modded, with
        the melee arcanes. No Melee Influence: it triggers only from direct strikes
        (Melee_Influence:46)."""
        b, base = weapon_base(self.weapon, b)
        scale = modded(1.0, Stat.SLAM_DAMAGE, b) * self.combo * self.falloff * base
        hits = []
        for stats, _ in self.parts[: len(self.parts) - (self.field is not None)]:
            scaled = {t: v * scale for t, v in stats.damage.items()}
            hit = modded_hit(with_damage(stats, scaled), b, self.bonus_element)
            hits.append(armed(hit, b))
        if self.field:
            crowd = field_crowd(self.field, slam_crowd(self.weapon))
            hits.append(field_hit(self.field, self.cycle_s, crowd, b))
        firing = Firing(
            fire_rate=1 / self.cycle_s,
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
        rate = effective_fire_rate(firing, 1.0)
        return Shot(hits, rate, 1.0, None, firing, False)


def weapon_base(weapon: MeleeWeapon, b: list[Bonus]) -> tuple[list[Bonus], float]:
    """Incarnon "+N base damage" is added to the heavy slam once, not multiplied by the heavy
    attack multiplier (Melee:681): the other bonuses and the factor on the slam's own base."""
    add = math.fsum(v for e, v in b if _base_damage(e))
    if not add:
        return b, 1.0
    total = weapon.heavy_slam_radial_damage
    return [x for x in b if not _base_damage(x.effect)], (total + add) / total


def _base_damage(e: Effect) -> bool:
    return e.stat == Stat.DAMAGE and e.operation == Operation.BASE


def with_damage(stats: AttackStats, damage: dict[DamageType, float]) -> AttackStats:
    return AttackStats(
        damage=damage,
        critical_chance=stats.critical_chance,
        critical_multiplier=stats.critical_multiplier,
        status_chance=stats.status_chance,
        multishot=stats.multishot,
    )


def slam_loadout(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    rules: MeleeRules,
    bonus: DamageType | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    incarnon: Sequence[tuple[str, Effects]] = (),
) -> SlamLoadout:
    """`incarnon`: Incarnon Form and perk entries (`melee.incarnon.form_entries`)."""
    entries = melee_entries(weapon, mods, bonus, arcane, sets, exilus, incarnon)
    # Initial Combo and efficiency: unconditional, melee-kill stacks at max (G78).
    b = bonuses(HEAVY_ATTACK, [e for _, e in entries], triggers=MELEE_KILLS)
    combo, slam = rules.combo, rules.heavy_slam
    form = mechanic(weapon)
    own = form.slam_efficiency if form else 0.0
    efficiency = min(combo.efficiency_cap, modded(0.0, Stat.HEAVY_ATTACK_EFFICIENCY, b) + own)
    points = slam_combo(
        modded(0.0, Stat.INITIAL_COMBO, b), efficiency, combo.regen_per_s, slam.cycle_s
    )
    multiplier = combo_multiplier(points, combo.hits_per_tier, combo.max_multiplier)
    stats = stats_of(weapon, {slam.damage_type: weapon.heavy_slam_radial_damage})
    # Radial damage: no Condition Overload (Ruvox:141, Condition_Overload_(Mechanic):826).
    radial = Attack(
        name="Heavy Slam",
        fire_rate=1 / slam.cycle_s,
        critical_chance=stats.critical_chance,
        critical_multiplier=stats.critical_multiplier,
        status_chance=stats.status_chance,
        shot_type=ShotType.AOE,
        damage=dict(stats.damage),
        direct_bonus=DirectBonus.NONE,
    )
    named, element = at_combo(entries, multiplier), bonus_element(weapon, bonus)
    field = form.slam_field if form else None
    return SlamLoadout(
        weapon=weapon,
        named=named,
        parts=[Part(stats, radial), *([Part(stats, FIELD_ATTACK)] if field else [])],
        bonus_element=element,
        combo_points=points,
        combo=multiplier,
        cycle_s=slam.cycle_s,
        falloff=disc_falloff_average(slam.edge_damage),
        field=field,
    )


@dataclass(frozen=True)
class SlamCombat:
    single: Combat  # one target at the average falloff
    enemies: float  # expected enemies in the slam's circle

    @property
    def score(self) -> float:
        """Average kill time over the enemies hit (lower is better)."""
        return self.single.score / self.enemies


def slam_crowd(weapon: MeleeWeapon) -> float:
    return enemies_hit(DENSITY, disc_area(weapon.heavy_slam_radius), MAX_PRIMED)


def slam_combat(
    lo: SlamLoadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> SlamCombat:
    return SlamCombat(combat(lo, enemies, factions, rules, horizon), slam_crowd(lo.weapon))
