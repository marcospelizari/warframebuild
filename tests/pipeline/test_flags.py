import math
from pathlib import Path

import pytest

from app.domain.enemies.combat import CAP_S
from app.domain.enemies.crowd import MAX_PRIMED
from app.gamedata.builds import Build, WeaponBuilds
from app.gamedata.store import GameData
from app.pipeline import flags
from app.pipeline.flags import Flagged, Row, RowKind, check, crowd_ratios, rows
from app.pipeline.publish import dump
from tests.conftest import Built

_BUILD: dict[str, object] = {
    "mods": [],
    "exilus": None,
    "arcane": None,
    "perks": [],
    "score": 1.0,
    "status": "best_found",
    "search_scope": [],
    "evaluations": 1,
    "forma": None,
    "costs": {},
}


def _row(
    slug: str, score: float, kind: RowKind = RowKind.FACTION, ratio: float | None = None
) -> Row:
    return Row(slug, "- The Murmur", kind, score, ratio)


def test_a_change_far_from_its_kinds_median_is_flagged_up_and_down() -> None:
    # median x2: x44 (Paris Prime The Murmur, wiki buildAll_10 §2) and x0.4 are flagged
    now = [_row("a", 2.0), _row("b", 2.0), _row("c", 2.0), _row("paris", 44.0), _row("d", 0.4)]
    before = {(r.slug, r.label): 1.0 for r in now}
    assert [(f.slug, f.rule) for f in check(now, before)] == [("d", 1), ("paris", 1)]


def test_a_build_that_killed_nothing_before_is_left_out_of_rule_1() -> None:
    """A build that killed no enemy by the cap had the floored cost `CAP_S / f` (budget-1
    Lex Prime Sentient 0.001 to 1.2, x1.2e3 against median x253); one that killed slowly
    (score under 1 / CAP_S, some enemy past the cap) is still checked."""
    now = [_row(s, 253.0) for s in "abc"] + [_row("lex", 1.2)]
    before: dict[tuple[str, str], float] = {(r.slug, r.label): 1.0 for r in now}
    before[("lex", "- The Murmur")] = 0.001
    assert check(now, before, killed_nothing_before=frozenset({("lex", "- The Murmur")})) == []
    assert [f.slug for f in check(now, before)] == ["lex"]


def test_killed_reads_the_per_enemy_costs() -> None:
    build = Build.model_validate(_BUILD | {"costs": {"a": 2 * CAP_S, "b": 3 * CAP_S}})
    assert not flags._killed(build)
    assert flags._killed(build.model_copy(update={"costs": {"a": 2 * CAP_S, "b": CAP_S}}))
    assert flags._killed(build.model_copy(update={"costs": {}}))  # Max: not kill-time


def test_what_if_builds_are_left_out_of_rule_1() -> None:
    """G140: a `what_if` row moves whenever element 1's build changes (release
    `4d35c97bb77a7cdf`: Bubonico Grineer x6.74, Sobek Infested x8.93), now or before."""
    steady = [_row(s, 1.0) for s in "abc"]
    now = [*steady, Row("bubonico", "cold Grineer", RowKind.FACTION, 6.74, what_if=True)]
    before = {(r.slug, r.label): 1.0 for r in now}
    assert check(now, before) == []
    searched = [*steady, Row("plinx", "cold Grineer", RowKind.FACTION, 0.39)]
    was = frozenset({("plinx", "cold Grineer")})
    old = {**{(r.slug, r.label): 1.0 for r in steady}, ("plinx", "cold Grineer"): 2.36}
    assert [f.slug for f in check(searched, old)] == ["plinx"]  # x0.165 against median x1
    assert check(searched, old, was) == []


def test_rows_mark_what_if_builds(built: Built) -> None:
    w = built("Kuva Ogris", 20)
    marked = {r.label for r in rows(w) if r.what_if}
    stored = {
        f"{v.element.value if v.element else '-'} {f}"
        for v in w.variants
        for f, b in v.factions.items()
        if b.status == "what_if"
    }
    assert marked and marked == stored


def test_a_build_missing_before_is_not_compared() -> None:
    assert check([_row("new", 1000.0)], {}) == []


def test_a_crowd_rate_over_the_crowd_cap_is_flagged() -> None:
    # Paris Prime The Murmur before G128: about x200 its one-target rate; the cap is 12
    assert [f.rule for f in check([_row("paris-prime", 56.7, ratio=200.0)], {})] == [2]
    assert check([_row("kuva-ogris", 10.6, ratio=12.0)], {}) == []


def test_a_score_not_finite_and_positive_is_flagged() -> None:
    now = [_row("a", 0.0), _row("b", math.nan), _row("c", math.inf), _row("d", 1.0)]
    assert [(f.slug, f.rule) for f in check(now, {})] == [("a", 3), ("b", 3), ("c", 3)]


def test_a_score_that_was_already_zero_is_not_flagged_again() -> None:
    # Sonicor's Primer scores 0 in releases a2638991c9eae7ae and baec8e6d0258161f
    assert check([_row("sonicor", 0.0)], {("sonicor", "- The Murmur"): 0.0}) == []


def test_a_stored_crowd_build_stays_within_the_crowd_cap(built: Built, gamedata: GameData) -> None:
    """G128: each group around the target dies at most once per target fight."""
    w = built("Kuva Ogris", 1)
    ratio = crowd_ratios(gamedata)
    for v in w.variants:
        for faction, b in [(None, v.recommended), *v.factions.items()]:
            assert 1.0 <= ratio(w, v.element, faction, b) <= MAX_PRIMED
    kinds = {r.kind for r in rows(w, ratio) if r.ratio is not None}
    assert kinds == {"recommended", "faction"} | ({"frame"} & kinds)


def test_rules_2_and_3_run_without_a_previous_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built: Built
) -> None:
    """Deep review 01 R5: the zero-score and crowd-ratio rules need no baseline."""
    w = built("Kuva Ogris", 1)
    v = w.variants[0]
    zero = w.model_copy(
        update={"variants": [v.model_copy(update={"max": v.max.model_copy(update={"score": 0.0})})]}
    )
    (tmp_path / "builds").mkdir()
    (tmp_path / "builds" / f"{w.slug}.json").write_bytes(dump(zero))
    monkeypatch.setattr(flags, "load", lambda _: None)
    monkeypatch.setattr(flags, "crowd_ratios", lambda _: lambda *_: 2.0 * MAX_PRIMED)
    with pytest.raises(Flagged) as stopped:
        flags.of_release(tmp_path, None, accept=False)
    assert {f.rule for f in stopped.value.found} == {2, 3}
    found = flags.of_release(tmp_path, None, accept=True)
    assert flags.lines(found, None)[0] == f"weird-build flags (no previous release): {len(found)}"


def test_a_zero_primer_is_not_flagged_without_a_previous_release() -> None:
    """A gun with no AoE part primes nothing: its Primer scores 0 on the first release."""
    w = WeaponBuilds(weapon="/a", slug="a", variants=[], elements=[])
    assert flags.flags([w], None) == []
    zero = [Row("a", "- Primer", RowKind.PRIMER, 0.0), Row("a", "- Max", RowKind.MAX, 0.0)]
    assert [f.label for f in check(zero, {("a", "- Primer"): 0.0})] == ["- Max"]
