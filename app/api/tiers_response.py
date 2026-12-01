"""A weapon class's stored Recommended or Single-target builds -> its tier list (PLAN G92,
G100); no search."""

import math

from app.api.schemas.tiers import Tier, TierBuild, TierGun, TierList
from app.domain.combat import CAP_S
from app.gamedata.builds import Build, Variant
from app.gamedata.models import Category
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.candidates import unmodelled
from app.optimize.tiers import TIERS, tier


def tier_list(
    data: GameData, release: Release, category: Category, build: TierBuild = "recommended"
) -> bytes:
    guns = sorted(
        (
            _gun(data, _ranked(release.builds(w.slug).variants[0], build), w.slug)
            for w in data.weapons
            if w.category == category
        ),
        key=lambda g: (g.kill_time, g.slug),
    )
    fastest = guns[0].kill_time if guns else 0.0
    by_tier: dict[str, list[TierGun]] = {name: [] for name, _ in TIERS}
    for g in guns:
        by_tier[tier(g.kill_time / fastest)].append(g)
    out = TierList(
        release=release.id,
        category=category,
        build=build,
        fastest=fastest,
        level=data.enemy_level,
        factions=len({e.faction for e in data.enemies}),
        tiers=[
            Tier(name=name, up_to=None if math.isinf(top) else top, guns=by_tier[name])
            for name, top in TIERS
        ],
    )
    return out.model_dump_json().encode()


def _ranked(v: Variant, build: TierBuild) -> Build:
    """Releases made before G100 have no Single-target build: Recommended stands in."""
    if build == "single_target" and v.single_target is not None:
        return v.single_target
    return v.recommended


def _gun(data: GameData, rec: Build, slug: str) -> TierGun:
    weapon = data.weapon_by_slug[slug]
    return TierGun(
        slug=slug,
        kill_time=1 / rec.score,
        capped=any(cost > CAP_S for cost in rec.costs.values()),
        partial=any(u.kind == "perk" for u in unmodelled(data, weapon)),
    )
