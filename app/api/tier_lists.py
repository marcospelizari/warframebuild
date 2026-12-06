"""Stored builds -> a weapon class's tier list (PLAN G92, G98, G100); no search. Guns and melee
share the ranking; each kind supplies its rows (guns: first variant; melee: one row per
weapon, its best mode) and its response model."""

import math
from collections.abc import Iterable

from app.answers.schemas.melee import MeleeTier, MeleeTierList, MeleeTierRow
from app.answers.schemas.tiers import RECOMMENDED, SINGLE_TARGET, Tier, TierBuild, TierGun, TierList
from app.domain.enemies.combat import CAP_S, kill_time
from app.domain.weapons.kinds import Category
from app.gamedata.melee.builds import MeleeBuild
from app.gamedata.models import EntryKind, Weapon
from app.gamedata.release import Release
from app.gamedata.store import GameData
from app.optimize.advice.tiers import TIERS, tier
from app.optimize.fight.candidates import unmodelled


def stand_in[T](single_target: bool, single: T | None, recommended: T) -> T:
    """The ranked build: `single` when asked for and stored (not None or empty); releases
    made before G100 have no Single-target build, so Recommended stands in."""
    return single if single_target and single else recommended


type Tiers[R] = list[tuple[str, float | None, list[R]]]


def ranked_tiers[R: (TierGun, MeleeTierRow)](rows: Iterable[R]) -> tuple[float, Tiers[R]]:
    """The fastest kill time and the tiers S first: name, highest ratio to the fastest
    (None: no limit) and rows fastest first (ties by slug)."""
    ranked = sorted(rows, key=lambda r: (r.kill_time, r.slug))
    fastest = ranked[0].kill_time if ranked else 0.0
    by_tier: dict[str, list[R]] = {name: [] for name, _ in TIERS}
    for r in ranked:
        by_tier[tier(r.kill_time / fastest)].append(r)
    return fastest, [(n, None if math.isinf(top) else top, by_tier[n]) for n, top in TIERS]


def _factions(data: GameData) -> int:
    return len({e.faction for e in data.enemies})


def tier_list(
    data: GameData, release: Release, category: Category, build: TierBuild = RECOMMENDED
) -> bytes:
    single = build == SINGLE_TARGET
    guns = (_gun(data, release, w, single) for w in data.weapons if w.category == category)
    fastest, tiers = ranked_tiers(guns)
    out = TierList(
        release=release.id,
        category=category,
        build=build,
        fastest=fastest,
        level=data.enemy_level,
        factions=_factions(data),
        tiers=[Tier(name=name, up_to=top, guns=rows) for name, top, rows in tiers],
    )
    return out.model_dump_json().encode()


def _gun(data: GameData, release: Release, weapon: Weapon, single: bool) -> TierGun:
    v = release.builds(weapon.slug).variants[0]
    rec = stand_in(single, v.single_target, v.recommended)
    return TierGun(
        slug=weapon.slug,
        kill_time=kill_time(rec.score),
        capped=any(cost > CAP_S for cost in rec.costs.values()),
        partial=any(u.kind == EntryKind.PERK for u in unmodelled(data, weapon)),
    )


def melee_tier_list(data: GameData, release: Release, build: TierBuild = RECOMMENDED) -> bytes:
    single = build == SINGLE_TARGET
    rows = (_melee_row(release, w.slug, w.incarnon, single) for w in data.melee)
    fastest, tiers = ranked_tiers(rows)
    out = MeleeTierList(
        release=release.id,
        build=build,
        fastest=fastest,
        level=data.enemy_level,
        factions=_factions(data),
        tiers=[MeleeTier(name=name, up_to=top, weapons=rows) for name, top, rows in tiers],
    )
    return out.model_dump_json().encode()


def _melee_row(release: Release, slug: str, incarnon: bool, single: bool) -> MeleeTierRow:
    own: list[MeleeBuild] = [b for b in release.melee_builds(slug).builds if b.faction is None]
    singles = [b for b in own if b.single_target]
    recs = [b for b in own if not b.single_target]
    ranked = stand_in(single, singles, recs) or own  # no Recommended stored: any mode's build
    best = max(ranked, key=lambda b: b.score)  # ties: the first mode
    return MeleeTierRow(
        slug=slug, mode=best.mode, kill_time=kill_time(best.score), partial=incarnon
    )
