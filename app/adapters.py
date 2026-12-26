"""Status, stats, activity, health and actions for every non-torrent and torrent app."""
import asyncio
from datetime import datetime, timedelta, timezone

from . import meta
from .torrents import CLIENTS
from .upstream import Upstream, UpstreamError

ARR_API = {"sonarr": "/api/v3", "radarr": "/api/v3", "whisparr": "/api/v3", "lidarr": "/api/v1",
           "readarr": "/api/v1", "prowlarr": "/api/v1"}

# How each searchable library app names things.
MEDIA = {
    "sonarr": {"resource": "series", "key": "tvdbId", "title": "title", "search": "searchForMissingEpisodes",
               "metadata": False},
    "radarr": {"resource": "movie", "key": "tmdbId", "title": "title", "search": "searchForMovie",
               "metadata": False},
    "lidarr": {"resource": "artist", "key": "foreignArtistId", "title": "artistName",
               "search": "searchForMissingAlbums", "metadata": True},
    "readarr": {"resource": "author", "key": "foreignAuthorId", "title": "authorName",
                "search": "searchForMissingBooks", "metadata": True},
}

MISSING = {"sonarr": "MissingEpisodeSearch", "radarr": "MissingMoviesSearch", "lidarr": "MissingAlbumSearch",
           "readarr": "MissingBookSearch"}


def actions_for(kind: str, stats_extra: dict) -> list[dict]:
    a = lambda i, label: {"id": i, "label": label}  # noqa: E731
    if kind in MISSING:
        return [a("search-missing", "Search missing"), a("rss-sync", "RSS sync")]
    if kind == "whisparr":
        return [a("rss-sync", "RSS sync")]
    if kind == "prowlarr":
        return [a("test-indexers", "Test indexers"), a("sync-apps", "Sync apps")]
    if kind == "kometa":
        return [a("stop", "Stop run")] if stats_extra.get("running") else [a("run-all", "Run Kometa")]
    if kind == "bazarr":
        return [a("subs-series", "Find episode subtitles"), a("subs-movies", "Find movie subtitles")]
    if kind == "previews":
        return [a("resume", "Resume") if stats_extra.get("paused") else a("pause", "Pause")]
    return [a("resume-all", "Start all"), a("pause-all", "Stop all")]


async def safe(coro, errors: list, default=None):
    try:
        return await coro
    except UpstreamError as exc:
        if str(exc) not in errors:
            errors.append(str(exc))
        return default


async def version(up: Upstream, app: dict) -> str:
    kind = app["type"]
    if kind in CLIENTS:
        return await CLIENTS[kind](up, app).version()
    if kind == "kometa":
        return (await meta.kometa_status(up, app))["status"]
    if kind == "previews":
        data = await up.get(app, "/api/system/version", timeout=8)
        found = data.get("current_version") if isinstance(data, dict) else None
    elif kind == "bazarr":
        data = await up.get(app, "/api/system/status", timeout=8)
        found = (data.get("data") or {}).get("bazarr_version") if isinstance(data, dict) else None
    else:
        data = await up.get(app, f"{ARR_API[kind]}/system/status", timeout=8)
        found = data.get("version") if isinstance(data, dict) else None
    if not found:
        raise UpstreamError(f"{app['name']} did not identify itself. Check the address and app type")
    return found


def stat(label, value, tone="", unit=""):
    return {"label": label, "value": value, "tone": tone, "unit": unit}


