import asyncio
import logging
import shutil

from pyrogram import Client, filters, idle
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app import config
from app.database import Database
from app.queue import JobQueue
from app.media import available_video_encoders

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("just.a.press")

db = Database(config.DATA_DIR / "just_a_press.sqlite3")
app = Client(
    "just_a_press",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    workdir=str(config.DATA_DIR),
)
jobs = JobQueue(app, db)
AVAILABLE_ENCODERS: set[str] = set()


def is_owner(message) -> bool:
    return bool(message.from_user and message.from_user.id == config.OWNER_ID)


def is_video_message(message) -> bool:
    """Return True for Telegram videos, including videos sent as documents."""
    if getattr(message, "video", None):
        return True
    document = getattr(message, "document", None)
    mime_type = getattr(document, "mime_type", "") if document else ""
    return bool(mime_type and mime_type.lower().startswith("video/"))


def button(text: str, data: str):
    return InlineKeyboardButton(text, callback_data=data)


async def queue_source(reply_message, source_message, kind: str, overrides: dict | None = None):
    try:
        return await jobs.submit(source_message, kind=kind, overrides=overrides)
    except Exception:
        logger.exception("Failed to persist a new queue job")
        await reply_message.reply_text(
            "I couldn't save this job to the queue. Check persistent storage space and try again."
        )
        return None


def settings_home(settings: dict):
    text = (
        "just.a.press settings\n\n"
        f"Video: {settings['video_codec'].upper()}\n"
        f"Quality: CRF {settings['crf']} · {settings['preset']}\n"
        f"Resolution: {settings['resolution']} · FPS: {settings['fps']}\n"
        f"Audio: {settings['audio_mode']} · {settings['audio_bitrate']}\n"
        f"Screenshots: {settings['screenshot_count']} · {settings['screenshot_mode']} · {settings['screenshot_format'].upper()}\n"
        f"Delivery: {settings['output_mode']}\n"
        f"When I send a video: {settings.get('default_action', 'compress')}\n\n"
        "Waiting queue: unlimited (∞)\n"
        "Active processing: 1 job\n"
        "Choose a category:"
    )
    keyboard = InlineKeyboardMarkup([
        [button("Video", "menu:video"), button("Quality", "menu:quality")],
        [button("Resolution / FPS", "menu:resolution"), button("Audio", "menu:audio")],
        [button("Screenshots", "menu:screenshots"), button("Queue", "menu:queue")],
        [button("Output", "menu:output"), button("Default action", "menu:default")],
        [button("Reset", "menu:reset-confirm")],
    ])
    return text, keyboard


