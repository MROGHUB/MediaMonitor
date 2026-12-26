"""MediaMonitor web server."""
import asyncio
import base64
import hashlib
import secrets
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, adapters, indexing, library, meta
from .catalog import GROUPS, TYPES
from .store import ConfigError, Store, env, hash_password
from .torrents import CLIENTS
from .upstream import Upstream, UpstreamError

STATIC = Path(__file__).parent / "static"
AUTH_USER, AUTH_PASSWORD = env("AUTH_USER"), env("AUTH_PASSWORD")


class Vault:
    """Search results kept server-side: they can contain links with API keys."""

    def __init__(self, limit: int = 1000):
        self.items: OrderedDict[str, tuple] = OrderedDict()
        self.limit = limit

    def put(self, *value) -> str:
        token = secrets.token_urlsafe(12)
        self.items[token] = value
        while len(self.items) > self.limit:
            self.items.popitem(last=False)
        return token

    def get(self, token: str, owner: str):
        value = self.items.get(token)
        if value is None or value[0] != owner:
            raise UpstreamError("That result expired. Search again", 410)
        return value[1]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.store = Store(env("DATA_DIR", "/data"))
    app.state.up = Upstream()
    app.state.vault = Vault()
    app.state.verified = set()
    app.state.history = {}
    yield
    await app.state.up.close()


