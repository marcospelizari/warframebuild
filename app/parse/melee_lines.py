"""Melee stat lines (PLAN G96): counts (Range, Initial Combo), heavy-attack doubling, values
per combo multiplier (Blood Rush, Weeping Wounds), Slam damage, Heavy Attack Efficiency and
Condition Overload. Anchored patterns, one short line each (S5)."""

import re

from app.domain.effects import HEAVY_ATTACK, Effect, Operation, Stat, Trigger

_NUM = r"(?P<value>[+-]?\d{1,4}(?:\.\d{1,3})?)"
_COUNTS = {"range": Stat.RANGE, "initial combo": Stat.INITIAL_COMBO}
_COUNT = re.compile(rf"{_NUM} (?P<stat>Range|Initial Combo)", re.IGNORECASE)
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
_CHANCES = {"critical chance": Stat.CRITICAL_CHANCE, "status chance": Stat.STATUS_CHANCE}


def melee_effects(line: str, trigger: Trigger) -> list[Effect] | None:
    """Effects of a melee-only line; None when the line is not one of these."""
    if m := _COUNT.fullmatch(line):
        stat = _COUNTS[m["stat"].lower()]
        return [
            Effect(stat=stat, value=float(m["value"]), operation=Operation.ADD, trigger=trigger)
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


def _pct(text: str) -> float:
    return round(float(text) / 100, 6)
