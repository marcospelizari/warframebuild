from pathlib import Path

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.polarity import capacity
from app.gamedata.melee.builds import SLAM, MeleeMode
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Arcane, Mod, Perk
from app.gamedata.store import GameData, load
from app.optimize.melee.builds import (
    MeleeBuild,
    MeleeBuilds,
    MeleeSearch,
    build_loadout,
    melee_score,
    modes,
    plan,
    run,
    stored,
)
from app.optimize.melee.incarnon import perk_options
from app.optimize.melee.slam import SlamLoadout
from app.optimize.melee.throw import ThrowLoadout
from app.optimize.scoring.forma import forma_layout, stored_forma
from app.optimize.scoring.searches import arcane_options
from app.optimize.search import Result, rounded


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_modes_per_weapon(gamedata: GameData) -> None:
    """Glaives throw only; slam-oriented weapons slam beside normal; the rest normal."""
    assert modes(_weapon(gamedata, "Skana Prime")) == ["normal"]
    assert modes(_weapon(gamedata, "Tenet Exec")) == ["normal", "slam"]
    assert modes(_weapon(gamedata, "Glaive Prime")) == ["throw"]
    melee = load(Path(__file__).resolve().parents[3] / "gamedata").melee  # every melee weapon
    counts = {m: sum(m in modes(w) for w in melee) for m in ("normal", "slam", "throw")}
    assert (counts["slam"], counts["throw"]) == (18, 12)  # + Furax x2, Sibear (G99); MK1 out (G171)
    assert counts["normal"] == len(melee) - 12


def test_each_mode_loads_its_own_attack(gamedata: GameData) -> None:
    tenet = _weapon(gamedata, "Tenet Exec")
    assert isinstance(build_loadout(gamedata, tenet, "slam", [], None, ()), SlamLoadout)
    glaive = _weapon(gamedata, "Glaive Prime")
    assert isinstance(build_loadout(gamedata, glaive, "throw", [], None, ()), ThrowLoadout)


def _fake(task: MeleeSearch, score: float = 1.0) -> MeleeBuild:
    return MeleeBuild(task, Result([], None, (None,), score, "optimal", 0), None, False)


def test_plan_is_recommended_each_faction_and_single_target_per_mode(
    gamedata: GameData,
) -> None:
    factions = sorted({e.faction for e in gamedata.enemies})
    steps = plan(gamedata, _weapon(gamedata, "Skana Prime"))
    first = next(steps)
    assert first == [MeleeSearch("normal", None)]
    second = steps.send([_fake(t) for t in first])
    single = MeleeSearch("normal", None, single_target=True)
    assert second == [*(MeleeSearch("normal", None, f) for f in factions), single]
    with pytest.raises(StopIteration) as stop:
        steps.send([_fake(t) for t in second])
    done = stop.value.value
    assert [b.search.faction for b in done.builds] == [None, *factions, None]
    assert [b.search.single_target for b in done.builds] == [False] * 9 + [True]
    assert stored(done).builds[-1].single_target
    assert len(factions) == 8


def test_tenet_melee_take_the_best_elements_faction_builds(gamedata: GameData) -> None:
    """Every element's Recommended per mode; the best one's element gets the factions."""
    w = _weapon(gamedata, "Tenet Exec")
    steps = plan(gamedata, w)
    first = next(steps)
    rolls = [e for e in (w.bonus_element.elements if w.bonus_element else []) if e != "impact"]
    assert first == [MeleeSearch(m, e) for m in ("normal", "slam") for e in rolls]
    scores = {DamageType.TOXIN: 3.0, DamageType.HEAT: 2.0}
    second = steps.send([_fake(t, scores.get(t.bonus or DamageType.IMPACT, 1.0)) for t in first])
    assert {t.bonus for t in second} == {DamageType.TOXIN}
    assert {t.mode for t in second} == {"normal", "slam"}
    with pytest.raises(StopIteration) as stop:
        steps.send([_fake(t) for t in second])
    done = stop.value.value
    top = [(e, r.score) for e, r in done.elements["slam"][:2]]
    assert top == [(DamageType.TOXIN, 3.0), (DamageType.HEAT, 2.0)]
    assert len(done.builds) == 2 * 10
    assert {t.bonus for t in second if t.single_target} == {DamageType.TOXIN}


