"""qBittorrent, Transmission, Deluge and rTorrent behind one interface.

version(), list(), control(hashes, action), limits(), set_limits(down, up, hashes), add(url).
hashes=None means every torrent. Speed limits are KiB/s and 0 means unlimited.
"""
import xmlrpc.client

import httpx

from .upstream import Upstream, UpstreamError


def row(hash_, name, progress, state, down=0, up=0, eta=None, size=0, ratio=0, error="",
        down_limit=0, up_limit=0):
    eta = eta if eta and 0 < eta < 8_640_000 else None
    return {"hash": hash_, "name": name, "progress": round(progress * 100, 1), "state": state, "down": down,
            "up": up, "eta": eta, "size": size, "ratio": round(max(ratio or 0, 0), 2), "error": error,
            "down_limit": max(int(down_limit or 0), 0), "up_limit": max(int(up_limit or 0), 0)}


class Client:
    controls = ("start", "stop")
    per_torrent_limits = True

    def __init__(self, up: Upstream, app: dict):
        self.up, self.app = up, app

    def fail(self, message: str):
        raise UpstreamError(f"{self.app['name']}: {message}")


class QBittorrent(Client):
    async def _call(self, method: str, path: str, data=None, retry=True) -> httpx.Response:
        if self.app.get("username") and not self.up.session.get(self.app["id"]):
            reply = await self.up.send(self.app, "POST", "/api/v2/auth/login",
                                       data={"username": self.app["username"], "password": self.app.get("password", "")})
            if reply.status_code not in (200, 204) or reply.text.strip() == "Fails.":
                self.fail("login failed")
            self.up.session[self.app["id"]] = True
        response = await self.up.send(self.app, method, f"/api/v2/{path}", data=data)
        if response.status_code in (401, 403) and retry:
            self.up.session.pop(self.app["id"], None)
            return await self._call(method, path, data, retry=False)
        if response.status_code in (401, 403):
            self.fail("login failed")
        return response

    async def version(self) -> str:
        response = await self._call("GET", "app/version")
        text = response.text.strip()
        if response.status_code != 200 or len(text) > 30 or "<" in text:
            self.fail("unexpected reply. Check the address")
        return text.lstrip("v")

    async def list(self) -> list[dict]:
        items = self.up.parse(self.app, await self._call("GET", "torrents/info"))
        states = {"pausedDL": "paused", "stoppedDL": "paused", "pausedUP": "paused", "stoppedUP": "paused",
                  "uploading": "seeding", "stalledUP": "seeding", "forcedUP": "seeding", "queuedUP": "queued",
                  "downloading": "downloading", "forcedDL": "downloading", "metaDL": "downloading",
                  "stalledDL": "stalled", "queuedDL": "queued", "error": "error", "missingFiles": "error"}
        return [row(t["hash"], t["name"], t.get("progress", 0), states.get(t.get("state"), "checking"),
                    t.get("dlspeed", 0), t.get("upspeed", 0), t.get("eta"), t.get("size", 0), t.get("ratio", 0),
                    down_limit=t.get("dl_limit", 0) / 1024, up_limit=t.get("up_limit", 0) / 1024)
                for t in items or []]

    async def control(self, hashes, action: str):
        data = {"hashes": "|".join(hashes) if hashes else "all"}
        # qBittorrent 5 renamed pause/resume to stop/start.
        response = await self._call("POST", f"torrents/{action}", data)
        if response.status_code == 404:
            response = await self._call("POST", f"torrents/{'resume' if action == 'start' else 'pause'}", data)
        if response.status_code >= 300:
            self.fail("request refused")

    async def limits(self) -> dict:
        out = {}
        for key, path in (("down", "transfer/downloadLimit"), ("up", "transfer/uploadLimit")):
            text = (await self._call("GET", path)).text.strip()
            out[key] = int(text) // 1024 if text.isdigit() else 0
        return out

    async def set_limits(self, down: int, up: int, hashes=None):
        for value, kind in ((down, "Download"), (up, "Upload")):
            data = {"limit": value * 1024}
            if hashes:
                data["hashes"] = "|".join(hashes)
            response = await self._call("POST", f"{'torrents' if hashes else 'transfer'}/set{kind}Limit", data)
            if response.status_code >= 300:
                self.fail("could not set the speed limit")

    async def add(self, url: str):
        response = await self._call("POST", "torrents/add", {"urls": url})
        if response.status_code >= 300 or response.text.strip() == "Fails.":
            self.fail("could not add that torrent")


