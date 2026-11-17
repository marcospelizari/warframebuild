import pytest

from app.domain.conditions import NEVER
from app.domain.effects import HEAVY_ATTACK, DamageType, Effect, Operation, Stat, Support, Trigger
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


# Melee arcanes at max rank (DE level stats, PLAN G97).
DUPLICATE = "On Base Critical Hits: 100% chance for your attack to strike a second time"
DOUGHTY = "Gain 1.0x Critical Damage for every 10% Puncture Status chance on your Melee Weapon."
INFLUENCE = (
    "On Melee Electricity Status: 20% chance for elemental Melee Status Effects to apply to "
    "enemies within 20m for 18s. Cannot refresh while active."
)
EXPOSURE = "On Ability Cast: Gain 60% Corrosive Damage on Melee strikes for 25s. Stacks up to 240%."
RETALIATION = (
    "Gain 30% Melee Damage for every 200 current Shields, up to 420%. Bonus halved for Overshields."
)
ANIMOSITY = "On Melee Hit: Gain 42% Critical Chance on your next Heavy Attack, up to 420%"


def _arcane(line: str) -> Effect:
    parsed = parse([line], melee=True)
    assert parsed.support == Support.FULL
    (effect,) = parsed.effects
    return effect


def test_duplicate_is_an_extra_hit_on_crits() -> None:
    e = _arcane(DUPLICATE)
    assert (e.stat, e.value, e.trigger) == (Stat.EXTRA_HIT, 1.0, Trigger.ON_CRIT)


def test_doughty_is_crit_damage_per_puncture_status_chance() -> None:
    e = _arcane(DOUGHTY)
    assert (e.stat, e.damage_type, e.operation) == (
        Stat.CRITICAL_DAMAGE_PER_STATUS,
        DamageType.PUNCTURE,
        Operation.ADD,
    )
    assert e.value == pytest.approx(10.0)  # 1.0x per 10% = 10x per 100%


def test_influence_spreads_on_electricity_procs() -> None:
    e = _arcane(INFLUENCE)
    assert (e.stat, e.trigger, e.trigger_damage_type) == (
        Stat.STATUS_SPREAD,
        Trigger.ON_STATUS,
        DamageType.ELECTRICITY,
    )
    assert (e.chance, e.duration_s, e.value) == (0.2, 18.0, 20.0)


@pytest.mark.parametrize(
    ("line", "trigger", "stacks"),
    [
        (EXPOSURE, Trigger.ON_ABILITY_CAST, 4),
        (RETALIATION, Trigger.WARFRAME_SHIELDS, 14),
        (ANIMOSITY, Trigger.NEXT_HEAVY_ATTACK, 10),
    ],
)
def test_never_active_arcanes_parse_with_a_trigger_a_fight_never_meets(
    line: str, trigger: Trigger, stacks: int
) -> None:
    e = _arcane(line)
    assert (e.trigger, e.max_stacks) == (trigger, stacks)
    assert e.trigger in NEVER


def test_galvanized_reflex_stacks_initial_combo_on_melee_kill() -> None:
    """DE text: "On Melee Kill:" "+20 Initial Combo for 20s. Stacks up to 4x." """
    parsed = parse(
        [
            "+50% Heavy Attack Efficiency",
            "On Melee Kill:\r\n+20 Initial Combo for 20s. Stacks up to 4x.",
        ],
        melee=True,
    )
    assert parsed.support == Support.FULL and not parsed.unparsed
    combo = next(e for e in parsed.effects if e.stat == Stat.INITIAL_COMBO)
    assert (combo.value, combo.trigger, combo.duration_s, combo.max_stacks) == (
        20.0,
        Trigger.ON_MELEE_KILL,
        20.0,
        4,
    )
