"""Fake replies for every supported app, with demo data."""
import json
import xmlrpc.client
from urllib.parse import parse_qs

import httpx

CALLS: list[tuple[str, str, object]] = []
GB = 1024 ** 3


def reply(data, status=200, headers=None):
    return httpx.Response(status, json=data, headers=headers)


def torrent_reply(request: httpx.Request, host: str, path: str) -> httpx.Response:
    if host == "qbittorrent":
        if path.endswith("/auth/login"):
            ok = parse_qs(request.content.decode())["password"] == ["pw"]
            return httpx.Response(200, text="Ok." if ok else "Fails.", headers={"set-cookie": "SID=1; path=/"} if ok else {})
        if "SID=1" not in request.headers.get("cookie", ""):
            return httpx.Response(403)
        if path.endswith(("/transfer/downloadLimit", "/transfer/uploadLimit")):
            return httpx.Response(200, text="2048000")
        if path.endswith("/app/version"):
            return httpx.Response(200, text="v5.1.2")
        if path.endswith("/torrents/info"):
            return reply([{"hash": "a" * 40, "name": "Demo.Linux.ISO", "progress": 0.71, "state": "downloading",
                           "dlspeed": 8_400_000, "upspeed": 900_000, "eta": 540, "size": 6 * GB, "ratio": 0.4},
                          {"hash": "b" * 40, "name": "Demo.Archive", "progress": 1, "state": "stalledUP",
                           "size": 2 * GB, "ratio": 2.1}])
        return httpx.Response(200, text="Ok.")
    if host == "transmission":
        if request.headers.get("x-transmission-session-id") != "abc":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "abc"})
        method = json.loads(request.content)["method"]
        args = {"version": "4.0.6", "speed-limit-down": 500, "speed-limit-down-enabled": True} if method == "session-get" else {"torrents": [
            {"hashString": "c" * 40, "name": "Demo.T", "percentDone": 0.5, "status": 4}]}
        return reply({"result": "success", "arguments": args})
    if host == "deluge":
        method = json.loads(request.content)["method"]
        result = {"auth.login": True, "web.connected": True, "daemon.get_version": "2.1.1",
                  "core.get_config_values": {"max_download_speed": -1.0, "max_upload_speed": 100.0},
                  "core.get_torrents_status": {"d" * 40: {"name": "Demo.D", "progress": 25.0, "state": "Downloading"}}}
        return reply({"result": result.get(method), "error": None, "id": 1})
    params, method = xmlrpc.client.loads(request.content)
    result = {"system.client_version": "0.9.8",
              "d.multicall2": [["E" * 40, "Demo.R", 100, 40, 10, 0, 500, 1, 1, ""]]}.get(method, 0)
    if method.startswith("throttle.") and not method.endswith(".set"):
        result = 1024000
    return httpx.Response(200, content=xmlrpc.client.dumps((result,), methodresponse=True))


