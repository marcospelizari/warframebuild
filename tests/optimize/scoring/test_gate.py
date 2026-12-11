from collections.abc import Callable

import pytest

from app.domain.damage.damage_type import DamageType
from app.domain.mods.effects import Effect, Stat, Support
from app.gamedata.builds import SearchedBuild
from app.gamedata.models import Arcane, Effects, Mod
from app.optimize.scoring import gate
from app.optimize.scoring.gate import searched, settle
from app.optimize.search import Option, Result, rounded, search

NONE = Effects(support=Support.FULL, effects=[], unparsed=[])


class Pick:
    def __init__(self, name: str) -> None:
        self.name = name


def _mod(name: str, element: DamageType | None = None) -> Mod:
    effects = NONE
    if element is not None:
        effect = Effect(stat=Stat.ELEMENT, value=0.9, damage_type=element)
        effects = Effects(support=Support.FULL, effects=[effect], unparsed=[])
    return Mod.model_construct(
        unique_name=name, name=name, family=None, exilus=False, effects=effects
    )


Scorer = Callable[[list[Mod], Mod | None, tuple[Option, ...]], tuple[float, float]]


def _fillers(scale: float = 1.0) -> tuple[list[Mod], Scorer]:
    """Twelve fillers, each worth a little less than the one before."""
    mods = [_mod(f"f{i:02}") for i in range(12)]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        return scale * sum(2 - int(m.name[1:]) / 100 for m in regular), 0.0

    return mods, score


def _kept(r: Result, **update: object) -> SearchedBuild:
    return searched(r).model_copy(update=update)


def test_a_build_no_probe_beats_is_kept_with_the_new_score() -> None:
    mods, score = _fillers()
    first = search(mods, score, 3_000)
    assert first.status == "best_found" and not first.budget_capped
    _, doubled = _fillers(2.0)  # a code change that moves every score, not the best build
    kept = settle(mods, doubled, 3_000, (), (), _kept(first))
    assert kept.kept and kept.probes > 0
    assert [m.name for m in kept.mods] == [m.name for m in first.mods]
    assert rounded(kept.score) == rounded(2 * first.score)
    assert kept.evaluations == first.evaluations  # the stored search's, not the gate's


