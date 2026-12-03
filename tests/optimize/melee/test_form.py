"""Incarnon Form mechanics of reference/melee_incarnon.json (PLAN G99, M-h2)."""

import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.crowd import DENSITY, MAX_PRIMED
from app.domain.mods.effects import HEAVY_ATTACK, Stat
from app.domain.mods.stats import modded
from app.domain.weapons.melee import disc_area, enemies_hit, slam_combo
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.fight.combat import timeline
from app.optimize.fight.loadout import bonuses
from app.optimize.melee.builds import modes
from app.optimize.melee.combat import melee_combat, swing_crowd
from app.optimize.melee.incarnon import chosen, form_entries
from app.optimize.melee.loadout import MELEE_KILLS, MeleeLoadout, melee_loadout
from app.optimize.melee.slam import slam_crowd, slam_loadout

TOP = 12.0


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def _obex(data: GameData, perk: str | None, *mods: str) -> MeleeLoadout:
    obex = _weapon(data, "Prisma Obex")
    perks = chosen(obex, [perk] if perk else [])
    return melee_loadout(obex, _mods(data, *mods), combo=TOP, incarnon=form_entries(obex, perks))


def test_finisher_loop_only_with_balanced_stagger(gamedata: GameData) -> None:
    """Armored Finisher has the same +10 base damage but no stun: no finishers."""
    for perk in (None, "Armored Finisher"):
        lo = _obex(gamedata, perk)
        assert lo.finisher is None
        assert not any(h.cinematic for h in lo.shot(lo.body_bonuses()).hits)
    lo = _obex(gamedata, "Balanced Stagger")
    assert lo.finisher is not None and lo.finisher.bonus == 0.0
    shot = lo.shot(lo.body_bonuses())
    assert [h.cinematic for h in shot.hits] == [False, True]


def test_finisher_damage_and_its_animation(gamedata: GameData) -> None:
    """20% stun per enemy hit, one finisher each: 8x modded weapon damage x (1 + stealth
    bonus + crit chance x crit multiplier), stealth bonus 1 + 0.2 x 30, over every enemy
    within 12 m (Finisher:102, :112, :306; Incarnon_Evolutions:2778); each costs its
    animation time between swings."""
    lo = _obex(gamedata, "Balanced Stagger")
    assert lo.finisher is not None
    loop = lo.finisher.loop
    shot = lo.shot(lo.body_bonuses())
    hit, fin = shot.hits
    _, n, share = swing_crowd(lo)
    crowd = enemies_hit(DENSITY, disc_area(12), MAX_PRIMED)
    one = hit.modded_base * 8 * (1 + (1 + 0.2 * 30) + hit.critical_chance * hit.critical_multiplier)
    assert fin.multishot == pytest.approx(0.2 * n)
    assert fin.projectile_damage == pytest.approx(one * crowd / share, rel=1e-3)
    assert fin.critical_chance == 0.0 and fin.status_chance == 0.0
    swings = lo.weapon.attack_speed
    assert shot.rate == pytest.approx(1 / (1 / swings + 0.2 * n * loop.time_s))


def test_elemental_mods_count_half_in_the_finisher(gamedata: GameData) -> None:
    """Finisher:110: elemental and physical mods apply half their bonus."""
    plain = _obex(gamedata, "Balanced Stagger")
    heat = _obex(gamedata, "Balanced Stagger", "Molten Impact")
    h0, f0 = plain.shot(plain.body_bonuses()).hits
    h1, f1 = heat.shot(heat.body_bonuses()).hits
    bonus = h1.projectile_damage / h1.modded_base - 1
    assert bonus > 0
    assert f1.projectile_damage / f0.projectile_damage == pytest.approx(1 + bonus / 2, rel=1e-3)
    assert h1.modded_base == pytest.approx(h0.modded_base)


def test_finisher_damage_ignores_armor(gamedata: GameData) -> None:
    """Finisher damage bypasses armor (Damage:363): the timeline sends it unarmored."""
    enemy = max(gamedata.enemies, key=lambda e: e.armor)
    with_loop, without = (_obex(gamedata, p) for p in ("Balanced Stagger", "Armored Finisher"))

    def unarmored(lo: MeleeLoadout) -> float:
        return math.fsum(math.fsum(e.unarmored) for e in timeline(lo, enemy, gamedata.status_rules))

    assert unarmored(with_loop) > unarmored(without) + 1e3


