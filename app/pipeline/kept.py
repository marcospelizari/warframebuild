"""The stored build of each search task, for the result gate (PLAN G108)."""

from app.gamedata.builds import Build, SearchedBuild, WeaponBuilds
from app.gamedata.melee_builds import MeleeBuild, MeleeWeaponBuilds
from app.optimize.build_tasks import Search
from app.optimize.melee_builds import MeleeSearch


def gun_kept(stored: WeaponBuilds, task: Search) -> SearchedBuild | None:
    """The build `task` searched in `stored`; None when the file has none (a what-if, an
    element ranked lower, a file made before G108)."""
    recommended = (
        task.kind == "combat" and task.faction is None and not task.single_target and not task.frame
    )
    for v in stored.variants:
        if v.element != task.bonus:
            continue
        if task.kind == "max":
            return _of(v.max)
        if task.kind == "primer":
            return _of(v.primer)
        if task.single_target:
            return _of(v.single_target)
        if task.frame:
            return _of(v.frame)
        if task.faction is not None:
            return _of(v.factions.get(task.faction))
        return _of(v.recommended)
    row = next((r for r in stored.elements if r.element == task.bonus), None)
    return row.recommended if recommended and row else None


def gun_builds(stored: WeaponBuilds) -> list[SearchedBuild]:
    """Every searched build in `stored`, once each, in file order."""
    out: list[SearchedBuild] = []
    for v in stored.variants:
        for b in (v.recommended, v.max, v.primer, v.single_target, v.frame, *v.factions.values()):
            if (s := _of(b)) is not None and s not in out:
                out.append(s)
    return out


def melee_kept(stored: MeleeWeaponBuilds, task: MeleeSearch) -> SearchedBuild | None:
    for b in stored.builds:
        if (b.mode, b.element, b.faction, b.single_target) == (
            task.mode,
            task.bonus,
            task.faction,
            task.single_target,
        ):
            return _of(b)
    if task.faction is not None or task.single_target:
        return None
    rows = (r for r in stored.elements if (r.mode, r.element) == (task.mode, task.bonus))
    row = next(rows, None)
    return row.recommended if row else None


def _of(b: Build | MeleeBuild | None) -> SearchedBuild | None:
    if b is None or b.status == "what_if":
        return None
    return SearchedBuild(
        mods=b.mods,
        exilus=b.exilus,
        arcane=b.arcane,
        perks=b.perks,
        status=b.status,
        evaluations=b.evaluations,
        budget_capped=b.budget_capped,
    )
