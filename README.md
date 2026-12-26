# MediaMonitor

Control your media apps from one web page.

## Features

- View downloads, upcoming releases, and issues
- Search and add shows, movies, music, and books
- Search indexers and grab releases
- Add, pause, and resume torrents
- Make video previews for Plex
- Check app health and disk space

## Supported apps

- Media: Sonarr, Radarr, Lidarr, Readarr, Whisparr
- Subtitles: Bazarr
- Indexers: Prowlarr
- Torrents: qBittorrent, Transmission, Deluge, rTorrent
- Video previews: Media Preview Generator

You only need to connect the apps you use. You can add the same app more than once (for example, a second Radarr for 4K).

## Install

Requires Docker and Docker Compose.

1. Create a folder named `mediamonitor`.
2. Download `docker-compose.yml` into it.
3. Run `docker compose up -d` in that folder.
4. Open `http://SERVER-IP:8585` in your browser.

Replace `SERVER-IP` with your Docker host's IP address.

## Connect apps

1. Open **Settings**.
2. Choose an app under **Add an app**.
3. Enter its URL (for example, `http://192.168.1.10:8989`).
4. Enter its API key, token, or login.
5. Click **Test connection**, then **Save**.

Use the server's IP address, not `localhost`.

### Where to find keys and logins

- Sonarr, Radarr, Lidarr, Readarr, Whisparr, Prowlarr, Bazarr: API key in **Settings > General**
- qBittorrent, Transmission: Web UI username and password
- Deluge: Web UI password
- rTorrent: XML-RPC URL (often ends with `/RPC2`), plus username and password if set
- Media Preview Generator: Access token

## Security

Keep MediaMonitor on your local network only. Do not expose it to the internet.

To add a login, go to **Settings > Preferences**, set a username and password, and save.

## Update

Run this in the `mediamonitor` folder:

```bash
docker compose pull
docker compose up -d