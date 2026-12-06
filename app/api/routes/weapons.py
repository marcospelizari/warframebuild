"""GET /api/weapons: the gun list, filtered by category and a plain name search (S4)."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.answers.schemas.lists import ExcludedWeapon, WeaponItem, WeaponList
from app.api.routes.img import listed_icon
from app.api.schemas.base import ApiError
from app.api.serving import LISTS_KEPT, remember, served
from app.domain.weapons.kinds import Category
from app.gamedata.store import GameData

ERRORS: dict[int | str, dict[str, object]] = {429: {"model": ApiError}}

router = APIRouter()
# A gun waiting for source data (U7/U8): its detailed reason is for `wfb update` / `wfb check`.
PENDING = "New in the game: builds come with a later data update"


@router.get("/api/weapons", response_model=WeaponList, responses=ERRORS)
async def weapons(
    request: Request,
    category: Category | None = None,
    q: Annotated[str, Query(max_length=64)] = "",
) -> Response:
    """Answers without `q` (what the app asks for) are kept per release; building an answer
    counts against the per-address rate limit."""
    now = served(request)
    key = f"weapons:{category}"
    body = None if q else now.lists_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        good = now.release.good_primers if now.release else frozenset()
        data, img = now.data, request.app.state.img_dir
        body = await run_in_threadpool(_body, data, img, category, q, good)  # off the loop
    if not q:
        remember(now.lists_cache, key, body, LISTS_KEPT)
    return Response(body, media_type="application/json")


def _body(
    data: GameData, img_dir: Path, category: Category | None, q: str, good: frozenset[str]
) -> bytes:
    return _list(data, img_dir, category, q, good).model_dump_json().encode()


def _list(
    data: GameData, img_dir: Path, category: Category | None, q: str, good: frozenset[str]
) -> WeaponList:
    needle = q.casefold()
    return WeaponList(
        dataset_hash=data.meta.dataset_hash,
        level=data.enemy_level,
        weapons=[
            WeaponItem(
                slug=w.slug,
                name=w.name,
                category=w.category,
                weapon_type=w.weapon_type,
                incarnon=w.unique_name in data.incarnon_by_id,
                progenitor=w.bonus_element is not None,
                mastery=w.mastery_req,
                image=listed_icon(img_dir, w.slug),
                good_primer=w.slug in good,
            )
            for w in sorted(data.weapons, key=lambda w: (w.name, w.slug))
            if (category is None or w.category == category) and needle in w.name.casefold()
        ],
        excluded=[
            ExcludedWeapon(name=e.name, reason=PENDING if e.pending else e.reason)
            for e in sorted(data.meta.excluded_weapons, key=lambda e: e.name)
            if needle in e.name.casefold()
        ],
    )
