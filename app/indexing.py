"""Indexer health, release search and sending releases to the right app."""
import asyncio
from datetime import datetime, timezone

from .upstream import Upstream, UpstreamError


async def indexers(up: Upstream, app: dict) -> list[dict]:
    items, usage, status = await asyncio.gather(
        up.get(app, "/api/v1/indexer"), up.get(app, "/api/v1/indexerstats"), up.get(app, "/api/v1/indexerstatus"))
    stats = {r.get("indexerId"): r for r in (usage or {}).get("indexers", [])}
    failing = {s.get("indexerId"): s for s in status or []}
    out = []
    for i in items or []:
        s, f = stats.get(i.get("id"), {}), failing.get(i.get("id"))
        out.append({"id": i.get("id"), "name": i.get("name"), "enabled": bool(i.get("enable")),
                    "protocol": i.get("protocol"), "failing": bool(f), "until": (f or {}).get("disabledTill"),
                    "queries": s.get("numberOfQueries", 0), "grabs": s.get("numberOfGrabs", 0),
                    "failures": s.get("numberOfFailedQueries", 0), "response": s.get("averageResponseTime")})
    return sorted(out, key=lambda r: (not r["failing"], not r["enabled"], str(r["name"]).lower()))


def suggest(categories: list[int]) -> str:
    """Which kind of app a release belongs to, from its Newznab categories."""
    for c in categories:
        if c == 3030 or 7000 <= c < 8000:
            return "readarr"
        for low, kind in ((2000, "radarr"), (3000, "lidarr"), (5000, "sonarr")):
            if low <= c < low + 1000:
                return kind
    return ""


async def push(up: Upstream, target: dict, release: dict) -> str:
    """Hand a release to a library app so that it tracks and imports the download."""
    api = "/api/v3" if target["type"] in ("sonarr", "radarr") else "/api/v1"
    body = {"title": release["title"], "protocol": release["protocol"],
            "publishDate": release.get("publishDate") or datetime.now(timezone.utc).isoformat()}
    for key in ("downloadUrl", "magnetUrl"):
        if release.get(key):
            body[key] = release[key]
    result = await up.post(target, f"{api}/release/push", body, timeout=90)
    first = (result[0] if isinstance(result, list) and result else result) or {}
    if first.get("approved") is False or first.get("rejected"):
        reasons = [r if isinstance(r, str) else r.get("reason", "") for r in first.get("rejections", [])]
        raise UpstreamError(f"{target['name']} declined it: {'; '.join(filter(None, reasons)) or 'no reason given'}", 409)
    return f"Sent to {target['name']}"
