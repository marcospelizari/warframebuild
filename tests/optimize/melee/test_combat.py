import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX
from app.gamedata.enemies import Enemy
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.fight.combat import timeline
from app.optimize.melee.combat import melee_combat, swing_crowd
from app.optimize.melee.loadout import melee_loadout

TOP = 12.0  # combo multiplier of normal-attack builds (G96 Q3, Melee_Combo:88)


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _enemy(data: GameData, name: str) -> Enemy:
    return next(e for e in data.enemies if e.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_hits_land_one_attack_interval_apart(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    lo = melee_loadout(w, _mods(gamedata, "Fury"), combo=TOP)
    events = timeline(lo, _enemy(gamedata, "Charger"), gamedata.status_rules)
    hits = [e.time for e in events if sum(e.armored) > 0]
    interval = 1 / (w.attack_speed * 1.3)
    assert hits[0] == pytest.approx(interval)
    assert hits[1] - hits[0] == pytest.approx(interval)
    assert hits[9] == pytest.approx(10 * interval)


def test_more_damage_kills_faster(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    data = gamedata
    plain = melee_combat(
        melee_loadout(w, [], combo=TOP), data.enemies, data.factions, data.status_rules
    )
    strong = melee_combat(
        melee_loadout(w, _mods(data, "Pressure Point"), combo=TOP),
        data.enemies,
        data.factions,
        data.status_rules,
    )
    assert strong.score < plain.score
    assert set(strong.single.factions) == {e.faction for e in data.enemies}
    for a, b in zip(strong.single.enemies, plain.single.enemies, strict=True):
        assert a.outcome.cost <= b.outcome.cost


def test_slash_procs_bleed_one_second_after_the_hit(gamedata: GameData) -> None:
    """Like guns: a Slash proc ticks without armor from 1 s after the hit."""
    lo = melee_loadout(_weapon(gamedata, "Skana Prime"), _mods(gamedata, "Jagged Edge"), combo=TOP)
    events = timeline(lo, _enemy(gamedata, "Lancer"), gamedata.status_rules)
    first_hit = events[0].time
    tick = next(e for e in events if e.unarmored[INDEX[DamageType.SLASH]] > 0)
    assert tick.time == pytest.approx(first_hit + 1.0)


def test_crowd_and_follow_through_divide_the_score(gamedata: GameData, dense_crowd: float) -> None:
    """Skana Prime, 2.5 m: N = 1/8 x pi 2.5² / 2 = 1.23 enemies, total (1 - 0.6^N) / 0.4
    (Melee:832); score = single-target score / that total."""
    data = gamedata
    w = _weapon(data, "Skana Prime")
    scored = melee_combat(
        melee_loadout(w, [], combo=TOP), data.enemies, data.factions, data.status_rules
    )
    n = math.pi * 2.5**2 / 2 / 8
    assert scored.reach == pytest.approx(2.5)
    assert scored.enemies == pytest.approx(n)
    assert scored.share == pytest.approx((1 - 0.6**n) / 0.4)
    assert scored.score == pytest.approx(scored.single.score / scored.share)


def test_primed_reach_raises_enemies_hit(gamedata: GameData) -> None:
    """+3 Range (flat metres): 5.5 m -> 1/32 x pi 5.5² / 2 = 1.48 enemies."""
    w = _weapon(gamedata, "Skana Prime")
    r, n, share = swing_crowd(melee_loadout(w, _mods(gamedata, "Primed Reach"), combo=TOP))
    assert r == pytest.approx(5.5)
    assert n == pytest.approx(math.pi * 5.5**2 / 64)
    assert share == pytest.approx((1 - 0.6**n) / 0.4)
    _, plain, _ = swing_crowd(melee_loadout(w, [], combo=TOP))
    assert n > plain


def test_status_range_counts_in_the_swing_at_its_held_stacks(
    gamedata: GameData, dense_crowd: float
) -> None:
    """Spring-Loaded Blade: +1 m per status proc for 24 s, 2 stacks (Melee:1478); a weapon
    that procs often holds both, so the swing reaches 2 m further (G104)."""
    w = _weapon(gamedata, "Skana Prime")
    base = _mods(gamedata, "Condition Overload")
    r0, n0, _ = swing_crowd(melee_loadout(w, base, combo=TOP))
    r, n, _ = swing_crowd(
        melee_loadout(w, [*base, *_mods(gamedata, "Spring-Loaded Blade")], combo=TOP)
    )
    assert r - r0 == pytest.approx(2.0)
    assert n > n0


def test_condition_overload_raises_damage_with_statuses_on_target(gamedata: GameData) -> None:
    """+80% per status type on the target, adding to base damage mods like Galvanized
    (Condition_Overload_(Mechanic):12-23): no status, no bonus; with Heat on, more damage."""
    w = _weapon(gamedata, "Skana Prime")
    enemy = _enemy(gamedata, "Lancer")
    rules = gamedata.status_rules

    def damage(*names: str) -> list[float]:
        events = timeline(melee_loadout(w, _mods(gamedata, *names), combo=TOP), enemy, rules)
        return [sum(e.armored) for e in events if sum(e.armored) > 0]

    plain, co = damage("Molten Impact"), damage("Molten Impact", "Condition Overload")
    assert co[0] == pytest.approx(plain[0])  # first hit: nothing on the target yet
    assert co[-1] > plain[-1] * 1.5  # later hits: Heat (and others) on the target
