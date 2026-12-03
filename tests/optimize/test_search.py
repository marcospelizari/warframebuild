import pytest

from app.domain.mods.effects import Support
from app.domain.weapons.headshot import Head
from app.gamedata.models import Effects, Mod
from app.gamedata.store import GameData
from app.optimize.fight.loadout import loadout
from app.optimize.scoring.objectives import max_score
from app.optimize.search import Option, Result, climb, rounded, search

NONE = Effects(support=Support.FULL, effects=[], unparsed=[])
LEX = (
    "Hornet Strike",
    "Barrel Diffusion",
    "Pistol Gambit",
    "Target Cracker",
    "Heated Charge",
    "Deep Freeze",
    "Pathogen Rounds",
    "Convulsion",
    "Galvanized Shot",
    "Augur Pact",
)


def _run(data: GameData, names: tuple[str, ...], budget: int) -> Result:
    by_name = {m.name: m for m in data.mods.mods}
    lex = next(w for w in data.weapons if w.name == "Lex Prime")
    head = Head(data.reference_head.multiplier, critical=data.reference_head.critical)

    def score(
        mods: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        lo = loadout(lex, mods, form="normal", sets=data.set_by_id, exilus=exilus)
        return max_score(lo, head, data.status_rules), 0.0

    return search([by_name[n] for n in names], score, budget)


def test_small_pool_is_searched_exhaustively(gamedata: GameData) -> None:
    """10 mods: at most 1,023 sets x 3 element pairings fit the budget."""
    result = _run(gamedata, LEX, 5_000)
    assert result.status == "optimal"
    assert len(result.mods) == 8


def test_heuristic_finds_the_exhaustive_best_on_a_small_pool(gamedata: GameData) -> None:
    best = _run(gamedata, LEX, 5_000)
    found = _run(gamedata, LEX, 3_000)  # below 1,023 x 3: heuristic mode
    assert found.status == "best_found"
    assert rounded(found.score) == rounded(best.score)
    assert {m.name for m in found.mods} == {m.name for m in best.mods}


def test_family_members_never_share_a_build(gamedata: GameData) -> None:
    result = _run(gamedata, ("Target Cracker", "Primed Target Cracker", "Pistol Gambit"), 5_000)
    names = {m.name for m in result.mods}
    assert not {"Target Cracker", "Primed Target Cracker"} <= names


def test_budget_ends_the_search(gamedata: GameData) -> None:
    result = _run(gamedata, LEX, 40)
    assert result.status == "best_found"
    assert result.evaluations == 40


def test_search_is_deterministic(gamedata: GameData) -> None:
    a, b = _run(gamedata, LEX, 3_000), _run(gamedata, LEX, 3_000)
    assert [m.unique_name for m in a.mods] == [m.unique_name for m in b.mods]
    assert a.score == b.score


def test_ninth_mod_goes_to_the_exilus_slot() -> None:
    """Synthetic score: every mod adds 1; only exilus-capable mods may take slot 9."""

    def mod(i: int, exilus: bool) -> Mod:
        return Mod.model_construct(unique_name=f"m{i}", family=None, exilus=exilus, effects=NONE)

    pool = [mod(i, exilus=i == 0) for i in range(10)]
    result = search(pool, lambda mods, ex, picks: (len(mods) + (ex is not None), 0.0), 5_000)
    assert result.status == "optimal"
    assert result.score == 9
    assert result.exilus is not None and result.exilus.unique_name == "m0"


def test_without_exilus_capable_mods_eight_slots(gamedata: GameData) -> None:
    def mod(i: int) -> Mod:
        return Mod.model_construct(unique_name=f"m{i}", family=None, exilus=False, effects=NONE)

    result = search(
        [mod(i) for i in range(10)], lambda mods, ex, picks: (float(len(mods)), 0.0), 5_000
    )
    assert result.score == pytest.approx(8)
    assert result.exilus is None


def test_choice_slots_are_searched() -> None:
    """Synthetic: two slots, the score adds the option values."""

    class Pick:
        def __init__(self, name: str, value: float) -> None:
            self.name, self.value = name, value

    a, b, c = Pick("a", 1), Pick("b", 3), Pick("c", 2)

    def score(mods: list[Mod], ex: Mod | None, picks: tuple[Option, ...]) -> tuple[float, float]:
        return sum(p.value for p in picks if isinstance(p, Pick)), 0.0

    result = search([], score, 5_000, [[None, a, b], [None, c]])
    assert result.status == "optimal"
    assert result.picks == (b, c)
    heuristic = search([], score, 3, [[None, a, b], [None, c]])
    assert heuristic.status == "best_found"


def test_starts_reach_a_pair_that_one_mod_moves_cannot(monkeypatch: pytest.MonkeyPatch) -> None:
    """The primer's Viral needs Toxin and Cold together: either alone scores less than the
    plain build, so the climb from empty never adds them (G49)."""
    monkeypatch.setattr(climb, "JOINT_MOVES", 0)  # no pair moves
    mods = [
        Mod.model_construct(unique_name=n, name=n, family=None, exilus=False, effects=NONE)
        for n in ("toxin", "cold", "status")
    ]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        names = {m.name for m in regular}
        pair = {"toxin", "cold"} <= names
        return (5.0 if pair else -1.0 * len(names & {"toxin", "cold"})) + ("status" in names), 0.0

    plain = search(mods, score, budget=20)  # under the exhaustive size (24): a local climb
    assert plain.status == "best_found" and {m.name for m in plain.mods} == {"status"}
    seeded = search(mods, score, budget=20, starts=[mods[:2]])
    assert {m.name for m in seeded.mods} == {"toxin", "cold", "status"}
    monkeypatch.undo()
    paired = search(mods, score, budget=20)  # a pair move: both adds in one step
    assert {m.name for m in paired.mods} == {"toxin", "cold", "status"}


def test_equal_scores_go_to_the_higher_tie_break() -> None:
    """G32: equal kill times go to more damage at the killing event, not the mod name."""
    mods = [
        Mod.model_construct(unique_name=n, name=n, family=None, exilus=False, effects=NONE)
        for n in ("a", "b")
    ]

    def score(mods: list[Mod], ex: Mod | None, picks: tuple[Option, ...]) -> tuple[float, float]:
        names = {m.name for m in mods}
        return (1.0, 0.5 if names == {"b"} else 0.0) if len(names) == 1 else (0.0, 0.0)

    assert [m.name for m in search(mods, score, 5_000).mods] == ["b"]


def test_joint_move_reaches_an_option_that_pays_only_beside_a_mod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """G102: an arcane that needs a mod it triggers on (Melee Influence and an Electricity
    mod): the arcane alone and the mod alone each score less, so one-move steps stop."""

    class Pick:
        def __init__(self, name: str) -> None:
            self.name = name

    doughty, influence = Pick("doughty"), Pick("influence")
    mods = [
        Mod.model_construct(unique_name=n, name=n, family=None, exilus=False, effects=NONE)
        for n in ("shock", *(f"f{i}" for i in range(9)))
    ]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        names = {m.name for m in regular}
        fillers = sum(1 + int(n[1:]) / 100 for n in names if n.startswith("f"))
        shock = "shock" in names
        arcane = 2.0 if picks[0] is doughty else 4.0 * shock  # influence: only with shock
        return fillers + 0.5 * shock + arcane, 0.0

    slots = [[doughty, influence]]
    best = search(mods, score, 20_000, slots)
    assert best.status == "optimal" and best.picks == (influence,)
    found = search(mods, score, 3_000, slots)  # below the exhaustive size: a local climb
    assert found.status == "best_found"
    assert found.picks == (influence,) and "shock" in {m.name for m in found.mods}
    assert rounded(found.score) == rounded(best.score)
    monkeypatch.setattr(climb, "JOINT_MOVES", 0)  # one-move steps only
    monkeypatch.setattr(climb.Climb, "option_climbs", lambda self: None)
    plain = search(mods, score, 3_000, slots)
    assert plain.picks == (doughty,) and plain.score < found.score


def test_option_climbs_escape_an_option_that_wins_early(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """G107: Exposure wins the first step, so the climb fills for it; Influence pays only
    with two Shock mods, and one mod move beside the arcane change scores less."""

    class Pick:
        def __init__(self, name: str) -> None:
            self.name = name

    exposure, influence = Pick("exposure"), Pick("influence")
    mods = [
        Mod.model_construct(unique_name=n, name=n, family=None, exilus=False, effects=NONE)
        for n in ("s1", "s2", *(f"f{i}" for i in range(9)))
    ]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        names = {m.name for m in regular}
        fillers = sum(1 + int(n[1:]) / 100 for n in names if n.startswith("f"))
        shocks = len(names & {"s1", "s2"}) * (3.0 if picks[0] is influence else -0.5)
        return fillers + shocks + 3.0 * (picks[0] is exposure), 0.0

    slots = [[None, exposure, influence]]
    best = search(mods, score, 20_000, slots)
    assert best.status == "optimal" and best.picks == (influence,)
    found = search(mods, score, 3_000, slots)
    assert found.status == "best_found" and found.evaluations <= 3_000
    assert found.picks == (influence,) and rounded(found.score) == rounded(best.score)
    monkeypatch.setattr(climb.Climb, "option_climbs", lambda self: None)
    plain = search(mods, score, 3_000, slots)
    assert plain.picks == (exposure,) and plain.score < found.score


def test_option_climbs_keep_to_the_budget() -> None:
    class Pick:
        def __init__(self, name: str) -> None:
            self.name = name

    mods = [
        Mod.model_construct(
            unique_name=f"m{i}", name=f"m{i}", family=None, exilus=False, effects=NONE
        )
        for i in range(12)
    ]
    slots = [[None, *(Pick(f"a{i}") for i in range(6))]]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        return len(regular) + (picks[0] is not None), 0.0

    for budget in (50, 400, 2_000):
        found = search(mods, score, budget, slots)
        assert found.status == "best_found" and found.evaluations <= budget
        assert found.budget_capped == (found.evaluations == budget)  # G108
    assert found.score == 9 and not found.budget_capped
    assert search(mods, score, 50, slots).budget_capped
