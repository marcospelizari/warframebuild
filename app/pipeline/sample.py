"""`wfb sample`: a release of a few guns and melee weapons, made exactly like build-all, in
minutes instead of hours: to check a change before the full run and to work on the web app
(`wfb serve --sample`). It has its own folders; the real release is never touched. Its
builds are checked against the real release's for weird builds (`flags`); a flag stops it."""

from collections.abc import Callable
from pathlib import Path

from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import build_all, frozen_data
from app.pipeline.answers import Answer

# The test set (wiki buildAll_10 §2), run before any build-all: the gun types where model
# errors showed (crowd, Blast, Incarnon, bonus element, primer); the full build-all on
# GitHub checks every weapon (flags).
GUNS = (
    "Soma Prime",  # auto rifle, Incarnon, checked in game
    "Paris Prime",  # charge bow, Incarnon, Blast detonation
    "Vectis Prime",  # sniper, Incarnon
    "Tigris Prime",  # duplex shotgun, checked in game
    "Prisma Angstrum",  # volley, Incarnon charges
    "Kuva Ogris",  # AoE launcher, Kuva bonus element
    "Tenet Cycron",  # Tenet beam secondary
    "Epitaph",  # primer
)
# A sword (normal), a slam weapon with a bonus element (normal + slam), a glaive (throw).
MELEE = ("Skana Prime", "Tenet Exec", "Glaive Prime")


def paths(root: Path) -> build_all.Paths:
    """The sample's own gamedata copy (GUNS and MELEE only) and releases folder under
    cache/sample/."""
    return build_all.Paths(
        root / "cache/sample/gamedata",
        root / "reference",
        root / "cache/sample/releases",
        root / "app",
    )


def run(
    gamedata: Path,
    sample: build_all.Paths,
    workers: int | None = None,
    budget: int = MAX_EVALUATIONS,
    progress: Callable[[str], None] = lambda _: None,
    rivens: bool = False,
    *,
    answer: Answer,
    against: Path | None = None,
    accept: bool = False,
) -> list[str]:
    """Copy `gamedata` with only GUNS and MELEE into `sample.gamedata`, then build-all on it;
    weapons whose inputs did not change are copied from the previous sample release.
    `against`: the real releases folder its builds are checked against for weird builds
    (`build_all.run`)."""
    frozen_data.write(gamedata, sample.gamedata, GUNS, MELEE)
    return build_all.run(
        sample, workers, budget, progress, rivens, answer=answer, against=against, accept=accept
    )
