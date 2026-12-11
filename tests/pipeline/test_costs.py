from pathlib import Path

from app.gamedata.builds import WeaponBuilds
from app.pipeline import costs, release_writer, search_pool


def test_split_gives_each_weapon_to_one_shard_by_weight() -> None:
    weights = {"a": 10.0, "b": 6.0, "c": 5.0, "d": 4.0, "e": 1.0}
    todo = sorted(weights)
    parts = [costs.split(todo, weights, (i, 2)) for i in range(2)]
    assert parts == [["a", "d"], ["b", "c", "e"]]  # 14 and 12: heaviest first, lightest shard
    assert sorted(parts[0] + parts[1]) == todo


def test_split_weighs_an_unknown_weapon_the_mean() -> None:
    parts = [costs.split(["a", "b", "new"], {"a": 9.0, "b": 1.0}, (i, 2)) for i in range(2)]
    assert parts == [["a"], ["new", "b"]]  # new weighs 5


def test_split_without_weights_deals_in_order() -> None:
    todo = ["a", "b", "c", "d", "e"]
    assert [costs.split(todo, {}, (i, 2)) for i in range(2)] == [["a", "c", "e"], ["b", "d"]]


def test_weights_fall_back_to_stored_evaluations(tmp_path: Path) -> None:
    built = WeaponBuilds(weapon="/a", slug="a", variants=[], elements=[])
    assert costs.weights(tmp_path, {"a": built}) == {"a": 0.0}
    (tmp_path / release_writer.COSTS).write_text('{"a": 3.5}')
    assert costs.weights(tmp_path, {"a": built}) == {"a": 3.5}


def test_a_gate_only_weapon_keeps_its_earlier_seconds() -> None:
    built = WeaponBuilds(weapon="/a", slug="a", variants=[], elements=[])
    tally = {"a": search_pool.Tally(kept=12)}
    rec = costs.Recorder({"a": 900.0}, {"a": 30.0}, tally, {"a"})
    rec(built)
    assert rec.seconds == {"a": 900.0}
    tally["a"].searched = 1
    rec(built)
    assert rec.seconds == {"a": 30.0}
