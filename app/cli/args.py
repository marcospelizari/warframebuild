"""The `wfb` argument parser."""

import argparse

from app.domain.damage.damage_type import DamageType
from app.optimize.search import MAX_EVALUATIONS


def parser() -> argparse.ArgumentParser:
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
    run_options(every, budget=True)
    once = every.add_mutually_exclusive_group()
    once.add_argument(
        "--improve",
        type=positive,
        metavar="BUDGET",
        help="search on from builds that ended at the budget, with this budget (G120)",
    )
    once.add_argument(
        "--reseed", action="store_true", help="search every gun again from its builds, no gate"
    )
    every.add_argument(
        "--shard", type=shard, metavar="I/N", help="search every N-th weapon from the I-th only"
    )
    every.add_argument("--plan", action="store_true", help="print the count to search; no search")
    smp = sub.add_parser(
        "sample",
        help="build-all of the 8-gun test set and 3 melee into cache/sample/, checked for "
        "weird builds against the current release (stops on a flag)",
    )
    run_options(smp, budget=False)
    upd = sub.add_parser(
        "update", help="after a game update: refresh, build-all (changed guns only), what needs you"
    )
    upd.add_argument("--offline", action="store_true", help="use files already in cache/raw/")
    run_options(upd, budget=True)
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
    pre.add_argument("--level", type=positive, default=220)
    pre.add_argument("--enemy", default="Heavy Gunner")
    pre.add_argument("--aura", help='the frame\'s aura, e.g. "Corrosive Projection"')
    return parser


def run_options(p: argparse.ArgumentParser, *, budget: bool) -> None:
    """Options of the commands that run build-all."""
    p.add_argument("--workers", type=positive, help="worker processes (default: all CPUs)")
    if budget:
        p.add_argument(
            "--budget", type=positive, default=MAX_EVALUATIONS, help="evaluations per build (E3)"
        )
    p.add_argument(
        "--rivens",
        action="store_true",
        help="also search riven advice beside each Recommended build (slower; off by default)",
    )
    p.add_argument("--accept-flags", action="store_true", help="publish past weird-build flags")


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {value}")
    return value


def shard(text: str) -> tuple[int, int]:
    i, _, n = text.partition("/")
    if not (i.isdigit() and n.isdigit() and int(i) < int(n)):
        raise argparse.ArgumentTypeError(f"expected I/N with 0 <= I < N, got {text}")
    return int(i), int(n)
