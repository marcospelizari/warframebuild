"""GET /api/tiers/{category}: a weapon class's tier list from the current release's
Recommended or Single-target builds (PLAN G92, G100). Made once per release and kind on the
runner (it reads every gun's builds), then kept; only that fill counts against the
per-address rate limit."""

from fastapi import APIRouter, Request, Response

from app.answers.schemas.tiers import RECOMMENDED, TierBuild, TierList
from app.api import jobs
from app.api.schemas.base import ApiError
from app.api.serving import LISTS_KEPT, fresh, remember, served
from app.domain.weapons.kinds import Category

ERRORS: dict[int | str, dict[str, object]] = {429: {"model": ApiError}, 503: {"model": ApiError}}

router = APIRouter()


@router.get("/api/tiers/{category}", response_model=TierList, responses=ERRORS)
async def tiers(category: Category, request: Request, build: TierBuild = RECOMMENDED) -> Response:
    now = served(request)  # one release for the whole request (U11)
    release = fresh(now)
    key = f"tiers:{category}:{build}"
    body = now.lists_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        body = await jobs.run(
            now.runner, jobs.tiers, release, category, build, gone=request.is_disconnected
        )
    remember(now.lists_cache, key, body, LISTS_KEPT)
    return Response(body, media_type="application/json")
