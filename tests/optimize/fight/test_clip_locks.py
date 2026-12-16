"""Locks on builds checked against in-game clips (cache/builds-to-test.md, local): 20 Heavy
Gunners level 220 in one clump, from 0 kill stacks. Each test pins the model's current numbers
on the frozen tests/fixtures/gamedata, so a calculator change that moves a fitted build fails
here. When a change is meant to move one, compare it with the clip first, then update the lock.
"""

import pytest

from app.domain.damage.damage_type import DamageType
from app.gamedata.store import GameData, load
from app.optimize.fight.loadout import loadout
from app.optimize.scoring.objectives import combat_of
from tests.conftest import ROOT

# Heavy Gunner at level 220 as `wfb predict --level 220` builds it (`predict.at_level`, saved
# Module:Enemies/data/grineer and Enemy_Level_Scaling); armor stays at its 2,700 cap.
HEAVY_GUNNER_220_HEALTH = 381598.6328125
EXACT = 1e-9


@pytest.fixture(scope="module")
def frozen() -> GameData:
    return load(ROOT / "tests/fixtures/gamedata")


def _clump(
    data: GameData,
    slug: str,
    mods: list[str],
    exilus: str | None,
    arcane: str | None,
    perks: list[str],
    bonus: str | None = None,
) -> tuple[float, float, float]:
    """(first kill s, 12th kill s, cost per kill s) over a clump of Heavy Gunners at 220."""
    by_name = {m.name: m for m in data.mod_by_id.values()}
    arcanes = {a.name: a for a in data.arcane_by_id.values()}
    w = data.weapon_by_slug[slug]
    lo = loadout(
        w,
        [by_name[m] for m in mods],
        DamageType(bonus) if bonus else None,
        data.incarnon_by_id.get(w.unique_name),
        perks,
        arcane=arcanes[arcane] if arcane else None,
        sets=data.set_by_id,
        exilus=by_name[exilus] if exilus else None,
    )
    gunners = [
        e.model_copy(update={"health": HEAVY_GUNNER_220_HEALTH, "level": 220})
        for e in data.enemies
        if e.name == "Heavy Gunner"
    ]
    c = combat_of(data, lo, gunners)
    assert c.kill_times is not None
    kills, twelfth = 0.0, None
    for t, n in c.kill_times.kills:
        kills += n
        if twelfth is None and kills >= 12:
            twelfth = t
    assert twelfth is not None
    return c.kill_times.kills[0][0], twelfth, c.score


def test_haalvu_calculator_build(frozen: GameData) -> None:
    """Clip 071443 (2026-12-05): 2.4 s per kill over kills 1-12, first kill ~5.5 s after the
    first hit. The model's per-kill cost is within ~10%; its first kill is ~2x slow."""
    first, twelfth, cost = _clump(
        frozen,
        "haalvu",
        ["Critical Delay", "Vile Acceleration", "Vital Sense", "Galvanized Chamber",
         "Galvanized Aptitude", "Primed Cryo Rounds", "Malignant Force", "Hellfire"],
        "Vigilante Supplies",
        "Primary Merciless",
        [],
    )  # fmt: skip
    assert cost == pytest.approx(2.702583761204008, rel=EXACT)
    assert (first, twelfth) == pytest.approx((12.988329581894067, 39.88878038593179), rel=EXACT)


