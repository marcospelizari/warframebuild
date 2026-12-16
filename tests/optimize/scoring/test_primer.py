import math

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.crowd import MAX_PRIMED
from app.gamedata.models import Mod
from app.gamedata.store import GameData
from app.optimize.fight.candidates import pool
from app.optimize.fight.conditions import resolve
from app.optimize.fight.loadout import Loadout, loadout
from app.optimize.fight.timeline import Timeline
from app.optimize.scoring.primer import (
    BURST_S,
    FOLLOW_S,
    enemies_reached,
    follow_up_times,
    good_primers,
    primed,
    primer_shot,
)


def _gun(data: GameData, name: str, *mods: str, blast: str | None = None) -> Loadout:
    """`blast`: the gun's primary-fire blast; "" = none."""
    by_name: dict[str, Mod] = {m.name: m for m in data.mods.mods}
    weapon = next(w for w in data.weapons if w.name == name)
    if blast is not None:
        weapon = weapon.model_copy(update={"blasts": [blast] if blast else []})
    return loadout(weapon, [by_name[n] for n in mods])


def _soma(data: GameData, *mods: str) -> Loadout:
    return _gun(data, "Soma Prime", *mods)


def test_follow_up_window_starts_when_the_burst_ends() -> None:
    times = follow_up_times()
    assert BURST_S < times[0] < times[-1] < BURST_S + FOLLOW_S


def test_corrosive_and_viral_prime_more_than_plain_damage(gamedata: GameData) -> None:
    """Priming:21-23: Viral and Corrosive are the elements to prime with."""
    plain = primed(_soma(gamedata, "Serration"), gamedata.enemies, gamedata.status_rules)
    corrosive = _soma(gamedata, "Infected Clip", "Stormbringer")
    viral = _soma(gamedata, "Infected Clip", "Cryo Rounds")
    for lo in (corrosive, viral):
        p = primed(lo, gamedata.enemies, gamedata.status_rules)
        assert p.boost > plain.boost >= 1.0
        assert p.status_types > 0
    assert plain.enemies == 1.0 and plain.radius is None  # Soma: no blast


def test_a_burst_wears_off_over_the_follow_up(gamedata: GameData) -> None:
    lo = _soma(gamedata, "Infected Clip", "Stormbringer")
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules, until=BURST_S)
    assert tl.times and tl.times[-1] <= BURST_S
    window = gamedata.status_rules.types[DamageType.CORROSIVE].duration_s * tl.duration
    early, late = tl.debuffs_at(BURST_S + 0.1), tl.debuffs_at(tl.times[-1] + window + 0.1)
    assert early.armor_kept < late.armor_kept == pytest.approx(1.0)  # Corrosive expired


def test_heat_armor_comes_back_after_the_last_burning_shot(gamedata: GameData) -> None:
    """Heat_Damage:81: the strip holds while burning, then returns step by step."""
    lo = _soma(gamedata, "Hellfire")
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules, until=BURST_S)
    life = gamedata.status_rules.types[DamageType.HEAT].duration_s * tl.duration
    end = tl.times[-1] + life
    kept = [tl.debuffs_at(end + s).armor_kept for s in (-0.1, 1.6, 3.1, 7.0)]
    assert kept == sorted(kept) and kept[0] < kept[-1] == pytest.approx(1.0)


def test_a_blast_primes_the_enemies_around_by_its_radius(
    gamedata: GameData, dense_crowd: float
) -> None:
    """Area_of_Effect:35: every enemy in the blast rolls its own statuses."""
    rules = gamedata.status_rules
    lo = _gun(gamedata, "Torid", "Infected Clip", "Stormbringer", blast="Poison Cloud")
    p = primed(lo, gamedata.enemies, rules)
    assert p.radius == pytest.approx(3.0)
    assert p.enemies == pytest.approx(dense_crowd * math.pi * 9)
    assert p.area_boost > 1.0
    assert p.score == pytest.approx((p.boost - 1) + (p.enemies - 1) * (p.area_boost - 1))
    no_row = primed(
        _gun(gamedata, "Torid", "Infected Clip", "Stormbringer", blast=""), gamedata.enemies, rules
    )
    assert (no_row.enemies, no_row.area_boost, no_row.radius) == (1.0, 1.0, None)
    assert no_row.boost == pytest.approx(p.boost)  # the target is primed the same


