# just.a.press

A Telegram media-processing bot built around FFmpeg. The project is being rebuilt in phases.

## Phase 1 foundation

- Python application structure and validated environment configuration.
- Aiogram bot startup and `/start` user registration.
- PostgreSQL connection using SQLAlchemy async.
- Initial user, subscription, and job models.
- Persistent priority queue primitives, premium jobs sort ahead of free jobs.
- FFprobe media inspection helper.
- Recovery of jobs interrupted by a process restart.
- Docker image with FFmpeg installed.
- Automated tests and GitHub Actions checks.

The Phase 1 worker is a recovery and queue foundation. It does not process FFmpeg jobs yet. Media commands and the active worker arrive in Phase 3 and Phase 4.

## Requirements

- Python 3.14
- PostgreSQL
- FFmpeg and FFprobe
- Telegram bot token

## Setup

1. Copy `.env.example` to `.env`.
2. Set `BOT_TOKEN` and `DATABASE_URL`.
3. Install dependencies: `pip install -r requirements-dev.txt`.
4. Run tests: `pytest`.
5. Start the bot: `python main.py`.

Example database URL: `postgresql+asyncpg://botuser:password@localhost:5432/justapress`

## Docker

Build with `docker build -t just-a-press .`. Provide `BOT_TOKEN` and `DATABASE_URL` as runtime environment variables. Keep secrets out of the image and repository.

Never commit `.env` or Telegram credentials.