class Transmission(Client):
    async def _rpc(self, method: str, arguments: dict | None = None) -> dict:
        auth = (self.app["username"], self.app.get("password", "")) if self.app.get("username") else None
        path = "" if self.app["url"].endswith("/rpc") else "/transmission/rpc"
        for _ in range(2):
            headers = {"X-Transmission-Session-Id": self.up.session.get(self.app["id"], "")}
            response = await self.up.send(self.app, "POST", path, headers=headers, auth=auth,
                                          json={"method": method, "arguments": arguments or {}})
            if response.status_code != 409:
                break
            self.up.session[self.app["id"]] = response.headers.get("X-Transmission-Session-Id", "")
        body = self.up.parse(self.app, response)
        if not isinstance(body, dict) or body.get("result") != "success":
            self.fail(str((body or {}).get("result", "unexpected reply")))
        return body.get("arguments", {})

    async def version(self) -> str:
        return (await self._rpc("session-get")).get("version", "")

    async def list(self) -> list[dict]:
        fields = ["hashString", "name", "percentDone", "status", "rateDownload", "rateUpload", "eta",
                  "totalSize", "uploadRatio", "errorString",
                  "downloadLimit", "downloadLimited", "uploadLimit", "uploadLimited"]
        states = {0: "paused", 1: "queued", 2: "checking", 3: "queued", 4: "downloading", 5: "queued", 6: "seeding"}
        items = (await self._rpc("torrent-get", {"fields": fields})).get("torrents", [])
        return [row(t["hashString"], t["name"], t.get("percentDone", 0),
                    "error" if t.get("errorString") else states.get(t.get("status"), "checking"),
                    t.get("rateDownload", 0), t.get("rateUpload", 0), t.get("eta"), t.get("totalSize", 0),
                    t.get("uploadRatio", 0), t.get("errorString", ""),
                    t.get("downloadLimit", 0) if t.get("downloadLimited") else 0,
                    t.get("uploadLimit", 0) if t.get("uploadLimited") else 0) for t in items]

    async def control(self, hashes, action: str):
        await self._rpc("torrent-start" if action == "start" else "torrent-stop", {"ids": hashes} if hashes else {})

    async def limits(self) -> dict:
        s = await self._rpc("session-get")
        return {"down": s.get("speed-limit-down", 0) if s.get("speed-limit-down-enabled") else 0,
                "up": s.get("speed-limit-up", 0) if s.get("speed-limit-up-enabled") else 0}

    async def set_limits(self, down: int, up: int, hashes=None):
        if hashes:
            await self._rpc("torrent-set", {"ids": hashes, "downloadLimit": down, "downloadLimited": down > 0,
                                            "uploadLimit": up, "uploadLimited": up > 0})
        else:
            await self._rpc("session-set", {"speed-limit-down": down, "speed-limit-down-enabled": down > 0,
                                            "speed-limit-up": up, "speed-limit-up-enabled": up > 0})

    async def add(self, url: str):
        await self._rpc("torrent-add", {"filename": url})


