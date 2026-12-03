from bisect import bisect_right
from dataclasses import replace

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX
from app.domain.enemies.crowd import kept_share
from app.domain.status.dot import dot_ticks
from app.domain.weapons.forms import Form
from app.gamedata.models import Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.combat import combat
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline.area_ticks import AreaTicks, capped


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _mods(data: GameData, weapon: Weapon, names: list[str]) -> list[Mod]:
    return [
        next(m for m in data.mods.mods if m.name == n and m.category == weapon.mod_category)
        for n in names
    ]


def _lo(data: GameData, gun: str, mods: list[str], form: Form | None = None) -> Loadout:
    w = _gun(data, gun)
    inc = data.incarnon_by_id.get(w.unique_name)
    return loadout(w, _mods(data, w, mods), None, inc, form=form, sets=data.set_by_id)


def _one(data: GameData) -> GameData:
    return replace(data, single_target=True)


GAS = ["Serration", "Hellfire", "Infected Clip", "Split Chamber"]


def test_area_ticks_keep_only_gas_and_electricity_dots(gamedata: GameData) -> None:
    lo = _lo(gamedata, "Soma Prime", GAS)
    one = combat(lo, gamedata.enemies, gamedata.factions, gamedata.status_rules)
    tl = AreaTicks(lo, one.conditions, None, None, gamedata.status_rules)
    events = tl.events()
    assert events
    kept = {i for e in events for i, v in enumerate(e.armored) if v}
    assert kept == {list(DamageType).index(DamageType.GAS)}
    assert not any(any(e.unarmored) for e in events)


def test_gas_cap_counts_both_forms_after_the_revert(gamedata: GameData) -> None:
    """Kunai's 20 charges run out mid-fight: the live Gas instances of the Incarnon Form and
    the normal form count together toward the cap."""
    gas, g = DamageType.GAS, INDEX[DamageType.GAS]
    types = gamedata.status_rules.types
    one = types[gas].model_copy(update={"instances_max": 1})
    rules = gamedata.status_rules.model_copy(update={"types": {**types, gas: one}})
    lo = _lo(gamedata, "Kunai", ["Hornet Strike", "Pathogen Rounds", "Heated Charge"])
    tl = AreaTicks(lo, resolve(lo, False), None, None, rules)
    events = tl.events()
    assert tl.after is not None and tl.after.procs[gas] > 0
    kept = capped(events, tl)
    at = next(i for i, e in enumerate(events) if e.time > tl.after.times[1] and e.armored[g])
    t, live = events[at].time, 0.0
    for p in (tl, tl.after):
        k = dot_ticks(tl.dots[gas], p.window[gas], p.shot.hits[0].status_duration)
        live += p.procs[gas] * (
            bisect_right(p.times, t + 1e-6) - bisect_right(p.times, t - k + 1e-6)
        )
    share = kept[at].armored[g] / events[at].armored[g]
    assert share == pytest.approx(kept_share(live, 1)) and share < 1
