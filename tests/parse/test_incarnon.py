import pytest

from app.domain.mods.effects import Operation, Stat, Support, Trigger
from app.parse.incarnon import met_conditions, parse_perk


def test_base_stat_lines() -> None:
    parsed, form = parse_perk(
        ["Increase Base Critical Chance by +19%.", "Increase Base Damage by +20."], []
    )
    assert form == "both"
    assert parsed.support == Support.FULL
    assert [(e.stat, e.value, e.operation) for e in parsed.effects] == [
        (Stat.CRITICAL_CHANCE, 0.19, Operation.BASE),
        (Stat.DAMAGE, 20.0, Operation.BASE),
    ]


def test_known_condition_keeps_trigger_and_timing() -> None:
    parsed, _ = parse_perk(["On Kill: Increase Base Damage by +6 for 8 seconds."], [])
    (effect,) = parsed.effects
    assert (effect.when.trigger, effect.when.duration_s) == (Trigger.ON_KILL, 8.0)


def test_unknown_condition_is_not_modelled() -> None:
    parsed, _ = parse_perk(["On Shield Break: Increase Base Damage by +80 for 8 seconds."], [])
    assert parsed.effects == []
    assert parsed.support == Support.UNSUPPORTED


def test_form_scope() -> None:
    assert parse_perk(["+50% Reload Speed"], ["Does not affect Incarnon Form"])[1] == "normal"
    assert parse_perk(["Increase Base Status Chance by 10% for Incarnon Form."], [])[1] == (
        "incarnon"
    )


def test_stacking_note_keeps_perk_partial() -> None:
    parsed, _ = parse_perk(
        ["+20% Status Chance"], ["Bonuses are added after mods as a flat value."]
    )
    assert parsed.support == Support.PARTIAL


def test_melee_conditions_counted_as_met() -> None:
    """G99 Q6: a warframe-gated melee perk counts as met; guns keep it unmodelled."""
    lines = ["Increase Base Damage by +150.", "With Armor Over 450: +70% Heavy Attack Efficiency."]
    melee, _ = parse_perk(lines, [], melee=True)
    assert melee.support == Support.FULL
    assert [(e.stat, e.when.trigger) for e in melee.effects] == [
        (Stat.DAMAGE, Trigger.ALWAYS),
        (Stat.HEAVY_ATTACK_EFFICIENCY, Trigger.ALWAYS),
    ]
    assert parse_perk(lines, [])[0].support == Support.PARTIAL
    assert met_conditions(lines) == ["With Armor Over 450"]


def test_melee_condition_header_on_its_own_line() -> None:
    """Bo's Stalwart Oak: the header, then its lines (Incarnon_Evolutions:474-476)."""
    lines = ["With Armor over 450:", "+30 Parry Angle", "+300% Combo Count Chance while Blocking."]
    parsed, _ = parse_perk(lines, [], melee=True)
    assert parsed.support == Support.FULL and parsed.effects == []


def test_melee_range_line() -> None:
    parsed, _ = parse_perk(["+0.5 Range"], [], melee=True)
    assert [(e.stat, e.value, e.operation) for e in parsed.effects] == [
        (Stat.RANGE, 0.5, Operation.ADD)
    ]
    assert parse_perk(["+0.5 Range"], [])[0].support == Support.UNSUPPORTED


def test_plain_wordings_add_to_the_base() -> None:
    """Saved Incarnon:771-772 (Commodore's Fortune raises base crit chance), :996-997
    (Elemental Balance adds base status per projectile), Critical_Hit:235-237 (Critical
    Parallel's +x joins the base multiplier); Atomos "+24 Damage" on base 29 is x1.83 in
    game (G115)."""
    parsed, _ = parse_perk(
        [
            "Increase Critical Chance by +19%.",
            "Increase Status Chance by +20%.",
            "Increase Critical Damage Multiplier by +0.4x.",
            "Increase Damage by +24.",
            "Increase Base Status by +10% per projectile.",
            "+1 Base Multishot.",
        ],
        [],
    )
    assert parsed.support == Support.FULL
    assert [(e.stat, e.value, e.operation) for e in parsed.effects] == [
        (Stat.CRITICAL_CHANCE, 0.19, Operation.BASE),
        (Stat.STATUS_CHANCE, 0.2, Operation.BASE),
        (Stat.CRITICAL_DAMAGE, 0.4, Operation.BASE),
        (Stat.DAMAGE, 24.0, Operation.BASE),
        (Stat.STATUS_CHANCE, 0.1, Operation.BASE),
        (Stat.MULTISHOT, 1.0, Operation.BASE),
    ]


def test_percent_damage_without_base_is_not_base_damage() -> None:
    parsed, _ = parse_perk(["Increase Damage by +30% if enemy has less than half health."], [])
    assert not any(e.operation == Operation.BASE for e in parsed.effects)
    assert parsed.support != Support.FULL


