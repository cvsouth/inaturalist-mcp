"""A small client for the public iNaturalist API: https://api.inaturalist.org/v2/docs/"""

from collections import deque
from importlib.metadata import version
from types import TracebackType
from typing import Any, Self

import anyio
import httpx2
from mcp.server.mcpserver.exceptions import ToolError

BASE_URL = "https://api.inaturalist.org/v2"
USER_AGENT = (
    f"inaturalist-mcp/{version('inaturalist-mcp')} (+https://github.com/cvsouth/inaturalist-mcp)"
)
# iNaturalist asks clients to stay at or below this, and blocks those over 100.
REQUESTS_PER_MINUTE = 60


class RateLimiter:
    """Lets at most `limit` requests start in any `period` seconds. Others wait their turn."""

    def __init__(self, limit: int, period: float = 60) -> None:
        self._period = period
        self._limit = limit
        self._starts: deque[float] = deque(maxlen=limit)
        self._lock = anyio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            if len(self._starts) == self._limit:
                await anyio.sleep_until(self._starts[0] + self._period)
            self._starts.append(anyio.current_time())


class INaturalist:
    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._http = httpx2.AsyncClient(
            base_url=BASE_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=30,
            transport=transport,
        )
        self._limiter = RateLimiter(REQUESTS_PER_MINUTE)

    async def __aenter__(self) -> Self:
        await self._http.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._http.__aexit__(exc_type, exc, traceback)

    async def get(self, path: str, *, fields: str, **params: Any) -> dict[str, Any]:
        """Get `path`. `fields` names what each result holds, in RISON: (id:!t,taxon:(name:!t))."""
        query = {name: value for name, value in params.items() if value is not None}
        await self._limiter.wait()
        try:
            response = await self._http.get(path, params={**query, "fields": fields})
        except httpx2.TimeoutException as error:
            raise ToolError(
                "iNaturalist took too long to answer. Try again, or narrow the search."
            ) from error
        except httpx2.RequestError as error:
            raise ToolError(f"Could not reach iNaturalist ({type(error).__name__}).") from error

        if response.status_code == 404:
            raise ToolError("iNaturalist has nothing with that ID.")
        if response.status_code == 429:
            raise ToolError("iNaturalist is limiting requests. Wait a minute, then try again.")
        if response.is_error:
            raise ToolError(
                f"iNaturalist refused the request ({response.status_code}){_reasons(response)}"
            )
        body: dict[str, Any] = response.json()
        return body


def _reasons(response: httpx2.Response) -> str:
    """The reasons an error response gives, such as ": per_page must be integer"."""
    try:
        errors = response.json()["errors"]
        reasons = [f"{e.get('path', '')} {e['message']}".strip() for e in errors]
    except (ValueError, KeyError, TypeError, AttributeError):
        return "."
    return ": " + "; ".join(reasons)
