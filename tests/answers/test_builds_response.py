"""A gun's stored builds as the /builds answer: every stored field carried, each build scored."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.answers.builds_response import expand
from app.gamedata.builds import WeaponBuilds
from app.gamedata.release import Release
from app.gamedata.store import GameData
from tests.conftest import Built

GUN = "Soma Prime"


@dataclass(frozen=True)
class _Stored(Release):
    """A release whose builds come from the session's search, not from a folder."""

    stored: WeaponBuilds | None = None

    def builds(self, slug: str) -> WeaponBuilds:
        assert self.stored is not None and slug == self.stored.slug
        return self.stored


def _answer(gamedata: GameData, built: Built) -> tuple[WeaponBuilds, Any]:
    stored = built(GUN, 20)
    release = _Stored(Path("/nonexistent"), "rel", "hash", stored=stored)
    return stored, json.loads(expand(gamedata, release, stored.slug))


def test_every_stored_build_is_carried_with_its_fields(gamedata: GameData, built: Built) -> None:
    stored, answer = _answer(gamedata, built)
    assert (answer["release"], answer["dataset_hash"]) == ("rel", "hash")
    (variant,) = answer["variants"]
    (v,) = stored.variants
    for name, b in (("max", v.max), ("recommended", v.recommended)):
        shown = variant[name]
        for field in ("status", "search_scope", "evaluations", "score", "without"):
            assert shown[field] == getattr(b, field), (name, field)
        assert shown["build"]["weapon"]["slug"] == stored.slug  # scored by `build_response`
    assert set(variant["factions"]) == set(v.factions)
    for faction, b in v.factions.items():
        assert variant["factions"][faction]["score"] == b.score


def test_the_primer_tab_is_only_for_good_primers(gamedata: GameData, built: Built) -> None:
    """No `primers.json` in this release: Soma Prime is not a good primer."""
    _, answer = _answer(gamedata, built)
    assert answer["good_primer"] is False
    assert all(v["primer"] is None for v in answer["variants"])
