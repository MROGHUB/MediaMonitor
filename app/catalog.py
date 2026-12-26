"""Every app MediaMonitor can talk to, and what is needed to connect to each."""


def _field(key, label, secret=False, required=True, hint=""):
    return {"key": key, "label": label, "secret": secret, "required": required, "hint": hint}


API_KEY = [_field("api_key", "API key", secret=True, hint="Settings, General in the app")]
USER_PASS = [_field("username", "Username", required=False), _field("password", "Password", secret=True, required=False)]


def _type(name, group, port, fields, env=None, path=""):
    return {"name": name, "group": group, "example": f"http://192.168.1.10:{port}{path}", "fields": fields, "env": env}


TYPES = {
    "sonarr": _type("Sonarr", "media", 8989, API_KEY, "SONARR"),
    "radarr": _type("Radarr", "media", 7878, API_KEY, "RADARR"),
    "lidarr": _type("Lidarr", "media", 8686, API_KEY, "LIDARR"),
    "readarr": _type("Readarr", "media", 8787, API_KEY, "READARR"),
    "whisparr": _type("Whisparr", "media", 6969, API_KEY, "WHISPARR"),
    "bazarr": _type("Bazarr", "subtitles", 6767, API_KEY, "BAZARR"),
    "prowlarr": _type("Prowlarr", "indexing", 9696, API_KEY, "PROWLARR"),
    "previews": _type("Preview Generator", "meta", 8080,
                      [_field("token", "Access token", secret=True)], "PREVIEW"),
    "kometa": _type("Kometa Quickstart", "meta", 7171, [
        _field("config_path", "Kometa config file", required=False,
               hint="Optional. Path to your .yml as Quickstart sees it"),
        _field("username", "Proxy username", required=False, hint="Only if a proxy asks for a login"),
        _field("password", "Proxy password", secret=True, required=False)], "KOMETA"),
    "qbittorrent": _type("qBittorrent", "downloads", 8080, USER_PASS, "QBITTORRENT"),
    "transmission": _type("Transmission", "downloads", 9091, USER_PASS, "TRANSMISSION"),
    "deluge": _type("Deluge", "downloads", 8112,
                    [_field("password", "Web UI password", secret=True)], "DELUGE"),
    "rtorrent": _type("rTorrent", "downloads", 80, USER_PASS, "RTORRENT", "/RPC2"),
}
GROUPS = [
    {"id": "media", "name": "Media managers"},
    {"id": "subtitles", "name": "Subtitles"},
    {"id": "indexing", "name": "Indexing"},
    {"id": "downloads", "name": "Download clients"},
    {"id": "meta", "name": "Meta management"},
]
SECRET_KEYS = {"api_key", "token", "password"}
