"""GET /api/melee, /api/melee/tiers, /api/melee/{slug}/builds (PLAN G98): melee weapons,
their tier list and stored builds, read-only. Builds of another melee calculator answer 503
`melee_rebuilding` while gun routes keep serving. A weapon's builds answer is the one
`wfb build-all` stored (G101 R6); the tier list is made once per release on the runner and
counts against the per-address rate limit."""

from pathlib import Path

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.answers.schemas.melee import MeleeBuildsResponse, MeleeItem, MeleeList, MeleeTierList
from app.answers.schemas.tiers import RECOMMENDED, TierBuild
from app.api import jobs
from app.api.errors import ApiFailure
from app.api.routes.img import listed_icon
from app.api.schemas.base import ApiError
from app.api.serving import LISTS_KEPT, fresh, remember, served, stored_answer
from app.gamedata.release import AnswerKind
from app.gamedata.store import GameData
from app.optimize.melee.builds import modes

ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ApiError},
    429: {"model": ApiError},
    503: {"model": ApiError},
}

router = APIRouter()


@router.get("/api/melee", response_model=MeleeList, responses={429: {"model": ApiError}})
async def melee_list(request: Request) -> Response:
    """Made from the game data: listed even while melee builds are rebuilt."""
    now = served(request)
    body = now.lists_cache.pop("melee", None)
    if body is None:
        request.app.state.rate_limit.check(request)
        # built off the request loop
        body = await run_in_threadpool(_body, now.data, request.app.state.img_dir)
    remember(now.lists_cache, "melee", body, LISTS_KEPT)
    return Response(body, media_type="application/json")


def _body(data: GameData, img_dir: Path) -> bytes:
    return _list(data, img_dir).model_dump_json().encode()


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
                image=listed_icon(img_dir, w.slug),
            )
            for w in sorted(data.melee, key=lambda w: (w.name, w.slug))
        ],
    )


@router.get("/api/melee/tiers", response_model=MeleeTierList, responses=ERRORS)
async def melee_tiers(request: Request, build: TierBuild = RECOMMENDED) -> Response:
    now = served(request)  # one release for the whole request (U11)
    release = fresh(now, melee=True)
    key = f"tiers:melee:{build}"
    body = now.lists_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        body = await jobs.run(
            now.runner, jobs.melee_tiers, release, build, gone=request.is_disconnected
        )
    remember(now.lists_cache, key, body, LISTS_KEPT)
    return Response(body, media_type="application/json")


@router.get("/api/melee/{slug}/builds", response_model=MeleeBuildsResponse, responses=ERRORS)
async def melee_builds(slug: str, request: Request) -> Response:
    now = served(request)
    if slug not in now.data.melee_by_slug:  # also keeps `slug` from naming any other file
        raise ApiFailure(404, "unknown_weapon", "no such melee weapon", "slug")
    return stored_answer(request, now, fresh(now, melee=True), AnswerKind.MELEE, slug)