def test_strun_prime_owner_build(frozen: GameData) -> None:
    """Clips 162309 / 162427 (2026-12-04): first kill 3-5 s, 12th 18.5 s (G157 density fit).
    Gauge-filling shots on heads (2026-12-06): 5.75 / 21.9 s -> 4.75 / 20.9 s, nearer the clips.
    From the form's start (G174): 3.5 / 20.0 s."""
    first, twelfth, cost = _clump(
        frozen,
        "strun-prime",
        ["Toxic Barrage", "Galvanized Savvy", "Frigid Blast", "Primed Point Blank",
         "Galvanized Hell", "Critical Deceleration", "Primed Charged Shell", "Primed Ravage"],
        "Galvanized Acceleration",
        "Primary Merciless",
        ["Blazing Barrel", "Galvanic Reload", "Brutal Edge"],
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((3.5, 20.0), rel=EXACT)
    assert cost == pytest.approx(1.470902792888833, rel=EXACT)


def test_strun_prime_blast_build(frozen: GameData) -> None:
    """Clip 051756 (2026-12-04): first kill 9.0 s, 12th 23.0 s after the first shot. Open:
    the model is ~1.5x slow on later kills (G163). Gauge-filling shots on heads (2026-12-06):
    9.8 / 38.8 s -> 9.0 / 36.8 s. From the form's start (G174): 7.6 / 35.8 s."""
    first, twelfth, cost = _clump(
        frozen,
        "strun-prime",
        ["Frail Momentum", "Primed Chilling Grasp", "Primed Ravage", "Primed Point Blank",
         "Galvanized Hell", "Scattering Inferno", "Shotgun Barrage", "Critical Deceleration"],
        "Vigilante Supplies",
        "Primary Merciless",
        ["Blazing Barrel"],
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((7.6, 35.8), rel=EXACT)
    assert cost == pytest.approx(2.380469070750586, rel=EXACT)


def test_coda_pox_calculator_build(frozen: GameData) -> None:
    """Clip 074820 (2026-12-05, Valence Cold 60%, thrown at the floor): first kill ~14 s after
    the first hit, at least 12 kills by ~34 s (low-resolution read). With the cloud crowd
    (G164) the 12th kill is ~1.25x slow."""
    first, twelfth, cost = _clump(
        frozen,
        "coda-pox",
        ["Anemic Agility", "Lethal Torrent", "Hornet Strike", "Galvanized Diffusion",
         "Galvanized Shot", "Frostbite", "Pistol Pestilence", "Primed Convulsion"],
        None,
        "Secondary Merciless",
        [],
        "cold",
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((12.064586432640114, 42.61166186579715), rel=EXACT)
    assert cost == pytest.approx(3.054233908947599, rel=EXACT)


def test_haalvu_owner_build(frozen: GameData) -> None:
    """Clip 071722 (2026-12-05, Primary Debilitate rank 2): first kill ~11.5 s after the first
    hit, 6.75 s per kill over kills 1-5. Model at rank 5: per kill ~1.4x slow; first kill ~2.4x
    slow (the split procs start only at 10 expected Gas stacks)."""
    first, twelfth, cost = _clump(
        frozen,
        "haalvu",
        ["Serration", "Galvanized Chamber", "Galvanized Aptitude", "Critical Delay",
         "Malignant Force", "Thermite Rounds", "Rifle Elementalist", "Vital Sense"],
        None,
        "Primary Debilitate",
        [],
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((27.69925902801893, 122.17334753815764), rel=EXACT)
    assert cost == pytest.approx(9.177897971582452, rel=EXACT)


def test_coda_pox_owner_build(frozen: GameData) -> None:
    """Clip 075153 (2026-12-05, no riven; the 4th top slot was hidden by a tooltip, left
    empty here): first kill ~7.5 s after the first hit, 4 kills by ~10 s after it. Secondary
    Enervate scored as its average final crit chance."""
    first, twelfth, cost = _clump(
        frozen,
        "coda-pox",
        ["Hornet Strike", "Galvanized Diffusion", "Magnetic Might", "Primed Fulmination",
         "Primed Target Cracker", "Pistol Elementalist", "Primed Convulsion"],
        "Pistol Ammo Mutation",
        "Secondary Enervate",
        [],
        "electricity",
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((6.864999500800039, 21.699998464000117), rel=EXACT)
    assert cost == pytest.approx(1.5308788580945707, rel=EXACT)


def test_coda_pox_heat_build(frozen: GameData) -> None:
    """Clip 175415 (2026-12-05, Valence Heat 60%, the Recommended search's build): first kill
    ~3.5-4 s after the first hit, ~1.05 s per kill over the clump of 20 (G164 fit). The
    model's first kill leaves out the canister's flight and the cloud's 1 s delay."""
    first, twelfth, cost = _clump(
        frozen,
        "coda-pox",
        ["Anemic Agility", "Lethal Torrent", "Primed Target Cracker", "Hornet Strike",
         "Galvanized Diffusion", "Frostbite", "Pistol Pestilence", "Primed Heated Charge"],
        None,
        "Secondary Enervate",
        [],
        "heat",
    )  # fmt: skip
    assert (first, twelfth) == pytest.approx((2.191999984640001, 12.06399935488005), rel=EXACT)
    assert cost == pytest.approx(0.9425109668679313, rel=EXACT)
