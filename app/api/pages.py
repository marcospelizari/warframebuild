"""HTML for page URLs (PLAN G88): index.html with the page's title, description,
canonical URL and link-preview tags, so crawlers and chat previews see each gun without
running JavaScript. An unknown gun or faction gets a real 404 (the app shows its own page)."""

import re
from html import escape
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.api.melee_pages import MELEE_TIERS, melee_meta
from app.api.page_meta import FRAME, SINGLE_TARGET, SITE, Meta, faction_slug
from app.api.serving import served
from app.gamedata.builds import Build, Variant, WeaponBuilds
from app.gamedata.models import Category, Weapon
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.frame_build import frame_conditions

# web/index.html marks the block this module replaces.
BLOCK = re.compile(r"<!-- page-meta -->.*?<!-- /page-meta -->", re.DOTALL)
PRIMER = "primer"  # /w/<slug>/primer; no faction has this name

router = APIRouter()


ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?")


def origin(value: str) -> str:
    """The site's public address (scheme + host), checked at startup."""
    value = value.rstrip("/")
    if not ORIGIN.fullmatch(value):
        raise ValueError(f"public origin must look like https://example.org, got {value!r}")
    return value


def _scored(data: GameData) -> str:
    return f"Calculated against level {data.enemy_level} Steel Path enemies."


def _primed(data: GameData) -> str:
    return (
        "Statuses that make follow-up hits stronger, "
        f"against level {data.enemy_level} Steel Path enemies."
    )


def render(page: str, meta: Meta, site: str) -> str:
    url = site + meta.path
    tags = [
        f"<title>{escape(meta.title)}</title>",
        f'<meta name="description" content="{escape(meta.description)}" />',
        f'<link rel="canonical" href="{escape(url)}" />',
        '<meta property="og:type" content="website" />',
        f'<meta property="og:site_name" content="{SITE}" />',
        f'<meta property="og:title" content="{escape(meta.title)}" />',
        f'<meta property="og:description" content="{escape(meta.description)}" />',
        f'<meta property="og:url" content="{escape(url)}" />',
        '<meta name="twitter:card" content="summary" />',
    ]
    if meta.image:
        tags.append(f'<meta property="og:image" content="{escape(site + meta.image)}" />')
    if meta.noindex:
        tags.append('<meta name="robots" content="noindex" />')
    block = "<!-- page-meta -->\n    " + "\n    ".join(tags) + "\n    <!-- /page-meta -->"
    return BLOCK.sub(lambda _: block, page, count=1)


def _summary(data: GameData, build: Build) -> str:
    names = [data.mod_by_id[m].name for m in build.mods if m in data.mod_by_id]
    shown = ", ".join(names[:3])
    more = f" and {len(names) - 3} more mods" if len(names) > 3 else ""
    forma = f", {build.forma.forma} forma" if build.forma else ""
    arcane = data.arcane_by_id.get(build.arcane or "")
    return f"{shown}{more}{forma}{f', {arcane.name}' if arcane else ''}."


def _stored(release: Release | None, slug: str) -> WeaponBuilds | None:
    if release is None:
        return None
    try:
        return release.builds(slug)
    except (OSError, ValueError):
        return None


def weapon_meta(
    data: GameData, release: Release | None, gun: Weapon, faction: str | None
) -> Meta | None:
    """None: no such faction among the gun's stored builds. `faction` "primer": the Primer
    build (G49)."""
    stored = _stored(release, gun.slug)
    variant = stored.variants[0] if stored and stored.variants else None
    image = f"/img/weapons/{gun.slug}.png"
    if faction == PRIMER:
        good = release is not None and gun.slug in release.good_primers
        return _primer_meta(data, gun, variant, image, good)
    if faction == SINGLE_TARGET:
        return _single_meta(data, gun, variant, image)
    if faction == FRAME:
        return _frame_meta(data, gun, variant, image)
    if faction is None:
        line = (
            f"Recommended {gun.name} build: {_summary(data, variant.recommended)} "
            if variant
            else ""
        )
        return Meta(
            f"{gun.name} build: mods, forma, arcane | {SITE}",
            f"{line}{_scored(data)}".strip(),
            f"/w/{gun.slug}",
            image,
        )
    if variant is None:  # no builds to check the faction against: the app explains
        return Meta(f"{gun.name} build | {SITE}", _scored(data), f"/w/{gun.slug}/{faction}", image)
    name = next((f for f in variant.factions if faction_slug(f) == faction), None)
    if name is None:
        return None
    summary = _summary(data, variant.factions[name])
    return Meta(
        f"{gun.name} build against {name} | {SITE}",
        f"{gun.name} build against {name}: {summary} {_scored(data)}",
        f"/w/{gun.slug}/{faction}",
        image,
    )


