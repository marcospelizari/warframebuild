"""Melee stat lines (PLAN G96): counts (Range, Initial Combo), heavy-attack doubling, values
per combo multiplier (Blood Rush, Weeping Wounds), Slam damage, Heavy Attack Efficiency and
Condition Overload. Anchored patterns, one short line each (S5)."""

import re

from app.domain.effects import HEAVY_ATTACK, DamageType, Effect, Operation, Stat, Trigger

_NUM = r"(?P<value>[+-]?\d{1,4}(?:\.\d{1,3})?)"
_COUNTS = {"range": Stat.RANGE, "initial combo": Stat.INITIAL_COMBO}
# "+20 Initial Combo for 20s. Stacks up to 4x." (Galvanized Reflex, under "On Melee Kill:")
_COUNT = re.compile(
    rf"{_NUM} (?P<stat>Range|Initial Combo)"
    r"(?: for (?P<dur>\d{1,3})s\.?(?: Stacks up to (?P<stacks>\d{1,3})x\.?)?)?",
    re.IGNORECASE,
)
# "+60% Critical Chance (x2 for Heavy Attacks)" (Sacrificial Steel)
_HEAVY_X2 = re.compile(rf"{_NUM}% Critical Chance \(x2 for Heavy Attacks\)", re.IGNORECASE)
# "+40% Critical Chance stacks with Combo Multiplier" (Blood Rush),
# "+40% Status Chance per Combo Multiplier" (Weeping Wounds)
_PER_COMBO = re.compile(
    rf"{_NUM}% (?P<stat>Critical Chance|Status Chance) "
    r"(?:stacks with|per) Combo Multiplier",
    re.IGNORECASE,
)
# A separate multiplier on slams, with other melee damage bonuses (Melee:179).
_SLAM = re.compile(rf"{_NUM}% Slam Attack Damage", re.IGNORECASE)
# Share of the combo a heavy attack keeps (Melee_Combo:192), summed over the build's mods.
_EFFICIENCY = re.compile(rf"{_NUM}% Heavy Attack Efficiency", re.IGNORECASE)
# Condition Overload: a Condition-Overload-type bonus, the category of Galvanized's direct
# damage per status type, additive with the others (Condition_Overload_(Mechanic):12-23,
# :41); plain swings take the default `adding` (the catalog from :511 lists special attacks).
_PER_STATUS_TYPE = re.compile(
    rf"{_NUM}% Melee Damage per Status Type affecting the target", re.IGNORECASE
)
# Melee arcanes (G97). Melee Duplicate (under "On Base Critical Hits:").
_EXTRA_HIT = re.compile(rf"{_NUM}% chance for your attack to strike a second time\.?", re.I)
# Melee Doughty: "+1.0x Critical Damage for every 10% Puncture Status chance".
_PER_STATUS_CRIT = re.compile(
    rf"Gain {_NUM}x Critical Damage for every (?P<step>\d{{1,3}})% (?P<type>[A-Za-z]{{3,12}}) "
    r"Status chance on your Melee Weapon\.?",
    re.IGNORECASE,
)
# Melee Influence (under "On Melee Electricity Status:"); "Cannot refresh while active." is
# part of the stat (`STATUS_SPREAD`).
_SPREAD = re.compile(
    rf"{_NUM}% chance for elemental Melee Status Effects to apply to enemies within "
    r"(?P<radius>\d{1,3})m for (?P<dur>\d{1,3})s\.?",
    re.IGNORECASE,
)
_NO_REFRESH = re.compile(r"Cannot refresh while active\.?", re.IGNORECASE)
# Melee Exposure (under "On Ability Cast:"): "+60% Corrosive Damage on Melee strikes for 25s.
# Stacks up to 240%."
_STRIKE_ELEMENT = re.compile(
    rf"Gain {_NUM}% (?P<type>[A-Za-z]{{3,12}}) Damage on Melee strikes for "
    r"(?P<dur>\d{1,3})s\.? Stacks up to (?P<cap>\d{1,4})%\.?",
    re.IGNORECASE,
)
# Melee Retaliation: per 200 current Warframe shields (never in a fight, G97).
_PER_SHIELDS = re.compile(
    rf"Gain {_NUM}% Melee Damage for every \d{{1,4}} current Shields, up to (?P<cap>\d{{1,4}})%\.?",
    re.IGNORECASE,
)
_OVERSHIELDS = re.compile(r"Bonus halved for Overshields\.?", re.IGNORECASE)
# Melee Animosity (under "On Melee Hit:"): normal hits charge the next heavy attack.
_NEXT_HEAVY = re.compile(
    rf"Gain {_NUM}% Critical Chance on your next Heavy Attack, up to (?P<cap>\d{{1,4}})%\.?",
    re.IGNORECASE,
)
_CHANCES = {"critical chance": Stat.CRITICAL_CHANCE, "status chance": Stat.STATUS_CHANCE}


