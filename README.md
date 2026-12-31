# just.a.press

A Telegram media-processing bot built around FFmpeg. The project is being rebuilt in phases.

## Phase 1 status

- Python application structure and configuration.
- Aiogram bot startup and `/start` registration.
- PostgreSQL connection using SQLAlchemy async.
- Initial user, subscription, and job models.
- Persistent priority queue primitives.
- FFprobe media inspection helper.
- Recovery of jobs interrupted by a restart.
- Docker image with FFmpeg installed.

Media commands, full worker execution, Telegram Stars billing, and admin tools are scheduled for later phases.

## Requirements

- Python 3.14
- PostgreSQL
- FFmpeg and FFprobe
- Telegram bot token

## Setup

1. Copy `.env.example` to `.env`.
2. Set `BOT_TOKEN` and `DATABASE_URL`.
3. Install dependencies with `pip install -r requirements.txt`.
4. Start the bot with `python main.py`.

Example database URL: `postgresql+asyncpg://botuser:password@localhost:5432/justapress`

Never commit `.env` or Telegram credentials.
