import math

import pytest

from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Mod, Perk
from app.gamedata.store import GameData
from app.optimize.fight.loadout import BuildError
from app.optimize.melee.builds import MeleeSearch, build_loadout, run
from app.optimize.melee.combat import reach
from app.optimize.melee.incarnon import FORM, chosen, form_entries, perk_options
from app.optimize.melee.loadout import melee_loadout
from app.optimize.melee.slam import slam_loadout

TOP = 12.0
# Arsenal check (cache/raw/img/bo_prime.png, REPORT 2026-11-17): Bo Prime, normal form,
# EVO2 option 2, EVO3 and EVO4 option 1.
BO_MODS = (
    "Galvanized Elementalist",
    "Galvanized Steel",
    "Condition Overload",
    "Blood Rush",
    "Primed Fury",
    "Primed Fever Strike",
    "Gladiator Might",
    "Weeping Wounds",
)
BO_PERKS = ("Swordsman's Flourish", "Orokin Reach", "Flashing Bleed")


def _weapon(data: GameData, name: str) -> MeleeWeapon:
    return next(w for w in data.melee if w.name == name)


def _mods(data: GameData, *names: str) -> list[Mod]:
    by_name = {m.name: m for m in data.mods.mods}
    return [by_name[n] for n in names]


def test_bo_prime_evolutions_match_the_arsenal(gamedata: GameData) -> None:
    """Normal-form perks count: +30 base damage (466.4 -> 545.9) and +0.5 range (3.5 m)."""
    bo = _weapon(gamedata, "Bo Prime")
    perks = [(p.name, p.effects) for p in chosen(bo, BO_PERKS)]
    lo = melee_loadout(bo, _mods(gamedata, *BO_MODS), combo=TOP, sets=gamedata.set_by_id)
    with_perks = melee_loadout(
        bo, _mods(gamedata, *BO_MODS), combo=TOP, sets=gamedata.set_by_id, incarnon=perks
    )
    before = lo.shot(lo.body_bonuses()).hits[0].arsenal_damage
    after = with_perks.shot(with_perks.body_bonuses()).hits[0].arsenal_damage
    assert math.fsum(before.values()) == pytest.approx(466.4, abs=0.05)
    assert math.fsum(after.values()) == pytest.approx(545.9, abs=0.05)
    assert {t.value: round(v, 1) for t, v in after.items()} == {
        "toxin": 339.9,
        "puncture": 20.6,
        "impact": 185.4,
    }
    assert reach(with_perks) == pytest.approx(3.5)


def test_form_adds_its_common_part(gamedata: GameData) -> None:
    """Bo's form (Incarnon_Evolutions:460-462): +100% Melee Damage, +4 Range."""
    bo = _weapon(gamedata, "Bo Prime")
    plain = melee_loadout(bo, [], combo=TOP)
    form = melee_loadout(bo, [], combo=TOP, incarnon=form_entries(bo, []))
    hit = form.shot(form.body_bonuses()).hits[0]
    base = plain.shot(plain.body_bonuses()).hits[0]
    assert hit.modded_base == pytest.approx(2 * base.modded_base)
    assert reach(form) == pytest.approx(bo.range + 4)
    assert form_entries(bo, [])[0][0] == FORM
    assert form_entries(_weapon(gamedata, "Glaive Prime"), []) == []


def test_one_slot_per_tier_of_modelled_perks(gamedata: GameData) -> None:
    bo = _weapon(gamedata, "Bo Prime")
    slots = [[o.name if isinstance(o, Perk) else None for o in s] for s in perk_options(bo)]
    assert slots == [
        [None, "Stalwart Oak", "Swordsman's Flourish"],
        [None, "Orokin Reach"],  # Overhand: not modelled; Celerity: no damage
        [None, "Subtle Force", "Absolute Dominion"],  # Flashing Bleed: not modelled
    ]
    assert perk_options(_weapon(gamedata, "Glaive Prime")) == []


def test_normal_form_only_perks_never_act(gamedata: GameData) -> None:
    bo = _weapon(gamedata, "Bo Prime")
    perk = chosen(bo, ["Subtle Force"])[0].model_copy(update={"form": "normal"})
    assert [n for n, _ in form_entries(bo, [perk])] == [FORM]


def test_two_perks_of_one_tier_are_refused(gamedata: GameData) -> None:
    with pytest.raises(BuildError, match="EVO2"):
        chosen(_weapon(gamedata, "Bo Prime"), ["Stalwart Oak", "Swordsman's Flourish"])


def test_base_damage_perk_adds_once_to_the_slam(gamedata: GameData) -> None:
    """Incarnon base damage is not multiplied by the heavy attack multiplier (Melee:681):
    +30 base damage adds 30 to the 3x slam, not 90."""
    bo = _weapon(gamedata, "Bo Prime")
    rules = gamedata.melee_rules
    perk = [(p.name, p.effects) for p in chosen(bo, ["Swordsman's Flourish"])]
    plain = slam_loadout(bo, [], rules)
    raised = slam_loadout(bo, [], rules, incarnon=perk)
    before = plain.shot(plain.body_bonuses()).hits[0].base_total
    after = raised.shot(raised.body_bonuses()).hits[0].base_total
    slam = bo.heavy_slam_radial_damage
    assert after == pytest.approx(before * (slam + 30) / slam)
    assert slam == pytest.approx(3 * math.fsum(bo.damage.values()))  # Melee:686


def test_search_picks_perks_and_counts_them(gamedata: GameData) -> None:
    """G83: the melee search fills the EVO slots, one perk per tier, in the scored loadout."""
    bo = _weapon(gamedata, "Bo Prime")
    found = run(gamedata, bo, MeleeSearch("normal", None), 3000).result
    perks = [p for p in found.picks[1:] if isinstance(p, Perk)]
    assert perks and len({p.tier for p in perks}) == len(perks)
    lo = build_loadout(gamedata, bo, "normal", found.mods, found.exilus, found.picks)
    assert {FORM, *(p.name for p in perks)} <= {n for n, _ in lo.named}
