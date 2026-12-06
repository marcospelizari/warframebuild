from pathlib import Path

import pytest
import uvicorn

from app import cli
from app.cli import ROOT, jobs
from app.cli import serve as cli_serve
from app.pipeline import release_writer
from app.pipeline.update import UpdateError


@pytest.fixture(autouse=True)
def recovered(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """`serve` recovers the releases folder it serves; never the real one in tests."""
    seen: list[Path] = []

    def recover(releases: Path) -> bool:
        seen.append(releases)
        return True

    monkeypatch.setattr(release_writer, "recover_idle", recover)
    return seen


def test_root_is_the_project_folder() -> None:
    """The commands work in the project folder: `ROOT` must resolve to it."""
    assert (ROOT / "pyproject.toml").is_file() and (ROOT / "reference").is_dir()


def test_interrupted_task_prints_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    def interrupted() -> list[str]:
        raise KeyboardInterrupt

    assert jobs.guarded(interrupted, "build-all failed, current release unchanged") == 130
    assert capsys.readouterr().err == "build-all failed, current release unchanged: interrupted\n"


def test_own_errors_print_one_line_others_their_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def flagged() -> list[str]:
        raise UpdateError("2 flags")

    def bug() -> list[str]:
        empty: dict[str, str] = {}
        return [empty["x"]]

    assert jobs.guarded(flagged, "sample failed") == 1
    assert capsys.readouterr().err == "sample failed: 2 flags\n"
    assert jobs.guarded(bug, "sample failed") == 1
    err = capsys.readouterr().err
    assert "Traceback" in err and err.endswith("sample failed: 'x'\n")


@pytest.mark.parametrize("flag", ["--workers", "--budget"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_build_all_rejects_counts_below_one(flag: str, value: str) -> None:
    with pytest.raises(SystemExit) as exit:
        cli.main(["build-all", flag, value])
    assert exit.value.code == 2


def test_serve_off_loopback_needs_the_public_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Page URLs would otherwise come from each request's Host header."""
    with pytest.raises(SystemExit):
        cli.main(["serve", "--host", "0.0.0.0"])
    started: list[str] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: started.append(kw["host"]))
    cli.main(["serve", "--host", "::1"])
    cli.main(["serve", "--host", "0.0.0.0", "--public-origin", "https://example.org"])
    assert started == ["::1", "0.0.0.0"]


def test_serve_sample_serves_the_sample_release(monkeypatch: pytest.MonkeyPatch) -> None:
    served: list[object] = []
    monkeypatch.setattr(cli_serve, "create_app", lambda **kw: served.append(kw["releases"]))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    cli.main(["serve"])
    cli.main(["serve", "--sample"])
    assert served == [ROOT / "cache/releases", ROOT / "cache/sample/releases"]


def test_serve_recovers_a_half_swapped_release_first(
    monkeypatch: pytest.MonkeyPatch, recovered: list[Path]
) -> None:
    """Deep review 01 R3: a crash between a republish's two renames is repaired before the
    app reads `current`."""
    apps: list[int] = []
    monkeypatch.setattr(cli_serve, "create_app", lambda **kw: apps.append(len(recovered)))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    cli.main(["serve"])
    assert recovered == [ROOT / "cache/releases"] and apps == [1]  # recovered, then the app


def test_predict_share_needs_bonus(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["predict", "Soma Prime", "--share", "0.5"])
    assert "--share needs --bonus" in capsys.readouterr().err


def test_predict_rejects_unknown_bonus(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["predict", "Soma Prime", "--bonus", "fire"])
    assert "invalid" in capsys.readouterr().err