async def stats(up: Upstream, app: dict, errors: list) -> tuple[list, dict]:
    """Returns (stats, extra)."""
    kind = app["type"]
    if kind in CLIENTS:
        items = await safe(CLIENTS[kind](up, app).list(), errors)
        if items is None:
            return [], {}
        return [stat("torrents", len(items)),
                stat("downloading", sum(t["state"] == "downloading" for t in items)),
                stat("seeding", sum(t["state"] == "seeding" for t in items)),
                stat("down", sum(t["down"] for t in items), unit="rate"),
                stat("up", sum(t["up"] for t in items), unit="rate")], {}

    if kind == "kometa":
        data = await safe(meta.kometa_status(up, app), errors, {}) or {}
        running = data.get("status") in ("running", "scheduled_waiting")
        return [stat("state", (data.get("status") or "unknown").replace("_", " "))], {"running": running}

    if kind in MEDIA:
        api, resource = ARR_API[kind], MEDIA[kind]["resource"]
        items, queue, missing = await asyncio.gather(
            safe(up.cached(app, f"{api}/{resource}"), errors),
            safe(up.get(app, f"{api}/queue/status"), errors),
            safe(up.get(app, f"{api}/wanted/missing?page=1&pageSize=1&monitored=true"), errors))
        queued = (queue or {}).get("totalCount")
        out = []
        if items is not None:
            inner = [i.get("statistics") or {} for i in items]
            out.append(stat({"sonarr": "series", "radarr": "movies", "lidarr": "artists",
                             "readarr": "authors"}[kind], len(items)))
            if kind == "radarr":
                out.append(stat("downloaded", sum(bool(i.get("hasFile")) for i in items)))
                size = sum(i.get("sizeOnDisk", 0) for i in items)
            else:
                label, field = {"sonarr": ("episodes", "episodeFileCount"), "lidarr": ("tracks", "trackFileCount"),
                                "readarr": ("books", "bookFileCount")}[kind]
                out.append(stat(label, sum(s.get(field, 0) for s in inner)))
                size = sum(s.get("sizeOnDisk", 0) for s in inner)
        count = (missing or {}).get("totalRecords")
        out += [stat("missing", count, "warn" if count else ""), stat("queued", queued)]
        if items is not None:
            out.append(stat("on disk", size, unit="bytes"))
        return out, {}

    if kind == "whisparr":
        queue = await safe(up.get(app, "/api/v3/queue/status"), errors)
        return [stat("queued", (queue or {}).get("totalCount"))], {}

    if kind == "prowlarr":
        indexers, usage, status = await asyncio.gather(
            safe(up.get(app, "/api/v1/indexer"), errors), safe(up.get(app, "/api/v1/indexerstats"), errors),
            safe(up.get(app, "/api/v1/indexerstatus"), errors))
        rows = (usage or {}).get("indexers", [])
        failing = None if status is None else len({s.get("indexerId") for s in status})
        return [stat("indexers", None if indexers is None else len(indexers)),
                stat("enabled", None if indexers is None else sum(bool(i.get("enable")) for i in indexers)),
                stat("failing", failing, "bad" if failing else ""),
                stat("queries", None if usage is None else sum(r.get("numberOfQueries", 0) for r in rows)),
                stat("grabs", None if usage is None else sum(r.get("numberOfGrabs", 0) for r in rows))], {}

    if kind == "bazarr":
        badges = await safe(up.get(app, "/api/badges"), errors, {}) or {}
        return [stat(label, badges.get(key), "warn" if badges.get(key) else "") for label, key in
                (("episodes missing subtitles", "episodes"), ("movies missing subtitles", "movies"),
                 ("providers throttled", "providers"))], {}

    jobs, state = await asyncio.gather(
        safe(up.get(app, "/api/jobs/stats"), errors), safe(up.get(app, "/api/processing/state"), errors))
    jobs = jobs or {}
    paused = (state or {}).get("paused")
    return [stat(k, jobs.get(k), "bad" if k == "failed" and jobs.get(k) else "")
            for k in ("running", "pending", "completed", "failed")], {"paused": paused}


def motion(source, title, progress, detail="", warning=False):
    return {"app": source["id"], "source": source["name"], "title": title, "progress": progress,
            "detail": detail, "warning": warning}


def _queue_title(item: dict) -> str:
    if item.get("series") and item.get("episode"):
        e = item["episode"]
        return f"{item['series'].get('title')} S{e.get('seasonNumber', 0):02}E{e.get('episodeNumber', 0):02}"
    if item.get("movie"):
        return f"{item['movie'].get('title')} ({item['movie'].get('year')})"
    if item.get("artist") and item.get("album"):
        return f"{item['artist'].get('artistName')}: {item['album'].get('title')}"
    return item.get("title") or "Unknown"


async def activity(up: Upstream, app: dict, errors: list) -> list[dict]:
    """What this app is doing right now."""
    kind = app["type"]
    if kind in CLIENTS:
        items = await safe(CLIENTS[kind](up, app).list(), errors, [])
        busy = [t for t in items if t["state"] in ("downloading", "stalled", "error", "checking")]
        return [motion(app, t["name"], t["progress"], t["error"] or t["state"], t["state"] in ("stalled", "error"))
                | {"down": t["down"], "eta": t["eta"]} for t in busy[:30]]
    if kind == "previews":
        data = await safe(up.get(app, "/api/jobs/workers"), errors, {}) or {}
        return [motion(app, w.get("current_title") or w.get("current_file"), round(w.get("progress_percent", 0), 1),
                       " ".join(filter(None, [w.get("speed"), w.get("eta") and f"{w['eta']} left"])))
                for w in data.get("workers", []) if w.get("status") == "processing"]
    if kind == "kometa":
        data = await safe(meta.kometa_status(up, app), errors, {}) or {}
        if data.get("status") != "running":
            return []
        return [motion(app, "Kometa run", 0, "running") | {"indeterminate": True}]
    if kind not in MEDIA and kind != "whisparr":
        return []
    query = {"sonarr": "includeSeries=true&includeEpisode=true", "radarr": "includeMovie=true",
             "lidarr": "includeArtist=true&includeAlbum=true"}.get(kind, "")
    data = await safe(up.get(app, f"{ARR_API[kind]}/queue?page=1&pageSize=50&{query}"), errors, {}) or {}
    out = []
    for item in data.get("records", []):
        size, left = item.get("size") or 0, item.get("sizeleft") or 0
        out.append(motion(app, _queue_title(item), round(100 * (size - left) / size, 1) if size else 0,
                          " ".join(filter(None, [item.get("status"), item.get("timeleft")])),
                          item.get("trackedDownloadStatus") in ("warning", "error")))
    return out


