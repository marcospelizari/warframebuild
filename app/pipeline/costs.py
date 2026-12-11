"""Each weapon's search seconds: the weights of the build-all shard split (PLAN G167).

A run records the seconds each finished weapon's tasks took (summed over workers,
`search_pool` `busy`); a weapon that only went through the result gate keeps its earlier
seconds, so a weight bounds a full search. A shard writes them beside its builds
(`FOLDER`), which `resume` carries; a published release's go to `COSTS` beside the
releases. Without that file the split weighs by the stored builds' evaluations.
"""

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from app.pipeline.release_writer import COSTS
from app.pipeline.search_pool import Stored, Tally
from app.pipeline.stored import evaluations

FOLDER = "costs"  # in a run's `.<id>.tmp` / `.resume`: one file per weapon, its seconds


def read(releases: Path) -> dict[str, float]:
    if not (releases / COSTS).is_file():
        return {}
    return {s: float(v) for s, v in json.loads((releases / COSTS).read_bytes()).items()}


def read_folder(folder: Path) -> dict[str, float]:
    """The seconds a run kept in `folder` (`FOLDER`); a file cut off mid-write is skipped."""
    out: dict[str, float] = {}
    for f in sorted((folder / FOLDER).glob("*")) if (folder / FOLDER).is_dir() else []:
        try:
            out[f.name] = float(f.read_text())
        except ValueError:
            continue
    return out


def keep(folder: Path, slug: str, seconds: float) -> None:
    (folder / FOLDER).mkdir(parents=True, exist_ok=True)
    (folder / FOLDER / slug).write_text(repr(seconds))


def weights(releases: Path, stored: Mapping[str, Stored]) -> dict[str, float]:
    """The last release's seconds; without them, the evaluations of `stored` builds."""
    return read(releases) or {s: float(evaluations(b)) for s, b in stored.items()}


def split(todo: list[str], weights: Mapping[str, float], shard: tuple[int, int]) -> list[str]:
    """Shard i of n's weapons of `todo`, heaviest first: each weapon, heaviest first (ties
    in `todo` order), goes to the shard with the least weight so far (ties: the lowest i).
    A weapon without a weight weighs the mean. The same on every shard of a run."""
    i, n = shard
    known = [weights[s] for s in todo if s in weights]
    mean = sum(known) / len(known) if known else 1.0
    weight = {s: weights.get(s, mean) for s in todo}
    loads = [0.0] * n
    mine: list[str] = []
    for s in sorted(todo, key=lambda s: -weight[s]):
        j = min(range(n), key=lambda k: (loads[k], k))
        loads[j] += weight[s]
        if j == i:
            mine.append(s)
    return mine


@dataclass(frozen=True)
class Recorder:
    """Puts each finished weapon's seconds into `seconds` (held: the earlier ones)."""

    seconds: dict[str, float]
    busy: dict[str, float]  # this run's, filled by `search_pool.search`
    tally: dict[str, Tally]
    gated: Collection[str]

    def __call__(self, b: Stored) -> Stored:
        gate_only = b.slug in self.gated and not self.tally.get(b.slug, Tally()).searched
        if not (gate_only and b.slug in self.seconds):
            self.seconds[b.slug] = self.busy.get(b.slug, 0.0)
        return b
