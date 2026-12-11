"""The searches of a build-all run and the release they go into (or a shard's kept builds)."""

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from app.gamedata.store import GameData
from app.pipeline import costs, release_writer, search_pool
from app.pipeline.answer_files import Answer
from app.pipeline.build_all.progress import Report
from app.pipeline.gun_inputs import Parts
from app.pipeline.search_pool import Stored

if TYPE_CHECKING:
    from app.pipeline.build_all import Paths  # the package imports this module


def publish(
    paths: "Paths",
    data: GameData,
    key: release_writer.Key,
    keys: tuple[dict[str, str], dict[str, str]],  # guns, melee
    parts: Parts,
    todo: list[str],
    kept: Iterator[Stored],
    workers: int,
    budget: int,
    report: Report,
    recorder: costs.Recorder,
    answer: Answer,
    seeds: dict[str, Stored],
    improve: tuple[set[str], int],
    reseed: set[str],
    targeted: dict[str, frozenset[str]],
    check: Callable[[Path], None],
    keep: Callable[[Iterator[Stored]], Path] | None,
) -> Path:
    """`keep`: consumes the searched weapons instead of publishing (a shard). `recorder`
    gets each finished weapon after `report`; its seconds go into the release."""
    guns, melee = keys

    def finished(searched: Iterator[Stored]) -> Iterator[Stored]:
        return map(recorder, map(report, searched))

    def publish(searched: Iterator[Stored]) -> Path:
        builds = itertools.chain(kept, finished(searched))
        return release_writer.publish(
            paths.releases,
            key,
            paths.gamedata,
            paths.reference,
            builds,
            set(guns),
            inputs=guns,
            parts=parts,
            melee=set(melee),
            melee_keys=melee,
            answer=answer,
            workers=workers,
            check=check,
            costs=recorder.seconds,
        )

    return search_pool.search(
        data,
        paths.gamedata,
        todo,
        workers,
        budget,
        publish if keep is None else (lambda searched: keep(finished(searched))),
        busy=recorder.busy,
        rivens=key.rivens,
        gated=report.gated,
        tally=report.tally,
        seeds=seeds,
        improve=improve,
        reseed=reseed,
        targeted=targeted,
    )
