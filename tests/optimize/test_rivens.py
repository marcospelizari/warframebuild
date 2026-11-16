import pytest

from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize import forma
from app.optimize.rivens import PREFIX, Advice, _Context, advise, riven_type
from app.optimize.scoring import best_combat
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


def _advice(data: GameData, gun: str) -> tuple[Result, Advice]:
    weapon = _weapon(data, gun)
    recommended = best_combat(data, weapon, None, None, BUDGET)
    advice = advise(data, weapon, recommended, None, BUDGET)
    assert advice is not None
    return recommended, advice


def test_advice_keeps_the_riven_and_never_scores_below_no_riven(gamedata: GameData) -> None:
    recommended, advice = _advice(gamedata, "Lex Prime")
    assert advice.without == recommended.score
    assert rounded(advice.build.score) > rounded(advice.without)
    rivens = [m for m in advice.build.mods if m.unique_name.startswith(PREFIX)]
    assert len(rivens) == 1
    assert forma.fits(_weapon(gamedata, "Lex Prime"), advice.build.mods, advice.build.exilus)
    shapes = {(s.bonus, s.curse) for s in gamedata.rivens.shapes}
    positive = sum(r.value > 0 for r in advice.rolls)
    assert (positive, len(advice.rolls) - positive) in shapes
    elements = [
        r for r in advice.rolls if any(e.stat == "element" for e in r.trait.effects.effects)
    ]
    assert len(elements) <= 1  # one element per riven: its place is the riven's slot
    scores = [p.score for p in advice.singles]
    assert scores == sorted(scores, reverse=True)


def test_the_riven_drains_18_without_polarity(gamedata: GameData) -> None:
    """Export-plus unveiled riven: base drain 10 + max rank 8; G95: no polarity."""
    _, advice = _advice(gamedata, "Lex Prime")
    riven = next(m for m in advice.build.mods if m.unique_name.startswith(PREFIX))
    assert riven.polarity is None
    assert forma.piece(riven).drain == 18


def test_a_short_research_keeps_the_placed_riven(gamedata: GameData) -> None:
    """A budget too small to climb past the start still returns the riven in the
    Recommended build, never something worse."""
    weapon = _weapon(gamedata, "Lex Prime")
    recommended = best_combat(gamedata, weapon, None, None, BUDGET)
    ctx = _Context(gamedata, weapon, riven_type(gamedata, weapon), recommended, None)  # type: ignore[arg-type]
    best = max(ctx.kind.traits, key=lambda t: t.coefficient)
    placed = ctx.place((ctx.roll(best, 1.2375),))
    found = ctx.research(placed, 2)
    assert rounded(found.score) >= rounded(placed.score[0])
    assert found.mods == placed.mods