def settings_page(page: str, settings: dict, encoders: set[str]):
    pages = {
        "video": (
            "Video settings\nChoose the codec and encoder.",
            [
                [button(("✓ " if settings["video_codec"] == "h264" else "") + "H.264 · libx264", "set:codec:h264")],
            ] + ([[button(("✓ " if settings["video_codec"] == "h265" else "") + "H.265 · libx265", "set:codec:h265")]] if "libx265" in encoders else []),
        ),
        "quality": (
            "Quality settings\nLower CRF means higher quality and a larger file.",
            [
                [button(f"CRF {v}" + (" ✓" if settings["crf"] == v else ""), f"set:crf:{v}") for v in (22, 24, 26)],
                [button(f"CRF {v}" + (" ✓" if settings["crf"] == v else ""), f"set:crf:{v}") for v in (28, 30, 32)],
                [button(f"Preset: {v}" + (" ✓" if settings["preset"] == v else ""), f"set:preset:{v}") for v in ("ultrafast", "superfast", "veryfast")],
                [button(f"Preset: {v}" + (" ✓" if settings["preset"] == v else ""), f"set:preset:{v}") for v in ("faster", "fast", "medium")],
            ],
        ),
        "resolution": (
            "Resolution and frame rate\nThe bot preserves aspect ratio and never upscales.",
            [
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("original", "2160p")],
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("1440p", "1080p")],
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("720p", "480p")],
                [button("FPS " + v + (" ✓" if settings["fps"] == v else ""), f"set:fps:{v}") for v in ("original", "60", "30")],
                [button("FPS " + v + (" ✓" if settings["fps"] == v else ""), f"set:fps:{v}") for v in ("25", "24")],
            ],
        ),
        "audio": (
            "Audio settings",
            [
                [button(v.upper() + (" ✓" if settings["audio_mode"] == v else ""), f"set:audio:{v}") for v in ("aac", "copy", "remove")],
                [button(v + (" ✓" if settings["audio_bitrate"] == v else ""), f"set:bitrate:{v}") for v in ("64k", "96k", "128k")],
                [button(settings["audio_bitrate"] + (" ✓" if settings["audio_bitrate"] == v else ""), f"set:bitrate:{v}") for v in ("160k", "192k", "256k")],
                [button("320k" + (" ✓" if settings["audio_bitrate"] == "320k" else ""), "set:bitrate:320k")],
            ],
        ),
        "screenshots": (
            "Screenshot settings\nUse /screenshots as a reply to a video. Count is 1–100.",
            [
                [button(f"{v} frames" + (" ✓" if settings["screenshot_count"] == v else ""), f"set:shots:{v}") for v in (1, 5, 10)],
                [button(f"{v} frames" + (" ✓" if settings["screenshot_count"] == v else ""), f"set:shots:{v}") for v in (25, 50, 100)],
                [button(v + (" ✓" if settings["screenshot_mode"] == v else ""), f"set:shotmode:{v}") for v in ("even", "random")],
                [button("beginning-middle-end" + (" ✓" if settings["screenshot_mode"] == "beginning-middle-end" else ""), "set:shotmode:beginning-middle-end")],
                [button("JPG" + (" ✓" if settings["screenshot_format"] == "jpg" else ""), "set:shotformat:jpg"),
                 button("PNG" + (" ✓" if settings["screenshot_format"] == "png" else ""), "set:shotformat:png")],
                [button(f"JPG quality {v}" + (" ✓" if settings["screenshot_quality"] == v else ""), f"set:shotquality:{v}") for v in (2, 3, 5, 8)],
            ],
        ),
        "queue": (
            "Queue settings\n\nWaiting jobs: UNLIMITED (∞)\nActive FFmpeg jobs: 1\nOrder: FIFO\n\n"
            "The queue is stored in SQLite. Media downloads begin only when a job starts. "
            "The active-job limit protects CPU, RAM, and disk.",
            [],
        ),
        "default": (
            "Default action\nWhen you send a video directly, the bot starts this job automatically. No confirmation step.",
            [[
                button("Compress" + (" ✓" if settings.get("default_action", "compress") == "compress" else ""), "set:default_action:compress"),
                button("Screenshots" + (" ✓" if settings.get("default_action", "compress") == "screenshots" else ""), "set:default_action:screenshots"),
            ]],
        ),
        "output": (
            "Output settings\nChoose how compressed videos are delivered.",
            [[
                button("Send as video" + (" ✓" if settings["output_mode"] == "video" else ""), "set:output:video"),
                button("Send as document" + (" ✓" if settings["output_mode"] == "document" else ""), "set:output:document"),
            ]],
        ),
    }
    text, rows = pages[page]
    rows.append([button("← Settings", "menu:home")])
    return text, InlineKeyboardMarkup(rows)


@app.on_message(filters.private & filters.command("id"))
async def id_handler(client, message):
    if message.from_user:
        await message.reply_text(f"Your Telegram user ID: `{message.from_user.id}`")


@app.on_message(filters.private & filters.command("start"))
async def start_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "just.a.press is ready.\n\n"
        "Send me a video to queue compression.\n"
        "/settings - configure compression and screenshots\n"
        "/screenshots - extract frames from a replied video\n"
        "/queue - view jobs\n"
        "/cancel - cancel the active job\n"
        "/help - show commands"
    )


@app.on_message(filters.private & filters.command("help"))
async def help_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "/settings - interactive settings\n"
        "/crf 26 - set CRF from 18 to 40\n"
        "/queue - active and waiting jobs\n"
        "/cancel - cancel active job\n"
        "/cancel JOB_ID - cancel a job\n"
        "/clearqueue - cancel all waiting jobs\n"
        "/screenshots - extract saved-count screenshots from a replied video\n"
        "/screenshots 37 - extract exactly 37 screenshots\n"
        "/screenshots at 10,20,30 - use custom timestamps in seconds\n"
        "/compress - compress a replied video\n"
        "/resetsettings - restore defaults\n\n"
        "Send a video directly to queue compression. Waiting queue: unlimited (∞)."
    )


@app.on_message(filters.private & filters.command("settings"))
async def settings_handler(client, message):
    if not is_owner(message):
        return
    text, keyboard = settings_home(db.get_settings(config.OWNER_ID))
    await message.reply_text(text, reply_markup=keyboard)


