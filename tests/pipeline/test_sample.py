import json
import shutil
from pathlib import Path

import pytest

from app.api.app import IMG
from app.gamedata.release import current
from app.gamedata.store import load
from app.optimize.melee.builds import modes
from app.pipeline import build_all, flags, sample
from tests.conftest import ROOT


def test_sample_publishes_its_own_release_of_its_guns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gamedata = tmp_path / "gamedata"
    shutil.copytree(ROOT / "tests/fixtures/gamedata", gamedata)
    before = sorted(p.name for p in gamedata.iterdir())
    monkeypatch.setattr(sample, "GUNS", ("Soma Prime", "Kuva Hind"))
    paths = build_all.Paths(
        tmp_path / "sample/gamedata",
        ROOT / "reference",
        tmp_path / "sample/releases",
        ROOT / "app",
        IMG,
    )
    lines = sample.run(gamedata, paths, workers=2, budget=1)
    assert lines[-1].endswith("now current")
    folder = current(paths.releases)
    assert folder is not None
    assert sorted(p.name for p in (folder / "builds").iterdir()) == [
        "kuva-hind.json",
        "soma-prime.json",
    ]
    rows = json.loads((folder / "gamedata/weapons.json").read_text())
    assert sorted(r["name"] for r in rows) == ["Kuva Hind", "Soma Prime"]  # served gun list
    assert sorted(p.name for p in gamedata.iterdir()) == before  # real data untouched
    assert sorted(p.name for p in (folder / "melee").iterdir()) == [
        "glaive-prime.json",
        "skana-prime.json",
        "tenet-exec.json",
    ]


def test_sample_melee_cover_every_mode() -> None:
    """A sword (normal), Tenet Exec (normal + slam, bonus element), a glaive (throw)."""
    data = load(ROOT / "gamedata")
    by_name = {w.name: w for w in data.melee}
    picked = [by_name[n] for n in sample.MELEE]
    assert [modes(w) for w in picked] == [["normal"], ["normal", "slam"], ["throw"]]
    assert picked[1].bonus_element is not None


def test_sample_stops_on_a_weird_build_against_the_real_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gamedata = tmp_path / "gamedata"
    shutil.copytree(ROOT / "tests/fixtures/gamedata", gamedata)
    monkeypatch.setattr(sample, "GUNS", ("Soma Prime", "Kuva Hind"))
    # budget-1 builds kill nothing by the cap; rule 1 would skip them all (G161)
    monkeypatch.setattr(flags, "_no_kill", lambda kind, score: False)
    paths = build_all.Paths(
        tmp_path / "sample/gamedata",
        ROOT / "reference",
        tmp_path / "sample/releases",
        ROOT / "app",
        IMG,
    )
    sample.run(gamedata, paths, workers=2, budget=1)
    real = tmp_path / "real"
    shutil.copytree(paths.releases, real)
    folder = current(real)
    assert folder is not None
    soma = folder / "builds/soma-prime.json"
    stored = json.loads(soma.read_text())
    stored["variants"][0]["recommended"]["score"] *= 100  # the new build is x0.01 of it
    soma.write_text(json.dumps(stored))

    with pytest.raises(flags.Flagged) as stop:
        sample.run(gamedata, paths, workers=2, budget=1, against=real)
    found = stop.value.found
    assert ("soma-prime", "- Recommended", 1) in [(f.slug, f.label, f.rule) for f in found]
    lines = sample.run(gamedata, paths, workers=2, budget=1, against=real, accept=True)
    assert lines[-len(found) - 2 : -1] == [
        f"weird-build flags against {folder.name}: {len(found)}",
        *(f"accepted: {f.line()}" for f in found),
    ]
