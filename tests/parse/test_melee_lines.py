import pytest

from app.domain.effects import HEAVY_ATTACK, Operation, Stat
from app.parse.effects import parse


def _one(line: str) -> tuple[Stat, float]:
    (effect,) = parse([line], melee=True).effects
    return effect.stat, effect.value


@pytest.mark.parametrize(
    ("line", "stat", "value"),
    [
        ("+120% Melee Damage", Stat.DAMAGE, 1.2),  # Pressure Point: base damage
        ("+30% Attack Speed", Stat.FIRE_RATE, 0.3),  # Fury: melee fire rate (DE fireRate)
        ("+3 Range", Stat.RANGE, 3.0),  # Primed Reach: metres added
        ("+30 Initial Combo", Stat.INITIAL_COMBO, 30.0),  # Corrupt Charge
        ("+200% Slam Attack Damage", Stat.SLAM_DAMAGE, 2.0),  # Seismic Wave (Melee:179)
    ],
)
def test_melee_lines(line: str, stat: Stat, value: float) -> None:
    assert _one(line) == (stat, value)


def test_counts_add_and_combo_lines_count_per_multiplier() -> None:
    (count,) = parse(["+30 Initial Combo"], melee=True).effects
    assert count.operation == Operation.ADD
    (blood_rush,) = parse(["+40% Critical Chance stacks with Combo Multiplier"], melee=True).effects
    (weeping,) = parse(["+40% Status Chance per Combo Multiplier"], melee=True).effects
    assert (blood_rush.stat, blood_rush.per_combo) == (Stat.CRITICAL_CHANCE, True)
    assert (weeping.stat, weeping.per_combo) == (Stat.STATUS_CHANCE, True)


def test_heavy_attacks_double_like_bows() -> None:
    (crit,) = parse(["+220% Critical Chance (x2 for Heavy Attacks)"], melee=True).effects
    assert (crit.value, crit.class_values) == (2.2, {HEAVY_ATTACK: 4.4})


def test_melee_only_lines_stay_unparsed_on_guns() -> None:
    """A gun's "+8 Range" is its beam's reach (Gammacor Incarnon): not a melee range."""
    parsed = parse(["+8 Range"])
    assert parsed.effects == [] and parsed.unparsed == ["+8 Range"]


def test_melee_utility_lines_change_no_damage() -> None:
    parsed = parse(["+40% Heavy Attack Wind Up Speed", "+60% Combo Count Chance"], melee=True)
    assert parsed.effects == [] and parsed.unparsed == []


def test_heavy_attack_efficiency_adds_up() -> None:
    (effect,) = parse(["+60% Heavy Attack Efficiency"], melee=True).effects
    assert (effect.stat, effect.value, effect.operation) == (
        Stat.HEAVY_ATTACK_EFFICIENCY,
        0.6,
        Operation.ADD,
    )


def test_condition_overload_is_direct_damage_per_status_type() -> None:
    """A Condition-Overload-type bonus like Galvanized's (Condition_Overload_(Mechanic):23)."""
    (effect,) = parse(
        ["+80% Melee Damage per Status Type affecting the target"], melee=True
    ).effects
    assert (effect.stat, effect.value, effect.per_status_type) == (Stat.DIRECT_DAMAGE, 0.8, True)
    assert parse(["+80% Melee Damage per Status Type affecting the target"]).effects == []