@app.on_callback_query(filters.regex(r"^(menu|set|confirm):"))
async def settings_callback(client, callback):
    if not callback.from_user or callback.from_user.id != config.OWNER_ID:
        await callback.answer("Not authorized.", show_alert=True)
        return
    data = callback.data.split(":")
    settings = db.get_settings(config.OWNER_ID)
    if data[0] == "confirm":
        if data[1] == "clearqueue":
            removed = await jobs.clear_waiting(config.OWNER_ID)
            await callback.message.edit_text(f"Cancelled {removed} waiting job(s).")
            await callback.answer("Queue cleared.")
            return
        await callback.answer("Cancelled.")
        return
    if data[0] == "menu":
        page = data[1]
        if page == "reset-confirm":
            await callback.message.edit_text(
                "Reset all settings to defaults?",
                reply_markup=InlineKeyboardMarkup([[
                    button("Confirm reset", "set:reset:yes"),
                    button("Keep settings", "menu:home"),
                ]]),
            )
            await callback.answer()
            return
        if page == "home":
            text, keyboard = settings_home(settings)
        else:
            text, keyboard = settings_page(page, settings, AVAILABLE_ENCODERS)
        await callback.message.edit_text(text, reply_markup=keyboard)
        await callback.answer()
        return

    if data[1] == "reset" and data[2] == "yes":
        db.reset_settings(config.OWNER_ID)
        settings = db.get_settings(config.OWNER_ID)
    else:
        key, value = data[1], data[2]
        try:
            if key == "codec":
                expected_encoder = {"h264": "libx264", "h265": "libx265"}.get(value)
                if not expected_encoder or expected_encoder not in AVAILABLE_ENCODERS:
                    raise ValueError("This encoder is not available on the current host.")
                settings["video_codec"] = value
            elif key == "crf":
                settings["crf"] = int(value)
            elif key == "preset":
                settings["preset"] = value
            elif key == "resolution":
                settings["resolution"] = value
            elif key == "fps":
                settings["fps"] = value
            elif key == "audio":
                settings["audio_mode"] = value
            elif key == "bitrate":
                settings["audio_bitrate"] = value
            elif key == "shots":
                settings["screenshot_count"] = int(value)
            elif key == "shotmode":
                settings["screenshot_mode"] = value
            elif key == "shotformat":
                settings["screenshot_format"] = value
            elif key == "shotquality":
                settings["screenshot_quality"] = int(value)
            elif key == "output":
                settings["output_mode"] = value
            elif key == "default_action":
                if value not in {"compress", "screenshots"}:
                    raise ValueError("Invalid default action.")
                settings["default_action"] = value
            else:
                raise ValueError("Unknown setting.")
            db.save_settings(config.OWNER_ID, settings)
        except (ValueError, KeyError):
            await callback.answer("Invalid setting.", show_alert=True)
            return
    await callback.answer("Settings saved.")
    text, keyboard = settings_home(settings)
    await callback.message.edit_text(text, reply_markup=keyboard)


@app.on_message(filters.private & filters.command("crf"))
async def crf_handler(client, message):
    if not is_owner(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.reply_text(
            f"Current CRF: {db.get_settings(config.OWNER_ID)['crf']}. Use /crf 18–40."
        )
        return
    try:
        value = int(parts[1].strip())
    except ValueError:
        await message.reply_text("CRF must be a whole number from 18 to 40.")
        return
    if not 18 <= value <= 40:
        await message.reply_text("CRF must be between 18 and 40.")
        return
    settings = db.get_settings(config.OWNER_ID)
    settings["crf"] = value
    db.save_settings(config.OWNER_ID, settings)
    await message.reply_text(f"Default CRF saved: {value}.")


@app.on_message(filters.private & filters.command("resetsettings"))
async def reset_settings_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "Reset all settings to defaults?",
        reply_markup=InlineKeyboardMarkup([[
            button("Confirm reset", "set:reset:yes"),
            button("Keep settings", "confirm:cancel"),
        ]]),
    )