def _single_meta(data: GameData, gun: Weapon, variant: Variant | None, image: str) -> Meta | None:
    """None (a 404): a release made before G100 has no Single-target build."""
    path = f"/w/{gun.slug}/{SINGLE_TARGET}"
    title = f"{gun.name} single-target build | {SITE}"
    if variant is None:
        return Meta(title, _scored(data), path, image)
    if variant.single_target is None:
        return None
    summary = _summary(data, variant.single_target)
    return Meta(title, f"{gun.name} build without Galvanized kill stacks: {summary}", path, image)


def _frame_meta(data: GameData, gun: Weapon, variant: Variant | None, image: str) -> Meta | None:
    """None (a 404): the gun has no frame build (G118)."""
    path = f"/w/{gun.slug}/{FRAME}"
    title = f"{gun.name} build with frame condition | {SITE}"
    if variant is None:
        return Meta(title, _scored(data), path, image)
    if variant.frame is None:
        return None
    summary = _summary(data, variant.frame)
    needs = ", ".join(frame_conditions(data, gun, variant.frame.perks))
    return Meta(title, f"{gun.name} build that needs {needs}: {summary}", path, image)


def _primer_meta(
    data: GameData, gun: Weapon, variant: Variant | None, image: str, good: bool
) -> Meta | None:
    """None (a 404): only good primers have a Primer page."""
    if variant is None:
        return Meta(
            f"{gun.name} primer build | {SITE}", _primed(data), f"/w/{gun.slug}/{PRIMER}", image
        )
    if not good or variant.primer is None or variant.primer_numbers is None:
        return None
    n = variant.primer_numbers
    reach = f"about {n.enemies:.0f} enemies" if n.enemies >= 1.5 else "one enemy"
    line = f"Primes {reach}: follow-up hits do {n.boost:.1f}x damage."
    return Meta(
        f"{gun.name} primer build: status mods | {SITE}",
        f"{gun.name} primer build: {_summary(data, variant.primer)} {line} {_primed(data)}",
        f"/w/{gun.slug}/{PRIMER}",
        image,
    )


def site(request: Request) -> str:
    # Behind a proxy the request's own scheme/host can be wrong or forged: prefer the
    # configured address; the request's is for local runs.
    return request.app.state.public_origin or str(request.base_url).rstrip("/")


def _page(request: Request, slug: str, faction: str | None) -> HTMLResponse:
    index: Path = request.app.state.web_dist / "index.html"
    page = index.read_text(encoding="utf-8")
    now = served(request)
    data: GameData = now.data
    gun = data.weapon_by_slug.get(slug)
    melee = None if gun else data.melee_by_slug.get(slug)
    if gun:
        meta = weapon_meta(data, now.release, gun, faction)
    else:
        meta = melee_meta(data, now.release, melee, faction) if melee else None
    address = site(request)
    if meta is None:
        missing = Meta(f"Page not found | {SITE}", "No such gun or faction.", "/", noindex=True)
        return HTMLResponse(render(page, missing, address), status_code=404)
    noindex = "b" in request.query_params  # an edited build: index the plain page only
    meta = Meta(meta.title, meta.description, meta.path, meta.image, noindex)
    return HTMLResponse(render(page, meta, address))


UPDATES = Meta(
    f"Game updates | {SITE}",
    "What each Warframe update and each calculator change did to the gun builds.",
    "/updates",
)


ABOUT = Meta(
    f"About | {SITE}",
    "Terms, privacy, source code, licences and credits of warframeBuild.",
    "/about",
)


def tier_meta(category: Category) -> Meta:
    plural = "primaries" if category == Category.PRIMARY else "secondaries"
    return Meta(
        f"{category.value.capitalize()} tier list | {SITE}",
        f"Warframe {plural} ranked S to F by the kill time of their calculated builds "
        "against Steel Path enemies.",
        f"/tier-list/{category.value}",
    )


@router.get("/updates", include_in_schema=False)
def updates_page(request: Request) -> HTMLResponse:
    return _static(request, UPDATES)


@router.get("/about", include_in_schema=False)
def about_page(request: Request) -> HTMLResponse:
    return _static(request, ABOUT)


@router.get("/tier-list/{category}", include_in_schema=False)
def tier_page(request: Request, category: str) -> HTMLResponse:
    """An unknown class (an old or shared link) gets the app's page with a real 404."""
    if category == "melee":
        return _static(request, MELEE_TIERS)
    if category not in set(Category):
        missing = Meta(f"Page not found | {SITE}", "No such tier list.", "/", noindex=True)
        return _static(request, missing, 404)
    return _static(request, tier_meta(Category(category)))


def _static(request: Request, meta: Meta, status: int = 200) -> HTMLResponse:
    """A page whose meta tags do not depend on the release."""
    index: Path = request.app.state.web_dist / "index.html"
    page = render(index.read_text(encoding="utf-8"), meta, site(request))
    return HTMLResponse(page, status_code=status)


@router.get("/w/{slug}", include_in_schema=False)
def weapon_page(request: Request, slug: str) -> HTMLResponse:
    return _page(request, slug, None)


@router.get("/w/{slug}/{faction}", include_in_schema=False)
def faction_page(request: Request, slug: str, faction: str) -> HTMLResponse:
    return _page(request, slug, faction)
