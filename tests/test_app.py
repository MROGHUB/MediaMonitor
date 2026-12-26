import json
import stat

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.catalog import TYPES
from app.upstream import Upstream, _error_text
from tests.mock_services import CALLS, handler

H = {"X-Requested-With": "MediaMonitor"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with TestClient(main.app) as c:
        main.app.state.up = Upstream(httpx.MockTransport(handler))
        CALLS.clear()
        c.data_dir = tmp_path
        yield c


def payload(kind, **extra):
    body = {"type": kind, "url": f"http://{kind}", "api_key": "test-key", "token": "test-key",
            "username": "admin", "password": "pw"}
    return body | extra


def add(client, kind, **extra) -> str:
    response = client.post("/api/apps", json=payload(kind, **extra), headers=H)
    assert response.status_code == 200, response.text
    return response.json()["app"]["id"]


@pytest.mark.parametrize("kind", list(TYPES))
def test_every_app_connects_and_reports(client, kind):
    assert client.post("/api/apps/test", json=payload(kind), headers=H).status_code == 200
    app_id = add(client, kind)
    info = client.get("/api/overview").json()["apps"][0]
    assert info["online"] and info["stats"] and not info["warnings"], info
    assert not client.get("/api/activity").json()["errors"]
    assert client.get("/api/health").json()["apps"][0]["online"]
    for action in info["actions"]:
        response = client.post(f"/api/apps/{app_id}/actions/{action['id']}", headers=H)
        assert response.status_code == 200, (action, response.text)


def test_secrets_stay_on_the_server(client):
    app_id = add(client, "sonarr")
    assert "test-key" not in client.get("/api/config").text
    saved = client.data_dir / "config.json"
    assert "test-key" in saved.read_text() and stat.S_IMODE(saved.stat().st_mode) == 0o600
    keep = payload("sonarr", api_key="", name="TV")
    assert client.put(f"/api/apps/{app_id}", json=keep, headers=H).status_code == 200
    moved = payload("sonarr", api_key="", url="http://elsewhere")
    response = client.put(f"/api/apps/{app_id}", json=moved, headers=H)
    assert response.status_code == 400 and "again" in response.json()["error"]
    assert client.delete(f"/api/apps/{app_id}", headers=H).status_code == 200
    assert client.get("/api/config").json()["apps"] == []


def test_validation_and_csrf(client):
    assert client.post("/api/apps", json=payload("sonarr")).status_code == 403
    for bad in ({"url": "file:///etc/passwd"}, {"url": ""}, {"api_key": ""}, {"type": "nope"}):
        assert client.post("/api/apps", json=payload("sonarr") | bad, headers=H).status_code == 400


def test_offline_and_bad_key_do_not_break_others(client):
    add(client, "sonarr", api_key="wrong")
    add(client, "radarr", url="http://offline")
    add(client, "prowlarr")
    apps = client.get("/api/overview").json()["apps"]
    assert "rejected" in apps[0]["error"] and "Cannot connect" in apps[1]["error"] and apps[2]["online"]
    assert client.get("/api/health").json()["status"] == "error"


@pytest.mark.parametrize("kind", ["sonarr", "radarr", "lidarr", "readarr"])
def test_search_and_add(client, kind):
    app_id = add(client, kind)
    result = client.get(f"/api/apps/{app_id}/lookup?q=demo").json()["results"][0]
    assert client.get(f"/api/apps/{app_id}/options").json()["profiles"]
    body = {"token": result["token"], "profile": 4, "folder": "/data/media", "metadata": 4}
    assert client.post(f"/api/apps/{app_id}/add", json=body, headers=H).status_code == 200
    sent = json.loads(CALLS[-1][2])
    assert sent["rootFolderPath"] == "/data/media" and sent["addOptions"]
    assert ("metadataProfileId" in sent) == (kind in ("lidarr", "readarr"))


def test_releases(client):
    app_id = add(client, "prowlarr")
    response = client.get(f"/api/apps/{app_id}/releases?q=demo")
    assert "SECRET" not in response.text
    token = response.json()["results"][0]["token"]
    assert client.post(f"/api/apps/{app_id}/grab", json={"token": token}, headers=H).status_code == 200
    assert client.post(f"/api/apps/{app_id}/grab", json={"token": "bad"}, headers=H).status_code == 410


@pytest.mark.parametrize("kind", ["qbittorrent", "transmission", "deluge", "rtorrent"])
def test_torrents(client, kind):
    app_id = add(client, kind)
    first = client.get(f"/api/apps/{app_id}/torrents").json()["torrents"][0]
    for running in (True, False):
        body = {"hash": first["hash"], "running": running}
        assert client.post(f"/api/apps/{app_id}/torrents/state", json=body, headers=H).status_code == 200
    url = f"/api/apps/{app_id}/torrents/add"
    assert client.post(url, json={"url": "magnet:?xt=urn:btih:abc"}, headers=H).status_code == 200
    assert client.post(url, json={"url": "/etc/passwd"}, headers=H).status_code == 400


def test_wrong_torrent_password(client):
    response = client.post("/api/apps/test", json=payload("qbittorrent", password="no"), headers=H)
    assert response.status_code == 502 and "login failed" in response.json()["error"]


def test_previews(client):
    app_id = add(client, "previews")
    paths = client.get(f"/api/apps/{app_id}/media?q=demo").json()["results"][0]["paths"]
    assert client.post(f"/api/apps/{app_id}/process", json={"paths": paths}, headers=H).status_code == 200
    assert json.loads(CALLS[-1][2])["file_paths"] == paths


def test_login_set_in_settings(client):
    body = {"refresh": 30, "auth_user": "admin", "auth_password": "s3cret"}
    assert client.put("/api/preferences", json=body, headers=H).status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("admin", "nope")).status_code == 401
    assert client.get("/", auth=("admin", "s3cret")).status_code == 200
    assert client.get("/healthz").status_code == 200
    assert "s3cret" not in (client.data_dir / "config.json").read_text()


def test_environment_seeds_first_run(tmp_path, monkeypatch):
    from app.store import Store
    monkeypatch.setenv("SONARR_URL", "192.168.1.5:8989")
    monkeypatch.setenv("SONARR_API_KEY", "abc")
    first = Store(tmp_path)
    assert first.instances[0]["url"] == "http://192.168.1.5:8989"
    first.delete(first.instances[0]["id"])
    assert Store(tmp_path).instances == []


def test_nested_error_message():
    body = [{"validationFailures": [{"errorMessage": "Indexer unreachable"}]}]
    assert _error_text(httpx.Response(400, json=body)) == "Indexer unreachable"
