"""When conditional effects count and at how many stacks (PLAN R2, G78).

A fight starts mid-mission, in steady state: kill stacks at max, hit-triggered buffs at the
stacks the build's own trigger rate holds. "When the buff times out, one stack is lost and
the buff duration resets" (saved Primary_Merciless:36, Galvanized_Aptitude:45): triggers
arriving faster than the duration never lose a stack, slower ones hold a share of one.
Stacks "removed all at once" when they time out give the same expected value (saved
Arcane_Enhancement:1392, 1452, 1731; Cascadia_Flare:55; Split_Flights:61-62). Incarnon
perks: the rule is assumed. Stacks a reload resets (Blazing Barrel, its icon
GainMultishotOnFireResetOnReload) build up again over each magazine.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from app.domain.mods.effects import Effect, Operation, Trigger, When

# Triggers a fight never produces: no melee (checklist, step 4); no Warframe shields, no
# build mixing normal hits and heavy attacks (G97).
NEVER = frozenset(
    {
        Trigger.ON_MELEE_KILL,
        Trigger.WARFRAME_SHIELDS,
        Trigger.NEXT_HEAVY_ATTACK,
    }
)
# The player casts abilities: their buffs are held at max stacks, like kill stacks (G106).
CAST = frozenset({Trigger.ON_ABILITY_CAST})
HEAD_HIT = frozenset({Trigger.ON_HEADSHOT, Trigger.ON_WEAK_POINT_HIT})
_COLD_EPS = 1e-9  # expected Cold stacks a hair below the threshold still count as reached


@dataclass(frozen=True)
class FightState:
    """What the fight gives an effect's `when`.

    `full`: triggers held at max stacks (kills, head hits); `rated`: triggers whose stacks
    follow the build's trigger rates; `cold_stacks`: Cold stacks on the target, None before
    the timeline (target conditions are then left to it)."""

    aiming: bool = False
    full: frozenset[Trigger] = frozenset()
    rated: frozenset[Trigger] = frozenset()
    cold_stacks: float | None = None


def applies(e: Effect | When, s: FightState) -> bool:
    """The effect (or its `when` part) is on in this fight state."""
    w = e.when if isinstance(e, Effect) else e
    if w.while_aiming and not s.aiming:
        return False
    need = w.target_cold_stacks
    if need is not None and s.cold_stacks is not None and s.cold_stacks < need - _COLD_EPS:
        return False
    return w.trigger == Trigger.ALWAYS or w.trigger in s.full or w.trigger in s.rated


def single_target_kept(e: Effect) -> bool:
    """The effect stays in a Single-target fight: nothing dies there, so kill stacks flagged
    `when.single_target` false are dropped (G100)."""
    return e.when.single_target


def frame_kept(e: Effect) -> bool:
    """The effect needs no Warframe state: counted outside the frame build (G118)."""
    return e.when.frame is None


def steady_stacks(
    triggers_per_s: float, duration_s: float | None, max_stacks: int, chance: float = 1.0
) -> float:
    """Expected stacks held: max when grants arrive at least once per duration (or the buff
    has none), else the share of time one stack is up."""
    grants = triggers_per_s * chance
    if grants <= 0:
        return 0.0
    if duration_s is None:
        return float(max_stacks)
    held = grants * duration_s
    return float(max_stacks) if held >= 1 else held


class KillTimes(NamedTuple):
    """Kills from the fight's start at 0 stacks: (time, kills) in time order; stacks are
    read over `window_s` from `start_s`. `head`: the shot targets' kills alone, those a
    head-kill trigger can count (area kills never: saved Laetum:23)."""

    kills: tuple[tuple[float, float], ...]
    window_s: float
    start_s: float = 0.0
    head: tuple[tuple[float, float], ...] = ()

    def stacks(
        self, duration_s: float | None, max_stacks: int, chance: float = 1.0, head: bool = False
    ) -> float:
        kills = self.head if head else self.kills
        return ramp_stacks(kills, duration_s, max_stacks, self.window_s, chance, self.start_s)


NO_KILLS = KillTimes((), 1.0)


def ramp_stacks(
    kills: Sequence[tuple[float, float]],
    duration_s: float | None,
    max_stacks: int,
    window_s: float,
    chance: float = 1.0,
    start_s: float = 0.0,
) -> float:
    """Mean stacks over `window_s` from `start_s`, from 0 stacks at time 0, `kills` = (time,
    kills) in time order: each kill adds a stack and resets the timer; each timeout removes
    one and resets it (Primary_Merciless:36). No duration: stacks are never lost."""
    if window_s <= 0:
        return 0.0
    end = start_s + window_s
    stacks, expires, last, area = 0.0, math.inf, 0.0, 0.0

    def held(a: float, b: float) -> float:
        return stacks * max(0.0, min(b, end) - max(a, start_s))

    for t, n in [*kills, (end, 0.0)]:
        t = min(t, end)
        while duration_s is not None and stacks > 0 and expires <= t:
            area += held(last, expires)
            stacks, last = max(0.0, stacks - 1), expires
            expires += duration_s
        area += held(last, t)
        last = t
        if n > 0 and t < end:
            stacks = min(float(max_stacks), stacks + n * chance)
            expires = t + duration_s if duration_s is not None else math.inf
    return area / window_s


def magazine_stacks(per_shot: float, shots: int, max_stacks: int) -> float:
    """Mean stacks over a magazine's shots when every reload resets them: shot k fires with
    the k stacks the shots before it granted (`per_shot` each), capped at `max_stacks`."""
    return math.fsum(min(k * per_shot, max_stacks) for k in range(shots)) / shots


def reload_uptime(duration_s: float | None, cycle_s: float | None) -> float:
    """Share of time a buff granted by each reload is up; `cycle_s` = reload to reload."""
    if cycle_s is None or cycle_s <= 0:
        return 0.0
    return 1.0 if duration_s is None else min(1.0, duration_s / cycle_s)


def first_shot_share(shots_per_magazine: float | None) -> float:
    """Share of shots that are the first of their magazine."""
    if shots_per_magazine is None or shots_per_magazine <= 0:
        return 0.0
    return min(1.0, 1 / shots_per_magazine)


def value_at(value: float, operation: Operation, stacks: float) -> float:
    """One stack's value at `stacks` expected stacks; a separate factor moves from x1."""
    if operation == Operation.MULTIPLY:
        return 1 + (value - 1) * stacks
    return value * stacks
