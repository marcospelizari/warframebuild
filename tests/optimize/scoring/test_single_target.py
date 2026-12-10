from app.domain.mods.effects import ANY_KILL, Stat, Trigger
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod, Weapon
from app.gamedata.store import GameData
from app.optimize.build_tasks import Search, SearchKind, run
from app.optimize.builds import weapon_builds
from app.optimize.fight.candidates import Slotted, pool
from app.optimize.melee.builds import build_loadout as melee_loadout
from app.optimize.melee.builds import melee_score
from app.optimize.scoring.objectives import combat_objective
from app.optimize.scoring.searches import build_loadout
from app.optimize.scoring.single_target import same_picks, single_target

BUDGET = 20


def _mod(data: GameData, name: str) -> Mod:
    return next(m for m in data.mods.mods if m.name == name)


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _melee(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def test_galvanized_kill_effects_are_removed_and_nothing_else(gamedata: GameData) -> None:
    single = single_target(gamedata)
    assert single_target(gamedata) is single  # kept per data object
    galvanized = [m for m in gamedata.mods.mods if m.name.startswith("Galvanized ")]
    assert {"Galvanized Chamber", "Galvanized Steel"} <= {m.name for m in galvanized}
    for before, after in zip(gamedata.mods.mods, single.mods.mods, strict=True):
        if not before.name.startswith("Galvanized "):
            assert after is before
            continue
        kept = [e for e in before.effects.effects if e.when.trigger not in ANY_KILL]
        assert after.effects.effects == kept
        assert after.model_copy(update={"effects": before.effects}) == before
    chamber = _mod(single, "Galvanized Chamber").effects.effects
    assert [(e.stat, e.when.trigger) for e in chamber] == [(Stat.MULTISHOT, Trigger.ALWAYS)]
    fury = _mod(single, "Berserker Fury")
    assert any(e.when.trigger == Trigger.ON_MELEE_KILL for e in fury.effects.effects)
    assert single.arcanes is gamedata.arcanes and single.incarnon is gamedata.incarnon


def test_stripped_galvanized_mods_keep_their_pool_place(gamedata: GameData) -> None:
    """The equivalent-mod merge (G47) and families see the same mods on both data."""
    single = single_target(gamedata)
    weapons: list[Slotted] = [*gamedata.weapons, *gamedata.melee]
    for w in weapons:
        a = pool(w, gamedata.mods.mods, gamedata.mods.sets)
        b = pool(w, single.mods.mods, single.mods.sets)
        assert [m.unique_name for m in a.mods] == [m.unique_name for m in b.mods], w.name
        assert [m.family for m in a.mods] == [m.family for m in b.mods]
        assert a.alternatives == b.alternatives


def test_gun_with_galvanized_mod_scores_lower_without_kill_stacks(gamedata: GameData) -> None:
    gun = _gun(gamedata, "Rubico Prime")  # no Incarnon: keeps the G165 cycle average out
    single = single_target(gamedata)

    def score(data: GameData) -> float:
        mods = [_mod(data, "Galvanized Aptitude"), _mod(data, "Serration")]
        return combat_objective(data)(build_loadout(data, gun, mods, None, ()))

    assert score(single) < score(gamedata)
    plain = [_mod(gamedata, "Serration")]
    same = [combat_objective(d)(build_loadout(d, gun, plain, None, ())) for d in (gamedata, single)]
    assert same[0] == same[1]


def test_single_target_build_is_the_recommended_search_on_stripped_data(
    gamedata: GameData,
) -> None:
    soma = _gun(gamedata, "Soma Prime")
    [v] = weapon_builds(gamedata, soma, BUDGET).variants
    rec = run(gamedata, soma, Search(SearchKind.COMBAT, None), BUDGET).build
    alone = run(single_target(gamedata), soma, Search(SearchKind.COMBAT, None), BUDGET).build
    assert v.recommended == rec  # Recommended unchanged
    assert v.single_target == alone
    assert v.single_target is not None and set(v.single_target.costs) == set(rec.costs)


def test_progenitor_gun_gets_a_single_target_build_per_variant(gamedata: GameData) -> None:
    hind = weapon_builds(gamedata, _gun(gamedata, "Kuva Hind"), BUDGET, rivens=True)
    assert all(v.single_target is not None for v in hind.variants)
    assert hind.variants[0].single_target_riven is not None
    assert all(v.single_target_riven is None for v in hind.variants[1:])


def test_plain_gun_single_target_riven_with_the_flag(gamedata: GameData) -> None:
    lex = _gun(gamedata, "Lex Prime")
    [v] = weapon_builds(gamedata, lex, BUDGET, rivens=True).variants
    assert v.riven is not None and v.single_target_riven is not None


def test_melee_galvanized_steel_scores_lower_without_kill_stacks(gamedata: GameData) -> None:
    skana = _melee(gamedata, "Skana Prime")
    single = single_target(gamedata)

    def score(data: GameData, name: str) -> float:
        mods = [_mod(data, name), _mod(data, "Pressure Point")]
        lo = melee_loadout(data, skana, "normal", mods, None, ())
        return melee_score(data, lo, data.enemies).score

    assert score(single, "Galvanized Steel") > score(gamedata, "Galvanized Steel")  # slower
    assert score(single, "Berserker Fury") == score(gamedata, "Berserker Fury")


def test_same_picks_ignores_slot_order(gamedata: GameData) -> None:
    [v] = weapon_builds(gamedata, _gun(gamedata, "Soma Prime"), BUDGET).variants
    rec = v.recommended
    turned = rec.model_copy(update={"mods": list(reversed(rec.mods))})
    assert same_picks(rec, turned)
    assert not same_picks(rec, rec.model_copy(update={"mods": rec.mods[1:]}))
