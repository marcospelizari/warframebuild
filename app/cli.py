"""`wfb` command line."""

import argparse
import ipaddress
import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path

import uvicorn

from app.api.answers import Answers
from app.api.app import IMG, RELEASES, create_app
from app.domain.combat import CAP_S
from app.domain.effects import DamageType
from app.optimize.search import MAX_EVALUATIONS
from app.pipeline import (
    build_all,
    check,
    fixtures,
    frozen_data,
    predict,
    predict_melee,
    reference_rows,
    refresh,
    sample,
    update,
)
from app.pipeline.sources.http import PoliteClient

ROOT = Path(__file__).resolve().parents[1]


def _loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {value}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wfb")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the app on http://127.0.0.1:8000")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument(
        "--sample", action="store_true", help="serve the `wfb sample` release (a few guns)"
    )
    serve.add_argument(
        "--public-origin",
        help="site address for canonical and link-preview URLs, e.g. https://example.org "
        "(default: the address each request came to)",
    )
    serve.add_argument(
        "--forwarded-allow-ips",
        help="proxy addresses whose X-Forwarded-For is trusted for the client address "
        "(rate limit); default $FORWARDED_ALLOW_IPS, else 127.0.0.1 and ::1",
    )
    sub.add_parser("openapi", help="print the OpenAPI schema (input for web/src/api/types.ts)")
    ref = sub.add_parser("refresh", help="download sources, rebuild and validate gamedata/")
    ref.add_argument("--offline", action="store_true", help="use files already in cache/raw/")
    ref.add_argument(
        "--no-images", action="store_true", help="skip gun icon, mod and arcane picture downloads"
    )
    sub.add_parser(
        "fixtures",
        help="trim cache/raw/ into tests/fixtures/raw/, gamedata/ into tests/fixtures/gamedata/",
    )
    chk = sub.add_parser("check", help="after a game update: what changed, what to re-check")
    chk.add_argument("--offline", action="store_true", help="skip the DE/WFCD source check")
    every = sub.add_parser(
        "build-all", help="precompute every gun's and melee weapon's builds into a new release"
    )
    every.add_argument("--workers", type=_positive, help="worker processes (default: all CPUs)")
    every.add_argument(
        "--budget", type=_positive, default=MAX_EVALUATIONS, help="evaluations per build (E3)"
    )
    every.add_argument(
        "--rivens",
        action="store_true",
        help="also search riven advice beside each Recommended build (slower; off by default)",
    )
    once = every.add_mutually_exclusive_group()
    once.add_argument(
        "--improve",
        type=_positive,
        metavar="BUDGET",
        help="search on from builds that ended at the budget, with this budget (G120)",
    )
    once.add_argument(
        "--reseed", action="store_true", help="search every gun again from its builds, no gate"
    )
    smp = sub.add_parser(
        "sample",
        help="build-all of 10 guns and 3 melee into cache/sample/ for `serve --sample` "
        "(minutes, not hours)",
    )
    smp.add_argument("--workers", type=_positive, help="worker processes (default: all CPUs)")
    smp.add_argument(
        "--rivens",
        action="store_true",
        help="also search riven advice beside each Recommended build (slower; off by default)",
    )
    upd = sub.add_parser(
        "update", help="after a game update: refresh, build-all (changed guns only), what needs you"
    )
    upd.add_argument("--offline", action="store_true", help="use files already in cache/raw/")
    upd.add_argument("--workers", type=_positive, help="worker processes (default: all CPUs)")
    upd.add_argument(
        "--budget", type=_positive, default=MAX_EVALUATIONS, help="evaluations per build (E3)"
    )
    upd.add_argument(
        "--rivens",
        action="store_true",
        help="also search riven advice beside each Recommended build (slower; off by default)",
    )
    pre = sub.add_parser(
        "predict", help="in-game test prediction: arsenal and Start/Stacked time to kill (TESTS)"
    )
    pre.add_argument("weapon", help='display name, e.g. "Soma Prime"')
    pre.add_argument("--mod", action="append", default=[], help="mod name, slot order; repeat")
    pre.add_argument("--exilus")
    pre.add_argument("--arcane")
    pre.add_argument("--perk", action="append", default=[], help="Incarnon perk; repeat")
    pre.add_argument(
        "--bonus", type=DamageType, choices=list(DamageType), help="bonus element, e.g. magnetic"
    )
    pre.add_argument("--share", type=float, help="bonus element share, e.g. 0.57")
    pre.add_argument("--level", type=_positive, default=220)
    pre.add_argument("--enemy", default="Heavy Gunner")
    pre.add_argument("--aura", help='the frame\'s aura, e.g. "Corrosive Projection"')
    args = parser.parse_args(argv)

    if args.command == "serve":
        if args.public_origin is None and not _loopback(args.host):
            # Page URLs would otherwise come from each request's Host header (S6).
            parser.error(f"--host {args.host} needs --public-origin https://<site address>")
        # The app's own lines (release swaps, unreadable releases); uvicorn keeps its own.
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(name)s: %(message)s")
        releases = sample.paths(ROOT).releases if args.sample else RELEASES
        app = create_app(releases=releases, public_origin=args.public_origin)
        # No access log: visitor addresses are not stored (S9); errors still go to stderr.
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            forwarded_allow_ips=args.forwarded_allow_ips,
            access_log=False,
            server_header=False,
        )
    elif args.command == "openapi":
        json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
    elif args.command == "refresh":
        return _guarded(
            lambda: refresh.run(
                refresh.Paths.project(ROOT), offline=args.offline, fetch_images=not args.no_images
            ).lines(),
            "refresh failed, gamedata/ unchanged",
        )
    elif args.command == "check":
        return _guarded(lambda: run_check(offline=args.offline), "check failed")
    elif args.command == "sample":
        return _guarded(
            lambda: sample.run(
                ROOT / "gamedata",
                sample.paths(ROOT),
                args.workers,
                progress=lambda line: print(line, file=sys.stderr, flush=True),
                rivens=args.rivens,
                answer=Answers(IMG),
            ),
            "sample failed",
        )
    elif args.command == "build-all":
        return _guarded(
            lambda: build_all.run(
                build_all.Paths.project(ROOT),
                args.workers,
                args.budget,
                lambda line: print(line, file=sys.stderr, flush=True),
                args.rivens,
                answer=Answers(IMG),
                improve=args.improve,
                reseed=args.reseed,
            ),
            "build-all failed, current release unchanged",
        )
    elif args.command == "update":
        return _guarded(
            lambda: update.run(
                refresh.Paths.project(ROOT),
                build_all.Paths.project(ROOT),
                offline=args.offline,
                workers=args.workers,
                budget=args.budget,
                progress=lambda line: print(line, file=sys.stderr, flush=True),
                rivens=args.rivens,
                answer=Answers(IMG),
            ),
            "update failed",
        )
    elif args.command == "predict":
        if args.share is not None and args.bonus is None:
            parser.error("--share needs --bonus")
        return _predict(args)
    elif args.command == "fixtures":
        fixtures.write(ROOT / "cache/raw", ROOT / "tests/fixtures/raw")
        frozen_data.write(ROOT / "gamedata", ROOT / "tests/fixtures/gamedata")
    return 0


