import pytest

from app.domain.rivens import trait_value


def test_value_follows_the_wiki_formula() -> None:
    """Riven_Mods:997: b x 10 x (rank + 1) x 1.2 x L x W; Rifle Multishot b = 0.01 is 90% at
    rank 8 before disposition and shape (Riven_Mods:880)."""
    assert trait_value(0.01, 10, 8, 1.0, 1.0) == pytest.approx(0.9)
    two_and_curse = trait_value(0.01, 10, 8, 1.2, 1.2375)
    assert two_and_curse == pytest.approx(0.9 * 1.2 * 1.2375)
    assert trait_value(0.01, 10, 8, 1.2, 1.2375, roll=1.1) == pytest.approx(two_and_curse * 1.1)


def test_a_curse_is_negative() -> None:
    assert trait_value(0.01, 10, 8, 1.2, -0.495) == pytest.approx(-0.9 * 1.2 * 0.495)
