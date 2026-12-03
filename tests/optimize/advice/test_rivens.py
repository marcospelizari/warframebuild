import pytest

from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.advice.rivens import advise, riven_type
from app.optimize.scoring.searches import best_combat
from app.optimize.search import Result, rounded

BUDGET = 300  # small searches: the rules hold at any budget


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


@pytest.mark.parametrize(
    ("gun", "kind"),
    [
        ("Soma Prime", "Rifle"),
        ("Rubico Prime", "Rifle"),  # sniper
        ("Nataruk", "Rifle"),  # bow
        ("Hek", "Shotgun"),
        ("Lex Prime", "Pistol"),
        ("Kunai", "Pistol"),  # throwing
    ],
)
def test_each_gun_takes_its_class_riven(gamedata: GameData, gun: str, kind: str) -> None:
    found = riven_type(gamedata, _weapon(gamedata, gun))
    assert found is not None and found.name == kind


@pytest.mark.parametrize("gun", ["Lex Prime", "Soma Prime", "Hek"])
def test_traits_rank_best_first_and_negatives_least_harmful_first(
    gamedata: GameData, gun: str
) -> None:
    weapon = _weapon(gamedata, gun)
    recommended = best_combat(gamedata, weapon, None, None, BUDGET)
    advice = advise(gamedata, weapon, recommended)
    assert advice is not None
    positives = [rounded(p.score) for p in advice.positives]
    assert positives == sorted(positives, reverse=True)
    assert all(p > rounded(advice.slot_free) for p in positives)  # only traits that add
    assert all(p.roll.value > 0 for p in advice.positives)
    assert all(n.roll.value < 0 for n in advice.negatives)
    best = advice.positives[0]
    assert best.roll.trait.tag not in {n.roll.trait.tag for n in advice.negatives}
    # Elements and punch through never roll negative (Riven_Mods:1544).
    cursed = {n.roll.trait.tag for n in advice.negatives}
    assert not cursed & {"WeaponFireDamageMod", "WeaponToxinDamageMod", "WeaponPunctureDepthMod"}
    zoom = next(n for n in advice.negatives if n.roll.trait.tag == "WeaponZoomFovMod")
    assert rounded(zoom.score) == rounded(best.score)  # a utility trait costs nothing
    negatives = [rounded(n.score) for n in advice.negatives]
    assert negatives == sorted(negatives, reverse=True)  # some may even help (shorter status)


@pytest.fixture(scope="module")
def soma(gamedata: GameData) -> tuple[Weapon, Result]:
    """Soma Prime's full 8,000-evaluation Recommended build, searched once for the module."""
    weapon = _weapon(gamedata, "Soma Prime")
    return weapon, best_combat(gamedata, weapon, None, None, 8000)


def test_capacity_does_not_hide_the_advice(gamedata: GameData, soma: tuple[Weapon, Result]) -> None:
    """A full build (every slot, capacity used) still gets traits ranked: the riven is
    scored in the weakest slot without a capacity check (G95)."""
    weapon, recommended = soma
    assert len(recommended.mods) == 8
    assert advise(gamedata, weapon, recommended) is not None


def test_the_riven_takes_the_slot_that_costs_least(
    gamedata: GameData, soma: tuple[Weapon, Result]
) -> None:
    """A full build frees the slot of the mod whose removal costs least; every trait is
    then scored in that one slot, so traits that lose to that mod still get an order."""
    weapon, recommended = soma
    advice = advise(gamedata, weapon, recommended)
    assert advice is not None and advice.replaces in recommended.mods
    assert len(advice.positives) >= 6
    assert rounded(advice.slot_free) < rounded(recommended.score)