def test_a_tie_after_rounding_keeps_the_build() -> None:
    """g07 scores as f07 up to float noise: the search takes f07 (names first), a stored
    build with g07 is kept, not searched again."""
    mods, base = _fillers()
    twin = _mod("g07")

    def tied(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        value, tie = base([m for m in regular if m is not twin], exilus, picks)
        return value + (1.93 + 1e-13 if twin in regular else 0.0), tie

    pool = [*mods, twin]
    best = search(pool, tied, 3_000)
    assert "f07" in [m.name for m in best.mods]
    other = _kept(best, mods=[("g07" if m.name == "f07" else m.name) for m in best.mods])
    held = settle(pool, tied, 3_000, (), (), other)
    assert held.kept and "g07" in [m.name for m in held.mods]


def test_a_better_neighbour_searches_again_from_the_kept_build() -> None:
    mods, score = _fillers()
    first = search(mods, score, 3_000)
    worse = _kept(first, mods=[m.name for m in first.mods[:-1]] + ["f11"])
    again = settle(mods, score, 3_000, (), (), worse)
    assert not again.kept and again.probes > 0
    assert rounded(again.score) == rounded(first.score)


def test_optimal_and_unknown_builds_are_searched_without_probes() -> None:
    mods, score = _fillers()
    first = search(mods, score, 3_000)
    for kept in (
        _kept(first, status="optimal"),
        _kept(first, mods=[*(m.name for m in first.mods[:-1]), "gone"]),
        _kept(first, arcane="/Lotus/Gone"),
    ):
        again = settle(mods, score, 3_000, (), (), kept)
        assert not again.kept and again.probes == 0


def test_probes_that_run_out_of_budget_search() -> None:
    mods, score = _fillers()
    first = search(mods, score, 3_000)
    again = settle(mods, score, 50, (), (), _kept(first))
    assert not again.kept and again.budget_capped


def _elements() -> tuple[list[Mod], Scorer, list[Mod]]:
    """Heat + Electricity is good; Toxin + Cold (Viral) is better, but either alone costs
    more than any filler swap, so no single, joint or pair move of the climb reaches it."""
    heat, elec = _mod("heat", DamageType.HEAT), _mod("elec", DamageType.ELECTRICITY)
    toxin, cold = _mod("toxin", DamageType.TOXIN), _mod("cold", DamageType.COLD)
    fillers = [_mod(f"f{i:02}") for i in range(40)]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        names = {m.name for m in regular}
        value = sum(1 - int(n[1:]) / 1000 for n in names if n.startswith("f"))
        value += 3.0 * ({"heat", "elec"} <= names)
        value += 5.0 * ({"toxin", "cold"} <= names) - 4.0 * (len(names & {"toxin", "cold"}) == 1)
        return value, 0.0

    stored = [*fillers[:6], heat, elec]
    return [heat, elec, toxin, cold, *fillers], score, stored


def test_an_element_pair_probe_finds_a_combined_element(monkeypatch: pytest.MonkeyPatch) -> None:
    pool, score, stored = _elements()
    kept = SearchedBuild(
        mods=[m.name for m in stored],
        exilus=None,
        arcane=None,
        perks=[],
        status="best_found",
        evaluations=1,
    )
    again = settle(pool, score, 20_000, (), (), kept)
    assert not again.kept
    assert {"toxin", "cold"} <= {m.name for m in again.mods}
    monkeypatch.setattr(gate, "element_probes", lambda c, state: iter(()))
    assert settle(pool, score, 20_000, (), (), kept).kept  # the climb's own moves miss it


def test_an_arcane_with_an_element_mod_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Influence pays only beside Electricity; Electricity alone costs more than any filler
    swap."""
    influence = Pick("influence")
    elec = _mod("elec", DamageType.ELECTRICITY)
    fillers = [_mod(f"f{i:02}") for i in range(40)]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        names = {m.name for m in regular}
        value = sum(1 - int(n[1:]) / 1000 for n in names if n.startswith("f"))
        shock = "elec" in names
        return value - 2.0 * shock + 4.0 * (shock and picks[0] is influence), 0.0

    kept = SearchedBuild(
        mods=[f"f{i:02}" for i in range(8)],
        exilus=None,
        arcane=None,
        perks=[],
        status="best_found",
        evaluations=1,
    )
    pool, slots = [elec, *fillers], [[None, influence]]
    found = settle(pool, score, 20_000, slots, (), kept)
    assert not found.kept and found.picks == (influence,)
    monkeypatch.setattr(gate, "element_probes", lambda c, state: iter(()))
    assert settle(pool, score, 20_000, slots, (), kept).kept


def test_the_gate_is_deterministic() -> None:
    pool, score, stored = _elements()
    kept = SearchedBuild(
        mods=[m.name for m in stored[:-1]] + ["f39"],
        exilus=None,
        arcane=None,
        perks=[],
        status="best_found",
        evaluations=1,
    )
    runs = [gate.gate(pool, score, 20_000, (), kept) for _ in range(2)]
    assert runs[0][2] == runs[1][2] > 0
    a, b = (settle(pool, score, 20_000, (), (), kept) for _ in range(2))
    assert a == b


def _trio() -> tuple[list[Mod], Scorer]:
    """Twelve fillers and three mods worth 100 only all together: no climb from the empty
    build reaches them, one from a stored build holding them does."""
    fillers, fill = _fillers()
    trio = [_mod(f"t{i}") for i in range(3)]

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        rest = [m for m in regular if m not in trio]
        bonus = 100.0 if all(m in regular for m in trio) else 0.0
        return fill(rest, exilus, picks)[0] + bonus, 0.0

    return [*fillers, *trio], score


def _stored(*mods: str) -> SearchedBuild:
    return SearchedBuild(
        mods=list(mods), exilus=None, arcane=None, perks=[], status="best_found", evaluations=1
    )


def test_a_search_climbs_from_its_seeds_first() -> None:
    """G119: a fresh search misses the trio; seeded with a stored build holding it, the
    search ends above that build, the fillers added around it."""
    pool, score = _trio()
    assert search(pool, score, 3_000).score < 100
    found = settle(pool, score, 3_000, (), (), None, [_stored("t0", "t1", "t2")])
    assert {"t0", "t1", "t2"} <= {m.name for m in found.mods}
    assert found.score > 100 + 2 * 4  # five fillers beside the trio
    assert not found.kept


def test_seeds_keep_their_mods_still_in_the_pool_once_each() -> None:
    pool, _ = _trio()
    seeds = [_stored("t0", "gone"), _stored("gone"), _stored("t0", "gone")]
    assert gate.seeded(pool, (), seeds) == [([pool[12]], ())]


def test_a_search_cut_short_never_ends_below_its_seed() -> None:
    """G120: a budget too small to climb from the seed still returns the seed."""
    pool, score = _trio()
    seed = _stored("t0", "t1", "t2", "f00")
    found = settle(pool, score, 2, (), (), None, [seed])
    assert found.budget_capped
    assert {m.name for m in found.mods} == {"t0", "t1", "t2", "f00"}
    assert found.score == pytest.approx(score(found.mods, None, ())[0])


def test_a_seed_that_breaks_the_rules_is_never_kept() -> None:
    """A family rule added after the release: a stored build with two mods of one family is
    not returned, however high it scores."""
    pool, trio = _trio()
    pool = [m.model_copy(update={"family": "t"}) if m.name in ("t0", "t1") else m for m in pool]
    by_name = {m.name: m for m in _trio()[0]}

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        return trio([by_name[m.name] for m in regular], exilus, picks)

    assert score([m for m in pool if m.name in ("t0", "t1", "t2")], None, ())[0] >= 100
    found = settle(pool, score, 2, (), (), None, [_stored("t0", "t1", "t2", "f00")])
    assert not {"t0", "t1"} <= {m.name for m in found.mods}
    assert found.score < 100


def _new() -> tuple[list[Mod], Scorer]:
    """The fillers and a new mod worth 50 beside them."""
    fillers, fill = _fillers()
    new = _mod("new")

    def score(
        regular: list[Mod], exilus: Mod | None, picks: tuple[Option, ...]
    ) -> tuple[float, float]:
        rest = [m for m in regular if m is not new]
        return fill(rest, exilus, picks)[0] + (50.0 if new in regular else 0.0), 0.0

    return [*fillers, new], score


def test_a_changed_mod_goes_into_the_stored_build_in_place_of_its_least_useful() -> None:
    """G170: a full stored build takes the changed mod in place of its weakest filler."""
    pool, score = _new()
    stored = _stored(*(f"f{i:02}" for i in range(8)))
    (start,) = gate.placed(pool, score, 3_000, (), stored, frozenset({"new", "gone"}))
    assert sorted(m.name for m in start[0]) == [*(f"f{i:02}" for i in range(7)), "new"]
    assert gate.placed(pool, score, 3_000, (), _stored("gone"), frozenset({"new"})) == []


def test_a_changed_arcane_takes_the_stored_build_s_arcane() -> None:
    pool, score = _new()
    old, changed = (Arcane.model_construct(unique_name=n, name=n) for n in ("a0", "a1"))
    stored = _stored("f00").model_copy(update={"arcane": "a0"})
    (start,) = gate.placed(pool, score, 3_000, [[old, changed]], stored, frozenset({"a1"}))
    assert start == ([pool[0]], (changed,))


def test_a_search_with_changed_mods_never_ends_below_its_seed() -> None:
    pool, score = _new()
    stored = _stored(*(f"f{i:02}" for i in range(8)))
    found = settle(pool, score, 3_000, (), (), None, [stored], frozenset({"new"}))
    assert "new" in {m.name for m in found.mods}
    assert found.score >= score([m for m in pool if m.name in stored.mods], None, ())[0]
