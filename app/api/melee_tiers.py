"""Stored melee builds -> the melee tier list (PLAN G98): one row per weapon, ranked by the
Recommended build of its best mode; no search."""

import math

from app.api.schemas.melee import MeleeTier, MeleeTierList, MeleeTierRow
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.tiers import TIERS, tier


def melee_tier_list(data: GameData, release: Release) -> bytes:
    rows = sorted((_row(release, w.slug, w.incarnon) for w in data.melee), key=_order)
    fastest = rows[0].kill_time if rows else 0.0
    by_tier: dict[str, list[MeleeTierRow]] = {name: [] for name, _ in TIERS}
    for r in rows:
        by_tier[tier(r.kill_time / fastest)].append(r)
    out = MeleeTierList(
        release=release.id,
        fastest=fastest,
        level=data.enemy_level,
        factions=len({e.faction for e in data.enemies}),
        tiers=[
            MeleeTier(name=name, up_to=None if math.isinf(top) else top, weapons=by_tier[name])
            for name, top in TIERS
        ],
    )
    return out.model_dump_json().encode()


def _order(r: MeleeTierRow) -> tuple[float, str]:
    return r.kill_time, r.slug


def _row(release: Release, slug: str, incarnon: bool) -> MeleeTierRow:
    recommended = [b for b in release.melee_builds(slug).builds if b.faction is None]
    best = max(recommended, key=lambda b: b.score)  # ties: the first mode
    return MeleeTierRow(slug=slug, mode=best.mode, kill_time=1 / best.score, partial=incarnon)
