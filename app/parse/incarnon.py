"""Incarnon perk text -> effects and the form it applies to (Q11, R6).

"Increase Base X by N" adds to the weapon's base value (`Operation.BASE`), and so do the
lines without "Base" (saved Incarnon:771-772 and :996-997: Commodore's Fortune and
Elemental Balance raise the base chance; Critical_Hit:235-237: Critical Parallel's +x joins
the base multiplier; Atomos "+24 Damage" on base 29 shows x1.83 in game, G115) except a
"% Damage" bonus; "+N Base Multishot" too. Other lines use the mod parser. Notes that
state a stacking rule keep the perk partial until reviewed.
"""

import re
from typing import Literal

from app.domain.effects import Effect, Operation, Parsed, Per, Stat, Trigger, When
from app.parse.effects import parse
from app.parse.groups import header, sentences

Form = Literal["both", "normal", "incarnon"]

_BASE_STATS = {
    "damage": Stat.DAMAGE,
    "critical chance": Stat.CRITICAL_CHANCE,
    "critical damage multiplier": Stat.CRITICAL_DAMAGE,
    "critical multiplier": Stat.CRITICAL_DAMAGE,
    "status chance": Stat.STATUS_CHANCE,
    "status": Stat.STATUS_CHANCE,
    "magazine capacity": Stat.MAGAZINE_CAPACITY,
    "multishot": Stat.MULTISHOT,
}
_BASE = re.compile(
    r"(?:Increased? (?P<base>Base )?(?P<stat>[A-Za-z ]+?) by "
    r"|(?=\+\d+(?:\.\d+)? Base (?P<plus>Multishot|Magazine Capacity)\b))"
    r"\+?(?P<value>-?\d+(?:\.\d+)?)(?P<unit>%|x)?(?: Base (?:Multishot|Magazine Capacity))?"
    r"(?: per projectile)?(?: for (?P<dur>\d+(?:\.\d+)?)(?: seconds|s))?\.?"
    r"(?: Stacks up to (?P<stacks>\d+)x\.?)?",
    re.I,
)
_INCARNON_ONLY = re.compile(r"\s*for Incarnon Form\.?$", re.I)
_NORMAL_ONLY = re.compile(
    r"(does not (apply to|affect) (the )?Incarnon form|only affects untransformed)", re.I
)
_STACKING_NOTE = re.compile(r"\b(multiplicative|additive|flat value)\b", re.I)
# Melee perk conditions counted as met (PLAN G99 Q6): the warframe's Armor; the weapon in hand.
_MET = re.compile(r"(?P<cond>With Armor over \d{1,4}|With Melee Weapon Equipped)\s?:\s?", re.I)
# Gun perk Warframe-state conditions: effects marked with them (PLAN G118).
_FRAME = re.compile(
    r"With (?P<cond>Overshields|Energy Max (?:over|above) \d{1,4}|Channeled Ability active"
    r"|Sprint Speed \d(?:\.\d{1,2})? or Higher|Armor Over \d{1,4})\s?:\s?",
    re.I,
)


def met_conditions(lines: list[str]) -> list[str]:
    """The conditions of a melee perk's lines that `parse_perk(melee=True)` counts as met."""
    return [m["cond"] for ln in lines if (m := _MET.match(ln))]


def parse_perk(lines: list[str], notes: list[str], melee: bool = False) -> tuple[Parsed, Form]:
    """`melee`: a melee weapon's perk: melee-only lines (Range, ...) are read too, and lines
    under a `met_conditions` header count as unconditional. Gun lines under a Warframe-state
    header ("With Overshields:") give effects marked `when.frame`."""
    effects: list[Effect] = []
    in_form: list[Effect] = []  # from "... for Incarnon Form" lines
    unparsed: list[str] = []
    form: Form = "normal" if any(_NORMAL_ONLY.search(n) for n in notes + lines) else "both"
    plain = False  # a line for both forms was read
    for raw in lines:
        if _NORMAL_ONLY.search(raw):
            continue
        line = _INCARNON_ONLY.sub("", raw)
        found = _effects(line, melee)
        if found is None:
            continue
        got, missed = found
        unparsed += missed
        if line != raw:
            in_form += [_in(e, "incarnon") for e in got]
        else:
            plain = True
            effects += got
    if in_form and not plain and form == "both":
        form = "incarnon"
    unparsed += [n for n in notes if _STACKING_NOTE.search(n)]
    # A stat also given "for Incarnon Form" takes that line's value in the form and the
    # other line's in normal form (Strun Prime Brutal Edge, saved Incarnon_Evolutions:3492-3500).
    stats = {e.stat for e in in_form if e.operation == Operation.BASE}
    effects = [_in(e, "normal") if e.stat in stats else e for e in effects]
    return Parsed(effects=effects + in_form, unparsed=unparsed), form


def _effects(line: str, melee: bool) -> tuple[list[Effect], list[str]] | None:
    """Effects and unparsed text of one perk line; None: nothing to read."""
    frame = None if melee else _FRAME.match(line)
    if frame:
        effects: list[Effect] = []
        unparsed: list[str] = []
        for part in sentences(line[frame.end() :]):
            p = _parse_line(part)
            effects += [_framed(e, frame["cond"]) for e in p.effects]
            unparsed += [f"{frame[0]}{part}"] if p.unparsed else []
        return effects, unparsed
    if melee:  # melee stat patterns are written for DE's text, without a full stop
        if met := _MET.match(line):
            line = line[met.end() :]
        line = line.rstrip(".")
        if not line:
            return None
    found = _base(line)
    if found is None:
        p = parse([line], melee=melee)
        return p.effects, p.unparsed
    return found, [] if found else [line]


def _in(e: Effect, form: Literal["normal", "incarnon"]) -> Effect:
    return e.model_copy(update={"when": e.when.model_copy(update={"form": form})})


def _parse_line(line: str) -> Parsed:
    found = _base(line)
    if found is None:
        return parse([line])
    return Parsed(effects=found, unparsed=[] if found else [line])


def _framed(e: Effect, cond: str) -> Effect:
    return e.model_copy(update={"when": e.when.model_copy(update={"frame": cond})})


def _base(line: str) -> list[Effect] | None:
    """Effects of an "Increase Base X" line; [] = recognised but not modelled; None = other."""
    trigger: Trigger | None = Trigger.ALWAYS
    rest = line
    if (h := header(line)) is not None:
        trigger, rest = h[0], h[3]
    m = _BASE.fullmatch(rest.strip())
    if m is None:
        return None
    stat = _BASE_STATS.get((m["stat"] or m["plus"]).lower())
    if m["stat"] and not m["base"] and stat == Stat.DAMAGE and m["unit"]:
        return None  # "+N% Damage": a damage bonus, the mod parser's
    if stat is None or trigger is None:
        return []
    value = float(m["value"]) / (100 if m["unit"] == "%" else 1)
    return [
        Effect(
            stat=stat,
            value=value,
            operation=Operation.BASE,
            when=When(trigger=trigger, duration_s=float(m["dur"]) if m["dur"] else None),
            per=Per(max_stacks=int(m["stacks"]) if m["stacks"] else 1),
        )
    ]
