from dataclasses import replace

from app.domain.mods.effects import Effect, Operation, Stat, When
from app.gamedata.models import Weapon
from app.gamedata.store import GameData
from app.optimize.build_tasks import Search, SearchKind, run
from app.optimize.builds import weapon_builds
from app.optimize.scoring.frame_build import frame_conditions, frame_met
from app.optimize.scoring.objectives import combat_objective
from app.optimize.scoring.searches import build_loadout

BUDGET = 20
PERK = "Guardian's Might"


def _gun(data: GameData, name: str) -> Weapon:
    return next(w for w in data.weapons if w.name == name)


def _with_frame_perk(data: GameData) -> GameData:
    """Paris Prime's Guardian's Might with its Overshields line as parsed since G115c (the
    frozen data predates it)."""
    framed = Effect(
        stat=Stat.DAMAGE, value=74.0, operation=Operation.BASE, when=When(frame="Overshields")
    )
    out = []
    for i in data.incarnon:
        if i.name == "Paris Prime":
            perks = [
                p.model_copy(
                    update={
                        "effects": p.effects.model_copy(
                            update={"effects": [*p.effects.effects, framed]}
                        )
                    }
                )
                if p.name == PERK
                else p
                for p in i.perks
            ]
            i = i.model_copy(update={"perks": perks})
        out.append(i)
    return replace(data, incarnon=out)


def test_frame_met_is_kept_per_data(gamedata: GameData) -> None:
    met = frame_met(gamedata)
    assert frame_met(gamedata) is met and met.frame and frame_met(met) is met
    assert met.mods is gamedata.mods and met.incarnon is gamedata.incarnon


def test_gun_with_a_frame_perk_gets_a_frame_build(gamedata: GameData) -> None:
    """G118: one extra search with the frame conditions met; Recommended stays the search
    on the data without them."""
    data = _with_frame_perk(gamedata)
    paris = _gun(data, "Paris Prime")
    assert frame_conditions(data, paris) == ["Sprint Speed 1.2 or Higher", "Overshields"]
    [v] = weapon_builds(data, paris, BUDGET).variants
    assert v.frame is not None
    assert v.frame == run(data, paris, Search(SearchKind.COMBAT, None, frame=True), BUDGET).build
    assert v.recommended == run(gamedata, paris, Search(SearchKind.COMBAT, None), BUDGET).build
    assert frame_conditions(data, paris, [PERK]) == ["Overshields"]


def test_frame_perk_counts_only_with_the_condition_met(gamedata: GameData) -> None:
    data = _with_frame_perk(gamedata)
    paris = _gun(data, "Paris Prime")
    serration = next(m for m in data.mods.mods if m.name == "Serration")

    def score(d: GameData) -> float:
        perk = next(p for p in d.incarnon_by_id[paris.unique_name].perks if p.name == PERK)
        return combat_objective(d)(build_loadout(d, paris, [serration], None, [None, perk]))

    assert score(frame_met(data)) > score(data) == score(gamedata)


def test_gun_without_a_frame_perk_gets_none(gamedata: GameData) -> None:
    soma = _gun(gamedata, "Soma Prime")
    assert frame_conditions(gamedata, soma) == []
    [v] = weapon_builds(gamedata, soma, BUDGET).variants
    assert v.frame is None
