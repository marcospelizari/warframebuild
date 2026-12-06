"""Read side of a release (PLAN C4): the `current` pointer, its manifest, builds and
stored /builds answers (G101 R6)."""

import json
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property
from pathlib import Path

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.updates import Updates, read_updates
from app.gamedata.versions import (
    APP,
    GUN_ANSWERS,
    GUN_SEARCH,
    MELEE_ANSWERS,
    MELEE_SEARCH,
    calculator_version,
)

POINTER = "current"
PRIMERS = "primers.json"  # {"good": [slugs]}: guns shown as good primers (G49)
MELEE = "melee"  # melee builds folder (G96)
ANSWERS = "answers"  # answers/<kind>/<slug>.json.gz: each weapon's finished /builds answer


class AnswerKind(StrEnum):
    """Which answers folder a weapon's finished answer is in."""

    GUNS = "guns"
    MELEE = "melee"


def current(releases: Path) -> Path | None:
    """The folder `current` names; None before the first `wfb build-all`."""
    pointer = releases / POINTER
    if not pointer.exists():
        return None
    return releases / pointer.read_text().strip()


@dataclass(frozen=True)
class Release:
    folder: Path
    id: str
    dataset_hash: str
    melee: bool = False  # melee builds and answers made by the running code (G96)

    @property
    def gamedata(self) -> Path:
        return self.folder / "gamedata"

    @cached_property
    def updates(self) -> Updates:
        """Read once: a release never changes."""
        return read_updates(self.folder)

    @cached_property
    def good_primers(self) -> frozenset[str]:
        """Empty for releases made before primers (G49)."""
        try:
            return frozenset(json.loads((self.folder / PRIMERS).read_bytes())["good"])
        except (OSError, ValueError, KeyError):
            return frozenset()

    def builds(self, slug: str) -> WeaponBuilds:
        """`slug` must be a known gun slug (it names a file)."""
        return WeaponBuilds.model_validate_json(
            (self.folder / "builds" / f"{slug}.json").read_bytes()
        )

    def melee_builds(self, slug: str) -> MeleeWeaponBuilds:
        """`slug` must be a known melee slug; only when `melee` (else they are stale)."""
        if not self.melee:
            raise StaleRelease(f"release {self.id}: melee builds from other calculator code")
        return MeleeWeaponBuilds.model_validate_json(
            (self.folder / MELEE / f"{slug}.json").read_bytes()
        )

    def answer(self, kind: AnswerKind, slug: str) -> bytes:
        """The stored /builds answer, gzip-compressed; `slug` must be a known slug of `kind`."""
        return answer_path(self.folder, kind, slug).read_bytes()


def answer_path(folder: Path, kind: AnswerKind, slug: str) -> Path:
    return folder / ANSWERS / kind / f"{slug}.json.gz"


class StaleRelease(ValueError):
    """The release was built by other calculator code than the one running."""


def open_current(
    releases: Path,
    calculator: str | None = None,
    melee: str | None = None,
    answers: str | None = None,
    melee_answers: str | None = None,
) -> Release | None:
    """`calculator`, `answers`: the running gun search's and gun answer code's versions
    (default: this checkout's); a release built by other code fails, so stale builds are
    never served as current (E10). `melee`, `melee_answers`: the same for melee; a mismatch
    only marks the melee builds stale (G96)."""
    folder = current(releases)
    if folder is None:
        return None
    manifest = json.loads((folder / "manifest.json").read_bytes())

    def running(given: str | None, entry: str) -> str:
        return calculator_version(APP, entry) if given is None else given

    for field, version in (
        ("calculator_version", running(calculator, GUN_SEARCH)),
        ("answers_version", running(answers, GUN_ANSWERS)),
    ):
        if manifest.get(field) != version:
            raise StaleRelease(f"{field} {manifest.get(field)}, running {version}")
    fresh = manifest.get("melee_calculator_version") == running(
        melee, MELEE_SEARCH
    ) and manifest.get("melee_answers_version") == running(melee_answers, MELEE_ANSWERS)
    return Release(folder, manifest["id"], manifest["dataset_hash"], fresh)
