import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.conditions import NEVER
from app.domain.mods.effects import HEAVY_ATTACK, Effect, Operation, Stat, Support, Trigger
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
    assert (blood_rush.stat, blood_rush.per.combo) == (Stat.CRITICAL_CHANCE, True)
    assert (weeping.stat, weeping.per.combo) == (Stat.STATUS_CHANCE, True)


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
    assert (effect.stat, effect.value, effect.per.status_type) == (Stat.DIRECT_DAMAGE, 0.8, True)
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
    assert (e.stat, e.value, e.when.trigger) == (Stat.EXTRA_HIT, 1.0, Trigger.ON_CRIT)


def test_doughty_is_left_to_its_override() -> None:
    """reference/overrides.json gives Melee Doughty with its wiki rounding and cap."""
    parsed = parse([DOUGHTY], melee=True)
    assert (parsed.effects, parsed.unparsed) == ([], [DOUGHTY])


def test_influence_spreads_on_electricity_procs() -> None:
    e = _arcane(INFLUENCE)
    assert (e.stat, e.when.trigger, e.when.trigger_damage_type) == (
        Stat.STATUS_SPREAD,
        Trigger.ON_STATUS,
        DamageType.ELECTRICITY,
    )
    assert (e.when.chance, e.when.duration_s, e.value) == (0.2, 18.0, 20.0)


@pytest.mark.parametrize(
    ("line", "trigger", "stacks"),
    [
        (RETALIATION, Trigger.WARFRAME_SHIELDS, 14),
        (ANIMOSITY, Trigger.NEXT_HEAVY_ATTACK, 10),
    ],
)
def test_never_active_arcanes_parse_with_a_trigger_a_fight_never_meets(
    line: str, trigger: Trigger, stacks: int
) -> None:
    e = _arcane(line)
    assert (e.when.trigger, e.per.max_stacks) == (trigger, stacks)
    assert e.when.trigger in NEVER


def test_exposure_is_held_by_ability_casts() -> None:
    """Casts are not a never-met trigger (G106): Exposure is held at its 4 stacks."""
    e = _arcane(EXPOSURE)
    assert (e.when.trigger, e.per.max_stacks) == (Trigger.ON_ABILITY_CAST, 4)
    assert e.when.trigger not in NEVER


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
    assert (combo.value, combo.when.trigger, combo.when.duration_s, combo.per.max_stacks) == (
        20.0,
        Trigger.ON_MELEE_KILL,
        20.0,
        4,
    )


def test_stacks_up_to_n_times() -> None:
    """Spring-Loaded Blade: "Stacks up to 2 times." is the 2-stack cap (Melee:1478)."""
    (e,) = parse(["On Status Effect: +1 Range for 24s. Stacks up to 2 times."], melee=True).effects
    assert (e.stat, e.value, e.operation) == (Stat.RANGE, 1.0, Operation.ADD)
    assert (e.when.trigger, e.when.duration_s, e.per.max_stacks) == (Trigger.ON_STATUS, 24.0, 2)