app = FastAPI(title="MediaMonitor", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def store() -> Store:
    return app.state.store


def up() -> Upstream:
    return app.state.up


async def authorised(request: Request) -> bool:
    if AUTH_USER and AUTH_PASSWORD:
        user, stored = AUTH_USER, None
    else:
        user, stored = store().data.get("auth_user"), store().data.get("auth_hash")
        if not (user and stored):
            return True
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        given_user, _, password = base64.b64decode(value).decode().partition(":")
    except ValueError:
        return False
    if not secrets.compare_digest(given_user.encode(), user.encode()):
        return False
    if stored is None:
        return secrets.compare_digest(password.encode(), AUTH_PASSWORD.encode())
    # Password hashing is deliberately slow, so remember logins that already passed.
    key = hashlib.sha256(f"{stored}:{value}".encode()).hexdigest()
    if key in app.state.verified:
        return True
    hashed = await asyncio.to_thread(hash_password, password, stored.split("$")[0])
    if secrets.compare_digest(hashed, stored):
        app.state.verified.add(key)
        return True
    return False


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.url.path != "/healthz":
        if not await authorised(request):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="MediaMonitor"'})
        # Stops other websites open in your browser from changing anything here.
        if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "MediaMonitor":
            return JSONResponse({"error": "Missing X-Requested-With header"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: http: data:; frame-ancestors 'none'")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(UpstreamError)
@app.exception_handler(ConfigError)
async def known_error(_: Request, exc):
    return JSONResponse({"error": str(exc)}, status_code=exc.status)


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/healthz")
async def healthz():
    return {"status": "healthy"}


# ---------------------------------------------------------------- settings
class Options(BaseModel):
    refresh: int = Field(default=10, ge=5, le=300)
    upcoming_days: int = Field(default=7, ge=1, le=60)
    page_size: int = Field(default=50, ge=10, le=200)
    add_monitored: bool = True
    add_search: bool = True
    result_limit: int = Field(default=100, ge=10, le=500)
    min_seeders: int = Field(default=0, ge=0, le=100000)
    route_releases: bool = True
    download_refresh: int = Field(default=5, ge=2, le=120)
    confirm_stop: bool = True
    force_previews: bool = False
    disk_warn: int = Field(default=90, ge=50, le=99)


def options_now() -> dict:
    saved = dict(store().data.get("options") or {})
    saved.setdefault("refresh", store().data.get("refresh", 10))
    return Options(**{k: v for k, v in saved.items() if k in Options.model_fields}).model_dump()


def save_data(data: dict) -> None:
    previous, store().data = store().data, data
    try:
        store().save()
    except ConfigError:
        store().data = previous
        raise


@app.put("/api/options")
async def save_options(body: dict):
    merged = options_now() | body
    try:
        checked = Options(**merged)
    except ValueError:
        raise ConfigError("One of those values is out of range") from None
    save_data(dict(store().data) | {"options": checked.model_dump()})
    return {"message": "Settings saved", "options": checked.model_dump()}


def settings_view() -> dict:
    data = store().data
    env_auth = bool(AUTH_USER and AUTH_PASSWORD)
    return {"version": __version__, "types": TYPES, "groups": GROUPS, "options": options_now(),
            "auth_user": AUTH_USER if env_auth else data.get("auth_user", ""),
            "auth_enabled": env_auth or bool(data.get("auth_hash")), "auth_from_env": env_auth,
            "apps": [store().public(i) for i in store().instances]}


@app.get("/api/config")
async def config():
    return settings_view()


class Preferences(BaseModel):
    auth_user: str = Field(default="", max_length=60)
    auth_password: str = Field(default="", max_length=200)


@app.put("/api/preferences")
async def preferences(body: Preferences):
    data = dict(store().data)
    user = body.auth_user.strip()
    if not (AUTH_USER and AUTH_PASSWORD):
        if not user:
            data["auth_user"] = data["auth_hash"] = ""
        elif ":" in user:
            raise ConfigError("Username cannot contain a colon")
        elif body.auth_password:
            data["auth_user"], data["auth_hash"] = user, hash_password(body.auth_password)
        elif user != data.get("auth_user"):
            raise ConfigError("Enter a password for this username")
    save_data(data)
    app.state.verified.clear()
    return {"message": "Login saved"}


@app.post("/api/apps/test")
async def test_app(body: dict):
    candidate = store().build(body, body.get("id") or None)
    probe = Upstream(up().transport)
    try:
        found = await adapters.version(probe, candidate)
    finally:
        await probe.close()
    return {"message": f"Connected. Version {found}"}


@app.post("/api/apps")
async def create_app(body: dict):
    item = store().build(body)
    store().put(item)
    return {"message": f"Added {item['name']}", "app": store().public(item)}


@app.put("/api/apps/{app_id}")
async def update_app(app_id: str, body: dict):
    item = store().build(body, app_id)
    store().put(item)
    await up().forget(app_id)
    return {"message": f"Saved {item['name']}", "app": store().public(item)}


@app.delete("/api/apps/{app_id}")
async def delete_app(app_id: str):
    store().delete(app_id)
    await up().forget(app_id)
    return {"message": "Removed"}


# ---------------------------------------------------------------- dashboard
def enabled(*types: str) -> list[dict]:
    return [i for i in store().instances if i["enabled"] and (not types or i["type"] in types)]


async def snapshot(item: dict) -> dict:
    info = {"id": item["id"], "type": item["type"], "name": item["name"], "group": TYPES[item["type"]]["group"],
            "url": item.get("public_url") or item["url"], "online": False, "version": None, "latency": None,
            "error": None, "stats": [], "actions": [], "warnings": []}
    started = time.monotonic()
    try:
        info["version"] = await adapters.version(up(), item)
        info["latency"] = round((time.monotonic() - started) * 1000)
        info["online"] = True
        info["stats"], extra = await adapters.stats(up(), item, info["warnings"])
        info["actions"] = adapters.actions_for(item["type"], extra)
    except UpstreamError as exc:
        info["error"] = str(exc)
    except Exception:  # one odd reply must not take down the whole page
        info["error"] = f"{item['name']} sent data MediaMonitor could not read"
    if item["type"] == "kometa" and info["online"]:
        info["version"] = None
    return info


@app.get("/api/overview")
async def overview():
    return {"apps": await asyncio.gather(*(snapshot(i) for i in enabled()))}


async def guarded(coro, item: dict, errors: list) -> list:
    try:
        return await coro
    except Exception:
        errors.append(f"Could not read {item['name']}")
        return []


@app.get("/api/activity")
async def activity():
    errors: list[str] = []
    items = enabled()
    moving, coming = await asyncio.gather(
        asyncio.gather(*(guarded(adapters.activity(up(), i, errors), i, errors) for i in items)),
        asyncio.gather(*(guarded(adapters.upcoming(up(), i, errors, options_now()["upcoming_days"]), i, errors) for i in items)))
    return {"motion": [r for rows in moving for r in rows],
            "upcoming": sorted((r for rows in coming for r in rows), key=lambda r: r["date"])[:30],
            "errors": errors}


async def app_health(item: dict) -> dict:
    out = {"id": item["id"], "name": item["name"], "type": item["type"], "group": TYPES[item["type"]]["group"],
           "online": False, "latency": None, "issues": [], "disks": []}
    started = time.monotonic()
    try:
        await adapters.version(up(), item)
        out["online"], out["latency"] = True, round((time.monotonic() - started) * 1000)
        out.update(await adapters.health(up(), item))
    except UpstreamError as exc:
        out["issues"] = [{"level": "error", "message": str(exc), "wiki": None}]
    except Exception:
        out["issues"] = [{"level": "error", "message": "Health data could not be read", "wiki": None}]
    history = app.state.history.setdefault(item["id"], deque(maxlen=40))
    history.append({"online": out["online"], "latency": out["latency"]})
    out["history"] = list(history)
    return out


@app.get("/api/health")
async def health():
    results = await asyncio.gather(*(app_health(i) for i in enabled()))
    limit = options_now()["disk_warn"]
    for r in results:
        for d in r["disks"]:
            if d["total"] and 100 * (d["total"] - d["free"]) / d["total"] >= limit:
                r["issues"].append({"level": "warning", "message": f"Disk {d['path']} is over {limit}% full", "wiki": None})
    levels = {i["level"] for r in results for i in r["issues"]}
    status = "error" if "error" in levels else "warning" if levels else "ok"
    return {"status": status, "apps": results}


@app.post("/api/apps/{app_id}/actions/{action}")
async def action(app_id: str, action: str):
    return {"message": await adapters.run_action(up(), store().get(app_id), action)}


@app.post("/api/recheck")
async def recheck():
    async def one(item):
        try:
            await up().post(item, f"{adapters.ARR_API[item['type']]}/command", {"name": "CheckHealth"})
        except UpstreamError:
            pass
    await asyncio.gather(*(one(i) for i in enabled(*adapters.ARR_API)))
    return {"message": "Health checks requested"}


# ---------------------------------------------------------------- search and add
@app.get("/api/apps/{app_id}/lookup")
async def lookup(app_id: str, q: str = Query(min_length=2, max_length=200)):
    item = store().get(app_id, *adapters.MEDIA)
    spec = adapters.MEDIA[item["type"]]
    found = await up().get(item, f"{adapters.ARR_API[item['type']]}/{spec['resource']}/lookup",
                           params={"term": q}, timeout=45)
    results = []
    for i in (found or [])[:30]:
        results.append({"token": app.state.vault.put(app_id, i), "title": i.get(spec["title"]), "year": i.get("year"),
                        "overview": i.get("overview") or "", "poster": library.poster(i), "added": bool(i.get("id"))})
    return {"results": results}


@app.get("/api/apps/{app_id}/options")
async def options(app_id: str):
    item = store().get(app_id, *adapters.MEDIA)
    api = adapters.ARR_API[item["type"]]
    wanted = ["qualityprofile", "rootfolder"]
    if adapters.MEDIA[item["type"]]["metadata"]:
        wanted.append("metadataprofile")
    data = await asyncio.gather(*(up().get(item, f"{api}/{w}") for w in wanted))
    named = lambda rows: [{"id": r["id"], "name": r["name"]} for r in rows]  # noqa: E731
    return {"profiles": named(data[0]),
            "folders": [{"path": f["path"], "free": f.get("freeSpace")} for f in data[1]],
            "metadata": named(data[2]) if len(data) > 2 else []}


class AddRequest(BaseModel):
    token: str
    profile: int
    folder: str
    metadata: int | None = None
    monitored: bool = True
    search: bool = True


@app.post("/api/apps/{app_id}/add")
async def add(app_id: str, body: AddRequest):
    item = store().get(app_id, *adapters.MEDIA)
    spec = adapters.MEDIA[item["type"]]
    media = dict(app.state.vault.get(body.token, app_id))
    if media.get("id"):
        raise UpstreamError("Already in your library", 409)
    media.update(qualityProfileId=body.profile, rootFolderPath=body.folder, monitored=body.monitored)
    options = {spec["search"]: body.search}
    if item["type"] == "radarr":
        media["minimumAvailability"] = "released"
    else:
        options["monitor"] = "all" if body.monitored else "none"
    if item["type"] == "sonarr":
        media["seasonFolder"] = True
    if spec["metadata"]:
        if body.metadata is None:
            raise UpstreamError("Choose a metadata profile", 400)
        media["metadataProfileId"] = body.metadata
    media["addOptions"] = options
    await up().post(item, f"{adapters.ARR_API[item['type']]}/{spec['resource']}", media, timeout=60)
    up().clear_cache(app_id)
    return {"message": f"Added {media.get(spec['title'])}"}


# ---------------------------------------------------------------- library
class Changes(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=2000)
    monitored: bool | None = None
    profile: int | None = None
    metadata: int | None = None
    season_folder: bool | None = None
    series_type: Literal["standard", "daily", "anime"] | None = None
    availability: Literal["announced", "inCinemas", "released"] | None = None


@app.get("/api/apps/{app_id}/library")
async def library_browse(app_id: str, q: str = Query("", max_length=200), show: str = "all", page: int = Query(1, ge=1)):
    item = store().get(app_id, *adapters.MEDIA)
    return await library.browse(up(), item, q.strip(), show, page, options_now()["page_size"])


@app.put("/api/apps/{app_id}/library")
async def library_update(app_id: str, body: Changes):
    item = store().get(app_id, *adapters.MEDIA)
    changes = body.model_dump(exclude={"ids"})
    return {"message": await library.update(up(), item, body.ids, changes)}


@app.post("/api/apps/{app_id}/library/{item_id}/{action}")
async def library_command(app_id: str, item_id: int, action: str):
    return {"message": await library.command(up(), store().get(app_id, *adapters.MEDIA), item_id, action)}


# ---------------------------------------------------------------- indexing
@app.get("/api/apps/{app_id}/indexers")
async def indexer_health(app_id: str):
    return {"indexers": await indexing.indexers(up(), store().get(app_id, "prowlarr"))}


@app.get("/api/apps/{app_id}/releases")
async def releases(app_id: str, q: str = Query(min_length=2, max_length=200),
                   category: list[int] = Query(default=[]), indexer: list[int] = Query(default=[])):
    item = store().get(app_id, "prowlarr")
    options = options_now()
    params = {"query": q, "type": "search", "limit": options["result_limit"]}
    if category:
        params["categories"] = category
    if indexer:
        params["indexerIds"] = indexer
    found = await up().get(item, "/api/v1/search", params=params, timeout=90)
    results = []
    for r in sorted(found or [], key=lambda r: r.get("seeders") or 0, reverse=True):
        if r.get("protocol") != "usenet" and (r.get("seeders") or 0) < options["min_seeders"]:
            continue
        keep = ("guid", "indexerId", "title", "downloadUrl", "magnetUrl", "protocol", "publishDate")
        token = app.state.vault.put(app_id, {k: r.get(k) for k in keep})
        cats = [c.get("id", 0) for c in r.get("categories") or []]
        results.append({"token": token, "title": r.get("title"), "indexer": r.get("indexer"), "size": r.get("size"),
                        "seeders": r.get("seeders"), "age": r.get("age"), "protocol": r.get("protocol"),
                        "kind": indexing.suggest(cats),
                        "category": next((c.get("name") for c in r.get("categories") or []), "")})
        if len(results) >= options["result_limit"]:
            break
    return {"results": results}


class Grab(BaseModel):
    token: str
    target: str = ""


@app.post("/api/apps/{app_id}/grab")
async def grab(app_id: str, body: Grab):
    item = store().get(app_id, "prowlarr")
    release = app.state.vault.get(body.token, app_id)
    if body.target:
        target = store().get(body.target, *adapters.MEDIA)
        return {"message": await indexing.push(up(), target, release)}
    await up().post(item, "/api/v1/search", {"guid": release["guid"], "indexerId": release["indexerId"]}, timeout=60)
    return {"message": "Sent to Prowlarr's download client"}


# ---------------------------------------------------------------- downloads
def torrent_client(app_id: str):
    item = store().get(app_id, *CLIENTS)
    return CLIENTS[item["type"]](up(), item)


async def client_view(item: dict) -> dict:
    client = CLIENTS[item["type"]](up(), item)
    out = {"id": item["id"], "name": item["name"], "type": item["type"], "online": False, "version": None,
           "latency": None, "error": None, "controls": client.controls, "per_torrent_limits": client.per_torrent_limits,
           "limits": None, "torrents": []}
    started = time.monotonic()
    try:
        out["version"] = await client.version()
        out["latency"], out["online"] = round((time.monotonic() - started) * 1000), True
        out["torrents"] = sorted(await client.list(), key=lambda t: (t["state"] != "downloading", t["name"].lower()))
        out["limits"] = await client.limits()
    except UpstreamError as exc:
        out["error"] = str(exc)
    except Exception:
        out["error"] = f"{item['name']} sent data MediaMonitor could not read"
    return out


@app.get("/api/downloads")
async def downloads():
    return {"clients": await asyncio.gather(*(client_view(i) for i in enabled(*CLIENTS)))}


HASH = r"^[A-Fa-f0-9]{32,64}$"


class TorrentControl(BaseModel):
    hash: str | None = Field(default=None, pattern=HASH)
    action: Literal["start", "pause", "stop"]


@app.post("/api/apps/{app_id}/torrents/control")
async def torrent_control(app_id: str, body: TorrentControl):
    client = torrent_client(app_id)
    if body.action not in client.controls:
        raise UpstreamError(f"{client.app['name']} does not support {body.action}", 400)
    await client.control([body.hash] if body.hash else None, body.action)
    return {"message": {"start": "Started", "pause": "Paused", "stop": "Stopped"}[body.action]}


class Limits(BaseModel):
    hash: str | None = Field(default=None, pattern=HASH)
    down: int = Field(ge=0, le=10_000_000)
    up: int = Field(ge=0, le=10_000_000)


@app.post("/api/apps/{app_id}/torrents/limit")
async def torrent_limit(app_id: str, body: Limits):
    await torrent_client(app_id).set_limits(body.down, body.up, [body.hash] if body.hash else None)
    return {"message": "Speed limit saved"}


class TorrentAdd(BaseModel):
    url: str = Field(min_length=8, max_length=4000)


@app.post("/api/apps/{app_id}/torrents/add")
async def torrent_add(app_id: str, body: TorrentAdd):
    url = body.url.strip()
    if not url.startswith(("magnet:?", "http://", "https://")):
        raise UpstreamError("Paste a magnet link or an http(s) address of a .torrent file", 400)
    await torrent_client(app_id).add(url)
    return {"message": "Torrent added"}


# ---------------------------------------------------------------- previews
@app.get("/api/apps/{app_id}/media")
async def preview_search(app_id: str, q: str = Query(min_length=2, max_length=200)):
    item = store().get(app_id, "previews")
    data = await up().get(item, "/api/media/search", params={"q": q}, timeout=45)
    return {"results": [{"title": r.get("title"), "year": r.get("year"), "kind": r.get("kind"),
                         "paths": r.get("paths", [])} for r in data.get("results", [])]}


class ProcessRequest(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=50)
    force: bool = False


@app.post("/api/apps/{app_id}/process")
async def preview_process(app_id: str, body: ProcessRequest):
    await up().post(store().get(app_id, "previews"), "/api/jobs/manual",
                    {"file_paths": body.paths, "force_regenerate": body.force})
    return {"message": "Preview job queued"}


# ---------------------------------------------------------------- meta management
@app.get("/api/apps/{app_id}/meta")
async def meta_view(app_id: str):
    item = store().get(app_id, "previews", "kometa")
    view = meta.previews_view if item["type"] == "previews" else meta.kometa_view
    return await view(up(), item)


class MetaAction(BaseModel):
    action: str
    target: str = Field(default="", max_length=100)
    server: str = Field(default="", max_length=100)


@app.post("/api/apps/{app_id}/meta")
async def meta_action(app_id: str, body: MetaAction):
    item = store().get(app_id, "previews", "kometa")
    if item["type"] == "previews":
        return {"message": await meta.previews_action(up(), item, body.action, body.target, body.server)}
    if body.action == "stop":
        return {"message": await meta.kometa_stop(up(), item)}
    if body.action == "run":
        return {"message": await meta.kometa_run(up(), item, body.target or "all")}
    raise UpstreamError("Unknown action", 404)
