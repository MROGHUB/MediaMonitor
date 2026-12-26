# MediaMonitor

> **Note:** MediaMonitor is a personal project built for my own setup and shared as-is. You're welcome to use it, though it isn't maintained as a general-purpose product. My best attempt at creating release versions early and current have been tagged.

Control your entire media stack from one web page. Watch download speeds, search indexers, browse libraries, and check app health without bouncing between tabs.

![MediaMonitor dashboard, shown with example data](docs/screenshot.png)

## What you can do

- **Dashboard** — See connected apps, library counts, active downloads, indexers, and health at a glance.
- **Media Management** — Browse libraries, adjust settings, and search for or add new titles.
- **Indexing** — Inspect indexers, search releases, and send them to the right app.
- **Downloads** — Track speeds, start or stop torrents, and set speed limits.
- **Meta Management** — Trigger Plex video previews and Kometa runs.
- **Health** — Check app status, response times, and disk space.
- **Settings** — Connect apps, configure login protection, and customize behavior.

## Screenshots

All shown with example data. Click an image to enlarge it.

<table>
<tr>
<td width="50%" valign="top"><b>Media Management</b><br><a href="docs/screenshots/media-management.png"><img src="docs/screenshots/media-management.png" alt="Media Management page, shown with example data"></a></td>
<td width="50%" valign="top"><b>Add new media</b><br><a href="docs/screenshots/media-add.png"><img src="docs/screenshots/media-add.png" alt="Add new media page, shown with example data"></a></td>
</tr>
<tr>
<td width="50%" valign="top"><b>Indexing</b><br><a href="docs/screenshots/indexing.png"><img src="docs/screenshots/indexing.png" alt="Indexing page, shown with example data"></a></td>
<td width="50%" valign="top"><b>Downloads</b><br><a href="docs/screenshots/downloads.png"><img src="docs/screenshots/downloads.png" alt="Downloads page, shown with example data"></a></td>
</tr>
<tr>
<td width="50%" valign="top"><b>Meta Management: Preview Generator</b><br><a href="docs/screenshots/meta-previews.png"><img src="docs/screenshots/meta-previews.png" alt="Meta Management: Preview Generator page, shown with example data"></a></td>
<td width="50%" valign="top"><b>Meta Management: Kometa</b><br><a href="docs/screenshots/meta-kometa.png"><img src="docs/screenshots/meta-kometa.png" alt="Meta Management: Kometa page, shown with example data"></a></td>
</tr>
<tr>
<td width="50%" valign="top"><b>Health</b><br><a href="docs/screenshots/health.png"><img src="docs/screenshots/health.png" alt="Health page, shown with example data"></a></td>
<td width="50%" valign="top"><b>Settings</b><br><a href="docs/screenshots/settings.png"><img src="docs/screenshots/settings.png" alt="Settings page, shown with example data"></a></td>
</tr>
</table>

## Supported apps

Connect only what you run. You can add multiple instances of the same app (for example, a second Radarr for 4K).

| Category | Apps |
|---|---|
| Media managers | Sonarr, Radarr, Lidarr, Readarr, Whisparr |
| Subtitles | Bazarr |
| Indexers | Prowlarr |
| Download clients | qBittorrent, Transmission, Deluge, rTorrent |
| Metadata tools | [Media Preview Generator](https://github.com/stevezau/media_preview_generator), [Kometa Quickstart](https://github.com/Kometa-Team/Quickstart) |

### Good to know

- **Library browsing** works with Sonarr, Radarr, Lidarr, and Readarr.
- **Sending releases** requires the title to already exist in the target app's library.
- **Pause and stop** behavior depends on your download client.
- **Speed limits** in rTorrent apply overall only.
- **Kometa runs** require Quickstart to have permission to start Kometa itself.

## Install with Docker

The image is published directly to GitHub Container Registry (`ghcr.io`), so there's nothing to build or import. You just need [Docker](https://docs.docker.com/get-started/get-docker/) with Docker Compose.

| What | Link or command |
|---|---|
| Image | `ghcr.io/mroghub/mediamonitor:latest` |
| Image page and versions | [github.com/MROGHUB/MediaMonitor/pkgs/container/mediamonitor](https://github.com/MROGHUB/MediaMonitor/pkgs/container/mediamonitor) |
| Pull the image | `docker pull ghcr.io/mroghub/mediamonitor:latest` |
| Compose file | [docker-compose.yml](https://raw.githubusercontent.com/MROGHUB/MediaMonitor/main/docker-compose.yml) |

### Option 1: Docker Compose (recommended)

1. Create a folder named `mediamonitor`.
2. Download [docker-compose.yml](https://raw.githubusercontent.com/MROGHUB/MediaMonitor/main/docker-compose.yml) into it (right-click → **Save link as**).
3. Open a terminal in that folder and start the container:
   ```bash
   docker compose up -d
   ```
4. Open `http://SERVER-IP:8585` in your browser, replacing `SERVER-IP` with the IP address of the host running Docker.

### Option 2: One command

If you don't use Docker Compose, run this, then open `http://SERVER-IP:8585`:

```bash
docker run -d --name mediamonitor --restart unless-stopped -p 8585:8585 -e PUID=1000 -e PGID=1000 -v mediamonitor-data:/data ghcr.io/mroghub/mediamonitor:latest
```

## Connect your apps

Use your server's LAN IP address rather than `localhost` so the container can reach each service.

1. Go to **Settings**.
2. Click **Add** under the matching app group.
3. Enter the app URL (for example, `http://192.168.1.10:8989`).
4. Enter the API key or credentials (see below).
5. Click **Test connection**, then **Save**.

### Where to find credentials

| App | What to enter |
|---|---|
| Sonarr, Radarr, Lidarr, Readarr, Whisparr, Prowlarr, Bazarr | API key (**Settings → General**) |
| qBittorrent, Transmission | Web UI username and password |
| Deluge | Web UI password |
| rTorrent | XML-RPC URL (often ending in `/RPC2`), plus username and password if enabled |
| Media Preview Generator | Sign-in access token |
| Kometa Quickstart | Leave blank unless protected by auth |

## Security

> **Keep MediaMonitor on your local network.** Do not expose it directly to the internet.

To require a sign-in prompt, open **Settings → General**, set a username and password, and click **Save login**.

## Update

Pull the latest image from `ghcr.io` and recreate the container (your configuration stays intact):

```bash
cd mediamonitor
docker compose pull
docker compose up -d
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Page won't load | Run `docker compose logs` in the `mediamonitor` folder to inspect startup errors. |
| Port `8585` is in use | Change `"8585:8585"` to `"8586:8585"` in `docker-compose.yml`, run `docker compose up -d`, and use port `8586`. |
| "Cannot connect" | Verify the IP, port, and that the target app is running. |
| "Rejected the login, key or token" | Re-copy the API key or credentials without extra spaces. |
| "Did not identify itself" or "unexpected reply" | Confirm the app type and include any URL base (such as `/sonarr`). |
| Readarr search returns nothing | Readarr is unmaintained, so search may no longer work. |

### Reset a forgotten login

Run these commands from your host:

```bash
docker exec -u 1000:1000 mediamonitor python -c "import json;p='/data/config.json';d=json.load(open(p));d.update(auth_user='',auth_hash='');json.dump(d,open(p,'w'))"
docker restart mediamonitor
```

If you customized `PUID` or `PGID` in `docker-compose.yml`, match those IDs instead of `1000:1000`.

## Data & privacy

Configuration is stored in a Docker volume on your host. API keys and credentials are saved unencrypted inside that volume, so treat backups as sensitive.