"""GET /api/mods?weapon=<slug>: what the editor may offer for one gun (F7, G20). Answers
are kept per release; building one counts against the per-address rate limit and runs off
the request loop."""

from pathlib import Path

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.answers.build_response import weapon_ref
from app.answers.mod_items import arcane_item, mod_item
from app.answers.schemas.lists import ModList, PerkItem, PerkTier
from app.api.errors import ApiFailure
from app.api.schemas.base import ApiError
from app.api.serving import LISTS_KEPT, remember, served
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.fight.candidates import arcane_fits, fits

ERRORS: dict[int | str, dict[str, object]] = {404: {"model": ApiError}, 429: {"model": ApiError}}

router = APIRouter()


@router.get("/api/mods", response_model=ModList, responses=ERRORS)
async def mods(request: Request, weapon: str = Query(max_length=100)) -> Response:
    now = served(request)
    gun = now.data.weapon_by_slug.get(weapon)
    if gun is None:
        raise ApiFailure(404, "unknown_weapon", "no such weapon", "weapon")
    key = f"mods:{gun.slug}"
    body = now.lists_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        body = await run_in_threadpool(_body, now.data, gun, request.app.state.img_dir)  # off loop
    remember(now.lists_cache, key, body, LISTS_KEPT)
    return Response(body, media_type="application/json")


def _body(data: GameData, gun: Weapon, img_dir: Path) -> bytes:
    return _mod_list(data, gun, img_dir).model_dump_json().encode()


def _mod_list(data: GameData, gun: Weapon, img_dir: Path) -> ModList:
    unfit = f"does not fit {gun.name}"
    incarnon = data.incarnon_by_id.get(gun.unique_name)
    perks = incarnon.perks if incarnon else []
    return ModList(
        dataset_hash=data.meta.dataset_hash,
        weapon=weapon_ref(gun),
        mods=[
            mod_item(m, img_dir, ok, None if ok else unfit)
            for m in sorted(data.mods.mods, key=lambda m: (m.name, m.unique_name))
            if m.category == gun.mod_category
            for ok in (fits(gun, m),)
        ],
        arcanes=[
            arcane_item(a, img_dir, ok, None if ok else f"{a.weapon_type} only")
            for a in sorted(data.arcanes, key=lambda a: (a.name, a.unique_name))
            if a.category == gun.mod_category
            for ok in (arcane_fits(gun, a),)
        ],
        perks=[
            PerkTier(
                tier=tier,
                options=[
                    PerkItem(name=p.name, form=p.form, support=p.effects.support)
                    for p in perks
                    if p.tier == tier
                ],
            )
            for tier in sorted({p.tier for p in perks})
        ],
    )
