"""Frame build (PLAN G118): the game data with Warframe-state Incarnon perk effects counted
as met, so the Recommended search and scoring run unchanged on it."""

from dataclasses import replace

from app.gamedata.frame_perks import conditions
from app.gamedata.models import Weapon
from app.gamedata.store import GameData

_cache: dict[int, tuple[GameData, GameData]] = {}


def frame_met(data: GameData) -> GameData:
    """`data` with every frame condition met; kept per data."""
    if data.frame:
        return data
    hit = _cache.get(id(data))
    if hit is not None and hit[0] is data:
        return hit[1]
    out = replace(data, frame=True)
    if len(_cache) >= 4:
        _cache.clear()
    _cache[id(data)] = (data, out)
    return out


def frame_conditions(data: GameData, weapon: Weapon, perks: list[str] | None = None) -> list[str]:
    """The Warframe states the gun's perks need (only `perks` when given); [] = no frame
    build."""
    incarnon = next((i for i in data.incarnon if i.unique_name == weapon.unique_name), None)
    if incarnon is None:
        return []
    return conditions(p for p in incarnon.perks if perks is None or p.name in perks)
