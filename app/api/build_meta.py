"""Meta tags of a weapon's build pages, guns and melee (PLAN G88, G98, G100, G118, G49). The
page rules are shared; each kind supplies its stored builds and its own pages (guns:
Primer and frame builds). None: a real 404."""

from collections.abc import Callable

from app.api.page_meta import FRAME, PRIMER, SINGLE_TARGET, SITE, Meta, faction_slug
from app.api.routes.img import icon_url
from app.gamedata.builds import Build, Variant
from app.gamedata.melee.builds import MeleeBuild
from app.gamedata.melee.weapons import MeleeWeapon
from app.gamedata.models import Weapon
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.scoring.frame_build import frame_conditions


def _scored(data: GameData) -> str:
    return f"Calculated against level {data.enemy_level} Steel Path enemies."


def _primed(data: GameData) -> str:
    return (
        "Statuses that make follow-up hits stronger, "
        f"against level {data.enemy_level} Steel Path enemies."
    )


def summary(data: GameData, build: Build | MeleeBuild) -> str:
    """First three mods, forma and arcane, as one sentence."""
    names = [data.mod_by_id[m].name for m in build.mods if m in data.mod_by_id]
    more = f" and {len(names) - 3} more mods" if len(names) > 3 else ""
    forma = f", {build.forma.forma} forma" if build.forma else ""
    arcane = data.arcane_by_id.get(build.arcane or "")
    return f"{', '.join(names[:3])}{more}{forma}{f', {arcane.name}' if arcane else ''}."


def stored[T](release: Release | None, read: Callable[[Release], T]) -> T | None:
    """`read(release)`; None without a release or when its builds cannot be read (stale)."""
    if release is None:
        return None
    try:
        return read(release)
    except (OSError, ValueError):
        return None


def _recommended(data: GameData, name: str, slug: str, best: Build | MeleeBuild | None) -> Meta:
    line = f"Recommended {name} build: {summary(data, best)} " if best else ""
    return Meta(
        f"{name} build: mods, forma, arcane | {SITE}",
        f"{line}{_scored(data)}",
        f"/w/{slug}",
        icon_url(slug),
    )


def _against(
    data: GameData, name: str, slug: str, faction: str, enemy: str, best: Build | MeleeBuild | None
) -> Meta:
    line = f"{summary(data, best)} " if best else ""
    return Meta(
        f"{name} build against {enemy} | {SITE}",
        f"{name} build against {enemy}: {line}{_scored(data)}",
        f"/w/{slug}/{faction}",
        icon_url(slug),
    )


def _single[T](
    slug: str, name: str, has_builds: bool, best: T | None, describe: Callable[[T | None], str]
) -> Meta | None:
    """G100: None (a 404) when stored builds hold no Single-target build (a release made
    before G100); without stored builds the app explains."""
    if has_builds and best is None:
        return None
    return Meta(
        f"{name} single-target build | {SITE}",
        describe(best),
        f"/w/{slug}/{SINGLE_TARGET}",
        icon_url(slug),
    )


def weapon_meta(
    data: GameData, release: Release | None, gun: Weapon, faction: str | None
) -> Meta | None:
    """None: no such faction among the gun's stored builds. `faction` "primer": the Primer
    build (G49)."""
    builds = stored(release, lambda r: r.builds(gun.slug))
    variant = builds.variants[0] if builds and builds.variants else None
    if faction == PRIMER:
        good = release is not None and gun.slug in release.good_primers
        return _primer_meta(data, gun, variant, good)
    if faction == SINGLE_TARGET:
        return _single(
            gun.slug,
            gun.name,
            variant is not None,
            variant.single_target if variant else None,
            lambda b: (
                f"{gun.name} build without Galvanized kill stacks: {summary(data, b)}"
                if b
                else _scored(data)
            ),
        )
    if faction == FRAME:
        return _frame_meta(data, gun, variant)
    if faction is None:
        return _recommended(data, gun.name, gun.slug, variant.recommended if variant else None)
    if variant is None:  # no builds to check the faction against: the app explains
        path = f"/w/{gun.slug}/{faction}"
        return Meta(f"{gun.name} build | {SITE}", _scored(data), path, icon_url(gun.slug))
    enemy = next((f for f in variant.factions if faction_slug(f) == faction), None)
    if enemy is None:
        return None
    return _against(data, gun.name, gun.slug, faction, enemy, variant.factions[enemy])


def _frame_meta(data: GameData, gun: Weapon, variant: Variant | None) -> Meta | None:
    """None (a 404): the gun has no frame build (G118)."""
    path = f"/w/{gun.slug}/{FRAME}"
    title = f"{gun.name} build with frame condition | {SITE}"
    image = icon_url(gun.slug)
    if variant is None:
        return Meta(title, _scored(data), path, image)
    if variant.frame is None:
        return None
    needs = ", ".join(frame_conditions(data, gun, variant.frame.perks))
    line = f"{gun.name} build that needs {needs}: {summary(data, variant.frame)}"
    return Meta(title, line, path, image)


def _primer_meta(data: GameData, gun: Weapon, variant: Variant | None, good: bool) -> Meta | None:
    """None (a 404): only good primers have a Primer page."""
    path, image = f"/w/{gun.slug}/{PRIMER}", icon_url(gun.slug)
    if variant is None:
        return Meta(f"{gun.name} primer build | {SITE}", _primed(data), path, image)
    if not good or variant.primer is None or variant.primer_numbers is None:
        return None
    n = variant.primer_numbers
    reach = f"about {n.enemies:.0f} enemies" if n.enemies >= 1.5 else "one enemy"
    line = f"Primes {reach}: follow-up hits do {n.boost:.1f}x damage."
    return Meta(
        f"{gun.name} primer build: status mods | {SITE}",
        f"{gun.name} primer build: {summary(data, variant.primer)} {line} {_primed(data)}",
        path,
        image,
    )


def _best(builds: list[MeleeBuild]) -> MeleeBuild | None:
    return max(builds, key=lambda b: b.score) if builds else None


def melee_meta(
    data: GameData, release: Release | None, weapon: MeleeWeapon, faction: str | None
) -> Meta | None:
    """None: no such faction among the scored enemies."""
    builds = stored(release, lambda r: r.melee_builds(weapon.slug).builds) or []
    if faction is None:
        recs = [b for b in builds if b.faction is None and not b.single_target]
        return _recommended(data, weapon.name, weapon.slug, _best(recs))
    if faction == SINGLE_TARGET:
        return _single(
            weapon.slug,
            weapon.name,
            bool(builds),
            _best([b for b in builds if b.single_target]),
            lambda b: (
                f"{weapon.name} build without Galvanized kill stacks"
                f"{f': {summary(data, b)}' if b else '.'} {_scored(data)}"
            ),
        )
    enemy = next((e.faction for e in data.enemies if faction_slug(e.faction) == faction), None)
    if enemy is None:
        return None
    found = _best([b for b in builds if b.faction == enemy])
    return _against(data, weapon.name, weapon.slug, faction, enemy, found)
