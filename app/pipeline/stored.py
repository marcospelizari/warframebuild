"""Builds of a stored release that build-all reads: gated, copied, seeds, the capped
builds `--improve` searches on and the guns `--reseed` searches again (PLAN G108, G119,
G120)."""

from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.gamedata.builds import Build, WeaponBuilds
from app.gamedata.melee.builds import MeleeBuild, MeleeWeaponBuilds
from app.gamedata.release import MELEE
from app.pipeline import triage
from app.pipeline.errors import RefreshError
from app.pipeline.search_pool import Stored


def builds(previous: Path | None, guns: set[str], melee: set[str]) -> dict[str, Stored]:
    if previous is None:
        return {}
    out: dict[str, Stored] = {s: read(previous, s) for s in guns}
    return out | {s: read_melee(previous, s) for s in melee}


def to_improve(previous: Path, guns: triage.Triage, melee: triage.Triage) -> None:
    """Copied or gated weapons with a build that ended at the budget move to `improved`."""
    for t, reader in ((guns, read), (melee, read_melee)):
        moved = {s for s in t.copied | t.gated if capped(reader(previous, s))}
        t.copied.difference_update(moved)
        t.gated.difference_update(moved)
        t.improved.update(moved)


def to_reseed(previous: Path, guns: triage.Triage) -> None:
    """Guns with builds in `previous` move to `reseeded`: every build searched again with no
    gate, seeded with all the gun's stored builds, so a build the gate keeps can still leave
    its local optimum (wiki buildAll_09). New guns stay searched."""
    stored = {s for s in guns.searched if (previous / "builds" / f"{s}.json").is_file()}
    guns.reseeded.update(guns.copied | guns.gated | stored)
    guns.copied.clear()
    guns.gated.clear()
    for s in stored:
        del guns.searched[s]


def seeds(previous: Path | None, guns: triage.Triage, melee: triage.Triage) -> dict[str, Stored]:
    """Each searched weapon's builds in `previous`, where it has them (G119)."""
    out: dict[str, Stored] = {}
    if previous is None:
        return out
    for slugs, folder, reader in ((guns, "builds", read), (melee, MELEE, read_melee)):
        for s in slugs.searched:
            if (previous / folder / f"{s}.json").is_file():
                out[s] = reader(previous, s)
    return out


def kept(previous: Path | None, guns: set[str], slugs: list[str]) -> Iterator[Stored]:
    """The copied weapons' builds, read as they are needed."""
    for s in slugs:
        assert previous is not None
        yield read(previous, s) if s in guns else read_melee(previous, s)


def capped(stored: Stored) -> int:
    return sum(b.budget_capped for b in _each(stored))


def evaluations(stored: Stored) -> int:
    """The evaluations of every build of `stored`'s searches."""
    return sum(b.evaluations for b in _each(stored))


def _each(stored: Stored) -> Iterator[Build | MeleeBuild]:
    if isinstance(stored, MeleeWeaponBuilds):
        yield from stored.builds
        return
    for v in stored.variants:
        extra = (v.primer, v.single_target, v.frame)
        yield from (b for b in (v.max, v.recommended, *v.factions.values(), *extra) if b)


def every(folder: Path, slugs: set[str] | None = None) -> dict[str, Stored]:
    """A release's builds by slug, guns and melee; `slugs`: only these."""
    out: dict[str, Stored] = {}
    for p in sorted((folder / "builds").glob("*.json")):
        if slugs is None or p.stem in slugs:
            out[p.stem] = read(folder, p.stem)
    for p in sorted((folder / MELEE).glob("*.json")):
        if slugs is None or p.stem in slugs:
            out[p.stem] = read_melee(folder, p.stem)
    return out


def read(previous: Path, slug: str) -> WeaponBuilds:
    return _read(WeaponBuilds, previous / "builds" / f"{slug}.json")


def read_melee(previous: Path, slug: str) -> MeleeWeaponBuilds:
    return _read(MeleeWeaponBuilds, previous / MELEE / f"{slug}.json")


def _read[M: BaseModel](model: type[M], path: Path) -> M:
    """A stored file in an older format (riven rolls before G146) stops the run plainly."""
    try:
        return model.model_validate_json(path.read_bytes())
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise RefreshError(
            f"{path}: not in this code's build format ({where}: {first['msg']}); move release "
            f"{path.parent.parent.name} out of releases/ to build without it"
        ) from error
