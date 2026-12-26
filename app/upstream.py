"""HTTP to the configured apps. One client per app so login cookies never mix."""
import time
from typing import Any

import httpx


class UpstreamError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(body, list):
        # Flat validation errors, or Prowlarr "test all" results with nested failures.
        rows = [f for i in body if isinstance(i, dict) for f in (i.get("validationFailures") or [i])]
        parts = [str(f.get("errorMessage", "")) for f in rows]
        return "; ".join(p for p in parts if p) or f"HTTP {response.status_code}"
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error") or f"HTTP {response.status_code}")
    return f"HTTP {response.status_code}"


class Upstream:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport
        self._clients: dict[str, httpx.AsyncClient] = {}
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}
        self.session: dict[str, Any] = {}  # per-app login state

    def client(self, app: dict) -> httpx.AsyncClient:
        if app["id"] not in self._clients:
            self._clients[app["id"]] = httpx.AsyncClient(
                verify=app.get("verify_tls", True), trust_env=False, transport=self.transport)
        return self._clients[app["id"]]

    async def forget(self, app_id: str) -> None:
        client = self._clients.pop(app_id, None)
        if client and not self.transport:
            await client.aclose()
        self.session.pop(app_id, None)
        self.clear_cache(app_id)

    def clear_cache(self, app_id: str) -> None:
        for key in [k for k in self._cache if k[0] == app_id]:
            del self._cache[key]

    async def close(self) -> None:
        for app_id in list(self._clients):
            await self.forget(app_id)

    async def send(self, app: dict, method: str, path: str, *, timeout: float = 15, **kwargs) -> httpx.Response:
        try:
            return await self.client(app).request(method, app["url"] + path, timeout=timeout, **kwargs)
        except httpx.TimeoutException:
            raise UpstreamError(f"{app['name']} timed out") from None
        except (httpx.HTTPError, httpx.InvalidURL):
            raise UpstreamError(f"Cannot connect to {app['name']}") from None

    async def request(self, app: dict, method: str, path: str, **kwargs) -> Any:
        """JSON call to an app that authenticates with a header."""
        header = "X-Auth-Token" if app["type"] == "previews" else "X-Api-Key"
        secret = app.get("token" if app["type"] == "previews" else "api_key", "")
        response = await self.send(app, method, path, headers={header: secret}, **kwargs)
        return self.parse(app, response)

    @staticmethod
    def parse(app: dict, response: httpx.Response) -> Any:
        if response.status_code in (401, 403):
            raise UpstreamError(f"{app['name']} rejected the login, key or token")
        if response.status_code >= 300:
            raise UpstreamError(f"{app['name']}: {_error_text(response)}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise UpstreamError(f"{app['name']} sent an unexpected reply. Check the address and URL base") from None

    async def get(self, app: dict, path: str, **kwargs) -> Any:
        return await self.request(app, "GET", path, **kwargs)

    async def post(self, app: dict, path: str, json: Any = None, **kwargs) -> Any:
        return await self.request(app, "POST", path, json=json, **kwargs)

    async def cached(self, app: dict, path: str, ttl: float = 60) -> Any:
        hit = self._cache.get((app["id"], path))
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        data = await self.get(app, path, timeout=60)
        self._cache[(app["id"], path)] = (time.monotonic(), data)
        return data