def test_the_normal_forms_blast_primes_only_after_the_revert(
    gamedata: GameData, dense_crowd: float
) -> None:
    """Torid primes from its Incarnon Form's start (G174): the form's hit-scan beam reaches
    no one around; once one charge is spent the normal form's Poison Cloud does."""
    w = next(w for w in gamedata.weapons if w.name == "Torid")
    w = w.model_copy(update={"blasts": ["Poison Cloud"]})
    by_name: dict[str, Mod] = {m.name: m for m in gamedata.mods.mods}
    mods = [by_name[n] for n in ("Infected Clip", "Stormbringer")]
    form = gamedata.incarnon_by_id[w.unique_name]
    in_form = primed(loadout(w, mods, None, form), gamedata.enemies, gamedata.status_rules)
    assert (in_form.radius, in_form.area_boost) == (None, 1.0)
    one = form.model_copy(update={"charges": 1, "gauge": None})
    p = primed(loadout(w, mods, None, one), gamedata.enemies, gamedata.status_rules)
    assert p.radius == pytest.approx(3.0)
    assert p.area_boost > 1.0


def test_radius_mods_widen_the_blast_up_to_the_crowd_cap(gamedata: GameData) -> None:
    plain = primed(_gun(gamedata, "Lenz", blast="Bubble Collapse"), [], gamedata.status_rules)
    wide = _gun(gamedata, "Lenz", "Primed Firestorm", blast="Bubble Collapse")
    assert plain.radius is not None
    assert primed(wide, [], gamedata.status_rules).radius == pytest.approx(plain.radius * 1.44)
    assert enemies_reached(None) == enemies_reached(0.1) == 1.0
    assert enemies_reached(100.0) == MAX_PRIMED


def test_radius_mods_join_only_the_primer_pool(gamedata: GameData) -> None:
    lenz = next(w for w in gamedata.weapons if w.name == "Lenz")
    sets = gamedata.mods.sets
    names = {m.name for m in pool(lenz, gamedata.mods.mods, sets).mods}
    primer = {m.name for m in pool(lenz, gamedata.mods.mods, sets, primer=True).mods}
    assert "Primed Firestorm" not in names
    assert "Primed Firestorm" in primer and names < primer


def test_the_primer_fires_its_own_shot_when_the_row_names_one(gamedata: GameData) -> None:
    """Epitaph: DE's numbers are the charged shot; the primer fires the uncharged one."""
    lo = _gun(gamedata, "Torid", "Infected Clip", "Stormbringer", blast="Poison Cloud")
    weapon = lo.weapon.model_copy(update={"primer_shot": ["Poison Cloud"], "blasts": []})
    fired = primer_shot(loadout(weapon, []))
    assert [a.name for _, a in fired.parts if a] == ["Poison Cloud"]
    assert primer_shot(lo) is lo  # no shot named: the scored shot


def test_good_primers_need_a_top_score_many_statuses_and_no_top_damage() -> None:
    """Project decision 2026-11-13: many elements and statuses make a primer, not an AoE
    alone; a top damage gun (Incarnon Torid) is not built as a primer."""
    guns = {f"f{i}": (float(i), 5.0, float(i)) for i in range(16)}  # middling guns
    guns |= {
        "epitaph": (50.0, 6.0, 1.0),
        "nukor": (40.0, 5.0, 2.0),
        "aoe": (100.0, 4.0, 3.0),  # best Primer score, one status type short
        "torid": (99.0, 6.0, 100.0),  # primes well, but the top damage gun
    }
    assert good_primers(guns) == ["epitaph", "nukor"]  # 10% of 20 guns
    assert good_primers({}) == []


def test_sparse_heat_procs_let_the_armor_return_between_burns(gamedata: GameData) -> None:
    """R17: Heat procs further apart than the burn lasts: each burn strips, then the armor
    returns until the next one (Heat_Damage:81), instead of holding to the last shot."""
    lo = _soma(gamedata, "Hellfire")
    shots = tuple(0.4 * i for i in range(1, 61))  # one expected Heat proc every ~8 s
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules, shots=shots)
    life = gamedata.status_rules.types[DamageType.HEAT].duration_s * tl.duration
    first, second = tl.burns.starts[:2]
    assert second - first > life
    burning, returning = tl.debuffs_at(first + life), tl.debuffs_at(second - 0.01)
    assert burning.armor_kept < returning.armor_kept
    assert tl.debuffs_at(second + 2.1).armor_kept < returning.armor_kept  # the new burn's


def test_one_sparse_heat_proc_burns_once_then_the_armor_returns(gamedata: GameData) -> None:
    """Sparse Heat with a single landed proc: that burn ends one burn life after it starts,
    not one burn life after the last shot (Heat_Damage:81)."""
    lo = _soma(gamedata, "Hellfire")
    shots = tuple(0.4 * i for i in range(1, 31))  # one expected Heat proc in 12 s
    tl = Timeline(lo, resolve(lo, False), None, None, gamedata.status_rules, shots=shots)
    life = gamedata.status_rules.types[DamageType.HEAT].duration_s * tl.duration
    assert tl.burns.sparse
    assert len(tl.burns.starts) == 1
    (first,) = tl.burns.starts
    assert first + life + 2 < shots[-1] + life  # still inside the old, too long burn
    burning = tl.debuffs_at(first + life)
    assert tl.debuffs_at(first + life + 2).armor_kept > burning.armor_kept
