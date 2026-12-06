"""The commands that build data: refresh, check, sample, build-all, update, fixtures."""

import argparse
import sys
import traceback
from collections.abc import Callable

from app.api.app import RELEASES
from app.cli.root import ROOT
from app.pipeline import build_all, fixtures, frozen_data, refresh, sample, update


def run_refresh(args: argparse.Namespace) -> int:
    return guarded(
        lambda: refresh.run(
            refresh.Paths.project(ROOT), offline=args.offline, fetch_images=not args.no_images
        ).lines(),
        "refresh failed, gamedata/ unchanged",
    )


def run_check(args: argparse.Namespace) -> int:
    return guarded(
        lambda: refresh.check_lines(refresh.Paths.project(ROOT), offline=args.offline),
        "check failed",
    )


def run_sample(args: argparse.Namespace) -> int:
    return guarded(
        lambda: sample.run(
            ROOT / "gamedata",
            sample.paths(ROOT),
            args.workers,
            progress=lambda line: print(line, file=sys.stderr, flush=True),
            rivens=args.rivens,
            against=RELEASES,
            accept=args.accept_flags,
        ),
        "sample failed",
    )


def run_build_all(args: argparse.Namespace) -> int:
    return guarded(
        lambda: build_all.run(
            build_all.Paths.project(ROOT),
            args.workers,
            args.budget,
            lambda line: print(line, file=sys.stderr, flush=True),
            args.rivens,
            improve=args.improve,
            reseed=args.reseed,
            accept=args.accept_flags,
            shard=args.shard,
            plan=args.plan,
        ),
        "build-all failed, current release unchanged",
    )


def run_update(args: argparse.Namespace) -> int:
    return guarded(
        lambda: update.run(
            refresh.Paths.project(ROOT),
            build_all.Paths.project(ROOT),
            offline=args.offline,
            workers=args.workers,
            budget=args.budget,
            progress=lambda line: print(line, file=sys.stderr, flush=True),
            rivens=args.rivens,
            accept=args.accept_flags,
        ),
        "update failed",
    )


def write_fixtures() -> int:
    fixtures.write(ROOT / "cache/raw", ROOT / "tests/fixtures/raw")
    frozen_data.write(ROOT / "gamedata", ROOT / "tests/fixtures/gamedata")
    return 0


def guarded(task: Callable[[], list[str]], failure: str) -> int:
    """Print the task's lines. On an error the app raises on purpose (its own exception
    types) print one plain line; on any other, its traceback before that line."""
    try:
        lines = task()
    except KeyboardInterrupt:
        print(f"{failure}: interrupted", file=sys.stderr)
        return 130
    except Exception as error:
        if not type(error).__module__.startswith("app."):  # a bug: keep where it came from
            traceback.print_exc()
        print(f"{failure}: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0
