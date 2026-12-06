"""Jobs the runner's workers execute, and the one helper routes await them through.

A worker holds the game data the app serves: spawned processes load it from the app's
`gamedata/` folder, threads (tests that inject data) get the object. A job returns the
response JSON or an error tuple, since ApiFailure does not cross a process boundary.
"""

from collections.abc import Callable
from typing import Any

from app.answers.build_response import ChoiceError, build_response
from app.answers.schemas.build import CalcRequest
from app.answers.schemas.tiers import RECOMMENDED, TierBuild
from app.api.errors import ApiFailure
from app.api.runner import Busy, Closed, Gone, Left, Restarted, Runner, TimedOut
from app.api.tier_lists import melee_tier_list, tier_list
from app.domain.weapons.kinds import Category
from app.gamedata.release import Release, StaleRelease
from app.gamedata.store import GameData, load

Outcome = tuple[bytes, None] | tuple[None, tuple[int, str, str, str | None]]
NOT_FOUND = frozenset({"unknown_weapon"})  # ChoiceError codes answered 404; the rest 422

_data: GameData | None = None


def load_data(source: Any) -> None:
    """Worker initializer: a gamedata/ folder (processes) or the GameData itself (threads)."""
    global _data
    _data = source if isinstance(source, GameData) else load(source)


def _worker_data() -> GameData:
    if _data is None:
        raise RuntimeError("worker started without its game data")
    return _data


def calc(body: str) -> Outcome:
    try:
        built = build_response(_worker_data(), CalcRequest.model_validate_json(body))
    except ChoiceError as e:
        return None, (404 if e.code in NOT_FOUND else 422, e.code, e.message, e.field)
    return built.model_dump_json().encode(), None


def tiers(release: Release, category: Category, build: TierBuild = RECOMMENDED) -> Outcome:
    try:
        return tier_list(_worker_data(), release, category, build), None
    except FileNotFoundError:  # a later build-all pruned this server's release
        return None, (503, "release_gone", "builds were replaced, try again", None)


GONE = (503, "release_gone", "builds were replaced, try again", None)
MELEE_STALE = (503, "melee_rebuilding", "melee builds are being rebuilt", None)


def melee_tiers(release: Release, build: TierBuild = RECOMMENDED) -> Outcome:
    try:
        return melee_tier_list(_worker_data(), release, build), None
    except FileNotFoundError:
        return None, GONE
    except StaleRelease:
        return None, MELEE_STALE


async def run(
    runner: Runner,
    job: Any,
    *args: Any,
    current: Callable[[], Runner] | None = None,
    timeout: float | None = None,
    gone: Gone | None = None,
) -> bytes:
    """Run `job` on the served release's runner; Busy/TimedOut/job errors become API errors.
    `current`: the runner served now; a job whose runner was closed for a newer release runs
    there once instead of failing (jobs that do not depend on the release only)."""
    try:
        body, error = await runner.run(job, *args, timeout=timeout, gone=gone)
    except Closed:
        newer = current() if current else runner
        if newer is runner:
            raise ApiFailure(
                503, "restarted", "workers restarted, try again", retry_after=1
            ) from None
        return await run(newer, job, *args, timeout=timeout, gone=gone)
    except Busy:
        raise ApiFailure(503, "busy", "too many requests in progress", retry_after=1) from None
    except Left:  # nobody reads the answer
        raise ApiFailure(503, "left", "the client closed the request") from None
    except TimedOut:
        raise ApiFailure(503, "timeout", "the request took too long", retry_after=1) from None
    except Restarted:
        raise ApiFailure(503, "restarted", "workers restarted, try again", retry_after=1) from None
    if error is not None:
        status, code, message, field = error
        raise ApiFailure(status, code, message, field)
    assert body is not None
    return bytes(body)
