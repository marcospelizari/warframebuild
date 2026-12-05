"""A glaive throw build (PLAN G96): one throw and in-flight detonation per cycle, scored over
the explosion's crowd.

Cycle: 1 / the throw's FireRate (wiki module), sped up by attack speed; no wind-up. Each cycle:
- the throw hits the target: the module's throw damage and stats as a normal hit, without the
  combo multiplier (Melee:1373) or heavy-attack values (Melee:748), with a guaranteed proc
  (Glaive_(Weapon_Type):13, `GlaiveThrowRules`) beside the module's forced procs;
- the explosion, a heavy attack (Melee:565): the module's explosion damage x combo multiplier,
  heavy-attack values, its forced procs (Glaive_(Weapon_Type):16), and its Falloff averaged
  over its disc (`disc_falloff_average`).

Combo at each explosion: the slam steady state (`slam_combo`) with the throw cycle.
Crowd: the Primer's density x pi R² of the explosion radius, 1 to the cap, no follow-through.
Score = single-target score / N enemies (lower is better). No Melee Influence on glaives
(Melee_Influence:48).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.domain.damage.damage_type import DamageType
from app.domain.damage.hit import AttackStats, Bonus, modded_hit
from app.domain.enemies.crowd import DENSITY, MAX_PRIMED
from app.domain.mods.conditions import KillTimes
from app.domain.mods.effects import HEAVY_ATTACK, Operation, Stat, Trigger
from app.domain.mods.stats import modded
from app.domain.status.rules import StatusRules
from app.domain.weapons.fire_rate import Firing, effective_fire_rate
from app.domain.weapons.melee import (
    combo_multiplier,
    disc_area,
    disc_falloff_average,
    enemies_hit,
    slam_combo,
)
from app.gamedata.enemies import Enemy, FactionModifiers
from app.gamedata.melee.rules import MeleeRules
from app.gamedata.melee.weapons import GlaiveThrow, MeleeWeapon
from app.gamedata.models import Arcane, Attack, Effects, Headshot, Mod, ModSet
from app.optimize.fight.combat import Combat, Horizon, combat
from app.optimize.fight.loadout import bonuses
from app.optimize.fight.shot import Part, Shot, stats_of
from app.optimize.melee.arcanes import armed
from app.optimize.melee.loadout import MELEE_KILLS, at_combo, bonus_element, melee_entries
from app.optimize.melee.slam import with_damage


@dataclass(frozen=True)
class ThrowLoadout:
    weapon: MeleeWeapon
    named: list[tuple[str, Effects]]  # per-combo effects at `combo`
    parts: list[Part]  # the throw, then the explosion
    bonus_element: tuple[DamageType, float] | None
    combo_points: float  # at each explosion, steady state
    combo: float  # its multiplier
    cycle_s: float  # one throw + explosion per cycle, after attack speed
    falloff: float  # average damage share over the explosion's disc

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
        """The throw (normal-hit values) and the explosion (x combo x falloff, heavy values)."""
        (throw, _), (explosion, _) = self.parts
        scale = self.combo * self.falloff
        scaled = with_damage(explosion, {t: v * scale for t, v in explosion.damage.items()})
        hits = [
            armed(modded_hit(throw, normal_values(b), self.bonus_element), b),
            armed(modded_hit(scaled, b, self.bonus_element), b),
        ]
        thrown = self.parts[0].attack
        assert thrown is not None and thrown.fire_rate is not None
        firing = Firing(
            fire_rate=thrown.fire_rate,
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


def normal_values(b: list[Bonus]) -> list[Bonus]:
    """Bonuses resolved at heavy-attack values, back at their plain value (additive only)."""
    out = []
    for e, v in b:
        heavy = e.class_values.get(HEAVY_ATTACK)
        if heavy is None or heavy == e.value:
            out.append(Bonus(e, v))
            continue
        if e.operation == Operation.MULTIPLY or heavy == 0:
            raise ValueError(f"{e.stat}: no plain value for a heavy-attack factor")
        out.append(Bonus(e, v * e.value / heavy))
    return out


def _stats(a: Attack) -> AttackStats:
    return stats_of(a, dict(a.damage))


def _forcing(a: Attack, proc: DamageType) -> Attack:
    procs = list(a.forced_procs or [])
    return a.model_copy(update={"forced_procs": procs if proc in procs else [*procs, proc]})


def glaive(weapon: MeleeWeapon) -> GlaiveThrow:
    if weapon.throw is None:
        raise ValueError(f"{weapon.name}: not a glaive (no throw attacks)")
    return weapon.throw


def throw_loadout(
    weapon: MeleeWeapon,
    mods: Sequence[Mod],
    rules: MeleeRules,
    bonus: DamageType | None = None,
    arcane: Arcane | None = None,
    sets: Mapping[str, ModSet] | None = None,
    exilus: Mod | None = None,
    incarnon: Sequence[tuple[str, Effects]] = (),
) -> ThrowLoadout:
    """`incarnon`: Incarnon Form and perk entries (`melee.incarnon.form_entries`)."""
    g = glaive(weapon)
    assert g.throw.fire_rate is not None
    entries = melee_entries(weapon, mods, bonus, arcane, sets, exilus, incarnon)
    # Attack speed, Initial Combo and efficiency: unconditional, melee-kill stacks at max (G78).
    b = bonuses(HEAVY_ATTACK, [e for _, e in entries], triggers=MELEE_KILLS)
    combo = rules.combo
    cycle = 1 / (g.throw.fire_rate * modded(1.0, Stat.FIRE_RATE, b))
    efficiency = min(combo.efficiency_cap, modded(0.0, Stat.HEAVY_ATTACK_EFFICIENCY, b))
    points = slam_combo(modded(0.0, Stat.INITIAL_COMBO, b), efficiency, combo.regen_per_s, cycle)
    multiplier = combo_multiplier(points, combo.hits_per_tier, combo.max_multiplier)
    thrown = _forcing(g.throw, rules.glaive_throw.throw_forced_proc)
    return ThrowLoadout(
        weapon=weapon,
        named=at_combo(entries, multiplier),
        parts=[Part(_stats(thrown), thrown), Part(_stats(g.explosion), g.explosion)],
        bonus_element=bonus_element(weapon, bonus),
        combo_points=points,
        combo=multiplier,
        cycle_s=cycle,
        falloff=disc_falloff_average(g.edge_damage),
    )


@dataclass(frozen=True)
class ThrowCombat:
    single: Combat  # one target: the throw and the explosion at the average falloff
    enemies: float  # expected enemies in the explosion's circle

    @property
    def score(self) -> float:
        """Average kill time over the enemies hit (lower is better)."""
        return self.single.score / self.enemies


def throw_crowd(weapon: MeleeWeapon) -> float:
    return enemies_hit(DENSITY, disc_area(glaive(weapon).radius), MAX_PRIMED)


def throw_combat(
    lo: ThrowLoadout,
    enemies: list[Enemy],
    factions: list[FactionModifiers],
    rules: StatusRules,
    horizon: Horizon | None = None,
) -> ThrowCombat:
    return ThrowCombat(combat(lo, enemies, factions, rules, horizon), throw_crowd(lo.weapon))
