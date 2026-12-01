"""Page meta tags of melee pages and the melee tier list (PLAN G98, G88)."""

from app.api.page_meta import SINGLE_TARGET, SITE, Meta, faction_slug
from app.gamedata.melee import MeleeWeapon
from app.gamedata.melee_builds import MeleeBuild
from app.gamedata.release import Release
from app.gamedata.store import GameData

MELEE_TIERS = Meta(
    f"Melee tier list | {SITE}",
    "Warframe melee weapons ranked S to F by the kill time per enemy of their calculated "
    "builds against Steel Path enemies.",
    "/tier-list/melee",
)


def _scored(data: GameData) -> str:
    return f"Calculated against level {data.enemy_level} Steel Path enemies."


def _summary(data: GameData, build: MeleeBuild) -> str:
    names = [data.mod_by_id[m].name for m in build.mods if m in data.mod_by_id]
    more = f" and {len(names) - 3} more mods" if len(names) > 3 else ""
    forma = f", {build.forma.forma} forma" if build.forma else ""
    arcane = data.arcane_by_id.get(build.arcane or "")
    return f"{', '.join(names[:3])}{more}{forma}{f', {arcane.name}' if arcane else ''}."


def _builds(release: Release | None, slug: str) -> list[MeleeBuild]:
    """[] without a release or while the melee builds are stale."""
    if release is None:
        return []
    try:
        return release.melee_builds(slug).builds
    except (OSError, ValueError):
        return []


def melee_meta(
    data: GameData, release: Release | None, weapon: MeleeWeapon, faction: str | None
) -> Meta | None:
    """None: no such faction among the scored enemies."""
    image = f"/img/weapons/{weapon.slug}.png"
    builds = _builds(release, weapon.slug)
    if faction is None:
        recs = [b for b in builds if b.faction is None and not b.single_target]
        best = max(recs, key=lambda b: b.score) if recs else None
        line = f"Recommended {weapon.name} build: {_summary(data, best)} " if best else ""
        return Meta(
            f"{weapon.name} build: mods, forma, arcane | {SITE}",
            f"{line}{_scored(data)}",
            f"/w/{weapon.slug}",
            image,
        )
    if faction == SINGLE_TARGET:
        single = [b for b in builds if b.single_target]
        if builds and not single:
            return None  # a release made before G100
        best = max(single, key=lambda b: b.score) if single else None
        line = f": {_summary(data, best)}" if best else "."
        return Meta(
            f"{weapon.name} single-target build | {SITE}",
            f"{weapon.name} build without Galvanized kill stacks{line} {_scored(data)}",
            f"/w/{weapon.slug}/{faction}",
            image,
        )
    name = next((e.faction for e in data.enemies if faction_slug(e.faction) == faction), None)
    if name is None:
        return None
    found = [b for b in builds if b.faction == name]
    line = f"{_summary(data, max(found, key=lambda b: b.score))} " if found else ""
    return Meta(
        f"{weapon.name} build against {name} | {SITE}",
        f"{weapon.name} build against {name}: {line}{_scored(data)}",
        f"/w/{weapon.slug}/{faction}",
        image,
    )