def melee_effects(
    line: str, trigger: Trigger, trigger_damage_type: DamageType | None = None
) -> list[Effect] | None:
    """Effects of a melee-only line; None when the line is not one of these."""
    if (arcane := _arcane_effects(line, trigger, trigger_damage_type)) is not None:
        return arcane
    if m := _COUNT.fullmatch(line):
        stat = _COUNTS[m["stat"].lower()]
        return [
            Effect(
                stat=stat,
                value=float(m["value"]),
                operation=Operation.ADD,
                trigger=trigger,
                duration_s=float(m["dur"]) if m["dur"] else None,
                max_stacks=int(m["stacks"]) if m["stacks"] else 1,
            )
        ]
    if m := _HEAVY_X2.fullmatch(line):
        value = _pct(m["value"])
        return [
            Effect(
                stat=Stat.CRITICAL_CHANCE,
                value=value,
                class_values={HEAVY_ATTACK: 2 * value},
                trigger=trigger,
            )
        ]
    if m := _PER_COMBO.fullmatch(line):
        stat = _CHANCES[m["stat"].lower()]
        return [Effect(stat=stat, value=_pct(m["value"]), per_combo=True, trigger=trigger)]
    if m := _SLAM.fullmatch(line):
        return [Effect(stat=Stat.SLAM_DAMAGE, value=_pct(m["value"]), trigger=trigger)]
    if m := _EFFICIENCY.fullmatch(line):
        return [
            Effect(
                stat=Stat.HEAVY_ATTACK_EFFICIENCY,
                value=_pct(m["value"]),
                operation=Operation.ADD,
                trigger=trigger,
            )
        ]
    if m := _PER_STATUS_TYPE.fullmatch(line):
        return [
            Effect(
                stat=Stat.DIRECT_DAMAGE,
                value=_pct(m["value"]),
                per_status_type=True,
                trigger=trigger,
            )
        ]
    return None


def _arcane_effects(
    line: str, trigger: Trigger, trigger_damage_type: DamageType | None
) -> list[Effect] | None:
    if _NO_REFRESH.fullmatch(line) or _OVERSHIELDS.fullmatch(line):
        return []  # riders of the spread and shield effects below
    if m := _EXTRA_HIT.fullmatch(line):
        return [Effect(stat=Stat.EXTRA_HIT, value=_pct(m["value"]), trigger=trigger)]
    if (m := _PER_STATUS_CRIT.fullmatch(line)) and (kind := _type(m["type"])):
        per = round(float(m["value"]) / _pct(m["step"]), 6)  # per 1.0 status chance
        return [
            Effect(
                stat=Stat.CRITICAL_DAMAGE_PER_STATUS,
                value=per,
                operation=Operation.ADD,
                damage_type=kind,
                trigger=trigger,
            )
        ]
    if m := _SPREAD.fullmatch(line):
        return [
            Effect(
                stat=Stat.STATUS_SPREAD,
                value=float(m["radius"]),
                operation=Operation.ADD,
                chance=_pct(m["value"]),
                duration_s=float(m["dur"]),
                trigger=trigger,
                trigger_damage_type=trigger_damage_type,
            )
        ]
    if (m := _STRIKE_ELEMENT.fullmatch(line)) and (kind := _type(m["type"])):
        value = _pct(m["value"])
        return [
            Effect(
                stat=Stat.ELEMENT,
                value=value,
                damage_type=kind,
                trigger=trigger,
                duration_s=float(m["dur"]),
                max_stacks=max(1, round(_pct(m["cap"]) / value)),
            )
        ]
    if m := _PER_SHIELDS.fullmatch(line):
        value = _pct(m["value"])
        return [
            Effect(
                stat=Stat.DAMAGE,
                value=value,
                trigger=Trigger.WARFRAME_SHIELDS,
                max_stacks=max(1, round(_pct(m["cap"]) / value)),
            )
        ]
    if m := _NEXT_HEAVY.fullmatch(line):
        value = _pct(m["value"])
        return [
            Effect(
                stat=Stat.CRITICAL_CHANCE,
                value=value,
                trigger=Trigger.NEXT_HEAVY_ATTACK,
                max_stacks=max(1, round(_pct(m["cap"]) / value)),
            )
        ]
    return None


def _type(name: str) -> DamageType | None:
    return DamageType(name.lower()) if name.lower() in DamageType.__members__.values() else None


def _pct(text: str) -> float:
    return round(float(text) / 100, 6)
