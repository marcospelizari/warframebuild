"""POST /api/calc: evaluate one build (no search): hit DPS and the combat score. Runs on
the app's runner (E6/E7), rate-limited per address, one running at a time per address."""

from fastapi import APIRouter, Request, Response

from app.answers.schemas.build import Build, CalcRequest
from app.api import jobs
from app.api.schemas.base import ApiError
from app.api.serving import served

ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ApiError},
    413: {"model": ApiError},
    422: {"model": ApiError},
    429: {"model": ApiError},
    503: {"model": ApiError},
}

router = APIRouter()
TIMEOUT_S = 15.0  # a kill-stack build fights ~320 target fights (G155); 2x restarts the pool


@router.post("/api/calc", response_model=Build, responses=ERRORS)
async def calc(body: CalcRequest, request: Request) -> Response:
    request.app.state.rate_limit.check(request)
    async with request.app.state.calc_running.held(request):
        built = await jobs.run(
            served(request).runner,
            jobs.calc,
            body.model_dump_json(),
            current=lambda: served(request).runner,  # reads no release: safe on a newer one
            timeout=TIMEOUT_S,
            gone=request.is_disconnected,
        )
    return Response(built, media_type="application/json")
