from collections.abc import Sequence
from dataclasses import replace
from math import comb

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.effects import Effect, Stat, Trigger, When
from app.gamedata.models import Arcane, Mod, Perk, Weapon
from app.gamedata.store import GameData
from app.optimize.scoring import searches
from app.optimize.scoring.gate import searched
from app.optimize.scoring.searches import best_combat, best_max, choices, combat_mods
from app.optimize.search import Result


def _weapon(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


class _Seen(Exception):
    """The spied search's first call was seen."""


def _banes(data: GameData, faction: str | None) -> set[str]:
    mods = combat_mods(data, _weapon(data, "Soma Prime"), faction)
    return {m.name for m in mods if "Bane" in m.name}


def test_faction_mods_only_in_their_own_faction_build(gamedata: GameData) -> None:
    assert _banes(gamedata, None) == set()
    grineer = _banes(gamedata, "Grineer")
    assert grineer and all("Grineer" in n for n in grineer)


def test_choice_slots_hold_the_arcane_and_one_per_evo_tier(gamedata: GameData) -> None:
    soma = _weapon(gamedata, "Soma Prime")
    arcanes, *tiers = choices(gamedata, soma)
    assert arcanes[0] is None
    assert all(isinstance(a, Arcane) and a.category == "primary" for a in arcanes[1:])
    assert len(tiers) == 3  # EVO 2-4
    for tier in tiers:
        assert tier[0] is None
        assert all(isinstance(p, Perk) and p.effects.support != "unsupported" for p in tier[1:])
    names = {p.name for t in tiers for p in t[1:] if p}
    assert "Fortifying Bloodshed" in names  # partial: its +10 Base Damage counts (G102)
    assert "Fresh Havoc" in names  # on-reload stacks (G115)
    assert "Kinetic Battle" not in names  # no damage effects


def test_guns_without_incarnon_have_only_the_arcane_slot(gamedata: GameData) -> None:
    assert len(choices(gamedata, _weapon(gamedata, "Rubico Prime"))) == 1


def test_combat_search_runs_within_its_budget(gamedata: GameData) -> None:
    """The budget holds per pass; Rubico Prime can pick a kill-stack arcane, so it runs the
    kill-times passes (G155)."""
    result = best_combat(gamedata, _weapon(gamedata, "Rubico Prime"), "Grineer", budget=30)
    assert result.status == "best_found"
    assert result.evaluations % 30 == 0 and 30 < result.evaluations <= searches.PASSES * 30
    assert result.score > 0


def test_max_search_climbs_from_each_element_pair(
    gamedata: GameData, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Sequence[Sequence[Mod]]] = []

    def spy(*args: object) -> None:
        starts = args[5]  # search_build(weapon, mods, score, budget, slots, starts, ...)
        assert isinstance(starts, list)
        seen.append(starts)
        raise _Seen

    monkeypatch.setattr(searches, "search_build", spy)
    with pytest.raises(_Seen):
        best_max(gamedata, _weapon(gamedata, "Soma Prime"))
    (starts,) = seen
    pairs = [frozenset(e.damage_type for m in s for e in m.effects.effects) for s in starts]
    assert pairs and all(len(p) == 2 for p in pairs)
    assert frozenset().union(*pairs) == {
        DamageType.HEAT,
        DamageType.COLD,
        DamageType.TOXIN,
        DamageType.ELECTRICITY,
    }
    assert len(set(pairs)) == len(pairs) == comb(4, 2)  # every pair once


def test_a_set_bonus_kill_trigger_takes_the_kill_schedule(gamedata: GameData) -> None:
    """A kill-triggered set bonus: the search ranks at kill-time passes, not a full clump
    per build."""
    w = _weapon(gamedata, "Lex Prime")
    mod = next(m for m in gamedata.mods.mods if m.name == "Carnis Stinger")
    assert mod.mod_set is not None
    assert not searches._kill_stacks(gamedata, w, [mod], [[None]])
    kill = Effect(stat=Stat.DAMAGE, value=0.1, when=When(trigger=Trigger.ON_KILL))
    s = gamedata.set_by_id[mod.mod_set]
    bonuses = [b.model_copy(update={"effects": [kill]}) for b in s.bonuses]
    sets = [x.model_copy(update={"bonuses": bonuses}) if x is s else x for x in gamedata.mods.sets]
    data = replace(gamedata, mods=gamedata.mods.model_copy(update={"sets": sets}))
    assert searches._kill_stacks(data, w, [mod], [[None]])


def test_a_search_never_ends_below_a_stored_build_at_its_own_kill_times(
    gamedata: GameData, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The passes' winner is picked at its own kill times; a stored build that ranks higher
    at its own is returned instead (the per-pass floor holds only at a pass's kill times)."""
    rubico = _weapon(gamedata, "Rubico Prime")
    good = best_combat(gamedata, rubico, "Grineer", budget=30)
    poor = replace(good, mods=good.mods[:1], exilus=None, kept=False)

    def stuck(*args: object, **kwargs: object) -> Result:
        return poor  # every pass ends on a weak build

    monkeypatch.setattr(searches, "search_build", stuck)
    alone = best_combat(gamedata, rubico, "Grineer", budget=30)
    assert alone.mods == poor.mods and alone.score < good.score
    floored = best_combat(gamedata, rubico, "Grineer", budget=30, seeds=[searched(good)])
    assert (floored.mods, floored.exilus, floored.picks) == (good.mods, good.exilus, good.picks)
    assert floored.score == pytest.approx(good.score)
    assert floored.status == "best_found" and not floored.kept
