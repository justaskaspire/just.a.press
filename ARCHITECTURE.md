# just.a.press — Technical Architecture

## 1. Stack

- Python 3.12+
- Kurigram 2.2.28 for Telegram MTProto bot sessions.
- Kuricrypt 0.1.1 for optimized Telegram cryptography.
- FFmpeg and FFprobe for media inspection, compression, and screenshots.
- SQLite for settings and durable queue metadata.
- asyncio for job orchestration.
- No paid API or external AI service is required.

## 2. Why MTProto / Kurigram

The standard hosted Telegram Bot API currently limits bot downloads to 20 MB and uploads to 50 MB. That is too restrictive for a video compressor. Kurigram uses Telegram MTProto and documents file transfers up to 2000 MiB for bot identities. This project therefore uses a bot-token MTProto session, not a user account session.

Required Telegram credentials:
- API_ID
- API_HASH
- BOT_TOKEN
- OWNER_ID

Keep all credentials in environment variables. Never commit them.

## 3. Main components

- Telegram adapter: receives messages and commands, sends status and results.
- Settings service: validates and stores structured preferences.
- Queue manager: SQLite-backed unlimited FIFO waiting jobs, one active media job by default.
- Database: SQLite job and settings records.
- Media inspector: reads duration, dimensions, frame rate, streams, and codecs with FFprobe.
- Compression engine: constructs validated FFmpeg argument lists and parses machine-readable progress.
- Screenshot engine: extracts requested frames independently from compression.
- Temporary storage manager: creates isolated job directories and removes them on every exit path.

## 4. Queue model

Waiting queue capacity is unlimited. There is no queue-count limit.

Only one job runs at a time by default. The queue stores message references and small metadata, not downloaded media. A job downloads its source only after it becomes active.

Queue records are persisted in SQLite. On restart, queued message references are revalidated before processing. An active job interrupted by restart is marked interrupted and is not silently reported as completed.

## 5. Job lifecycle

received → queued → downloading → inspecting → encoding or extracting → uploading → completed

Terminal states: failed, cancelled, interrupted.

Each job has a stable ID, source chat ID, source message ID, owner ID, creation time, status, and optional error summary.

## 6. Compression defaults

- H.264 via libx264.
- CRF 28.
- veryfast preset.
- Preserve source dimensions and frame rate by default.
- Never upscale.
- AAC audio at 128 kbps when re-encoding.
- MP4 with faststart.
- One active encode by default.

CRF mode prioritizes quality and does not guarantee an exact output size. Target-size mode is a separate bitrate workflow and must validate the resulting file.

## 7. Screenshot extraction

Screenshots are a separate job mode. Count range: 1–100. Supported selection modes: evenly spaced, random, beginning/middle/end, and custom timestamps in seconds. Images are written to disk and delivered in bounded batches. The bot must not load all images into RAM.

## 8. Progress and cancellation

Use FFmpeg's -progress pipe:1 output rather than parsing human-readable console output. Keep Telegram status edits throttled.

Cancellation sets a job event, terminates the FFmpeg subprocess, waits briefly, kills it if needed, and cleans up the job directory. Waiting jobs can be cancelled without downloading their media.

## 9. Resource safeguards

- One active media job by default.
- No full media buffering in RAM.
- Check free disk space before downloading and encoding.
- Use per-job temporary directories.
- Validate file types and media streams with FFprobe.
- Check FFmpeg encoder availability at startup and expose only installed codecs.
- Keep a configurable free-disk reserve and stop encoding if output or disk safety limits are reached.
- Bound processing time and reject files that exceed configured safety limits.
- Always clean temporary files in finally blocks.
- Build subprocess argument arrays. Never use shell=True or user-provided command fragments.

The waiting queue is unlimited, but active downloads and encodes remain constrained.

## 10. Telegram delivery

Kurigram MTProto is selected to avoid the hosted Bot API's 20 MB download and 50 MB upload ceilings. Current Kurigram documentation describes bot file transfer up to 2000 MiB. Actual account, Telegram, and library constraints still apply. Handle transfer failures and FloodWait responses explicitly.

## 11. Tests

- Settings validation and defaults.
- FFmpeg command construction.
- FFprobe parsing.
- Queue ordering and cancellation.
- Screenshot timestamp generation.
- Cleanup after success, failure, and cancellation.
- Integration tests with short synthetic videos.
- Telegram handlers tested separately from the media engine.

## 12. Build phases

1. Project bootstrap and configuration.
2. Telegram connection and owner-only command interface.
3. Durable unlimited queue and cancellation.
4. FFprobe inspection and H.264 compression.
5. Screenshot extraction.
6. Interactive settings menus and persistence.
7. Progress, recovery, resource safeguards, and tests.
8. Host benchmark and deployment documentation.

Deploy as a continuously running worker, not a request/response web service. The Dockerfile installs FFmpeg and the Procfile starts the worker. Persistent storage is required for the SQLite database and session files.