class Deluge(Client):
    controls = ("start", "pause")

    async def _raw(self, method: str, params: list):
        response = await self.up.send(self.app, "POST", "/json", json={"method": method, "params": params, "id": 1})
        body = self.up.parse(self.app, response)
        if not isinstance(body, dict):
            self.fail("unexpected reply")
        return body

    async def _login(self):
        if (await self._raw("auth.login", [self.app.get("password", "")])).get("result") is not True:
            self.fail("wrong password")
        if not (await self._raw("web.connected", [])).get("result"):
            hosts = (await self._raw("web.get_hosts", [])).get("result") or []
            if not hosts:
                self.fail("the web UI has no daemon to connect to")
            await self._raw("web.connect", [hosts[0][0]])
        self.up.session[self.app["id"]] = True

    async def _call(self, method: str, params: list, retry=True):
        if not self.up.session.get(self.app["id"]):
            await self._login()
        body = await self._raw(method, params)
        if body.get("error"):
            if retry:  # expired session or dropped daemon connection
                self.up.session.pop(self.app["id"], None)
                return await self._call(method, params, retry=False)
            self.fail(str(body["error"].get("message", "request failed")))
        return body.get("result")

    async def version(self) -> str:
        try:
            return str(await self._call("daemon.get_version", []))
        except UpstreamError:
            return str(await self._call("daemon.info", []))

    async def list(self) -> list[dict]:
        keys = ["name", "progress", "state", "download_payload_rate", "upload_payload_rate", "eta",
                "total_size", "ratio", "max_download_speed", "max_upload_speed"]
        items = await self._call("core.get_torrents_status", [{}, keys]) or {}
        return [row(h, t["name"], t.get("progress", 0) / 100, t.get("state", "").lower(),
                    t.get("download_payload_rate", 0), t.get("upload_payload_rate", 0), t.get("eta"),
                    t.get("total_size", 0), t.get("ratio", 0),
                    down_limit=t.get("max_download_speed", 0), up_limit=t.get("max_upload_speed", 0))
                for h, t in items.items()]

    async def control(self, hashes, action: str):
        hashes = hashes or [t["hash"] for t in await self.list()]
        if hashes:
            await self._call("core.resume_torrents" if action == "start" else "core.pause_torrents", [hashes])

    async def limits(self) -> dict:
        s = await self._call("core.get_config_values", [["max_download_speed", "max_upload_speed"]]) or {}
        return {"down": max(int(s.get("max_download_speed", 0)), 0), "up": max(int(s.get("max_upload_speed", 0)), 0)}

    async def set_limits(self, down: int, up: int, hashes=None):
        values = {"max_download_speed": down or -1, "max_upload_speed": up or -1}
        if hashes:
            await self._call("core.set_torrent_options", [hashes, values])
        else:
            await self._call("core.set_config", [values])

    async def add(self, url: str):
        method = "core.add_torrent_magnet" if url.startswith("magnet:") else "core.add_torrent_url"
        await self._call(method, [url, {}])


class RTorrent(Client):
    """The address is the full XML-RPC endpoint, for example http://host/RPC2."""

    controls = ("start", "pause", "stop")
    per_torrent_limits = False

    async def _call(self, method: str, *params):
        auth = None
        if self.app.get("username"):
            auth = httpx.DigestAuth(self.app["username"], self.app.get("password", ""))
        body = xmlrpc.client.dumps(params, method)
        response = await self.up.send(self.app, "POST", "", content=body, auth=auth,
                                      headers={"Content-Type": "text/xml"})
        if response.status_code == 401 and auth:  # the web server may want Basic instead of Digest
            response = await self.up.send(self.app, "POST", "", content=body, headers={"Content-Type": "text/xml"},
                                          auth=(self.app["username"], self.app.get("password", "")))
        if response.status_code != 200:
            self.fail(f"HTTP {response.status_code}")
        try:
            return xmlrpc.client.loads(response.content)[0][0]
        except xmlrpc.client.Fault as exc:
            self.fail(exc.faultString)
        except Exception:
            self.fail("unexpected reply. Use the XML-RPC address")

    async def version(self) -> str:
        return str(await self._call("system.client_version"))

    async def list(self) -> list[dict]:
        fields = ["d.hash=", "d.name=", "d.size_bytes=", "d.completed_bytes=", "d.down.rate=", "d.up.rate=",
                  "d.ratio=", "d.state=", "d.is_active=", "d.message="]
        out = []
        for h, name, size, done, down, up, ratio, state, active, message in await self._call(
                "d.multicall2", "", "main", *fields):
            progress = done / size if size else 0
            status = "stopped" if not state else "paused" if not active else "seeding" if progress >= 1 else "downloading"
            eta = int((size - done) / down) if down and progress < 1 else None
            out.append(row(h, name, progress, status, down, up, eta, size, ratio / 1000, message))
        return out

    async def control(self, hashes, action: str):
        methods = {"start": ("d.open", "d.start", "d.resume"), "pause": ("d.pause",), "stop": ("d.stop",)}[action]
        for h in hashes or [t["hash"] for t in await self.list()]:
            for method in methods:
                await self._call(method, h)

    async def limits(self) -> dict:
        return {key: int(await self._call(f"throttle.global_{key}.max_rate", "")) // 1024 for key in ("down", "up")}

    async def set_limits(self, down: int, up: int, hashes=None):
        if hashes:
            self.fail("per-torrent speed limits are not supported")
        await self._call("throttle.global_down.max_rate.set", "", down * 1024)
        await self._call("throttle.global_up.max_rate.set", "", up * 1024)

    async def add(self, url: str):
        await self._call("load.start", "", url)


CLIENTS = {"qbittorrent": QBittorrent, "transmission": Transmission, "deluge": Deluge, "rtorrent": RTorrent}
