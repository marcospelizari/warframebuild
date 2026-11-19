"""Stored melee builds -> the melee tier list (PLAN G98, G100): one row per weapon, ranked by
the Recommended or Single-target build of its best mode; no search."""

import math

from app.api.schemas.melee import MeleeTier, MeleeTierList, MeleeTierRow
from app.api.schemas.tiers import TierBuild
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.tiers import TIERS, tier


def melee_tier_list(data: GameData, release: Release, build: TierBuild = "recommended") -> bytes:
    single = build == "single_target"
    rows = sorted((_row(release, w.slug, w.incarnon, single) for w in data.melee), key=_order)
    fastest = rows[0].kill_time if rows else 0.0
    by_tier: dict[str, list[MeleeTierRow]] = {name: [] for name, _ in TIERS}
    for r in rows:
        by_tier[tier(r.kill_time / fastest)].append(r)
    out = MeleeTierList(
        release=release.id,
        build=build,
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


def _row(release: Release, slug: str, incarnon: bool, single: bool) -> MeleeTierRow:
    builds = release.melee_builds(slug).builds
    ranked = [b for b in builds if b.faction is None and b.single_target == single]
    # Releases made before G100 have no Single-target builds: Recommended stands in.
    ranked = ranked or [b for b in builds if b.faction is None]
    best = max(ranked, key=lambda b: b.score)  # ties: the first mode
    return MeleeTierRow(slug=slug, mode=best.mode, kill_time=1 / best.score, partial=incarnon)
