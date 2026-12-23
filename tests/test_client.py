import anyio
import pytest

from inaturalist_mcp.client import RateLimiter

pytestmark = pytest.mark.anyio


async def test_rate_limiter_holds_back_calls_made_at_once() -> None:
    limiter = RateLimiter(limit=3, period=0.2)
    starts: list[float] = []

    async def request() -> None:
        await limiter.wait()
        starts.append(anyio.current_time())

    async with anyio.create_task_group() as tasks:
        for _ in range(7):
            tasks.start_soon(request)

    assert len(starts) == 7
    for earlier, later in zip(starts, starts[3:], strict=False):
        assert later - earlier >= 0.19
