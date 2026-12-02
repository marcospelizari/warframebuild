"""Code structure rules (ARCHITECTURE.md, "Code structure"), checked in CI so they hold
while a task grows: every module belongs to one layer and imports only the layers listed
for it; modules stay small and are named after their job; app/data/ is gone for good."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# Layer -> layers it may import (itself always allowed).
ALLOWED: dict[str, frozenset[str]] = {
    "domain": frozenset(),
    "parse": frozenset({"domain"}),
    "gamedata": frozenset({"domain"}),
    "optimize": frozenset({"domain", "gamedata"}),
    "answers": frozenset({"domain", "gamedata", "optimize"}),
    "pipeline": frozenset({"domain", "parse", "gamedata", "optimize", "answers"}),
    "api": frozenset({"domain", "gamedata", "optimize", "answers"}),
    "cli": frozenset({"domain", "parse", "gamedata", "optimize", "answers", "pipeline", "api"}),
}

# Module prefix -> layer; the longest matching prefix wins.
LAYER_OF: dict[str, str] = {
    "app.domain": "domain",
    "app.parse": "parse",
    "app.gamedata": "gamedata",
    "app.optimize": "optimize",
    "app.answers": "answers",
    "app.pipeline": "pipeline",
    "app.api": "api",
    "app.cli": "cli",
}

# Layers that stay pure: no file, network or process access.
PURE = frozenset({"domain", "parse"})
IO_MODULES = frozenset(
    {"os", "pathlib", "shutil", "tempfile", "io", "urllib", "http", "socket", "subprocess"}
)


def layer_of(module: str) -> str | None:
    matches = [p for p in LAYER_OF if module == p or module.startswith(p + ".")]
    return LAYER_OF[max(matches, key=len)] if matches else None


def _module_name(path: Path, root: Path) -> str:
    parts = path.relative_to(root.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(tree: ast.Module, module: str) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: resolve against this package
                base = module.split(".")[: -node.level]
                target = ".".join([*base, node.module] if node.module else base)
            else:
                target = node.module or ""
            out.append((node.lineno, target))
    return out


def violations(root: Path = APP) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        module = _module_name(path, root)
        if module == "app":
            continue  # the root package itself holds no code
        layer = layer_of(module)
        where = path.relative_to(root.parent)
        if layer is None:
            found.append(f"{where}: belongs to no layer (add it to LAYER_OF)")
            continue
        for line, target in _imports(ast.parse(path.read_text(encoding="utf-8")), module):
            top = target.split(".")[0]
            if layer in PURE and top in IO_MODULES:
                found.append(f"{where}:{line}: {layer} must stay pure, imports {target}")
            if top != "app" or target == "app":
                continue
            other = layer_of(target)
            if other is None:
                found.append(f"{where}:{line}: imports {target}, which belongs to no layer")
            elif other != layer and other not in ALLOWED[layer]:
                found.append(f"{where}:{line}: {layer} may not import {other} ({target})")
    return found


def test_app_follows_layer_rule() -> None:
    assert violations() == []


def test_rule_catches_wrong_imports(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "domain").mkdir(parents=True)
    (app / "domain" / "damage.py").write_text("from app.gamedata.models import Mod\nimport os\n")
    (app / "api").mkdir()
    (app / "api" / "routes.py").write_text("from app.pipeline import refresh\n")
    (app / "stray").mkdir()
    (app / "stray" / "x.py").write_text("")
    assert violations(app) == [
        "app/api/routes.py:1: api may not import pipeline (app.pipeline)",
        "app/domain/damage.py:1: domain may not import gamedata (app.gamedata.models)",
        "app/domain/damage.py:2: domain must stay pure, imports os",
        "app/stray/x.py: belongs to no layer (add it to LAYER_OF)",
    ]


MAX_LINES = 300  # past this, a module is split by concept into a subpackage (rule 4)
BANNED_NAMES = frozenset({"common", "utils", "util", "helpers", "misc"})


def structure_violations(root: Path = APP) -> list[str]:
    found = []
    if (root / "data").exists():
        found.append("app/data/: removed in step 3d; use app/gamedata/ or app/pipeline/")
    for path in sorted(root.rglob("*.py")):
        where = path.relative_to(root.parent)
        if path.stem in BANNED_NAMES or path.parent.name in BANNED_NAMES:
            found.append(f"{where}: name says nothing about its job (no common/utils/helpers)")
        lines = len(path.read_text(encoding="utf-8").splitlines())
        if lines > MAX_LINES:
            found.append(f"{where}: {lines} lines > {MAX_LINES}, split into a subpackage")
    return found


def test_app_follows_structure_rules() -> None:
    assert structure_violations() == []


def test_structure_rules_catch_violations(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "parse").mkdir()
    (app / "parse" / "common.py").write_text("")
    (app / "domain").mkdir()
    (app / "domain" / "damage.py").write_text("x = 1\n" * (MAX_LINES + 1))
    assert structure_violations(app) == [
        "app/data/: removed in step 3d; use app/gamedata/ or app/pipeline/",
        f"app/domain/damage.py: {MAX_LINES + 1} lines > {MAX_LINES}, split into a subpackage",
        "app/parse/common.py: name says nothing about its job (no common/utils/helpers)",
    ]


# Rule 4 groups: a module `X` plus modules `X_*`, GROUP_MIN or more in one package, become
# subpackage `X/`. Known groups: (package, prefix) -> the step that moves them; an entry that
# no longer matches a group fails too.
GROUP_MIN = 3
KNOWN_GROUPS: dict[tuple[str, str], str] = {
    ("app/optimize", "melee"): "architecture_01 step 6 (optimize/melee/)",
    ("app/gamedata", "melee"): "architecture_01 step 6 (gamedata/melee/)",
    ("app/api", "melee"): "architecture_01 steps 3-4 (api/melee/, answers/)",
    ("app/pipeline/sources", "wiki"): "architecture_01 (sources/wiki/)",
    ("app/pipeline/build", "melee"): "architecture_01 (build/melee/)",
}


def prefix_groups(root: Path = APP) -> dict[tuple[str, str], int]:
    """(package, prefix) -> modules in the group, for groups of GROUP_MIN or more."""
    out: dict[tuple[str, str], int] = {}
    for package in sorted({p.parent for p in root.rglob("*.py")}):
        stems = [p.stem for p in package.glob("*.py") if p.stem != "__init__"]
        where = package.relative_to(root.parent).as_posix()
        for x in sorted({s.split("_")[0] for s in stems} - {""}):  # "" : private modules
            n = sum(1 for s in stems if s == x or s.startswith(x + "_"))
            if n >= GROUP_MIN:
                out[(where, x)] = n
    return out


def group_violations(
    root: Path = APP, known: dict[tuple[str, str], str] = KNOWN_GROUPS
) -> list[str]:
    groups = prefix_groups(root)
    found = [
        f"{pkg}: {n} modules {x} / {x}_*, make subpackage {pkg}/{x}/ (rule 4)"
        for (pkg, x), n in groups.items()
        if (pkg, x) not in known
    ]
    found += [
        f"{pkg}: known group {x} no longer matches, remove it from KNOWN_GROUPS"
        for pkg, x in known
        if (pkg, x) not in groups
    ]
    return found


def test_app_follows_group_rule() -> None:
    assert group_violations() == []


def test_group_rule_counts_the_bare_module_and_stale_entries(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "gamedata").mkdir(parents=True)
    for stem in ("melee", "melee_builds", "melee_rules", "models"):
        (app / "gamedata" / f"{stem}.py").write_text("")
    known = {("app/api", "melee"): "step"}
    assert group_violations(app, known) == [
        "app/gamedata: 3 modules melee / melee_*, make subpackage app/gamedata/melee/ (rule 4)",
        "app/api: known group melee no longer matches, remove it from KNOWN_GROUPS",
    ]


# Inside `optimize`, subpackages import in one direction: a rank imports only its own rank or
# lower; `search` and `layout` (the frozen search and what it imports) are open to all.
OPTIMIZE_RANK = {"fight": 0, "scoring": 1, "advice": 2, "melee": 4}
TOP_RANK = 3  # modules directly under app/optimize (the entry points)
OPEN = frozenset({"search", "layout"})


def _rank(module: str, root: Path) -> int | None:
    """Rank of an `app.optimize` module; None: open to all, or outside `optimize`."""
    parts = module.split(".")
    if parts[:2] != ["app", "optimize"] or len(parts) < 3 or parts[2] in OPEN:
        return None
    if not (root / "optimize" / parts[2]).is_dir():
        return TOP_RANK  # a module directly under optimize/ (e.g. scoring.py before step 6)
    return OPTIMIZE_RANK.get(parts[2], TOP_RANK)


def direction_violations(root: Path = APP) -> list[str]:
    found = []
    for path in sorted((root / "optimize").rglob("*.py")):
        module = _module_name(path, root)
        own = _rank(module, root)
        if own is None:
            continue
        for line, target in _imports(ast.parse(path.read_text(encoding="utf-8")), module):
            other = _rank(target, root)
            if other is not None and other > own:
                where = path.relative_to(root.parent)
                found.append(f"{where}:{line}: imports {target}, upward in optimize")
    return found


def test_optimize_imports_in_one_direction() -> None:
    assert direction_violations() == []


def test_direction_rule_catches_an_upward_import(tmp_path: Path) -> None:
    app = tmp_path / "app"
    for pkg in ("fight", "scoring", "search", "melee"):
        (app / "optimize" / pkg).mkdir(parents=True)
    (app / "optimize" / "fight" / "shot.py").write_text(
        "from app.optimize.scoring.gate import g\nfrom app.optimize.search.model import r\n"
    )
    (app / "optimize" / "scoring" / "gate.py").write_text("from app.optimize.fight.shot import s\n")
    (app / "optimize" / "builds.py").write_text("from app.optimize.melee.x import m\n")
    assert direction_violations(app) == [
        "app/optimize/builds.py:1: imports app.optimize.melee.x, upward in optimize",
        "app/optimize/fight/shot.py:1: imports app.optimize.scoring.gate, upward in optimize",
    ]
