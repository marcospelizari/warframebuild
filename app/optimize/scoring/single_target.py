"""Single-target build (PLAN G100): the game data with Galvanized kill stacks removed and
marked `single_target` (no crowd damage), so the Recommended search and scoring run on it."""

from dataclasses import replace
from typing import Protocol

from app.domain.mods.conditions import single_target_kept
from app.gamedata.models import Mod
from app.gamedata.store import GameData

_cache: dict[int, tuple[GameData, GameData]] = {}


def single_target(data: GameData) -> GameData:
    """`data` without the effects flagged off in a Single-target fight (Galvanized kill
    stacks, `When.single_target`); kept per data."""
    if data.single_target:
        return data
    hit = _cache.get(id(data))
    if hit is not None and hit[0] is data:
        return hit[1]
    mods = [_stripped(m) for m in data.mods.mods]
    out = replace(data, mods=data.mods.model_copy(update={"mods": mods}), single_target=True)
    if len(_cache) >= 4:
        _cache.clear()
    _cache[id(data)] = (data, out)
    return out


def _stripped(m: Mod) -> Mod:
    kept = [e for e in m.effects.effects if single_target_kept(e)]
    if len(kept) == len(m.effects.effects):
        return m
    return m.model_copy(update={"effects": m.effects.model_copy(update={"effects": kept})})


class Picks(Protocol):
    @property
    def mods(self) -> list[str]: ...

    @property
    def exilus(self) -> str | None: ...

    @property
    def arcane(self) -> str | None: ...


def same_picks(a: Picks, b: Picks) -> bool:
    """Same mods (any slot order), exilus and arcane; guns also compare their perks."""
    return sorted(a.mods) == sorted(b.mods) and a.exilus == b.exilus and a.arcane == b.arcane
