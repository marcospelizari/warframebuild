import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.melee.slam import slam_combat, slam_crowd, slam_loadout


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_heavy_slam_is_blast_at_the_average_falloff(gamedata: GameData) -> None:
    """3x weapon damage as Blast (Melee:65, :686), 0.8 average falloff, no Initial Combo: 1x."""
    w = _weapon(gamedata, "Skana Prime")
    lo = slam_loadout(w, [], gamedata.melee_rules)
    hit = lo.shot(lo.body_bonuses()).hits[0]
    assert (lo.combo_points, lo.combo) == (0.0, 1.0)
    assert set(hit.damage) == {DamageType.BLAST}
    assert hit.base_total == pytest.approx(3 * math.fsum(w.damage.values()) * 0.8)


def test_seismic_wave_is_a_separate_multiplier(gamedata: GameData) -> None:
    """+200% Slam Damage multiplies the Pressure Point-modded slam (Melee:179)."""
    w = _weapon(gamedata, "Skana Prime")
    rules = gamedata.melee_rules
    pp = slam_loadout(w, _mods(gamedata, "Pressure Point"), rules)
    both = slam_loadout(w, _mods(gamedata, "Pressure Point", "Seismic Wave"), rules)
    a = pp.shot(pp.body_bonuses()).hits[0]
    b = both.shot(both.body_bonuses()).hits[0]
    assert a.modded_base == pytest.approx(w.heavy_slam_radial_damage * 0.8 * 2.2)
    assert b.projectile_damage == pytest.approx(3 * a.projectile_damage, rel=0.01)


def test_slam_lands_at_the_steady_state_combo(gamedata: GameData) -> None:
    """Corrupt Charge +30 Initial Combo: 30 points at each 1 s slam (below 40/s x 1 s), 2x;
    the slam's crit counts its heavy-attack value and Blood Rush counts at 2x."""
    w = _weapon(gamedata, "Skana Prime")
    rules = gamedata.melee_rules
    plain = slam_loadout(w, [], rules)
    lo = slam_loadout(w, _mods(gamedata, "Corrupt Charge", "Blood Rush"), rules)
    assert lo.combo_points == pytest.approx(30.0)
    assert lo.combo == 2.0
    hit = lo.shot(lo.body_bonuses()).hits[0]
    base = plain.shot(plain.body_bonuses()).hits[0]
    assert hit.projectile_damage == pytest.approx(2 * base.projectile_damage, rel=0.01)
    assert hit.critical_chance == pytest.approx(w.critical_chance * (1 + 0.4 * (2 - 1)))
    assert lo.value_class == "Heavy Attack"


def test_one_slam_per_cycle_whatever_the_attack_speed(gamedata: GameData) -> None:
    lo = slam_loadout(
        _weapon(gamedata, "Skana Prime"), _mods(gamedata, "Fury"), gamedata.melee_rules
    )
    assert lo.shot(lo.body_bonuses()).rate == pytest.approx(
        1 / gamedata.melee_rules.heavy_slam.cycle_s
    )


def test_slam_crowd_is_the_full_circle_capped(gamedata: GameData) -> None:
    """Tenet Exec heavy slam radius 4 m: 1/32 x pi 4² = 1.57 enemies; Skana Prime 7 m: 4.81.
    No follow-through on slams (Melee:35)."""
    assert slam_crowd(_weapon(gamedata, "Tenet Exec")) == pytest.approx(math.pi * 16 / 32)
    assert slam_crowd(_weapon(gamedata, "Skana Prime")) == pytest.approx(math.pi * 49 / 32)
    data = gamedata
    lo = slam_loadout(_weapon(data, "Tenet Exec"), [], data.melee_rules)
    scored = slam_combat(lo, data.enemies, data.factions, data.status_rules)
    assert scored.score == pytest.approx(scored.single.score / (math.pi * 16 / 32))


def test_condition_overload_skips_the_slam(gamedata: GameData) -> None:
    """Radial damage: no Condition Overload (Ruvox:141, Condition_Overload_(Mechanic):826)."""
    lo = slam_loadout(_weapon(gamedata, "Tenet Exec"), [], gamedata.melee_rules)
    ((_, radial),) = lo.parts
    assert radial is not None and radial.direct_bonus == DirectBonus.NONE
