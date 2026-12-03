"""`wfb serve` and `wfb openapi`."""

import argparse
import ipaddress
import json
import logging
import sys

import uvicorn

from app.api.app import RELEASES, create_app
from app.cli.root import ROOT
from app.pipeline import release_writer, sample


def serve(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if args.public_origin is None and not loopback(args.host):
        # Page URLs would otherwise come from each request's Host header (S6).
        parser.error(f"--host {args.host} needs --public-origin https://<site address>")
    # The app's own lines (release swaps, unreadable releases); uvicorn keeps its own.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(name)s: %(message)s")
    releases = sample.paths(ROOT).releases if args.sample else RELEASES
    if not release_writer.recover_idle(releases):  # a half swap would leave `current` dangling
        logging.getLogger(__name__).info("release recovery skipped: build-all running")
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


def openapi() -> None:
    json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
