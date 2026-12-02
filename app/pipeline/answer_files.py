"""Each weapon's finished /builds answer in the release (PLAN G101 R6): made after the
builds are written, by the `app.answers` code the caller passes in (`Answer`),
gzip-compressed under `answers/<kind>/<slug>.json.gz`; validated with the release."""

import gzip
import json
from collections.abc import Callable, Iterable
from pathlib import Path

from app.gamedata.release import ANSWERS, AnswerKind, Release, answer_path
from app.gamedata.store import GameData, load
from app.pipeline.workers import spawned, stop

Answer = Callable[[GameData, Release, AnswerKind, str], bytes]  # the answer's JSON
Weapon = tuple[AnswerKind, str]

_worker: tuple[GameData, Release, Answer] | None = None


class AnswerError(RuntimeError):
    pass


def write(
    release: Release, data: GameData, weapons: list[Weapon], answer: Answer, workers: int
) -> None:
    """`release` is the temp folder being written; its builds and primers are in place."""
    for kind in ("guns", "melee"):
        (release.folder / ANSWERS / kind).mkdir(parents=True)
    if workers <= 1 or len(weapons) <= 1:
        made: Iterable[bytes] = (answer(data, release, k, s) for k, s in weapons)
        _save(release.folder, weapons, made)
        return
    with spawned(min(workers, len(weapons)), _load, (release, answer)) as pool:
        try:
            _save(release.folder, weapons, pool.map(_made, weapons))
        except BaseException:
            stop(pool)
            raise


def _save(folder: Path, weapons: list[Weapon], made: Iterable[bytes]) -> None:
    for (kind, slug), body in zip(weapons, made, strict=True):
        answer_path(folder, kind, slug).write_bytes(gzip.compress(body, mtime=0))


def _load(release: Release, answer: Answer) -> None:
    global _worker
    _worker = (load(release.gamedata), release, answer)


def _made(weapon: Weapon) -> bytes:
    assert _worker is not None, "worker started without its release"
    data, release, answer = _worker
    return answer(data, release, *weapon)


def validate(folder: Path, release_id: str, weapons: list[Weapon]) -> None:
    """Exactly one answer per weapon, each of this release and weapon."""
    expected = {answer_path(folder, k, s) for k, s in weapons}
    found = set((folder / ANSWERS).glob("*/*"))
    if found != expected:
        missing = sorted(p.relative_to(folder).as_posix() for p in expected - found)
        extra = sorted(p.relative_to(folder).as_posix() for p in found - expected)
        raise AnswerError(f"answers do not match the weapons: missing {missing}, extra {extra}")
    for kind, slug in weapons:
        body = json.loads(gzip.decompress(answer_path(folder, kind, slug).read_bytes()))
        if body.get("release") != release_id or body.get("weapon", {}).get("slug") != slug:
            raise AnswerError(f"answers/{kind}/{slug}: not this release's answer for {slug}")
