import math

import pytest

from app.api.melee_response import arsenal
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.melee_incarnon import chosen

BO_MODS = ("Galvanized Steel", "Blood Rush", "Primed Fury", "Primed Fever Strike")


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_melee_arsenal_is_the_normal_attack_at_combo_one(gamedata: GameData) -> None:
    """Blood Rush adds nothing at 1x combo (Blood_Rush:47); Bo's form doubles melee damage
    and adds 4 m (Incarnon_Evolutions:460-462); Orokin Reach adds 0.5 m."""
    bo = next(w for w in gamedata.melee if w.name == "Bo Prime")
    perks = chosen(bo, ["Orokin Reach"])
    plain = arsenal(gamedata, bo, None, _mods(gamedata, "Galvanized Steel"), None, [])
    full = arsenal(gamedata, bo, None, _mods(gamedata, *BO_MODS), None, perks)
    assert full.form and plain.form
    assert full.critical_chance == pytest.approx(plain.critical_chance)
    assert full.range == pytest.approx(bo.range + 4 + 0.5)
    assert full.attack_speed == pytest.approx(bo.attack_speed * 1.55)  # Primed Fury +55%
    assert full.total_damage == pytest.approx(math.fsum(full.damage.values()))
    assert "toxin" in {t.value for t in full.damage}  # Primed Fever Strike
