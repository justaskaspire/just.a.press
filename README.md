# just.a.press

A personal Telegram video compressor powered by Kurigram, FFmpeg, and FFprobe.

## Current build

Initial working foundation is on branch `feature/initial-bot-build`.

Implemented:
- Owner-only Telegram bot using a bot-token MTProto session.
- Automatic compression queue when you send a video.
- Unlimited waiting queue. No waiting-job count cap.
- One active FFmpeg job by default.
- SQLite persistence for queue metadata and settings.
- H.264 / AAC MP4 compression with CRF and preset controls.
- Progress updates and active-job cancellation.
- Screenshot extraction as a separate queued job, 1–100 frames.
- Screenshot delivery in batches.
- Temporary-file cleanup and basic disk/input/duration safeguards.

Still being built:
- Full interactive settings categories.
- Queue cancellation and restart recovery hardening.
- Better download progress and cancellation.
- Random and custom screenshot timestamps.
- Output-size targeting, resolution/FPS/audio controls.
- Automated tests and real-host benchmarks.

## Telegram setup

Create a bot with BotFather. Get API credentials from https://my.telegram.org.

Set these environment variables in your host:
- `API_ID`
- `API_HASH`
- `BOT_TOKEN`
- `OWNER_ID`

Copy `.env.example` as a local reference. Never commit your real `.env` file.

The bot uses Kurigram over MTProto. This avoids the standard hosted Bot API's 20 MB download and 50 MB upload limits. Kurigram documents bot file transfers up to 2000 MiB, subject to Telegram and library restrictions.

## Runtime requirements

- Python 3.12+
- FFmpeg with libx264
- FFprobe
- Persistent writable storage for SQLite and temporary media

Install:
```bash
python -m pip install -r requirements.txt
python main.py
```

## Queue behavior

The waiting queue is unlimited. Waiting jobs store message references and metadata, not downloaded media. A source is downloaded only when its job starts. Active processing stays limited to one job by default to protect small hosts.

## Important

This is an early build. Benchmark it on the target host before sending large files. Keep the host's disk and memory limits in mind. Do not expose the bot token, API hash, or session files.
