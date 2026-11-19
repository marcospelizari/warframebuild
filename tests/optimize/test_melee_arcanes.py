import math
from dataclasses import replace

import pytest

from app.domain.combat import INDEX
from app.domain.effects import DamageType, Faction
from app.gamedata.melee import MeleeWeapon
from app.gamedata.models import Arcane, Mod
from app.gamedata.store import GameData
from app.optimize.combat import timeline
from app.optimize.conditions import resolve
from app.optimize.melee_arcanes import doughty_bonus, tier_one_chance, uptime
from app.optimize.melee_builds import MeleeSearch, build_loadout, melee_ranked, run
from app.optimize.melee_loadout import melee_loadout, swing
from app.optimize.scoring import arcane_options

TOP = 12.0  # combo multiplier of normal-attack builds (Melee_Combo:88)
NEVER_ACTIVE = ("Melee Exposure", "Melee Retaliation", "Melee Animosity")


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def _arcane(data: GameData, name: str) -> Arcane:
    return next(a for a in data.arcanes if a.name == name)


@pytest.mark.parametrize(
    ("chance", "expected"), [(0.0, 0.0), (0.4, 0.4), (1.0, 1.0), (1.3, 0.7), (2.0, 0.0)]
)
def test_duplicate_triggers_on_tier_one_crits_only(chance: float, expected: float) -> None:
    """Melee_Duplicate:2, :34-35: base (yellow) crits only."""
    assert tier_one_chance(chance) == pytest.approx(expected)


