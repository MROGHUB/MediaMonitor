"""qBittorrent, Transmission, Deluge and rTorrent behind one interface.

version(), list(), set_running(hashes, running), add(url). hashes=None means every torrent.
"""
import xmlrpc.client

import httpx

from .upstream import Upstream, UpstreamError


def row(hash_, name, progress, state, down=0, up=0, eta=None, size=0, ratio=0, error=""):
    eta = eta if eta and 0 < eta < 8_640_000 else None
    return {"hash": hash_, "name": name, "progress": round(progress * 100, 1), "state": state, "down": down,
            "up": up, "eta": eta, "size": size, "ratio": round(max(ratio or 0, 0), 2), "error": error}


class Client:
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
                    t.get("dlspeed", 0), t.get("upspeed", 0), t.get("eta"), t.get("size", 0), t.get("ratio", 0))
                for t in items or []]

    async def set_running(self, hashes, running: bool):
        data = {"hashes": "|".join(hashes) if hashes else "all"}
        # qBittorrent 5 renamed pause/resume to stop/start.
        response = await self._call("POST", f"torrents/{'start' if running else 'stop'}", data)
        if response.status_code == 404:
            response = await self._call("POST", f"torrents/{'resume' if running else 'pause'}", data)
        if response.status_code >= 300:
            self.fail("request refused")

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
                  "totalSize", "uploadRatio", "errorString"]
        states = {0: "paused", 1: "queued", 2: "checking", 3: "queued", 4: "downloading", 5: "queued", 6: "seeding"}
        items = (await self._rpc("torrent-get", {"fields": fields})).get("torrents", [])
        return [row(t["hashString"], t["name"], t.get("percentDone", 0),
                    "error" if t.get("errorString") else states.get(t.get("status"), "checking"),
                    t.get("rateDownload", 0), t.get("rateUpload", 0), t.get("eta"), t.get("totalSize", 0),
                    t.get("uploadRatio", 0), t.get("errorString", "")) for t in items]

    async def set_running(self, hashes, running: bool):
        await self._rpc("torrent-start" if running else "torrent-stop", {"ids": hashes} if hashes else {})

    async def add(self, url: str):
        await self._rpc("torrent-add", {"filename": url})


class Deluge(Client):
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
                "total_size", "ratio"]
        items = await self._call("core.get_torrents_status", [{}, keys]) or {}
        return [row(h, t["name"], t.get("progress", 0) / 100, t.get("state", "").lower(),
                    t.get("download_payload_rate", 0), t.get("upload_payload_rate", 0), t.get("eta"),
                    t.get("total_size", 0), t.get("ratio", 0)) for h, t in items.items()]

    async def set_running(self, hashes, running: bool):
        hashes = hashes or [t["hash"] for t in await self.list()]
        if hashes:
            await self._call("core.resume_torrents" if running else "core.pause_torrents", [hashes])

    async def add(self, url: str):
        method = "core.add_torrent_magnet" if url.startswith("magnet:") else "core.add_torrent_url"
        await self._call(method, [url, {}])


class RTorrent(Client):
    """The address is the full XML-RPC endpoint, for example http://host/RPC2."""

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
            status = "paused" if not (state and active) else "seeding" if progress >= 1 else "downloading"
            eta = int((size - done) / down) if down and progress < 1 else None
            out.append(row(h, name, progress, status, down, up, eta, size, ratio / 1000, message))
        return out

    async def set_running(self, hashes, running: bool):
        for h in hashes or [t["hash"] for t in await self.list()]:
            await self._call("d.start" if running else "d.stop", h)
            if running:
                await self._call("d.resume", h)

    async def add(self, url: str):
        await self._call("load.start", "", url)


CLIENTS = {"qbittorrent": QBittorrent, "transmission": Transmission, "deluge": Deluge, "rtorrent": RTorrent}
