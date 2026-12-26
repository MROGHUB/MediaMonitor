"""Settings saved in DATA_DIR/config.json. Environment variables only seed the first run."""
import hashlib
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import SECRET_KEYS, TYPES


class ConfigError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def env(name: str, default: str = "") -> str:
    path = os.getenv(f"{name}_FILE")
    if path and os.path.isfile(path):
        return Path(path).read_text(encoding="utf-8").strip()
    return os.getenv(name, default).strip()


def clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = f"http://{url}"
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018  raises on a bad port
    except ValueError:
        raise ConfigError("That address is not valid") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("Address must start with http:// or https://")
    return url


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 300_000).hex()
    return f"{salt}${digest}"


class Store:
    def __init__(self, directory: str | Path):
        self.path = Path(directory) / "config.json"
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"instances": self._from_env(), "refresh": 10, "auth_user": "", "auth_hash": ""}
            if self.data["instances"]:
                self.save()

    @staticmethod
    def _from_env() -> list[dict]:
        found = []
        for key, spec in TYPES.items():
            prefix = spec["env"]
            url = env(f"{prefix}_URL")
            if not url:
                continue
            item = {"id": secrets.token_hex(4), "type": key, "name": spec["name"], "url": clean_url(url),
                    "public_url": clean_url(env(f"{prefix}_PUBLIC_URL")), "enabled": True,
                    "verify_tls": env("VERIFY_TLS", "true").lower() not in ("false", "0", "no")}
            for field in spec["fields"]:
                item[field["key"]] = env(f"{prefix}_{field['key'].upper()}")
            found.append(item)
        return found

    def save(self) -> None:
        temp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2)
            os.replace(temp, self.path)
        except OSError as exc:
            raise ConfigError(f"Cannot save settings: {exc.strerror}. Check the /data volume permissions", 500) from None

    # ----- instances
    @property
    def instances(self) -> list[dict]:
        return self.data["instances"]

    def get(self, instance_id: str, *types: str) -> dict:
        for item in self.instances:
            if item["id"] == instance_id and (not types or item["type"] in types):
                return item
        raise ConfigError("That app is no longer configured", 404)

    @staticmethod
    def public(item: dict) -> dict:
        """What the browser may see: everything except secret values."""
        out = {k: v for k, v in item.items() if k not in SECRET_KEYS}
        out["saved_secrets"] = [k for k in SECRET_KEYS if item.get(k)]
        return out

    def build(self, payload: dict, instance_id: str | None = None) -> dict:
        """Validate a form submission into an instance, without saving it."""
        old = self.get(instance_id) if instance_id else None
        kind = old["type"] if old else payload.get("type")
        if kind not in TYPES:
            raise ConfigError("Unknown app type")
        url = clean_url(payload.get("url", ""))
        if not url:
            raise ConfigError("Address is required")
        item = {"id": old["id"] if old else secrets.token_hex(4), "type": kind,
                "name": (payload.get("name") or "").strip()[:60] or TYPES[kind]["name"], "url": url,
                "public_url": clean_url(payload.get("public_url", "")),
                "enabled": bool(payload.get("enabled", True)), "verify_tls": bool(payload.get("verify_tls", True))}
        for field in TYPES[kind]["fields"]:
            key, value = field["key"], str(payload.get(field["key"]) or "").strip()
            if not value and field["secret"] and old and old.get(key):
                # A saved secret is never sent to a new address without being typed again.
                if url != old["url"]:
                    raise ConfigError(f"The address changed, so enter the {field['label'].lower()} again")
                value = old[key]
            if not value and field["required"]:
                raise ConfigError(f"{field['label']} is required")
            if key == "config_path" and value and (not value.lower().endswith((".yml", ".yaml"))
                                                   or any(c in value for c in "\"'\n\r")):
                raise ConfigError("The config file must be a .yml path without quotes")
            item[key] = value
        return item

    def put(self, item: dict) -> None:
        previous = list(self.instances)
        ids = [i["id"] for i in previous]
        if item["id"] in ids:
            self.instances[ids.index(item["id"])] = item
        else:
            self.instances.append(item)
        try:
            self.save()
        except ConfigError:
            self.data["instances"] = previous
            raise

    def delete(self, instance_id: str) -> None:
        self.get(instance_id)
        previous = self.instances
        self.data["instances"] = [i for i in previous if i["id"] != instance_id]
        try:
            self.save()
        except ConfigError:
            self.data["instances"] = previous
            raise
