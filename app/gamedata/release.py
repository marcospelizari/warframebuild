"""Read side of a release (PLAN C4): the `current` pointer, its manifest, builds and
stored /builds answers (G101 R6)."""

import ast
import hashlib
import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal

from app.gamedata.builds import WeaponBuilds
from app.gamedata.melee.builds import MeleeWeaponBuilds
from app.gamedata.updates import Updates, read_updates

APP = Path(__file__).resolve().parents[1]  # the `app` package
POINTER = "current"
PRIMERS = "primers.json"  # {"good": [slugs]}: guns shown as good primers (G49)
MELEE = "melee"  # melee builds folder (G96)
ANSWERS = "answers"  # answers/<kind>/<slug>.json.gz: each weapon's finished /builds answer
AnswerKind = Literal["guns", "melee"]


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


def tree_hash(folder: Path, pattern: str) -> str:
    """Hash of every file matching `pattern` under `folder`: relative path + bytes, sorted."""
    digest = hashlib.sha256()
    for path in sorted(folder.rglob(pattern)):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


SEARCH = "optimize/search"  # the search package: its behaviour, apart from the scores (G108)
GUN_SEARCH = "app.optimize.builds"  # entry point of the gun search (build-all, sample)
MELEE_SEARCH = "app.optimize.melee.builds"  # entry point of the melee search (G96)
GUN_ANSWERS = "app.answers.builds_response"  # code that makes a gun's stored answer (R6)
MELEE_ANSWERS = "app.answers.melee_response"


def calculator_version(app_dir: Path, entry: str = GUN_SEARCH) -> str:
    """E10, per weapon class: the source of every `app` module the class's search entry
    point imports, directly or not, and the packages they sit in. A module that search never
    imports (another class's mechanics, the API) cannot change its builds, so it is left
    out (wiki `buildAll/buildAll_04.md` finding 4). `app_dir`: the `app` package folder."""
    digest = hashlib.sha256()
    for path in sorted(_closure(app_dir, entry)):
        digest.update(path.relative_to(app_dir).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def search_version(app_dir: Path) -> str:
    """G108: hash of the search package's sources; a change searches every weapon again,
    any other calculator change goes through the result gate."""
    return tree_hash(app_dir / SEARCH, "*.py")


def _closure(app_dir: Path, entry: str) -> set[Path]:
    seen: set[Path] = set()
    todo = [entry]
    while todo:
        name = todo.pop()
        parts = name.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]  # packages run first
        path = _source(app_dir, parts[1:])
        if path is None or path in seen:
            continue
        seen.add(path)
        for node in ast.walk(ast.parse(path.read_bytes(), str(path))):
            if isinstance(node, ast.Import):
                found = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                found = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            else:
                continue  # relative imports are not used in `app`
            todo += [n for n in found if n == "app" or n.startswith("app.")]
    return seen


def _source(app_dir: Path, parts: list[str]) -> Path | None:
    """The file of module `app.<parts>`; None for a name that is not a module (a class)."""
    base = app_dir.joinpath(*parts)
    for path in (base.with_suffix(".py") if parts else None, base / "__init__.py"):
        if path is not None and path.is_file():
            return path
    return None
