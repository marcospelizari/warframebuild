"""Which weapons a build-all run searches, gates or copies, and in what order."""

from pathlib import Path

from app.gamedata.release import MELEE
from app.gamedata.store import GameData
from app.optimize.melee.builds import modes
from app.pipeline import melee_inputs, release_writer, triage
from app.pipeline.gun_inputs import INPUTS, gun_keys
from app.pipeline.melee_inputs import melee_keys


def triage_all(
    previous: Path | None,
    data: GameData,
    key: release_writer.Key,
    keys: dict[str, str],
    mkeys: dict[str, str],
) -> tuple[triage.Triage, triage.Triage]:
    old = triage.manifest(previous)
    # a release made before G108 records no search version: its search counts as unchanged
    same = old.get("search_version", key.search) == key.search
    changed = triage.changed_reason(old, key.dataset, key.reference, key.budget)
    gun_code, melee_code = old.get("calculator_version"), old.get("melee_calculator_version")
    before = gun_keys(data, gun_code, key.budget, key.rivens) if isinstance(gun_code, str) else None
    mbefore = melee_keys(data, melee_code, key.budget) if isinstance(melee_code, str) else None
    guns = triage.triage(previous, keys, before, INPUTS, "builds", same, changed)
    melee = triage.triage(previous, mkeys, mbefore, melee_inputs.INPUTS, MELEE, same, changed)
    return guns, melee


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
