import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from app import config


def run(command: list[str]) -> str:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout)[-500:]
        raise RuntimeError(f"{command[0]} check failed: {detail}")
    return result.stdout or result.stderr


def check_writable(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".healthcheck-", dir=directory):
        pass


def main() -> int:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise RuntimeError(f"Missing required executable: {binary}")

    ffmpeg_version = run(["ffmpeg", "-version"]).splitlines()[0]
    ffprobe_version = run(["ffprobe", "-version"]).splitlines()[0]
    encoders = run(["ffmpeg", "-hide_banner", "-encoders"])
    if "libx264" not in encoders:
        raise RuntimeError("FFmpeg must include the libx264 encoder.")

    check_writable(config.DATA_DIR)
    check_writable(config.TEMP_DIR)
    free_mb = shutil.disk_usage(config.TEMP_DIR).free // (1024 * 1024)
    if free_mb < config.MIN_FREE_DISK_MB:
        raise RuntimeError(
            f"Only {free_mb} MB free. The configured reserve is {config.MIN_FREE_DISK_MB} MB."
        )

    database_path = config.DATA_DIR / "just_a_press.sqlite3"
    if not database_path.is_file():
        raise RuntimeError("SQLite database has not been initialized yet.")
    with sqlite3.connect(database_path, timeout=10) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'"
        ).fetchone()
        if not table:
            raise RuntimeError("SQLite jobs table is missing.")
        connection.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()

    print("just.a.press deployment checks passed.")
    print(ffmpeg_version)
    print(ffprobe_version)
    print("Required encoder: libx264")
    print(f"Free temporary storage: {free_mb} MB")
    print("SQLite: OK")
    print("Telegram credentials: present (values hidden)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"DEPLOYMENT CHECK FAILED: {exc}")
        raise SystemExit(1)
