import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.damage.direct_bonus import DirectBonus
from app.domain.weapons.kinds import MeleeClass
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.melee.throw import throw_combat, throw_crowd, throw_loadout


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_glaive_prime_throw_data_comes_from_the_module(gamedata: GameData) -> None:
    """Module Glaive Prime: throw 1.25/s, recall explosion 592 Blast, 4.8 m, no falloff."""
    g = _weapon(gamedata, "Glaive Prime").throw
    assert g is not None
    assert g.throw.fire_rate == 1.25
    assert g.explosion.damage == {DamageType.BLAST: 592.0}
    assert g.radius == 4.8 and g.edge_damage == pytest.approx(1.0)
    assert all(
        (w.throw is not None) == (w.weapon_class == MeleeClass.GLAIVE) for w in gamedata.melee
    )


def test_one_throw_and_explosion_per_cycle(gamedata: GameData) -> None:
    """No mods: 0.8 s cycle, no Initial Combo so 1x; the explosion at full damage over its
    disc (Reduction 0); the throw unscaled."""
    w = _weapon(gamedata, "Glaive Prime")
    lo = throw_loadout(w, [], gamedata.melee_rules)
    shot = lo.shot(lo.body_bonuses())
    throw, explosion = shot.hits
    assert lo.cycle_s == pytest.approx(0.8)
    assert shot.rate == pytest.approx(1.25)
    assert (lo.combo_points, lo.combo) == (0.0, 1.0)
    assert lo.falloff == pytest.approx(1.0)
    assert explosion.base_total == pytest.approx(592)
    assert throw.base_total == pytest.approx(180)


def test_attack_speed_shortens_the_cycle(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    lo = throw_loadout(w, _mods(gamedata, "Fury"), gamedata.melee_rules)
    shot = lo.shot(lo.body_bonuses())
    assert shot.rate_factor > 1
    assert shot.rate == pytest.approx(1.25 * shot.rate_factor)
    assert lo.cycle_s == pytest.approx(0.8 / shot.rate_factor)


def test_combo_multiplies_the_explosion_only(gamedata: GameData) -> None:
    """Corrupt Charge +30 Initial Combo: min(30, 40/s x 0.8 s) = 30 points, 2x (Melee:1373)."""
    w = _weapon(gamedata, "Glaive Prime")
    rules = gamedata.melee_rules
    plain = throw_loadout(w, [], rules)
    lo = throw_loadout(w, _mods(gamedata, "Corrupt Charge"), rules)
    assert lo.combo_points == pytest.approx(30.0) and lo.combo == 2.0
    a = plain.shot(plain.body_bonuses()).hits
    b = lo.shot(lo.body_bonuses()).hits
    assert b[0].projectile_damage == pytest.approx(a[0].projectile_damage)
    assert b[1].projectile_damage == pytest.approx(2 * a[1].projectile_damage, rel=0.01)


def test_heavy_attack_crit_counts_on_the_explosion_only(gamedata: GameData) -> None:
    """True Steel: x2 for heavy attacks (Melee:748): the explosion, not the throw."""
    w = _weapon(gamedata, "Glaive Prime")
    lo = throw_loadout(w, _mods(gamedata, "True Steel"), gamedata.melee_rules)
    throw, explosion = lo.shot(lo.body_bonuses()).hits
    bonus = (throw.critical_chance / 0.24) - 1
    assert explosion.critical_chance == pytest.approx(0.24 * (1 + 2 * bonus))


def test_forced_procs(gamedata: GameData) -> None:
    """Throw: guaranteed Impact (Glaive_(Weapon_Type):13) beside its own; explosion: its own."""
    lo = throw_loadout(_weapon(gamedata, "Glaive Prime"), [], gamedata.melee_rules)
    (_, throw), (_, explosion) = lo.parts
    assert throw is not None and explosion is not None
    assert DamageType.IMPACT in (throw.forced_procs or [])
    assert explosion.forced_procs == [DamageType.IMPACT, DamageType.SLASH]
    w = _weapon(gamedata, "Glaive Prime")
    assert w.throw is not None
    bare = w.throw.model_copy(
        update={"throw": w.throw.throw.model_copy(update={"forced_procs": []})}
    )
    lo = throw_loadout(w.model_copy(update={"throw": bare}), [], gamedata.melee_rules)
    assert lo.parts[0][1] is not None and lo.parts[0][1].forced_procs == [DamageType.IMPACT]


def test_crowd_is_the_explosion_disc(gamedata: GameData) -> None:
    """1/32 per m² x pi 4.8² = 2.26 enemies; score = single-target score / that."""
    w = _weapon(gamedata, "Glaive Prime")
    assert throw_crowd(w) == pytest.approx(math.pi * 4.8**2 / 32)
    lo = throw_loadout(w, [], gamedata.melee_rules)
    scored = throw_combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    assert scored.score == pytest.approx(scored.single.score / throw_crowd(w))


def test_only_glaives_throw(gamedata: GameData) -> None:
    with pytest.raises(ValueError, match="not a glaive"):
        throw_loadout(_weapon(gamedata, "Skana Prime"), [], gamedata.melee_rules)


def test_condition_overload_counts_on_the_throw_only(gamedata: GameData) -> None:
    """Glaive_Prime:24: Condition Overload does not affect the explosion."""
    lo = throw_loadout(_weapon(gamedata, "Glaive Prime"), [], gamedata.melee_rules)
    (_, throw), (_, explosion) = lo.parts
    assert throw is not None and throw.direct_bonus == DirectBonus.ADDING
    assert explosion is not None and explosion.direct_bonus == DirectBonus.NONE
