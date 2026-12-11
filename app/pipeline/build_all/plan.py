"""Which weapons a build-all run searches, gates or copies, and in what order."""

from pathlib import Path

from app.gamedata.release import MELEE
from app.gamedata.store import GameData
from app.optimize.melee.builds import modes
from app.pipeline import melee_inputs, release_writer, stored, triage
from app.pipeline.gun_inputs import INPUTS, PARTS, Parts, fitting, gun_keys
from app.pipeline.kept import gun_builds
from app.pipeline.melee_inputs import melee_keys


def triage_all(
    previous: Path | None,
    data: GameData,
    key: release_writer.Key,
    keys: dict[str, str],
    mkeys: dict[str, str],
    parts: Parts | None = None,
) -> tuple[triage.Triage, triage.Triage]:
    """`parts`: this run's gun key parts; with the previous release's, a gun whose game data
    changed only in mods and arcanes its stored builds do not use is targeted (G170)."""
    old = triage.manifest(previous)
    # a release made before G108 records no search version: its search counts as unchanged
    same = old.get("search_version", key.search) == key.search
    changed = triage.changed_reason(old, key.dataset, key.reference, key.budget)
    gun_code, melee_code = old.get("calculator_version"), old.get("melee_calculator_version")
    before = gun_keys(data, gun_code, key.budget, key.rivens) if isinstance(gun_code, str) else None
    mbefore = melee_keys(data, melee_code, key.budget) if isinstance(melee_code, str) else None
    guns = triage.triage(previous, keys, before, INPUTS, "builds", same, changed)
    melee = triage.triage(previous, mkeys, mbefore, melee_inputs.INPUTS, MELEE, same, changed)
    calculator = old.get("calculator_version") == key.calculator
    if previous is not None and parts is not None and same and calculator:
        _target(guns, previous, data, parts)
    return guns, melee


def _target(guns: triage.Triage, previous: Path, data: GameData, parts: Parts) -> None:
    """Guns searched for changed game data whose shared and own inputs are the same and whose
    stored builds use no changed or removed mod or arcane: searched from those builds with
    each changed mod and arcane that fits put in (G170). A gun's own stats, an enemy, a
    faction or a stored build's own mod changed: searched in full."""
    try:
        old = Parts.model_validate_json((previous / PARTS).read_bytes())
    except (OSError, ValueError):
        return  # a release made before G170
    if old.shared != parts.shared:
        return
    changed = {n for n, h in parts.items.items() if old.items.get(n) != h}
    gone = set(old.items) - set(parts.items)
    for slug, reason in sorted(guns.searched.items()):
        if reason != triage.GAME_DATA or old.guns.get(slug) != parts.guns.get(slug):
            continue
        if not (previous / "builds" / f"{slug}.json").is_file():
            continue
        builds = gun_builds(stored.read(previous, slug))
        used = {n for b in builds for n in (*b.mods, b.exilus, b.arcane) if n is not None}
        if used & (changed | gone):
            continue
        guns.searched[slug] = triage.TARGETED
        guns.targeted[slug] = frozenset(fitting(data, data.weapon_by_slug[slug]) & changed)


def slowest_first(data: GameData, slugs: list[str]) -> list[str]:
    """Weapons with a bonus element (one Recommended search per element) first, then
    Incarnon guns and melee with two modes, then the rest: a long one never runs alone at the
    end of the run."""
    melee = {w.slug: w for w in data.melee}

    def key(slug: str) -> tuple[bool, bool, str]:
        if slug in melee:
            m = melee[slug]
            return (m.bonus_element is None, len(modes(m)) == 1, slug)
        w = data.weapon_by_slug[slug]
        return (w.bonus_element is None, w.unique_name not in data.incarnon_by_id, slug)

    return sorted(slugs, key=key)
