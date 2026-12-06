import pytest

from app.domain.damage.enervate import average_final
from app.domain.mods.effects import Effect, Operation, Stat, When
from app.domain.mods.stats import modded


@pytest.mark.parametrize(
    ("modded_cc", "afcc"),
    [
        (0.10, 1.0745),  # 102.45 + 0.5 x 10 (Secondary_Enervate, Notes)
        (1.20, 1.63036),  # 128.8 - 0.0075 x 120 + 0.00244 x 120^2
        (1.45, 1.79),  # 77.5 + 0.7 x 145
        (2.50, 2.75),  # 25 + x from 200%
    ],
)
def test_average_final_crit_chance_follows_the_page(modded_cc: float, afcc: float) -> None:
    assert average_final(modded_cc) == pytest.approx(afcc)


def test_enervate_averages_the_modded_value_only_when_present() -> None:
    plus = Effect(stat=Stat.CRITICAL_CHANCE, operation=Operation.STACKING_MULTIPLY, value=1.0)
    enervate = Effect(
        stat=Stat.CRITICAL_CHANCE, operation=Operation.ENERVATE, value=0.1, when=When()
    )
    assert modded(0.10, Stat.CRITICAL_CHANCE, [(plus, 1.0)]) == pytest.approx(0.20)
    assert modded(0.10, Stat.CRITICAL_CHANCE, [(plus, 1.0), (enervate, 0.1)]) == pytest.approx(
        average_final(0.20)
    )


def test_enervate_is_critical_chance_only() -> None:
    with pytest.raises(ValueError, match="enervate"):
        Effect(stat=Stat.STATUS_CHANCE, operation=Operation.ENERVATE, value=0.1)