def handler(request: httpx.Request) -> httpx.Response:
    host, path, method = request.url.host, request.url.path, request.method
    CALLS.append((method, f"{host}{path}", request.content.decode()))
    if host in ("qbittorrent", "transmission", "deluge", "rtorrent"):
        return torrent_reply(request, host, path)
    if host == "offline":
        raise httpx.ConnectError("refused")
    if host == "kometa":
        if path == "/kometa-status":
            return reply({"status": "not started"})
        if path == "/tail-log":
            return reply({"log": "[INFO] Demo Kometa log line"})
        return reply({"status": "Kometa started", "pid": 4})
    if request.headers.get("x-auth-token" if host == "previews" else "x-api-key") != "test-key":
        return reply({"message": "Unauthorized"}, 401)
    if path.endswith("/release/push"):
        rejected = "Unwanted" in request.content.decode()
        return reply([{"approved": not rejected, "rejected": rejected, "rejections": ["Not in library"] if rejected else []}])
    if method in ("POST", "PUT"):
        return reply({"id": 1}, 201)
    if path.endswith("/system/status"):
        if host == "bazarr":
            return reply({"data": {"bazarr_version": "1.5.2"}})
        return reply({"version": {"sonarr": "4.0.15", "radarr": "5.26.2", "lidarr": "2.11.2",
                                  "readarr": "0.4.18", "whisparr": "2.2.0", "prowlarr": "1.37.0"}[host]})
    if path == "/api/system/version":
        return reply({"current_version": "5.6.1"})
    if path.endswith("/lookup"):
        return reply([{"title": "Demo Title", "artistName": "Demo Artist", "authorName": "Demo Author",
                       "year": 2024, "tvdbId": 100, "tmdbId": 100, "overview": "Demo overview."}])
    if path == "/api/v3/series":
        return reply([{"id": n, "title": f"Demo Show {n:02}", "year": 2020, "monitored": n % 5 != 0, "qualityProfileId": 4,
                       "seriesType": "standard", "seasonFolder": True,
                       "statistics": {"episodeFileCount": 62, "episodeCount": 62 + n % 3, "sizeOnDisk": 90 * GB}}
                      for n in range(1, 49)])
    if path == "/api/v3/movie":
        return reply([{"id": n, "title": f"Demo Movie {n:03}", "monitored": True, "qualityProfileId": 4,
                       "hasFile": n <= 310, "sizeOnDisk": 8 * GB if n <= 310 else 0} for n in range(1, 318)])
    if path == "/api/v1/artist":
        return reply([{"statistics": {"trackFileCount": 140, "sizeOnDisk": 3 * GB}}] * 85)
    if path == "/api/v1/author":
        return reply([{"statistics": {"bookFileCount": 6, "sizeOnDisk": GB}}] * 12)
    if path.endswith("/wanted/missing"):
        return reply({"totalRecords": 23})
    if path.endswith("/queue/status"):
        return reply({"totalCount": 1})
    if path.endswith("/queue"):
        item = {"size": 100, "sizeleft": 38, "status": "downloading", "timeleft": "00:12:40", "title": "Demo"}
        if host == "sonarr":
            item |= {"series": {"title": "Demo Show"}, "episode": {"seasonNumber": 2, "episodeNumber": 5}}
        if host == "radarr":
            item |= {"movie": {"title": "Demo Movie", "year": 2025}}
        return reply({"records": [item] if host in ("sonarr", "radarr") else []})
    if path.endswith("/calendar"):
        if host == "sonarr":
            return reply([{"series": {"title": "Demo Show"}, "seasonNumber": 2, "episodeNumber": 6,
                           "airDateUtc": "2099-01-01T20:00:00Z"}])
        if host == "radarr":
            return reply([{"title": "Demo Movie Two", "digitalRelease": "2099-01-02T00:00:00Z"}])
        return reply([])
    if path == "/api/system/health":
        return reply({"data": []})
    if path.endswith("/health"):
        return reply([{"type": "warning", "message": "An update is available"}] if host == "radarr" else [])
    if path.endswith("/diskspace"):
        return reply([{"path": "/data", "freeSpace": 4096 * GB, "totalSpace": 16384 * GB}])
    if path.endswith(("/qualityprofile", "/metadataprofile")):
        return reply([{"id": 4, "name": "Standard"}])
    if path.endswith("/rootfolder"):
        return reply([{"path": "/data/media", "freeSpace": 4096 * GB}])
    if path == "/api/badges":
        return reply({"episodes": 14, "movies": 3, "providers": 0})
    if path == "/api/v1/indexer":
        return reply([{"id": i, "name": f"Demo Indexer {i}", "enable": True, "protocol": "torrent"} for i in range(1, 7)])
    if path == "/api/v1/indexerstats":
        return reply({"indexers": [{"indexerId": i, "numberOfQueries": 900 - i * 50, "numberOfGrabs": 40 - i, "averageResponseTime": 200 + i * 30} for i in range(1, 7)]})
    if path == "/api/v1/indexerstatus":
        return reply([])
    if path == "/api/v1/search":
        return reply([{"guid": "http://x/dl?apikey=SECRET", "indexerId": 1, "indexer": "Demo",
                       "title": "Demo.Release.1080p", "size": 4 * GB, "seeders": 42, "age": 3,
                       "protocol": "torrent", "categories": [{"id": 2000, "name": "Movies"}], "downloadUrl": "http://x/dl?apikey=SECRET"}])
    if path == "/api/libraries":
        return reply({"libraries": [{"id": "1", "name": "Movies", "server_id": "plex1", "server_name": "Plex"}]})
    if path == "/api/schedules":
        return reply({"schedules": [{"id": "nightly", "name": "Nightly scan", "enabled": True}]})
    if path == "/api/jobs":
        return reply({"jobs": [{"id": "abc123", "library_name": "Movies", "status": "running", "progress": {"percent": 40}}]})
    if path == "/api/jobs/stats":
        return reply({"pending": 0, "running": 76, "completed": 810, "failed": 0, "total": 897})
    if path == "/api/jobs/workers":
        return reply({"workers": [{"status": "processing", "current_title": "Demo Show S06E09",
                                   "progress_percent": 34.6, "speed": "92.6x", "eta": "17s"}]})
    if path == "/api/processing/state":
        return reply({"paused": False})
    if path == "/api/system/config-health":
        return reply({"config": {"warnings": []}, "media_mount_issues": []})
    if path == "/api/media/search":
        return reply({"results": [{"title": "Demo Movie", "year": 2025, "kind": "movie",
                                   "paths": ["/media/demo.mkv"]}]})
    return reply({"message": "not mocked"}, 404)
