# just.a.press

A personal Telegram video compressor built with Python, Kurigram (MTProto), Kuricrypt, FFmpeg, FFprobe, and SQLite.

## Current capabilities

- Owner-only Telegram bot using a bot token, not a user session.
- Kuricrypt's optimized Rust crypto backend for faster MTProto transfers.
- Send a video directly to trigger the saved default action automatically, compression or screenshot extraction, with no confirmation prompt. No reply-based media commands are used.
- Unlimited waiting queue (∞), stored in SQLite. No configured waiting-job count cap.
- One active media job by default to protect small hosts.
- FIFO processing. Waiting jobs store Telegram message references and settings snapshots, not downloaded media.
- H.264/libx264 and H.265/libx265 compression, plus VP9/libvpx-vp9 and AV1/libaom-av1 when detected by FFmpeg.
- CRF controls from 20–34 and seven speed presets: ultrafast through slow.
- Defaults: H.265 (H.264 fallback), CRF 26, medium preset, 480p cap, 24 FPS, AAC 64 kbps.
- Resolution caps preserve aspect ratio and never upscale.
- AAC audio, audio copy, or remove audio.
- MP4 output, sent as video or document.
- Separate screenshot jobs, 1–100 images, even/random/beginning-middle-end/custom timestamps, JPG/PNG.
- Inline welcome screen with clickable just.a.press brand link and Settings, Queue, Cancel, and Help actions.
- Settings categories for Video Quality, Resolution, Audio, Screenshots, Queue, Output, Default Action, and Recent jobs.
- Recent job history for completed, failed, cancelled, and interrupted jobs.
- Progress reporting, active-job cancellation, and waiting-job cancellation.
- SQLite recovery after restart, stale-temp cleanup, and bounded completed-job history.
- Disk, input size, output size, duration, and processing timeout safeguards.

## Telegram credentials

1. Create a bot with BotFather and copy its token.
2. Create Telegram API credentials at https://my.telegram.org.
3. Message your bot with `/id` to get your numeric Telegram user ID.
4. Set these environment variables in your host:

| Variable | Purpose |
|---|---|
| `API_ID` | Telegram application ID |
| `API_HASH` | Telegram application hash |
| `BOT_TOKEN` | BotFather token |
| `OWNER_ID` | Your numeric Telegram user ID |
| `DATA_DIR` | Persistent SQLite/session directory, default `data` |
| `TEMP_DIR` | Temporary media directory, default `tmp` |
| `MAX_INPUT_MB` | Maximum source size, default 1800 |
| `MAX_OUTPUT_MB` | Maximum output size, default 1900 |
| `MIN_FREE_DISK_MB` | Free disk reserve, default 300 |
| `MAX_JOB_SECONDS` | Maximum video duration / encode time, default 14400 |
| `MAX_DOWNLOAD_SECONDS` | Download timeout, default 7200 |
| `MAX_UPLOAD_SECONDS` | Upload timeout, default 7200 |

Never commit a real `.env`, bot token, API hash, or session file.

## Run locally or on a Python worker

Requirements:
- Python 3.12+
- FFmpeg and FFprobe on PATH
- FFmpeg compiled with libx264
- Persistent writable storage for `DATA_DIR` and enough free space in `TEMP_DIR`

Install and start:

```bash
python -m pip install -r requirements.txt
python main.py
```

The included `Procfile` uses `python main.py` as a long-running worker command. Run exactly one worker instance for each bot token. The SQLite-backed queue is designed for a single process, not horizontal replicas.

### Railway deployment

Railway does not support Dockerfile `VOLUME` instructions. The Dockerfile intentionally contains no `VOLUME` directive. In Railway, create a Railway Volume and mount it at `/app/data` to persist the SQLite database and bot session. Set `DATA_DIR=/app/data` and `TEMP_DIR=/app/tmp` in the service variables. `/app/tmp` is temporary working storage and does not need a persistent volume; ensure the service has enough ephemeral disk for the largest input and output files plus the configured free-space reserve. Keep one replica.

## Docker deployment

Build:

```bash
docker build -t just-a-press .
```

Run with persistent directories:

```bash
docker run -d --name just-a-press --restart unless-stopped \
  --env-file .env \
  -v just-a-press-data:/app/data \
  -v just-a-press-tmp:/app/tmp \
  just-a-press
```

Do not deploy this as a short-lived request/response web service. It needs a continuously running worker. Attach persistent storage to `/app/data`. Temporary media is deleted after each job, and stale job directories are cleaned on startup. The Docker image includes a health check for credentials, FFmpeg, free disk space, and the SQLite database.

## Queue guarantees

The waiting queue has no application-level count limit. It is SQLite-backed, so waiting jobs do not all need to stay in RAM. The host's disk capacity remains a physical limit. Media downloads begin only when a job becomes active.

The active processing limit is one job. Do not increase it on a low-CPU host without benchmarking. FFmpeg speed depends heavily on CPU and disk throughput.

## Telegram file transfer

Kurigram uses MTProto and documents bot file transfers up to 2000 MiB per file. The project defaults below that ceiling. Telegram, library, and account restrictions still apply.

The standard hosted Telegram Bot API has lower file transfer limits. This project uses Kurigram intentionally for larger media.

## Commands

- `/id`, show your Telegram user ID for initial setup
- `/start`
- `/help`
- `/settings`, choose the default action for incoming videos
- `/crf 26`, set CRF from 20–34
- `/queue`
- `/cancel` or `/cancel JOB_ID`
- `/clearqueue`
- `/resetsettings`

## Validation

GitHub Actions compiles the Python modules and runs the unit tests on Python 3.12. A successful CI run does not replace a live Telegram test or a benchmark on the actual host.

Before production use:
1. Confirm the host has persistent storage.
2. Confirm `ffmpeg -encoders` includes `libx264`.
3. Configure all required environment variables.
4. Start the worker and send a short test video.
5. Test compression, screenshots, cancellation, restart recovery, and files near the configured limits.
