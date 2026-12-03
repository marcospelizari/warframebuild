import pytest

from app.domain.enemies.faction import Faction
from app.domain.mods.effects import Effect, Stat
from app.domain.mods.rivens import TraitValue, at_value, shown, trait_value


def test_value_follows_the_wiki_formula() -> None:
    """Riven_Mods:997: b x 10 x (rank + 1) x 1.2 x L x W; Rifle Multishot b = 0.01 is 90% at
    rank 8 before disposition and shape (Riven_Mods:880)."""
    assert trait_value(0.01, 10, 8, 1.0, 1.0) == pytest.approx(0.9)
    two_and_curse = trait_value(0.01, 10, 8, 1.2, 1.2375)
    assert two_and_curse == pytest.approx(0.9 * 1.2 * 1.2375)
    assert trait_value(0.01, 10, 8, 1.2, 1.2375, roll=1.1) == pytest.approx(two_and_curse * 1.1)


def test_a_curse_is_negative() -> None:
    assert trait_value(0.01, 10, 8, 1.2, -0.495) == pytest.approx(-0.9 * 1.2 * 0.495)


def test_effects_scale_from_one_unit() -> None:
    multishot = Effect(stat=Stat.MULTISHOT, value=1.0)
    assert at_value(multishot, 1.336).value == pytest.approx(1.336)
    fire_rate = Effect(stat=Stat.FIRE_RATE, value=1.0, class_values={"Bow": 2.0})
    assert at_value(fire_rate, 0.5).class_values == {"Bow": pytest.approx(1.0)}
    corpus = Effect(stat=Stat.FACTION_DAMAGE, value=2.0, faction=Faction.CORPUS)
    assert at_value(corpus, 0.3).value == pytest.approx(1.3)  # x(1 + v), Riven_Mods:1019
    assert at_value(corpus, -0.2).value == pytest.approx(0.8)  # a curse


@pytest.mark.parametrize(
    ("name", "kind", "value", "out"),
    [
        ("Critical Damage", TraitValue.PERCENT, 1.012, "+101.2% Critical Damage"),
        ("Multishot", TraitValue.PERCENT, 1.1, "+110% Multishot"),
        ("Ammo Maximum", TraitValue.PERCENT, -0.81, "-81% Ammo Maximum"),
        ("Damage to Corpus", TraitValue.FACTOR, 0.27, "x1.27 Damage to Corpus"),  # :1019
        ("Punch Through", TraitValue.PLAIN, 3.24, "+3.2 Punch Through"),
    ],
)
def test_traits_read_as_the_game_shows_them(
    name: str, kind: TraitValue, value: float, out: str
) -> None:
    assert shown(name, kind, value) == out
