"""Make /data writable for PUID:PGID, drop root, start the server."""
import os


def main() -> None:
    data = os.getenv("DATA_DIR", "/data")
    if os.getuid() == 0:
        uid, gid = int(os.getenv("PUID", "1000")), int(os.getenv("PGID", "1000"))
        for path in (data, os.path.join(data, "config.json")):
            try:
                os.chown(path, uid, gid)
            except OSError:
                pass  # missing file, or the filesystem refuses; saving reports it later
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    os.execvp("uvicorn", ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", os.getenv("PORT", "8585"),
                          "--no-access-log"])


if __name__ == "__main__":
    main()