def test_duplicate_strikes_again_on_the_hit(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    mods = _mods(gamedata, "True Steel")
    plain = melee_loadout(w, mods, combo=TOP)
    dup = melee_loadout(w, mods, arcane=_arcane(gamedata, "Melee Duplicate"), combo=TOP)
    before = resolve(plain, False).shot.hits[0]
    after = resolve(dup, False).shot.hits[0]
    assert after.multishot == pytest.approx(1 + tier_one_chance(before.critical_chance))
    assert after.damage == before.damage


def test_doughty_matches_the_destreza_prime_example() -> None:
    """Melee_Doughty:36-38: Auger Strike, Drifting Contact, Weeping Wounds at 12x -> +9.7x."""
    share = 119 * (1 + 1.2) / 312.8
    status = 0.2 * (1 + 0.4 + 0.4 * 11)
    assert doughty_bonus(10.0, share, status, cap=50, decimals=1) == pytest.approx(9.7)
    assert doughty_bonus(10.0, 1.0, 9.0, cap=50, decimals=1) == 50  # cap (Melee_Doughty:39)


def test_doughty_adds_to_the_critical_multiplier(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    mods = _mods(gamedata, "Weeping Wounds")
    plain = resolve(melee_loadout(w, mods, combo=TOP), False).shot.hits[0]
    lo = melee_loadout(
        w,
        mods,
        arcane=_arcane(gamedata, "Melee Doughty"),
        combo=TOP,
        arcanes=gamedata.melee_rules.arcanes,
    )
    hit = resolve(lo, False).shot.hits[0]
    share = plain.damage[DamageType.PUNCTURE] / math.fsum(plain.damage.values())
    added = round(10.0 * share * plain.status_chance, 1)
    assert added > 0
    assert hit.critical_multiplier == pytest.approx(plain.critical_multiplier + added)


def test_careen_counts_only_once_the_target_is_frozen(gamedata: GameData) -> None:
    """x2.5 and +1.0x critical damage at 10 Cold stacks (Melee_Careen:46-47)."""
    w = _weapon(gamedata, "Skana Prime")
    cold_build = ("North Wind", "Vicious Frost", "Weeping Wounds", "Drifting Contact")
    mods = _mods(gamedata, *cold_build, "Quickening", "Berserker Fury", "Pressure Point")
    rules = gamedata.melee_rules.arcanes
    enemy = next(e for e in gamedata.enemies if e.name == "Charger")
    plain = melee_loadout(w, mods, combo=TOP)
    careen = melee_loadout(
        w, mods, arcane=_arcane(gamedata, "Melee Careen"), combo=TOP, arcanes=rules
    )
    cold = INDEX[DamageType.COLD]
    before = [
        e.armored[cold] for e in timeline(plain, enemy, gamedata.status_rules) if e.armored[cold]
    ]
    after = [
        e.armored[cold] for e in timeline(careen, enemy, gamedata.status_rules) if e.armored[cold]
    ]
    assert len(after) == len(before)
    assert after[0] == pytest.approx(before[0])  # no Cold stacks yet
    assert after[-1] > 2.5 * before[-1]  # frozen: x2.5 and a higher crit multiplier


def test_influence_uptime_cannot_refresh() -> None:
    """Up for one duration, then a mean wait of 1 / rate (Melee_Influence:2)."""
    assert uptime(1 / 18, 18.0) == pytest.approx(0.5)
    assert uptime(0.0, 18.0) == 0.0


def test_influence_spreads_the_skana_example_elements(gamedata: GameData) -> None:
    """Melee_Influence:53-57: Pressure Point, Vicious Frost, Virulent Scourge, Voltaic Strike:
    Electricity 1.2 x 0.6 and Viral 2.2 x (0.6 + 0.6) of the base spread; Slash never."""
    w = _weapon(gamedata, "Skana Prime")
    mods = _mods(gamedata, "Pressure Point", "Vicious Frost", "Virulent Scourge", "Voltaic Strike")
    rules = gamedata.melee_rules.arcanes
    lo = melee_loadout(
        w, mods, arcane=_arcane(gamedata, "Melee Influence"), combo=TOP, arcanes=rules
    )
    assert lo.spread == (DamageType.ELECTRICITY, DamageType.VIRAL)
    shot = resolve(lo, False).shot
    struck, *spread = shot.hits
    base = struck.base_total
    expected = {DamageType.ELECTRICITY: base * 2.2 * 0.6, DamageType.VIRAL: base * 2.2 * 1.2}
    _, share = swing(w, w.range)
    for t, hit in zip(lo.spread, spread, strict=True):
        assert list(hit.damage) == [t]
        assert hit.damage[t] / hit.status_chance == pytest.approx(expected[t], rel=0.03)
        assert 0 < hit.multishot <= share - 1  # uptime x the other enemies' share
    # Faction bonus twice on the spread damage (Melee_Influence:51).
    hit = replace(spread[0], faction_multiplier={Faction.GRINEER: 1.55})
    assert hit.hit_factor(Faction.GRINEER) / hit.hit_factor() == pytest.approx(1.55**2)


def test_no_influence_on_glaives(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Glaive Prime")
    mods = _mods(gamedata, "Pressure Point", "Voltaic Strike")
    rank = melee_ranked(gamedata, gamedata.enemies)
    plain = rank(build_loadout(gamedata, w, "throw", mods, None, ()))
    spread = rank(
        build_loadout(gamedata, w, "throw", mods, None, (_arcane(gamedata, "Melee Influence"),))
    )
    assert spread == plain


def test_no_influence_on_heavy_slams(gamedata: GameData) -> None:
    """Melee Influence triggers only from direct melee strikes (Melee_Influence:46)."""
    w = _weapon(gamedata, "Tenet Exec")
    mods = _mods(gamedata, "Pressure Point", "Voltaic Strike")
    rank = melee_ranked(gamedata, gamedata.enemies)
    plain = rank(build_loadout(gamedata, w, "slam", mods, None, ()))
    spread = rank(
        build_loadout(gamedata, w, "slam", mods, None, (_arcane(gamedata, "Melee Influence"),))
    )
    assert spread == plain


def test_never_active_arcanes_are_offered_but_score_nothing(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    offered = {a.name for a in arcane_options(gamedata, w) if a is not None}
    assert set(NEVER_ACTIVE) <= offered
    mods = _mods(gamedata, "Pressure Point", "Organ Shatter", "True Steel")
    rank = melee_ranked(gamedata, gamedata.enemies)
    plain = rank(build_loadout(gamedata, w, "normal", mods, None, ()))
    for name in NEVER_ACTIVE:
        lo = build_loadout(gamedata, w, "normal", mods, None, (_arcane(gamedata, name),))
        assert rank(lo) == plain
        assert name in resolve(lo, False).inactive


def test_search_picks_a_modelled_arcane_never_a_never_active_one(gamedata: GameData) -> None:
    w = _weapon(gamedata, "Skana Prime")
    found = run(gamedata, w, MeleeSearch("normal", None), budget=3000).result
    arcane = found.picks[0]
    assert isinstance(arcane, Arcane)
    assert arcane.name not in NEVER_ACTIVE


def test_careen_leaves_damage_over_time_unscaled(gamedata: GameData) -> None:
    """The x2.5 scales the hit only; bleed ticks gain only the +1.0x critical damage."""
    w = _weapon(gamedata, "Skana Prime")
    cold_build = ("North Wind", "Vicious Frost", "Weeping Wounds", "Drifting Contact")
    mods = _mods(gamedata, *cold_build, "Primed Fury", "Quickening", "Pressure Point")
    rules = gamedata.melee_rules.arcanes
    enemy = next(e for e in gamedata.enemies if e.name == "Charger")
    plain = melee_loadout(w, mods, combo=TOP)
    careen = melee_loadout(
        w, mods, arcane=_arcane(gamedata, "Melee Careen"), combo=TOP, arcanes=rules
    )
    slash = INDEX[DamageType.SLASH]
    before = [e.unarmored[slash] for e in timeline(plain, enemy, gamedata.status_rules)]
    after = [e.unarmored[slash] for e in timeline(careen, enemy, gamedata.status_rules)]
    last = max(i for i, v in enumerate(before) if v)  # the last bleed tick
    assert 1 < after[last] / before[last] < 1.5  # frozen bleed: +1.0x critical damage only