def test_incarnon_utility_lines_change_no_damage() -> None:
    parsed, _ = parse_perk(
        [
            "Increase Base Ammo Capacity to 160",
            "+50% Magazine Reloaded per second when Holstered.",
            "Headshots Build +50% more Incarnon Transmutation charge.",
        ],
        [],
    )
    assert (parsed.effects, parsed.unparsed) == ([], [])


def test_incarnon_form_line_replaces_the_normal_line_of_that_stat() -> None:
    """Ballistica Prime Elemental Balance: +18% per projectile in normal form, +72% for
    Incarnon Form in place of it."""
    parsed, form = parse_perk(
        [
            "Increase Base Status by +18% per projectile.",
            "Increase Base Status by +72% for Incarnon Form.",
        ],
        [],
    )
    assert form == "both"
    assert [(e.stat, e.value, e.when.form) for e in parsed.effects] == [
        (Stat.STATUS_CHANCE, 0.18, "normal"),
        (Stat.STATUS_CHANCE, 0.72, "incarnon"),
    ]


def test_mixed_form_perk_keeps_its_other_lines_in_both_forms() -> None:
    """Strun Prime Brutal Edge (saved Incarnon_Evolutions:3492-3500; arsenal: normal form
    crit +4%, status +4%; Incarnon Form status +48%, not +52%)."""
    parsed, form = parse_perk(
        [
            "Increase Base Critical Chance by +4%.",
            "Increase Base Status Chance by +4%.",
            "Increase Base Status Chance by +48% for Incarnon Form.",
        ],
        [],
    )
    assert form == "both"
    assert [(e.stat, e.value, e.when.form) for e in parsed.effects] == [
        (Stat.CRITICAL_CHANCE, 0.04, None),
        (Stat.STATUS_CHANCE, 0.04, "normal"),
        (Stat.STATUS_CHANCE, 0.48, "incarnon"),
    ]


def test_reload_from_empty_and_firing_headers() -> None:
    """Sustained fire reloads only from empty (G72), so "On Reload From Empty" is every
    reload; "On Firing" stacks per shot fired."""
    parsed, _ = parse_perk(
        [
            "On Reload From Empty: Increase Base Damage by +6. Stacks up to 2x.",
            "On Firing: +5% Multishot. Stacks up to 10x.",
        ],
        [],
    )
    assert parsed.support == Support.FULL
    assert [(e.when.trigger, e.per.max_stacks) for e in parsed.effects] == [
        (Trigger.ON_RELOAD, 2),
        (Trigger.ON_FIRE, 10),
    ]


@pytest.mark.parametrize(
    ("line", "cond", "stat", "value"),
    [
        ("With Overshields: Increase Base Damage by +40.", "Overshields", Stat.DAMAGE, 40.0),
        ("With Overshields: Increase Damage by +50.", "Overshields", Stat.DAMAGE, 50.0),
        (
            "With Energy Max Over 700: Increase Critical Damage Multiplier by +0.5x.",
            "Energy Max Over 700",
            Stat.CRITICAL_DAMAGE,
            0.5,
        ),
        (
            "With Channeled Ability active: +70% Fire Rate.",
            "Channeled Ability active",
            Stat.FIRE_RATE,
            0.7,
        ),
        (
            "With Sprint Speed 1.2 or Higher: +80% Fire Rate.",
            "Sprint Speed 1.2 or Higher",
            Stat.FIRE_RATE,
            0.8,
        ),
        ("With Armor Over 450: +80% Multishot.", "Armor Over 450", Stat.MULTISHOT, 0.8),
    ],
)
def test_frame_state_lines_parse_marked_with_their_condition(
    line: str, cond: str, stat: Stat, value: float
) -> None:
    """G118: Warframe-state lines give effects marked `when.frame`, otherwise as unmarked."""
    parsed, _ = parse_perk([line], [])
    assert parsed.support == Support.FULL
    [e] = parsed.effects
    assert (e.stat, e.value, e.when.frame, e.when.trigger) == (stat, value, cond, Trigger.ALWAYS)


def test_frame_line_with_two_stats_marks_both() -> None:
    parsed, _ = parse_perk(
        ["With Channeled Ability active: Increase Base Damage by +38. +50% Ammo Efficiency"], []
    )
    assert [(e.stat, e.when.frame) for e in parsed.effects] == [
        (Stat.DAMAGE, "Channeled Ability active"),
        (Stat.AMMO_EFFICIENCY, "Channeled Ability active"),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "On Shield Break: +50% Fire Rate.",  # target state, not the Warframe's
        "With Critical Chance below 40%: Increase Base Critical Damage Multiplier by +3x.",
        "With Channeled Ability Active: +3 Punch Through, +40% Accuracy.",
    ],
)
def test_other_conditions_and_unmodelled_frame_lines_stay_unparsed(line: str) -> None:
    parsed, _ = parse_perk([line], [])
    assert parsed.effects == [] and parsed.unparsed == [line]


def test_melee_perks_get_no_frame_marker() -> None:
    """Melee keeps its own met conditions (G99 Q6); frame lines there stay as before."""
    parsed, _ = parse_perk(["With Armor over 450: +80% Finisher Damage."], [], melee=True)
    assert all(e.when.frame is None for e in parsed.effects)
