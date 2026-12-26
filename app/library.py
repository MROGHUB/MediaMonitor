"""Browse and edit what Sonarr, Radarr, Lidarr and Readarr already have."""
import asyncio

from .adapters import ARR_API, MEDIA
from .upstream import Upstream, UpstreamError

ID_LIST = {"sonarr": "seriesIds", "radarr": "movieIds", "lidarr": "artistIds", "readarr": "authorIds"}


def poster(item: dict):
    return item.get("remotePoster") or next(
        (m.get("remoteUrl") for m in item.get("images", []) if m.get("coverType") in ("poster", "cover")), None)


def _row(kind: str, i: dict) -> dict:
    s = i.get("statistics") or {}
    if kind == "radarr":
        have, total, size = int(bool(i.get("hasFile"))), 1, i.get("sizeOnDisk", 0)
    else:
        key, total_key = {"sonarr": ("episodeFileCount", "episodeCount"), "lidarr": ("trackFileCount", "trackCount"),
                          "readarr": ("bookFileCount", "bookCount")}[kind]
        have, total, size = s.get(key, 0), s.get(total_key, 0), s.get("sizeOnDisk", 0)
    return {"id": i.get("id"), "title": i.get(MEDIA[kind]["title"]) or "Unknown", "year": i.get("year"),
            "monitored": bool(i.get("monitored")), "profile": i.get("qualityProfileId"), "have": have,
            "total": total, "size": size, "poster": poster(i), "series_type": i.get("seriesType"),
            "season_folder": i.get("seasonFolder"), "availability": i.get("minimumAvailability"),
            "metadata": i.get("metadataProfileId")}


async def browse(up: Upstream, app: dict, q: str, show: str, page: int, size: int) -> dict:
    kind = app["type"]
    api = ARR_API[kind]
    wanted = [up.cached(app, f"{api}/{MEDIA[kind]['resource']}"), up.get(app, f"{api}/qualityprofile")]
    if MEDIA[kind]["metadata"]:
        wanted.append(up.get(app, f"{api}/metadataprofile"))
    data = await asyncio.gather(*wanted)
    rows = [_row(kind, i) for i in data[0] or []]
    if q:
        rows = [r for r in rows if q.lower() in r["title"].lower()]
    keep = {"monitored": lambda r: r["monitored"], "unmonitored": lambda r: not r["monitored"],
            "missing": lambda r: r["monitored"] and r["have"] < r["total"]}.get(show)
    if keep:
        rows = [r for r in rows if keep(r)]
    rows.sort(key=lambda r: r["title"].lower())
    pages = max((len(rows) + size - 1) // size, 1)
    page = min(page, pages)
    named = lambda items: [{"id": x["id"], "name": x["name"]} for x in items or []]  # noqa: E731
    return {"items": rows[(page - 1) * size: page * size], "total": len(rows), "page": page, "pages": pages,
            "profiles": named(data[1]), "metadata": named(data[2]) if len(data) > 2 else []}


async def update(up: Upstream, app: dict, ids: list[int], changes: dict) -> str:
    kind = app["type"]
    names = {"monitored": "monitored", "profile": "qualityProfileId"}
    if kind == "sonarr":
        names |= {"series_type": "seriesType", "season_folder": "seasonFolder"}
    if kind == "radarr":
        names["availability"] = "minimumAvailability"
    if kind in ("lidarr", "readarr"):
        names["metadata"] = "metadataProfileId"
    body = {names[k]: v for k, v in changes.items() if k in names and v is not None}
    if not body:
        raise UpstreamError("Nothing to change", 400)
    body[ID_LIST[kind]] = ids
    await up.request(app, "PUT", f"{ARR_API[kind]}/{MEDIA[kind]['resource']}/editor", json=body, timeout=60)
    up.clear_cache(app["id"])
    return f"Updated {len(ids)} {'item' if len(ids) == 1 else 'items'}"


async def command(up: Upstream, app: dict, item_id: int, action: str) -> str:
    kind = app["type"]
    commands = {
        "sonarr": {"search": ("SeriesSearch", {"seriesId": item_id}),
                   "refresh": ("RefreshSeries", {"seriesIds": [item_id]})},
        "radarr": {"search": ("MoviesSearch", {"movieIds": [item_id]}),
                   "refresh": ("RefreshMovie", {"movieIds": [item_id]})},
        "lidarr": {"search": ("ArtistSearch", {"artistId": item_id}),
                   "refresh": ("RefreshArtist", {"artistIds": [item_id]})},
        "readarr": {"search": ("AuthorSearch", {"authorId": item_id}),
                    "refresh": ("RefreshAuthor", {"authorId": item_id})},
    }[kind]
    if action not in commands:
        raise UpstreamError("Unknown action", 404)
    name, extra = commands[action]
    await up.post(app, f"{ARR_API[kind]}/command", {"name": name, **extra})
    return f"{action.title()} requested"