def test_finisher_loop_ranks_ahead(gamedata: GameData) -> None:
    args = (gamedata.enemies, gamedata.factions, gamedata.status_rules)
    loop = melee_combat(_obex(gamedata, "Balanced Stagger"), *args)
    plain = melee_combat(_obex(gamedata, "Armored Finisher"), *args)
    assert loop.score < plain.score


def test_furax_and_sibear_are_slam_weapons(gamedata: GameData) -> None:
    for name in ("Furax", "Sibear"):  # MK1-Furax, Furax Wraith: test_melee_incarnon
        assert modes(_weapon(gamedata, name)) == ["normal", "slam"]


def test_furax_slam_field(gamedata: GameData) -> None:
    """Heat 50/s over 5 m, one field at a time: melee damage, elemental and faction mods
    apply; not the combo multiplier; 0% crit and 50% status whatever the mods
    (Incarnon_Evolutions:1705-1710)."""
    furax = _weapon(gamedata, "Furax")
    form = form_entries(furax, [])
    rules = gamedata.melee_rules
    crowd = enemies_hit(DENSITY, disc_area(5), MAX_PRIMED) / slam_crowd(furax)
    lo = slam_loadout(furax, [], rules, incarnon=form)
    assert lo.field is not None
    _, field = lo.shot(lo.body_bonuses()).hits
    assert field.damage == {DamageType.HEAT: pytest.approx(50 * 2 * crowd)}  # +100% melee
    assert (field.critical_chance, field.status_chance) == (0.0, 0.5)
    combo = slam_loadout(furax, _mods(gamedata, "Corrupt Charge"), rules, incarnon=form)
    assert combo.combo > lo.combo
    assert combo.shot(combo.body_bonuses()).hits[1].damage == field.damage
    modded = slam_loadout(
        furax,
        _mods(gamedata, "Molten Impact", "Smite Grineer", "Melee Prowess"),
        rules,
        incarnon=form,
    )
    _, f = modded.shot(modded.body_bonuses()).hits
    assert f.projectile_damage > field.projectile_damage
    assert f.faction_multiplier and f.status_chance == 0.5


def test_furax_slams_keep_90_percent_of_the_combo(gamedata: GameData) -> None:
    """Heavy Slams receive 90% Heavy Attack Efficiency (Incarnon_Evolutions:1705), up to the
    cap (Melee_Combo:190-197)."""
    furax = _weapon(gamedata, "Furax")
    mods, rules = _mods(gamedata, "Corrupt Charge", "Galvanized Reflex"), gamedata.melee_rules
    form = slam_loadout(furax, mods, rules, incarnon=form_entries(furax, []))
    bare = slam_loadout(furax.model_copy(update={"evolutions": None}), mods, rules)
    b = bonuses(HEAVY_ATTACK, [e for _, e in form.named], triggers=MELEE_KILLS)
    initial = modded(0.0, Stat.INITIAL_COMBO, b)
    efficiency = min(0.9, modded(0.0, Stat.HEAVY_ATTACK_EFFICIENCY, b) + 0.9)
    assert initial > 0
    assert form.combo_points == pytest.approx(slam_combo(initial, efficiency, 40, 1.0))
    assert form.combo_points > bare.combo_points


def test_sibear_slam_has_no_field(gamedata: GameData) -> None:
    sibear = _weapon(gamedata, "Sibear")
    lo = slam_loadout(sibear, [], gamedata.melee_rules, incarnon=form_entries(sibear, []))
    assert lo.field is None and len(lo.shot(lo.body_bonuses()).hits) == 1


def test_ruvox_converts_impact_to_puncture(gamedata: GameData) -> None:
    """Ruvox:54: 100% of Impact converted to Puncture."""
    ruvox = _weapon(gamedata, "Ruvox")
    lo = melee_loadout(ruvox, [], combo=TOP, incarnon=form_entries(ruvox, []))
    (stats, _) = lo.parts[0]
    assert DamageType.IMPACT not in stats.damage
    assert math.fsum(stats.damage.values()) == pytest.approx(math.fsum(ruvox.damage.values()))
