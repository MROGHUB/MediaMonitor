"""Every app MediaMonitor can talk to, and what is needed to connect to each."""


def _field(key, label, secret=False, required=True, hint=""):
    return {"key": key, "label": label, "secret": secret, "required": required, "hint": hint}


API_KEY = [_field("api_key", "API key", secret=True, hint="Settings, General in the app")]
USER_PASS = [_field("username", "Username", required=False), _field("password", "Password", secret=True, required=False)]


def _type(name, group, port, fields, env=None, path=""):
    return {"name": name, "group": group, "example": f"http://192.168.1.10:{port}{path}", "fields": fields, "env": env}


TYPES = {
    "sonarr": _type("Sonarr", "library", 8989, API_KEY, "SONARR"),
    "radarr": _type("Radarr", "library", 7878, API_KEY, "RADARR"),
    "lidarr": _type("Lidarr", "library", 8686, API_KEY, "LIDARR"),
    "readarr": _type("Readarr", "library", 8787, API_KEY, "READARR"),
    "whisparr": _type("Whisparr", "library", 6969, API_KEY, "WHISPARR"),
    "bazarr": _type("Bazarr", "subtitles", 6767, API_KEY, "BAZARR"),
    "prowlarr": _type("Prowlarr", "indexer", 9696, API_KEY, "PROWLARR"),
    "previews": _type("Preview Generator", "previews", 8080,
                      [_field("token", "Access token", secret=True)], "PREVIEW"),
    "qbittorrent": _type("qBittorrent", "torrent", 8080, USER_PASS, "QBITTORRENT"),
    "transmission": _type("Transmission", "torrent", 9091, USER_PASS, "TRANSMISSION"),
    "deluge": _type("Deluge", "torrent", 8112,
                    [_field("password", "Web UI password", secret=True)], "DELUGE"),
    "rtorrent": _type("rTorrent", "torrent", 80, USER_PASS, "RTORRENT", "/RPC2"),
}
SECRET_KEYS = {"api_key", "token", "password"}
