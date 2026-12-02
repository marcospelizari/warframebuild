"""What the app serves, swapped as a whole when `wfb build-all` makes a new release (G90 U11).

A request reads `Served` once, so it never mixes the data of one release with the builds or
workers of another; `stored_answer` serves a weapon's stored /builds answer. The watcher
loads a new release beside the old one and swaps it in; the old workers finish their
running jobs and stop. A release that fails to load is logged once and the old one keeps
serving.
"""

import asyncio
import gzip
import logging
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Request, Response

from app.api import jobs
from app.api.errors import ApiFailure
from app.api.runner import Runner
from app.gamedata.release import AnswerKind, Release, current, open_current
from app.gamedata.store import GameData, load

LISTS_KEPT = 72  # answers in Served.lists_cache: 64 guns' mod lists, weapon and tier lists
ANSWERS_KEPT = 128  # stored /builds answers (gzip, ~10 KB each) in Served.builds_cache
GZIP = {"Content-Encoding": "gzip"}
INTERVAL_S = 5.0  # how often the `current` pointer is read (one small file)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Served:
    data: GameData
    release: Release | None  # None: no usable release, /builds answers 503
    runner: Runner
    builds_cache: dict[str, bytes] = field(default_factory=dict)  # this release's answers
    lists_cache: dict[str, bytes] = field(default_factory=dict)  # /api/mods, /api/weapons


def remember(cache: dict[str, bytes], key: str, body: bytes, limit: int) -> None:
    """Keep `body` as the most recent answer; the oldest go past `limit`. Callers take an
    answer with `cache.pop(key)` and give it back here (async routes: one thread)."""
    cache[key] = body
    while len(cache) > limit:
        cache.pop(next(iter(cache)))


def fresh(now: Served, melee: bool = False) -> Release:
    """The served release when it was built from the served game data (`melee`: and holds
    this code's melee builds); else an ApiFailure 503."""
    release = now.release
    if release is None:
        raise ApiFailure(503, "no_release", "no builds yet: run `uv run wfb build-all`")
    if release.dataset_hash != now.data.meta.dataset_hash:
        raise ApiFailure(503, "release_mismatch", "the release was built from other game data")
    if melee and not release.melee:
        raise ApiFailure(503, "melee_rebuilding", "melee builds are being rebuilt")
    return release


def stored_answer(
    request: Request, now: Served, release: Release, kind: AnswerKind, slug: str
) -> Response:
    """A weapon's stored /builds answer (G101 R6), gzip as stored when the client takes it.
    `slug` must be a known slug of `kind` (it names a file)."""
    etag = f'"{release.id}-{request.app.state.api_version}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    key = f"{kind}:{slug}"
    body = now.builds_cache.pop(key, None)
    if body is None:
        request.app.state.rate_limit.check(request)
        try:
            body = release.answer(kind, slug)
        except FileNotFoundError:  # a later build-all pruned this server's release
            raise ApiFailure(503, "release_gone", "builds were replaced, try again") from None
    remember(now.builds_cache, key, body, ANSWERS_KEPT)
    if accepts_gzip(request.headers.get("accept-encoding", "")):
        return Response(body, media_type="application/json", headers=headers | GZIP)
    return Response(gzip.decompress(body), media_type="application/json", headers=headers)


def accepts_gzip(header: str) -> bool:
    """Accept-Encoding allows gzip: `gzip` (else `*`) listed with a q-value above 0; an
    explicit `gzip` entry wins over `*` (RFC 9110 12.5.3)."""
    q: dict[str, float] = {}
    for item in header.split(","):
        name, *params = (part.strip() for part in item.split(";"))
        value = next((v for k, _, v in (x.partition("=") for x in params) if k.strip() == "q"), "1")
        try:
            q.setdefault(name.lower(), float(value))
        except ValueError:
            q.setdefault(name.lower(), 0.0)
    return q.get("gzip", q.get("*", 0.0)) > 0


@dataclass
class Pool:
    """How workers are made: processes load the release's folder, threads get the data."""

    size: int
    queue: int
    timeout: float
    processes: bool

    def runner(self, data: GameData, folder: Path) -> Runner:
        source: object = folder if self.processes else data
        return Runner(
            self.size, self.queue, self.timeout, self.processes, jobs.load_data, (source,)
        )


def served(request: Request) -> Served:
    value: Served = request.app.state.served
    return value


def load_next(app: FastAPI) -> Served | None:
    """The new release, loaded (slow: run it off the event loop); None when there is none."""
    releases: Path = app.state.releases
    old: Served = app.state.served
    folder = current(releases)
    if folder is None or (old.release is not None and folder.name == old.release.id):
        return None
    if folder.name == app.state.failed_release:
        return None  # logged once; tried again when `current` changes
    try:
        release = open_current(releases)
        if release is None or release.folder != folder:
            return None  # `current` moved while reading: next round
        data = load(release.gamedata)
    except (OSError, ValueError, KeyError) as error:
        app.state.failed_release = folder.name
        log.warning("new release %s not served (%s): keeping the old one", folder.name, error)
        return None
    pool: Pool = app.state.pool
    return Served(data, release, pool.runner(data, release.gamedata))


def install(app: FastAPI, new: Served) -> None:
    """On the event loop: no request is between its runner check and its submit."""
    old: Served = app.state.served
    app.state.served = new
    app.state.failed_release = None
    old.runner.shutdown()  # running jobs finish; their requests still get their answer
    log.info("now serving release %s", new.release.id if new.release else "-")


async def watch(app: FastAPI) -> None:
    """Background task of the app's lifespan."""
    while True:
        await asyncio.sleep(INTERVAL_S)
        try:
            new = await asyncio.to_thread(load_next, app)
            if new is not None:
                install(app, new)
        except Exception:  # never end the watcher: the next round tries again
            log.exception("release check failed")
