"""One progress line per finished weapon of a build-all run."""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from app.pipeline import search_pool
from app.pipeline.search_pool import Stored


@dataclass(frozen=True)
class Report:
    """One progress line per finished weapon; a gated one says what the gate did (G108)."""

    total: int
    started: float
    progress: Callable[[str], None]
    gated: dict[str, Stored]
    tally: dict[str, search_pool.Tally]
    outcomes: Counter[str]
    reseeded: set[str] = field(default_factory=set)  # searched, not gated
    done: list[int] = field(default_factory=lambda: [0])

    def __call__(self, b: Stored) -> Stored:
        self.done[0] += 1
        minutes = (time.monotonic() - self.started) / 60
        line = f"{self.done[0]}/{self.total} {b.slug}"
        if b.slug in self.reseeded:
            t = self.tally.get(b.slug, search_pool.Tally())
            line += f" reseed: {t.searched} searched, {t.evaluations} evaluations"
        elif b.slug in self.gated:
            t = self.tally.get(b.slug, search_pool.Tally())
            outcome = _outcome(self.gated[b.slug], b, t)
            self.outcomes[outcome] += 1
            line += (
                f" gate: {outcome}, {t.kept} kept, {t.searched} searched, "
                f"{t.probes} gate + {t.evaluations} search evaluations"
            )
        self.progress(f"{line} ({minutes:.1f} min)")
        return b


def _outcome(old: Stored, new: Stored, t: search_pool.Tally) -> str:
    if t.searched:
        return "searched again"
    return "unchanged" if new == old else "updated"
