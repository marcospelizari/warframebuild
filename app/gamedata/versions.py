"""Code versions a release is keyed on (E10, G108): hashes of the `app` source each
weapon class's search and stored answers run on. A release built by other code is stale."""

import ast
import hashlib
from pathlib import Path

APP = Path(__file__).resolve().parents[1]  # the `app` package
SEARCH = "optimize/search"  # the search package: its behaviour, apart from the scores (G108)
GUN_SEARCH = "app.optimize.builds"  # entry point of the gun search (build-all, sample)
MELEE_SEARCH = "app.optimize.melee.builds"  # entry point of the melee search (G96)
GUN_ANSWERS = "app.answers.builds_response"  # code that makes a gun's stored answer (R6)
MELEE_ANSWERS = "app.answers.melee_response"
ENTRIES = (GUN_SEARCH, MELEE_SEARCH, GUN_ANSWERS, MELEE_ANSWERS)  # each must name a module


def tree_hash(folder: Path, pattern: str) -> str:
    """Hash of every file matching `pattern` under `folder`: relative path + bytes, sorted."""
    digest = hashlib.sha256()
    for path in sorted(folder.rglob(pattern)):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def calculator_version(app_dir: Path, entry: str = GUN_SEARCH) -> str:
    """E10, per weapon class: the source of every `app` module the class's search entry
    point imports, directly or not, and the packages they sit in. A module that search never
    imports (another class's mechanics, the API) cannot change its builds, so it is left
    out (wiki `buildAll/buildAll_04.md` finding 4). `app_dir`: the `app` package folder.
    `entry` must name a module: a name `_closure` skips would hash only package `__init__`
    files, and the version would stop following the code."""
    if _source(app_dir, entry.split(".")[1:]) is None:
        raise ValueError(f"version entry {entry!r} is not a module under {app_dir}")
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
