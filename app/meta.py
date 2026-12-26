"""Kometa Quickstart and Plex Media Preview Generator tools."""
import asyncio
import shlex

from .upstream import Upstream, UpstreamError

# Only these fixed Kometa options are ever sent. Quickstart runs whatever command it is given,
# so the command is built here and never taken from the browser.
KOMETA_MODES = {"all": "", "collections": "--collections-only", "overlays": "--overlays-only",
                "metadata": "--metadata-only", "operations": "--operations-only", "playlists": "--playlists-only"}


async def _kometa(up: Upstream, app: dict, method: str, path: str, **kwargs):
    auth = (app["username"], app.get("password", "")) if app.get("username") else None
    response = await up.send(app, method, path, auth=auth, **kwargs)
    return up.parse(app, response)


async def kometa_status(up: Upstream, app: dict) -> dict:
    data = await _kometa(up, app, "GET", "/kometa-status")
    if not isinstance(data, dict) or "status" not in data:
        raise UpstreamError(f"{app['name']} did not identify itself. Check the address and app type")
    return data


def kometa_command(app: dict, mode: str) -> str:
    if mode not in KOMETA_MODES:
        raise UpstreamError("Unknown run type", 400)
    parts = ["python", "kometa.py", "--run"]
    if KOMETA_MODES[mode]:
        parts.append(KOMETA_MODES[mode])
    path = app.get("config_path")
    if path:
        # Double quotes survive both Windows and Linux parsing in Quickstart.
        quoted = f'"{path}"' if "\\" in path else shlex.quote(path)
        parts += ["--config", quoted]
    return " ".join(parts)


async def kometa_run(up: Upstream, app: dict, mode: str) -> str:
    data = await _kometa(up, app, "POST", "/start-kometa", json={"command": kometa_command(app, mode)}, timeout=60)
    if (data or {}).get("status") == "queued":
        return "Kometa run queued until Plex maintenance ends"
    return "Kometa run started"


async def kometa_stop(up: Upstream, app: dict) -> str:
    data = await _kometa(up, app, "POST", "/stop-kometa", json={}, timeout=60)
    return (data or {}).get("warning") or "Kometa stop requested"


async def kometa_view(up: Upstream, app: dict) -> dict:
    status = await kometa_status(up, app)
    try:
        log = str((await _kometa(up, app, "GET", "/tail-log", params={"size": 60}) or {}).get("log", ""))
    except UpstreamError:
        log = ""
    return {"status": status["status"], "elapsed": status.get("elapsed_seconds"), "cpu": status.get("cpu_percent"),
            "memory_mb": status.get("memory_rss_mb"), "log": log[-12000:]}


async def previews_view(up: Upstream, app: dict) -> dict:
    async def part(path):
        try:
            return await up.get(app, path)
        except UpstreamError:
            return None
    jobs, stats, state, libraries, schedules = await asyncio.gather(
        part("/api/jobs?per_page=12"), part("/api/jobs/stats"), part("/api/processing/state"),
        part("/api/libraries"), part("/api/schedules"))
    if all(x is None for x in (jobs, stats, state)):
        await up.get(app, "/api/jobs/stats")  # raise the real reason
    return {
        "stats": stats or {}, "paused": (state or {}).get("paused"),
        "jobs": [{"id": j.get("id"), "name": j.get("library_name") or j.get("id"), "status": j.get("status"),
                  "percent": (j.get("progress") or {}).get("percent", 0)} for j in (jobs or {}).get("jobs", [])],
        "libraries": [{"id": str(x.get("id")), "name": x.get("name"), "server_id": x.get("server_id"),
                       "server_name": x.get("server_name")} for x in (libraries or {}).get("libraries", [])],
        "schedules": [{"id": s.get("id"), "name": s.get("name"), "enabled": s.get("enabled"),
                       "next_run": s.get("next_run")} for s in (schedules or {}).get("schedules", [])],
    }


async def previews_action(up: Upstream, app: dict, action: str, target: str, server: str) -> str:
    safe_id = target.replace("-", "").replace("_", "").isalnum()
    if action == "scan" and target:
        body = ({"libraries": [{"server_id": server, "library_id": target}]} if server
                else {"library_ids": [target]})
        await up.post(app, "/api/jobs", body, timeout=60)
        return "Library job started"
    if action == "schedule" and safe_id:
        await up.post(app, f"/api/schedules/{target}/run", {})
        return "Schedule started"
    if action == "cancel" and safe_id:
        await up.post(app, f"/api/jobs/{target}/cancel", {})
        return "Job cancelled"
    if action == "clear":
        await up.post(app, "/api/jobs/clear", {"statuses": ["completed"]})
        return "Completed jobs cleared"
    if action in ("pause", "resume"):
        await up.post(app, f"/api/processing/{action}", {})
        return f"Processing {action}d"
    raise UpstreamError("Unknown action", 404)