async def upcoming(up: Upstream, app: dict, errors: list, days: int = 7) -> list[dict]:
    kind = app["type"]
    if kind not in MEDIA:
        return []
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    query = f"start={start:%Y-%m-%dT%H:%M:%SZ}&end={start + timedelta(days=days):%Y-%m-%dT%H:%M:%SZ}"
    query += {"sonarr": "&includeSeries=true", "lidarr": "&includeArtist=true",
              "readarr": "&includeAuthor=true"}.get(kind, "")
    out = []
    for i in await safe(up.get(app, f"{ARR_API[kind]}/calendar?{query}"), errors, []) or []:
        title, date = i.get("title"), i.get("releaseDate")
        if kind == "sonarr":
            title = (f"{(i.get('series') or {}).get('title', 'Unknown')} "
                     f"S{i.get('seasonNumber', 0):02}E{i.get('episodeNumber', 0):02}")
            date = i.get("airDateUtc")
        elif kind == "radarr":
            dates = sorted(d for d in (i.get(f) for f in ("inCinemas", "digitalRelease", "physicalRelease")) if d)
            date = next((d for d in dates if d[:10] >= f"{start:%Y-%m-%d}"), None)
        else:
            owner = (i.get("artist") or i.get("author") or {})
            name = owner.get("artistName") or owner.get("authorName")
            title = f"{name}: {title}" if name else title
        if date:
            out.append({"source": app["name"], "title": title, "date": date})
    return out


async def health(up: Upstream, app: dict) -> dict:
    """Issues and disks for an app that is already known to be online."""
    kind, errors, issues, disks = app["type"], [], [], []
    add = lambda level, message, wiki=None: issues.append({"level": level, "message": message, "wiki": wiki})  # noqa
    if kind in CLIENTS:
        for t in await safe(CLIENTS[kind](up, app).list(), errors, []):
            if t["state"] == "error" or t["error"]:
                add("warning", f"{t['name']}: {t['error'] or 'error'}")
    elif kind == "kometa":
        pass
    elif kind == "previews":
        data = await safe(up.get(app, "/api/system/config-health"), errors, {}) or {}
        for w in (data.get("config") or {}).get("warnings", []):
            add("warning", w if isinstance(w, str) else w.get("message") or w.get("title") or str(w))
        for m in data.get("media_mount_issues", []):
            add("error", "Media mount: " + str(m if isinstance(m, str) else m.get("message") or m.get("path") or m))
    elif kind == "bazarr":
        data = await safe(up.get(app, "/api/system/health"), errors, {}) or {}
        for i in data.get("data", []):
            add("warning", f"{i.get('object')}: {i.get('issue')}")
    else:
        for i in await safe(up.get(app, f"{ARR_API[kind]}/health"), errors, []) or []:
            add("error" if i.get("type") == "error" else "warning", i.get("message"), i.get("wikiUrl"))
        if kind != "prowlarr":
            for d in await safe(up.get(app, f"{ARR_API[kind]}/diskspace"), errors, []) or []:
                disks.append({"path": d.get("path"), "free": d.get("freeSpace"), "total": d.get("totalSpace")})
    for message in errors:
        add("error", message)
    return {"issues": issues, "disks": disks}


async def run_action(up: Upstream, app: dict, action: str) -> str:
    kind, name = app["type"], app["name"]
    label = next((a["label"] for a in actions_for(kind, {"paused": action == "resume", "running": action == "stop"}) if a["id"] == action), None)
    if label is None:
        raise UpstreamError("Unknown action", 404)
    if kind in CLIENTS:
        await CLIENTS[kind](up, app).control(None, "start" if action == "resume-all" else
                                             "stop" if "stop" in CLIENTS[kind].controls else "pause")
    elif kind == "kometa":
        return await (meta.kometa_stop(up, app) if action == "stop" else meta.kometa_run(up, app, "all"))
    elif kind == "previews":
        await up.post(app, f"/api/processing/{action}", {})
    elif kind == "bazarr":
        task = "series" if action == "subs-series" else "movies"
        await up.post(app, f"/api/system/tasks?taskid=wanted_search_missing_subtitles_{task}")
    elif action == "test-indexers":
        await up.post(app, "/api/v1/indexer/testall", {}, timeout=120)
        return f"{name}: all indexers passed"
    else:
        command = {"search-missing": MISSING.get(kind), "rss-sync": "RssSync",
                   "sync-apps": "ApplicationIndexerSync"}[action]
        await up.post(app, f"{ARR_API[kind]}/command", {"name": command})
    return f"{name}: {label.lower()} done" if kind in CLIENTS else f"{name}: {label.lower()} requested"
