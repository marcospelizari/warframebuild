"""GET /api/melee, /api/melee/tiers, /api/melee/{slug}/builds (PLAN G98): melee weapons,
their tier list and stored builds, read-only. Builds of another melee calculator answer 503
`melee_rebuilding` while gun routes keep serving. Answers are kept per release; building one
counts against the per-address rate limit."""

from pathlib import Path

from fastapi import APIRouter, Request, Response

from app.api import jobs
from app.api.errors import ApiFailure
from app.api.melee_response import melee_by_slug
from app.api.schemas.base import ApiError
from app.api.schemas.melee import MeleeBuildsResponse, MeleeItem, MeleeList, MeleeTierList
from app.api.schemas.tiers import TierBuild
from app.api.serving import LISTS_KEPT, Served, remember, served
from app.gamedata.images import image_path
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.melee_builds import modes

CACHED_MELEE = 64  # melee builds responses kept beside the guns'
ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ApiError},
    429: {"model": ApiError},
    503: {"model": ApiError},
}

router = APIRouter()


def _fresh(now: Served) -> Release:
    """The served release when its melee builds are this code's; else an ApiFailure."""
    release = now.release
    if release is None:
        raise ApiFailure(503, "no_release", "no builds yet: run `uv run wfb build-all`")
    if release.dataset_hash != now.data.meta.dataset_hash:
        raise ApiFailure(503, "release_mismatch", "the release was built from other game data")
    if not release.melee:
        raise ApiFailure(503, "melee_rebuilding", "melee builds are being rebuilt")
    return release


@router.get("/api/melee", response_model=MeleeList, responses={429: {"model": ApiError}})
async def melee_list(request: Request) -> Response:
    """Made from the game data: listed even while melee builds are rebuilt."""
    now = served(request)
    body = now.lists_cache.pop("melee", None)
    if body is None:
        request.app.state.rate_limit.check(request)
        body = _list(now.data, request.app.state.img_dir).model_dump_json().encode()
    remember(now.lists_cache, "melee", body, LISTS_KEPT)
    return Response(body, media_type="application/json")


def _list(data: GameData, img_dir: Path) -> MeleeList:
    return MeleeList(
        dataset_hash=data.meta.dataset_hash,
        level=data.enemy_level,
        weapons=[
            MeleeItem(
                slug=w.slug,
                name=w.name,
                weapon_type=w.weapon_class,
                modes=modes(w),
                incarnon=w.incarnon,
                progenitor=w.bonus_element is not None,
                mastery=w.mastery_req,
                image=f"/img/weapons/{w.slug}.png"
                if image_path(img_dir, w.slug).is_file()
                else None,
            )
            for w in sorted(data.melee, key=lambda w: (w.name, w.slug))
        ],
    )


@router.get("/api/melee/tiers", response_model=MeleeTierList, responses=ERRORS)
async def melee_tiers(request: Request, build: TierBuild = "recommended") -> Response:
    now = served(request)  # one release for the whole request (U11)
    release = _fresh(now)
    key = f"tiers:melee:{build}"
    body = now.lists_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        body = await jobs.run(now.runner, jobs.melee_tiers, release, build)
    remember(now.lists_cache, key, body, LISTS_KEPT)
    return Response(body, media_type="application/json")


@router.get("/api/melee/{slug}/builds", response_model=MeleeBuildsResponse, responses=ERRORS)
async def melee_builds(slug: str, request: Request) -> Response:
    now = served(request)
    if slug not in melee_by_slug(now.data):  # also keeps `slug` from naming any other file
        raise ApiFailure(404, "unknown_weapon", "no such melee weapon", "slug")
    release = _fresh(now)
    etag = f'"{release.id}-{request.app.state.api_version}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    key = f"melee:{slug}"
    body = now.builds_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        img = request.app.state.img_dir
        body = await jobs.run(now.runner, jobs.melee_builds, release, slug, img)
    remember(now.builds_cache, key, body, CACHED_MELEE)
    return Response(body, media_type="application/json", headers=headers)
