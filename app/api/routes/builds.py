"""GET /api/weapons/{slug}/builds: a gun's /builds answer as `wfb build-all` stored it in the
current release (PLAN Q28b, G101 R6); never a search or a worker. ETag = release id + API
code version."""

from fastapi import APIRouter, Request, Response

from app.api.errors import ApiFailure
from app.api.schemas.base import ApiError
from app.api.schemas.stored import BuildsResponse
from app.api.serving import served, stored_answer
from app.gamedata.release import Release
from app.gamedata.store import GameData

ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ApiError},
    429: {"model": ApiError},
    503: {"model": ApiError},
}

router = APIRouter()


@router.get("/api/weapons/{slug}/builds", response_model=BuildsResponse, responses=ERRORS)
async def builds(slug: str, request: Request) -> Response:
    now = served(request)  # one release for the whole request (U11)
    data: GameData = now.data
    release: Release | None = now.release
    if release is None:
        raise ApiFailure(503, "no_release", "no builds yet: run `uv run wfb build-all`")
    if release.dataset_hash != data.meta.dataset_hash:
        raise ApiFailure(503, "release_mismatch", "the release was built from other game data")
    if slug not in data.weapon_by_slug:  # also keeps `slug` from naming any other file
        raise ApiFailure(404, "unknown_weapon", "no such weapon", "slug")
    return stored_answer(request, now, release, "guns", slug)
