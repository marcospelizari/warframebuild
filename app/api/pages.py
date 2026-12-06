"""HTML for page URLs (PLAN G88): index.html with the page's title, description,
canonical URL and link-preview tags, so crawlers and chat previews see each gun without
running JavaScript. An unknown gun or faction gets a real 404 (the app shows its own page)."""

import re
from html import escape
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.api.build_meta import melee_meta, weapon_meta
from app.api.page_meta import SITE, Meta
from app.api.serving import served
from app.domain.weapons.kinds import Category, ModCategory
from app.gamedata.store import GameData

# web/index.html marks the block this module replaces.
BLOCK = re.compile(r"<!-- page-meta -->.*?<!-- /page-meta -->", re.DOTALL)

router = APIRouter()


ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?")


def origin(value: str) -> str:
    """The site's public address (scheme + host), checked at startup."""
    value = value.rstrip("/")
    if not ORIGIN.fullmatch(value):
        raise ValueError(f"public origin must look like https://example.org, got {value!r}")
    return value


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


MELEE_TIERS = Meta(
    f"Melee tier list | {SITE}",
    "Warframe melee weapons ranked S to F by the kill time per enemy of their calculated "
    "builds against Steel Path enemies.",
    "/tier-list/melee",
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
    if category == ModCategory.MELEE:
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