def _predict(args: argparse.Namespace) -> int:
    from app.gamedata.store import load
    from app.optimize.loadout import BuildError
    from app.pipeline.errors import RefreshError

    req = predict.Request(
        args.weapon,
        args.mod,
        args.exilus,
        args.arcane,
        args.perk,
        args.bonus,
        args.share,
        args.level,
        args.enemy,
        args.aura,
    )
    try:
        data = predict.at_level(
            load(ROOT / "gamedata"), ROOT / "cache/raw", ROOT / "reference", args.level
        )
        run = predict_melee.predict if predict_melee.is_melee(data, req.weapon) else predict.predict
        out = run(data, req)
    except BuildError as error:
        print(f"error: {error.message}", file=sys.stderr)
        return 1
    except (OSError, RefreshError) as error:  # cache/raw/ missing or unreadable
        print(f"error: {error} (run `wfb refresh` first)", file=sys.stderr)
        return 1
    print(f"{out.weapon}, {out.enemy} level {out.level}")
    for line in out.arsenal:
        print(f"  {line}")
    for ph in out.phases:
        if ph.ttk is not None:
            print(f"  {ph.name} [{ph.form}]: {ph.ttk:.2f} s")
        else:
            guess = f", ~{CAP_S / ph.removed:.0f} s if linear" if ph.removed > 0 else ""
            print(f"  {ph.name} [{ph.form}]: alive at {CAP_S:g} s, {ph.removed:.0%} removed{guess}")
    for line in out.details:
        print(f"  {line}")
    return 0


def _guarded(task: Callable[[], list[str]], failure: str) -> int:
    """Print the task's lines; on any error print one plain line instead of a traceback."""
    try:
        lines = task()
    except KeyboardInterrupt:
        print(f"{failure}: interrupted", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"{failure}: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


def run_check(*, offline: bool) -> list[str]:
    paths = refresh.Paths.project(ROOT)
    current, error = refresh.load_previous(paths.gamedata)
    if current is None:
        raise RuntimeError(error or "no gamedata/ yet: run `uv run wfb refresh`")
    meta = current.meta
    changes = None if offline else check.source_changes(PoliteClient(), meta.sources)
    lines = check.source_lines(changes)
    rows = reference_rows.reference_rows(paths.reference)
    lines += reference_rows.stale_lines(
        reference_rows.stale_rows(rows, meta.changed_on), meta.changed_on
    )
    lines += check.wiki_lines(paths.raw, paths.reference)
    lines += check.export_plus_lines(paths.raw)
    lines += [f"no builds for {e.name}: {e.reason}" for e in meta.excluded_weapons]  # U7
    if changes:
        lines.append("next: `uv run wfb refresh`, then re-check the rows it lists")
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
