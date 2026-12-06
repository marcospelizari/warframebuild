import pytest

from app.domain.mods.effects import Support
from app.gamedata.models import EntryKind, Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import counted, fits, pool, unmodelled


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def test_pool_holds_fitting_fully_modelled_mods(gamedata: GameData) -> None:
    names = {
        m.name
        for m in pool(_weapon(gamedata, "Soma Prime"), gamedata.mods.mods, gamedata.mods.sets).mods
    }
    assert {"Serration", "Galvanized Aptitude", "Tainted Mag"} <= names
    assert "Shell Shock" not in names  # shotgun mod
    assert "Hornet Strike" not in names  # pistol mod
    assert "Lasting Purity" not in names  # a Vulkar augment


def test_pool_keeps_mods_whose_damage_is_their_set_bonus(gamedata: GameData) -> None:
    """Vigilante Supplies: no damage of its own, but a Vigilante set piece (exilus)."""
    names = {
        m.name
        for m in pool(_weapon(gamedata, "Soma Prime"), gamedata.mods.mods, gamedata.mods.sets).mods
    }
    assert "Vigilante Supplies" in names
    assert "Aero Periphery" not in names  # Hawk set bonus is not modelled


def test_equivalent_mods_collapse_to_the_lowest_drain(gamedata: GameData) -> None:
    """G47: same effects, tags and polarity, no family or set: one candidate."""
    caliber = next(m for m in gamedata.mods.mods if m.name == "Heavy Caliber")
    twin = caliber.model_copy(
        update={"unique_name": "/Test/HeavyCaliberTwin", "base_drain": caliber.base_drain + 2}
    )
    p = pool(_weapon(gamedata, "Soma Prime"), [*gamedata.mods.mods, twin], gamedata.mods.sets)
    assert twin.unique_name not in {m.unique_name for m in p.mods}
    assert p.alternatives[caliber.unique_name] == [twin.unique_name]


def test_unmodelled_lists_what_the_gun_can_use_but_the_search_leaves_out(
    gamedata: GameData,
) -> None:
    """U5: every fitting partial/unsupported perk, mod and arcane; never a full or unfit one."""
    weapon = _weapon(gamedata, "Soma Prime")
    found = unmodelled(gamedata, weapon)
    names = {u.name for u in found}
    assert "Lasting Purity" not in names  # Vulkar augment: does not fit
    assert "Serration" not in names  # fully modelled
    assert all(u.effects.support != Support.FULL for u in found)
    mods = [u for u in found if u.kind == EntryKind.MOD]
    assert mods and all(fits(weapon, m) for m in gamedata.mods.mods if m.name in names)
    kinds = [u.kind for u in found]
    assert kinds == sorted(kinds, key=["perk", "mod", "arcane"].index)


def _melee_pool(data: GameData, name: str) -> set[str]:
    melee = next(w for w in data.melee if w.name == name)
    return {m.name for m in pool(melee, data.mods.mods, data.mods.sets).mods}


def test_partial_mods_join_the_pool_for_their_parsed_part(gamedata: GameData) -> None:
    """G102: Sacrificial Steel's +220% Critical Chance is parsed, its Sentient line is not
    (Sacrificial_Steel:2); Split Flights fits non-AoE bows (Split_Flights:47-56)."""
    steel = next(m for m in gamedata.mods.mods if m.name == "Sacrificial Steel")
    assert steel.effects.support == Support.PARTIAL
    assert steel.effects.unparsed == ["x1.33 Damage to Sentients"]
    assert counted(steel.effects)
    assert "Sacrificial Steel" in _melee_pool(gamedata, "Skana Prime")
    bow = pool(_weapon(gamedata, "Cernos Prime"), gamedata.mods.mods, gamedata.mods.sets)
    assert "Split Flights" in {m.name for m in bow.mods}


@pytest.mark.parametrize("bow", ["Lenz", "Nataruk"])
def test_split_flights_never_on_an_aoe_bow(gamedata: GameData, bow: str) -> None:
    """Split_Flights:47-56: its incompatibility tags still block the listed bows."""
    weapon = _weapon(gamedata, bow)
    flights = next(m for m in gamedata.mods.mods if m.name == "Split Flights")
    assert not fits(weapon, flights)
    assert "Split Flights" not in {
        m.name for m in pool(weapon, gamedata.mods.mods, gamedata.mods.sets).mods
    }


def test_unsupported_items_stay_out_and_are_listed(gamedata: GameData) -> None:
    """R6/G13: unsupported entries never join the pool and stay in the not-modelled list."""
    soma = _weapon(gamedata, "Soma Prime")
    left = [u for u in unmodelled(gamedata, soma) if u.kind == EntryKind.MOD]
    unsupported = {u.name for u in left if u.effects.support == Support.UNSUPPORTED}
    assert unsupported
    names = {m.name for m in pool(soma, gamedata.mods.mods, gamedata.mods.sets).mods}
    assert not unsupported & names
