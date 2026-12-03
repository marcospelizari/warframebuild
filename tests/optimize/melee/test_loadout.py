import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.faction import Faction
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import BuildError
from app.optimize.melee.loadout import melee_loadout

TOP = 12.0  # combo multiplier of normal-attack builds (G96 Q3, Melee_Combo:88)


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_unmodded_hit_is_the_weapon_s_normal_attack(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    lo = melee_loadout(w, [], combo=TOP)
    shot = lo.shot(lo.body_bonuses())
    hit = shot.hits[0]
    assert hit.multishot == 1
    assert hit.base_total == pytest.approx(math.fsum(w.damage.values()))
    assert hit.critical_chance == pytest.approx(w.critical_chance)
    assert shot.rate == pytest.approx(w.attack_speed)
    assert shot.magazine is None


def test_pressure_point_raises_base_damage(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    plain = melee_loadout(w, [], combo=TOP)
    modded = melee_loadout(w, _mods(gamedata, "Pressure Point"), combo=TOP)
    before = plain.shot(plain.body_bonuses()).hits[0].modded_base
    after = modded.shot(modded.body_bonuses()).hits[0].modded_base
    assert after == pytest.approx(before * 2.2)  # +120% Melee Damage


def test_fury_raises_attack_speed(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    lo = melee_loadout(w, _mods(gamedata, "Fury"), combo=TOP)
    assert lo.shot(lo.body_bonuses()).rate == pytest.approx(w.attack_speed * 1.3)


def test_element_mod_adds_its_element(gamedata: GameData) -> None:
    lo = melee_loadout(
        _weapon(gamedata, "Skana Prime"), _mods(gamedata, "Molten Impact"), combo=TOP
    )
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert hit.damage[DamageType.HEAT] == pytest.approx(0.9 * hit.base_total, rel=0.02)


def test_two_elements_combine_in_slot_order(gamedata: GameData) -> None:
    lo = melee_loadout(
        _weapon(gamedata, "Skana Prime"), _mods(gamedata, "Molten Impact", "North Wind"), combo=TOP
    )
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert DamageType.BLAST in hit.damage  # Heat + Cold
    assert DamageType.HEAT not in hit.damage


def test_tenet_bonus_element_adds_damage(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Tenet Exec")
    plain = melee_loadout(w, [], combo=TOP)
    bonus = melee_loadout(w, [], bonus=DamageType.HEAT, combo=TOP)
    assert bonus.bonus_element == (DamageType.HEAT, 0.6)
    hit = bonus.shot(bonus.body_bonuses()).hits[0]
    base = plain.shot(plain.body_bonuses()).hits[0]
    assert hit.damage[DamageType.HEAT] == pytest.approx(0.6 * base.base_total, rel=0.02)
    with pytest.raises(BuildError, match="has no heat bonus"):
        melee_loadout(_weapon(gamedata, "Skana Prime"), [], bonus=DamageType.HEAT, combo=TOP)


def test_faction_mod_multiplies_against_its_faction(gamedata: GameData) -> None:
    lo = melee_loadout(
        _weapon(gamedata, "Skana Prime"), _mods(gamedata, "Smite Grineer"), combo=TOP
    )
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert hit.faction_multiplier[Faction.GRINEER] == pytest.approx(1.3)


def test_build_rules_are_the_gun_rules(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    with pytest.raises(BuildError, match="twice"):
        melee_loadout(w, _mods(gamedata, "Fury", "Fury"), combo=TOP)
    with pytest.raises(BuildError, match="clash"):
        melee_loadout(w, _mods(gamedata, "Pressure Point", "Primed Pressure Point"), combo=TOP)
    gun_mod = next(m for m in gamedata.mods.mods if m.name == "Serration")
    with pytest.raises(BuildError, match="primary mod"):
        melee_loadout(w, [gun_mod], combo=TOP)


def test_blood_rush_at_12x_adds_440_percent_to_the_crit_pool(gamedata: GameData) -> None:
    """0.40 x (12 - 1) = +440%, additive with True Steel (Blood_Rush:47)."""
    w = _weapon(gamedata, "Skana Prime")
    lo = melee_loadout(w, _mods(gamedata, "Blood Rush", "True Steel"), combo=TOP)
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert hit.critical_chance == pytest.approx(w.critical_chance * (1 + 1.2 + 4.4))
    low = melee_loadout(w, _mods(gamedata, "Blood Rush"), combo=4.0)
    assert low.shot(low.body_bonuses()).hits[0].critical_chance == pytest.approx(
        w.critical_chance * (1 + 0.4 * 3)
    )


def test_weeping_wounds_adds_to_the_status_pool(gamedata: GameData) -> None:
    """0.40 x (combo - 1) with the other status mods (Weeping_Wounds:35)."""
    w = _weapon(gamedata, "Skana Prime")
    lo = melee_loadout(w, _mods(gamedata, "Weeping Wounds"), combo=TOP)
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert hit.status_chance == pytest.approx(w.status_chance * (1 + 4.4))
    none = melee_loadout(w, _mods(gamedata, "Weeping Wounds"), combo=1.0)
    assert none.shot(none.body_bonuses()).hits[0].status_chance == pytest.approx(w.status_chance)


def test_melee_kill_stacks_count_at_max(gamedata: GameData) -> None:
    """Berserker Fury (+35% attack speed per melee kill, 2 stacks): kills of the swing are
    melee kills, at max stacks as gun kill stacks (G78)."""
    w = _weapon(gamedata, "Skana Prime")
    res = resolve(melee_loadout(w, _mods(gamedata, "Berserker Fury"), combo=TOP), False)
    assert res.needs_kills == ("Berserker Fury",)
    assert res.shot.rate == pytest.approx(w.attack_speed * 1.7)


def test_partial_sacrificial_steel_counts_its_parsed_critical_chance(gamedata: GameData) -> None:
    """G102: +220% Critical Chance counts (Sacrificial_Steel:2); x1.33 vs Sentients does not."""
    w = _weapon(gamedata, "Skana Prime")
    steel = _mods(gamedata, "Sacrificial Steel")
    lo = melee_loadout(w, steel, sets=gamedata.set_by_id, combo=TOP)
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert hit.critical_chance == pytest.approx(w.critical_chance * (1 + 2.2))
