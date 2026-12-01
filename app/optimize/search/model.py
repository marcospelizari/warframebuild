"""The search's types and constants (PLAN G81, E3, G108)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from app.gamedata.models import Mod

MAX_EVALUATIONS = 20_000  # per build (E3, G64)
REGULAR_SLOTS = 8
MAX_ORDERS = 3  # distinct pairings of up to four primary elements
JOINT_MOVES = 24  # best-scoring mod moves a joint or pair move is built from


class Named(Protocol):
    @property
    def name(self) -> str: ...


Option = Named | None  # None: nothing chosen in that slot
# Regular mods in slot order, the exilus mod, one option per choice slot.
# Returns (score, tie-break): both higher is better.
Score = Callable[[list[Mod], Mod | None, tuple[Option, ...]], tuple[float, float]]
State = tuple[frozenset[int], tuple[int, ...]]  # pool indices, option index per slot
Start = tuple[list[Mod], tuple[Option, ...]]  # mods (from the pool) and one option per slot


@dataclass(frozen=True)
class Result:
    mods: list[Mod]  # regular slots, slot order
    exilus: Mod | None
    picks: tuple[Option, ...]  # one per choice slot
    score: float
    status: Literal["optimal", "best_found"]
    evaluations: int
    budget_capped: bool = False  # the search ended at the evaluation budget
    kept: bool = False  # a stored build that passed the result gate (G108), not searched
    probes: int = 0  # evaluations the result gate spent on this build


def rounded(score: float) -> float:
    """Scores compare after rounding to 9 significant digits (G16)."""
    return float(f"{score:.9g}")