def test_faction_mods_only_in_their_factions_build(gamedata: GameData) -> None:
    """A small search: Smite Grineer may appear in the Grineer build, never elsewhere."""
    w = _weapon(gamedata, "Skana Prime")
    grineer = run(gamedata, w, MeleeSearch("normal", None, "Grineer"), budget=300)
    rec = run(gamedata, w, MeleeSearch("normal", None), budget=300)
    smite = {m.unique_name for m in gamedata.mods.mods if "Smite" in m.name}
    assert not smite & {m.unique_name for m in rec.result.mods}
    assert rec.result.score > 0 and grineer.result.score > 0
    assert rec.forma is not None and not rec.polarities_unknown


def test_unknown_polarities_are_solved_as_none_and_flagged(gamedata: GameData) -> None:
    """A weapon whose module row has no Polarities. Tenet Exec: DE maxLevelCap 40, capacity 80."""
    w = _weapon(gamedata, "Tenet Exec").model_copy(update={"polarities": None})
    assert w.max_rank == 40
    mods = _mods(gamedata, "Pressure Point", "Fury")
    layout = forma_layout(w, mods, None)
    assert layout is not None and layout.capacity == capacity(40) == 80
    assert all(s.forma or s.polarity is None for s in layout.regular)  # no built-in slot
    built_in = [m.polarity for m in mods if m.polarity]
    known = forma_layout(w.model_copy(update={"polarities": built_in}), mods, None)
    assert known is not None and known.forma == 0 and known.used < layout.used


def test_over_capacity_builds_score_zero(gamedata: GameData) -> None:
    """A weapon of max rank 1 (capacity 2) fits no mod: the search keeps the empty build."""
    w = _weapon(gamedata, "Skana Prime").model_copy(update={"max_rank": 1})
    found = run(gamedata, w, MeleeSearch("normal", None), budget=200)
    assert found.result.mods == [] and found.result.exilus is None


def test_melee_score_dispatches_by_mode(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    lo = build_loadout(gamedata, w, "throw", [], None, ())
    scored = melee_score(gamedata, lo, gamedata.enemies)
    assert scored.score == pytest.approx(scored.single.score / (3.14159265 * 4.8**2 / 32))


def test_stored_takes_every_field_from_the_search_and_its_result(gamedata: GameData) -> None:
    """The melee twin of `stored_build`'s mapping (G136 keeps the two stored types apart)."""
    weapon = _weapon(gamedata, "Skana Prime")
    mods = _mods(gamedata, "Pressure Point", "Spoiled Strike")
    arcane = next(a for a in arcane_options(gamedata, weapon) if isinstance(a, Arcane))
    perks = [next(p for p in tier if isinstance(p, Perk)) for tier in perk_options(weapon)]
    assert perks
    r = Result(mods, None, (arcane, *perks), 0.123456789012, "best_found", 42, True)
    layout = forma_layout(weapon, mods, None)
    task = MeleeSearch("normal", DamageType.HEAT, "Grineer", single_target=True)
    found = MeleeBuilds(weapon.unique_name, weapon.slug, [MeleeBuild(task, r, layout, True)], {})
    out = stored(found)
    (b,) = out.builds
    assert (b.mode, b.faction, b.single_target, b.element) == ("normal", "Grineer", True, "heat")
    assert b.mods == [m.unique_name for m in mods] and b.exilus is None
    assert b.arcane == arcane.unique_name and b.perks == [p.name for p in perks]
    assert b.score == rounded(r.score) != r.score
    assert (b.status, b.evaluations, b.budget_capped) == ("best_found", 42, True)
    assert b.forma == stored_forma(layout)
    assert out.polarities_unknown and (out.weapon, out.slug) == (weapon.unique_name, weapon.slug)


def test_a_tied_first_round_keeps_each_mode_s_previous_element_1(gamedata: GameData) -> None:
    """G141: every element's Recommended scores the same; each mode's element 1 is the listed
    first one, or that mode's previous one when given."""
    w = _weapon(gamedata, "Tenet Exec")

    def tops(previous: dict[MeleeMode, DamageType] | None) -> dict[str, DamageType | None]:
        steps = plan(gamedata, w, previous)
        second = steps.send([_fake(t) for t in next(steps)])
        return {t.mode: t.bonus for t in second}

    first = next(plan(gamedata, w))
    rolls = list(dict.fromkeys(t.bonus for t in first if t.bonus is not None))
    assert tops(None) == {"normal": rolls[0], "slam": rolls[0]}
    assert tops({SLAM: rolls[2]}) == {"normal": rolls[0], "slam": rolls[2]}
