import pytest

from app.domain.combat import INDEX
from app.domain.effects import DamageType
from app.gamedata.enemies import Enemy
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.combat import timeline
from app.optimize.melee_combat import melee_combat
from app.optimize.melee_loadout import melee_loadout


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _enemy(data: GameData, name: str) -> Enemy:
    return next(e for e in data.enemies if e.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_hits_land_one_attack_interval_apart(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    lo = melee_loadout(w, _mods(gamedata, "Fury"))
    events = timeline(lo, _enemy(gamedata, "Charger"), gamedata.status_rules)
    hits = [e.time for e in events if sum(e.armored) > 0]
    interval = 1 / (w.attack_speed * 1.3)
    assert hits[0] == pytest.approx(interval)
    assert hits[1] - hits[0] == pytest.approx(interval)
    assert hits[9] == pytest.approx(10 * interval)


def test_more_damage_kills_faster(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    data = gamedata
    plain = melee_combat(melee_loadout(w, []), data.enemies, data.factions, data.status_rules)
    strong = melee_combat(
        melee_loadout(w, _mods(data, "Pressure Point")),
        data.enemies,
        data.factions,
        data.status_rules,
    )
    assert strong.score < plain.score
    assert set(strong.factions) == {e.faction for e in data.enemies}
    for a, b in zip(strong.enemies, plain.enemies, strict=True):
        assert a.outcome.cost <= b.outcome.cost


def test_slash_procs_bleed_one_second_after_the_hit(gamedata: GameData) -> None:
    """Like guns: a Slash proc ticks without armor from 1 s after the hit."""
    lo = melee_loadout(_weapon(gamedata, "Skana Prime"), _mods(gamedata, "Jagged Edge"))
    events = timeline(lo, _enemy(gamedata, "Lancer"), gamedata.status_rules)
    first_hit = events[0].time
    tick = next(e for e in events if e.unarmored[INDEX[DamageType.SLASH]] > 0)
    assert tick.time == pytest.approx(first_hit + 1.0)
