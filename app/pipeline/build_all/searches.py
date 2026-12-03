"""The searches of a build-all run and the release they go into (or a shard's kept builds)."""

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from app.gamedata.store import GameData
from app.pipeline import release_writer, search_pool
from app.pipeline.answer_files import Answer
from app.pipeline.build_all.progress import Report
from app.pipeline.search_pool import Stored

if TYPE_CHECKING:
    from app.pipeline.build_all import Paths  # the package imports this module


def publish(
    paths: "Paths",
    data: GameData,
    key: release_writer.Key,
    keys: tuple[dict[str, str], dict[str, str]],  # guns, melee
    todo: list[str],
    kept: Iterator[Stored],
    workers: int,
    budget: int,
    report: Report,
    answer: Answer,
    seeds: dict[str, list[Stored]],
    improve: tuple[set[str], int],
    reseed: set[str],
    check: Callable[[Path], None],
    keep: Callable[[Iterator[Stored]], Path] | None,
) -> Path:
    """`keep`: consumes the searched weapons instead of publishing (a shard)."""
    guns, melee = keys

    def publish(searched: Iterator[Stored]) -> Path:
        builds = itertools.chain(kept, map(report, searched))
        return release_writer.publish(
            paths.releases,
            key,
            paths.gamedata,
            paths.reference,
            builds,
            set(guns),
            inputs=guns,
            melee=set(melee),
            melee_keys=melee,
            answer=answer,
            workers=workers,
            check=check,
        )

    return search_pool.search(
        data,
        paths.gamedata,
        todo,
        workers,
        budget,
        publish if keep is None else (lambda searched: keep(map(report, searched))),
        rivens=key.rivens,
        gated=report.gated,
        tally=report.tally,
        seeds=seeds,
        improve=improve,
        reseed=reseed,
    )