@app.on_message(filters.private & filters.command("queue"))
async def queue_handler(client, message):
    if not is_owner(message):
        return
    rows = db.list_jobs(config.OWNER_ID, limit=50)
    running, waiting = db.queue_counts(config.OWNER_ID)
    if not rows:
        await message.reply_text("Queue is empty. Waiting capacity: unlimited (∞).")
        return
    lines = [
        f"Active: {running} · Waiting: {waiting}",
        "Waiting capacity: unlimited (∞)",
        "",
    ]
    for row in rows:
        lines.append(
            f"{row['job_id']} · {row['status']} · {row['stage']} · {row['kind']}"
        )
    if waiting > sum(1 for row in rows if row["status"] == "queued"):
        lines.append("More waiting jobs exist. Showing the first 50.")
    await message.reply_text("\n".join(lines))


@app.on_message(filters.private & filters.command("cancel"))
async def cancel_handler(client, message):
    if not is_owner(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    result = await jobs.cancel(
        config.OWNER_ID,
        parts[1].strip() if len(parts) > 1 else None,
    )
    await message.reply_text(result)


@app.on_message(filters.private & filters.command("clearqueue"))
async def clear_queue_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "Cancel every waiting job?",
        reply_markup=InlineKeyboardMarkup([[
            button("Confirm", "confirm:clearqueue"),
            button("Keep queue", "confirm:cancel"),
        ]]),
    )


@app.on_message(filters.private & filters.command("screenshots"))
async def screenshots_handler(client, message):
    if not is_owner(message):
        return
    replied = message.reply_to_message
    if not replied or not is_video_message(replied):
        await message.reply_text("Reply to a video with /screenshots.")
        return
    overrides = {}
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1:
        raw = parts[1].strip()
        if raw.isdigit():
            count = int(raw)
            if not 1 <= count <= 100:
                await message.reply_text("Screenshot count must be between 1 and 100.")
                return
            overrides["screenshot_count"] = count
        else:
            timestamp_text = raw[3:].strip() if raw.lower().startswith("at ") else raw
            try:
                values = [float(item.strip()) for item in timestamp_text.split(",") if item.strip()]
                if not values or len(values) > 100 or any(value < 0 for value in values):
                    raise ValueError
            except ValueError:
                await message.reply_text(
                    "Use /screenshots 37 for a count, or /screenshots at 10,20,30 for timestamps."
                )
                return
            overrides.update(
                screenshot_mode="custom",
                custom_timestamps=",".join(map(str, values)),
            )
    queued = await queue_source(message, replied, "screenshots", overrides)
    if not queued:
        return
    job_id, position = queued
    await message.reply_text(
        f"Screenshot job {job_id} added. Position: {position}. Queue capacity: unlimited (∞)."
    )


@app.on_message(filters.private & filters.command("compress"))
async def compress_handler(client, message):
    if not is_owner(message):
        return
    replied = message.reply_to_message
    if not replied or not is_video_message(replied):
        await message.reply_text("Reply to a video with /compress, or send a video directly.")
        return
    queued = await queue_source(message, replied, "compress")
    if not queued:
        return
    job_id, position = queued
    await message.reply_text(f"Compression job {job_id} added. Position: {position}.")


@app.on_message(filters.private & (filters.video | filters.document))
async def media_handler(client, message):
    if not is_owner(message):
        return
    if not is_video_message(message):
        return
    settings = db.get_settings(config.OWNER_ID)
    kind = settings.get("default_action", "compress")
    queued = await queue_source(message, message, kind)
    if not queued:
        return
    job_id, position = queued
    action_label = "Screenshot extraction" if kind == "screenshots" else "Compression"
    await message.reply_text(
        f"{action_label} queued. Job: {job_id}\n"
        f"Waiting position: {position}\n"
        "Waiting queue capacity: unlimited (∞)."
    )


async def main():
    missing = [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]
    if missing:
        raise RuntimeError("Missing required binaries: " + ", ".join(missing))
    global AVAILABLE_ENCODERS
    AVAILABLE_ENCODERS = await available_video_encoders()
    if "libx264" not in AVAILABLE_ENCODERS:
        raise RuntimeError("FFmpeg must include the libx264 encoder.")
    saved_settings = db.get_settings(config.OWNER_ID)
    if saved_settings.get("video_codec") == "h265" and "libx265" not in AVAILABLE_ENCODERS:
        saved_settings["video_codec"] = "h264"
        db.save_settings(config.OWNER_ID, saved_settings)
        logger.warning("Saved H.265 preference is unavailable. Switched the default to H.264.")
    await app.start()
    try:
        await jobs.start(AVAILABLE_ENCODERS)
        logger.info("just.a.press started. Unlimited waiting queue enabled.")
        await idle()
    finally:
        await jobs.stop()
        await app.stop()


def run():
    asyncio.run(main())
