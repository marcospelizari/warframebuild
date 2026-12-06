import asyncio
from typing import cast

import pytest
from starlette.datastructures import Address
from starlette.requests import Request

from app.api import rate_limit
from app.api.errors import ApiFailure
from app.api.rate_limit import OneAtATime, RateLimit


def _request(host: str) -> Request:
    return Request({"type": "http", "client": (host, 1), "headers": []})


def test_each_address_has_its_own_bucket() -> None:
    limit = RateLimit(rate=1, burst=1, clock=lambda: 0.0)
    limit.check(_request("a"))
    limit.check(_request("b"))
    try:
        limit.check(_request("a"))
    except ApiFailure as failure:
        assert failure.status == 429
        assert failure.headers == {"Retry-After": "1"}
    else:
        raise AssertionError("second request from a should be limited")


def test_full_buckets_are_forgotten_past_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "MAX_CLIENTS", 2)
    now = [0.0]
    limit = RateLimit(rate=1, burst=1, clock=lambda: now[0])
    for host in ("a", "b"):
        limit.check(_request(host))
    now[0] = 5.0  # a and b are full again
    limit.check(_request("c"))
    assert set(limit._buckets) == {"c"}


def test_an_ipv6_slash_64_shares_one_bucket() -> None:
    limit = RateLimit(rate=1, burst=1, clock=lambda: 0.0)
    limit.check(_request("2001:db8:1:2::1"))
    with pytest.raises(ApiFailure):
        limit.check(_request("2001:db8:1:2:ffff::9"))  # same /64
    limit.check(_request("2001:db8:1:3::1"))  # next /64
    limit.check(_request("192.0.2.1"))
    limit.check(_request("192.0.2.2"))  # IPv4 stays per address


class _Client:
    """A request's address and whether its client left (`OneAtATime.held` reads only these)."""

    def __init__(self, host: str, left: bool = False) -> None:
        self.client, self.left = Address(host, 1), left

    async def is_disconnected(self) -> bool:
        return self.left


def test_one_request_runs_at_a_time_per_address() -> None:
    async def main() -> list[str]:
        one, order = OneAtATime(), []

        async def run(name: str, request: _Client, hold: float) -> None:
            async with one.held(cast(Request, request)):
                order.append(name)
                await asyncio.sleep(hold)

        first = asyncio.ensure_future(run("a1", _Client("a"), 0.7))
        await asyncio.sleep(0.05)
        await asyncio.gather(run("b1", _Client("b"), 0), run("a2", _Client("a"), 0))
        await first
        with pytest.raises(ApiFailure) as left:
            held = asyncio.ensure_future(run("a3", _Client("a"), 0.7))
            await asyncio.sleep(0.05)
            await run("a4", _Client("a", left=True), 0)
        assert left.value.error.code == "left"
        await held
        return order

    assert asyncio.run(main()) == ["a1", "b1", "a2", "a3"]
