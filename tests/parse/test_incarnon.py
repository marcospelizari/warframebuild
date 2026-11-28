from app.domain.effects import Operation, Stat, Support, Trigger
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
    """Ballistica Prime Elemental Balance: +18% per projectile (normal form) and +72% for
    Incarnon Form; the perk acts in form only, so only the +72% counts."""
    parsed, form = parse_perk(
        [
            "Increase Base Status by +18% per projectile.",
            "Increase Base Status by +72% for Incarnon Form.",
        ],
        [],
    )
    assert form == "incarnon"
    assert [(e.stat, e.value) for e in parsed.effects] == [(Stat.STATUS_CHANCE, 0.72)]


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
