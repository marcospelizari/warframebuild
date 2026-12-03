"""A timeline's damage per moment, armored or not, and its events with the target's debuffs."""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.domain.damage.damage_type import DamageType
from app.domain.enemies.combat import INDEX, TYPES, Event
from app.optimize.fight.timeline.landed import TIME_EPS


@dataclass(frozen=True)
class Debuffs:
    armor_kept: float  # share of armor left after strips
    viral: float  # health damage factor
    magnetic: float  # shield damage factor


@dataclass
class Table:
    armored: dict[int, list[float]] = field(default_factory=dict)
    unarmored: dict[int, list[float]] = field(default_factory=dict)
    exact: dict[int, float] = field(default_factory=dict)  # merge key -> first event time

    def add(self, t: float, dt: DamageType, v: float, unarmored: bool) -> None:
        table = self.unarmored if unarmored else self.armored
        key = round(t / TIME_EPS)  # events this close are one (float drift in sums)
        self.exact.setdefault(key, t)
        row = table.setdefault(key, [0.0] * len(TYPES))
        row[INDEX[dt]] += v

    def merge(self, other: "Table") -> None:
        """`other`'s damage joined to this table's."""
        for mine, theirs in ((self.armored, other.armored), (self.unarmored, other.unarmored)):
            for key, row in theirs.items():
                self.exact.setdefault(key, other.exact[key])
                into = mine.setdefault(key, [0.0] * len(TYPES))
                for i, v in enumerate(row):
                    into[i] += v

    def events(self, debuffs_at: Callable[[float], Debuffs]) -> list[Event]:
        """One event per moment, in time order, with the debuffs at its time."""
        zero = [0.0] * len(TYPES)
        out = []
        for key in sorted(self.armored.keys() | self.unarmored.keys()):
            t = self.exact[key]
            state = debuffs_at(t)
            out.append(
                Event(
                    time=t,
                    armored=self.armored.get(key, zero),
                    unarmored=self.unarmored.get(key, zero),
                    armor_kept=state.armor_kept,
                    viral=state.viral,
                    magnetic=state.magnetic,
                )
            )
        return out
