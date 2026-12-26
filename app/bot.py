import asyncio
import logging
import shutil
import time

from pyrogram import Client, filters, idle
from pyrogram.enums import ParseMode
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


VIDEO_EXTENSIONS = (
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".3gp", ".ts", ".flv", ".wmv",
)


def is_video_message(message) -> bool:
    """Return True for Telegram videos, including videos sent as documents."""
    if getattr(message, "video", None):
        return True
    document = getattr(message, "document", None)
    mime_type = getattr(document, "mime_type", "") if document else ""
    if (mime_type or "").lower().startswith("video/"):
        return True
    # Some apps upload videos with a generic type, so check the file name too.
    file_name = getattr(document, "file_name", "") if document else ""
    return (file_name or "").lower().endswith(VIDEO_EXTENSIONS)


def button(text: str, data: str):
    return InlineKeyboardButton(text, callback_data=data)


async def brand_html(client) -> str:
    """Return the exact brand name linked to this bot's real Telegram username."""
    me = await client.get_me()
    if not me.username:
        return "just.a.press"
    return f'<a href="https://t.me/{me.username}">just.a.press</a>'


async def queue_source(reply_message, source_message, kind: str, overrides: dict | None = None):
    try:
        return await jobs.submit(source_message, kind=kind, overrides=overrides)
    except Exception:
        logger.exception("Failed to persist a new queue job")
        await reply_message.reply_text(
            "I couldn't save this job to the queue. Check persistent storage space and try again."
        )
        return None


def settings_home(settings: dict, brand: str = "just.a.press"):
    text = (
        f"{brand} settings\n\n"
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
        [button("Video Quality", "menu:video_quality"), button("Resolution", "menu:resolution")],
        [button("Audio", "menu:audio"), button("Screenshots", "menu:screenshots")],
        [button("Queue", "menu:queue"), button("Output", "menu:output")],
        [button("Default Action", "menu:default"), button("Recent", "menu:recent")],
        [button("Reset settings", "menu:reset-confirm")],
    ])
    return text, keyboard


def settings_page(page: str, settings: dict, encoders: set[str], recent_jobs: list[dict] | None = None):
    pages = {
        "video_quality": (
            "Video quality\nChoose the encoder, CRF quality, and encoding speed.",
            [
                [button(("✓ " if settings["video_codec"] == key else "") + label, f"set:codec:{key}")
                 for key, label, encoder in (
                    ("h264", "H.264 · libx264", "libx264"),
                    ("h265", "H.265 · libx265", "libx265"),
                 ) if encoder in encoders],
                [button(("✓ " if settings["video_codec"] == key else "") + label, f"set:codec:{key}")
                 for key, label, encoder in (
                    ("vp9", "VP9 · libvpx-vp9", "libvpx-vp9"),
                    ("av1", "AV1 · libaom-av1", "libaom-av1"),
                 ) if encoder in encoders],
                *[[button(f"CRF {v}" + (" ✓" if settings["crf"] == v else ""), f"set:crf:{v}")
                   for v in pair] for pair in ((20, 21), (22, 23), (24, 25), (26, 27), (28, 29), (30, 31), (32, 33), (34,))],
                *[[button(f"Preset: {v}" + (" ✓" if settings["preset"] == v else ""), f"set:preset:{v}")
                   for v in pair] for pair in (("ultrafast", "superfast"), ("veryfast", "faster"), ("fast", "medium"), ("slow",))],
            ],
        ),
        "resolution": (
            "Resolution and frame rate\nThe bot preserves aspect ratio and never upscales.",
            [
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("original", "2160p")],
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("1440p", "1080p")],
                [button(v + (" ✓" if settings["resolution"] == v else ""), f"set:resolution:{v}") for v in ("720p", "480p")],
                [button("FPS " + v + (" ✓" if settings["fps"] == v else ""), f"set:fps:{v}") for v in ("original", "60")],
                [button("FPS " + v + (" ✓" if settings["fps"] == v else ""), f"set:fps:{v}") for v in ("30", "25")],
                [button("FPS " + v + (" ✓" if settings["fps"] == v else ""), f"set:fps:{v}") for v in ("24",)],
            ],
        ),
        "audio": (
            "Audio settings",
            [
                [button(v.upper() + (" ✓" if settings["audio_mode"] == v else ""), f"set:audio:{v}") for v in ("aac", "copy")],
                [button(v.upper() + (" ✓" if settings["audio_mode"] == v else ""), f"set:audio:{v}") for v in ("remove",)],
                [button(v + (" ✓" if settings["audio_bitrate"] == v else ""), f"set:bitrate:{v}") for v in ("64k", "96k")],
                [button(v + (" ✓" if settings["audio_bitrate"] == v else ""), f"set:bitrate:{v}") for v in ("128k", "160k")],
                [button(v + (" ✓" if settings["audio_bitrate"] == v else ""), f"set:bitrate:{v}") for v in ("192k", "256k")],
                [button("320k" + (" ✓" if settings["audio_bitrate"] == "320k" else ""), "set:bitrate:320k")],
            ],
        ),
        "screenshots": (
            "Screenshot settings\nUse /screenshots as a reply to a video. Count is 1–100.",
            [
                [button(f"{v} frames" + (" ✓" if settings["screenshot_count"] == v else ""), f"set:shots:{v}") for v in (1, 5)],
                [button(f"{v} frames" + (" ✓" if settings["screenshot_count"] == v else ""), f"set:shots:{v}") for v in (10, 25)],
                [button(f"{v} frames" + (" ✓" if settings["screenshot_count"] == v else ""), f"set:shots:{v}") for v in (50, 100)],
                [button(v + (" ✓" if settings["screenshot_mode"] == v else ""), f"set:shotmode:{v}") for v in ("even", "random")],
                [button("beginning-middle-end" + (" ✓" if settings["screenshot_mode"] == "beginning-middle-end" else ""), "set:shotmode:beginning-middle-end")],
                [button("JPG" + (" ✓" if settings["screenshot_format"] == "jpg" else ""), "set:shotformat:jpg"),
                 button("PNG" + (" ✓" if settings["screenshot_format"] == "png" else ""), "set:shotformat:png")],
                [button(f"JPG quality {v}" + (" ✓" if settings["screenshot_quality"] == v else ""), f"set:shotquality:{v}") for v in (2, 3)],
                [button(f"JPG quality {v}" + (" ✓" if settings["screenshot_quality"] == v else ""), f"set:shotquality:{v}") for v in (5, 8)],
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
        "recent": (
            "Recent jobs\nLatest completed, failed, and cancelled jobs.",
            [[button("Refresh", "menu:recent")]],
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
    if page == "recent":
        recent_jobs = recent_jobs or []
        if recent_jobs:
            lines = [text, ""]
            for job in recent_jobs[:10]:
                when = job.get("finished_at") or job.get("created_at")
                stamp = time.strftime("%d %b %H:%M", time.localtime(when)) if when else "time unknown"
                lines.append(f"{job['job_id']} · {job['status']} · {job['kind']} · {stamp}")
            text = "\n".join(lines)
        else:
            text += "\n\nNo recent jobs yet."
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
    brand = await brand_html(client)
    await message.reply_text(
        f"{brand} is ready.\n\n"
        "Send a video to start your default action automatically.\n"
        "Choose an action below or open Settings to configure the bot.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([
            [button("Settings", "menu:home"), button("Queue", "action:queue")],
            [button("Help", "action:help")],
        ]),
    )


@app.on_message(filters.private & filters.command("help"))
async def help_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "/settings - interactive settings\n"
        "/crf 26 - set CRF from 20 to 34\n"
        "/queue - active and waiting jobs\n"
        "/cancel - cancel active job\n"
        "/cancel JOB_ID - cancel a job\n"
        "/clearqueue - cancel all waiting jobs\n"
        "Send a video directly to run your selected default action automatically.\n"
        "/resetsettings - restore defaults\n\n"
        "Send a video directly to run your selected default action. Waiting queue: unlimited (∞)."
    )


@app.on_message(filters.private & filters.command("settings"))
async def settings_handler(client, message):
    if not is_owner(message):
        return
    text, keyboard = settings_home(db.get_settings(config.OWNER_ID), await brand_html(client))
    await message.reply_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


@app.on_callback_query(filters.regex(r"^(menu|set|confirm|action):"))
async def settings_callback(client, callback):
    if not callback.from_user or callback.from_user.id != config.OWNER_ID:
        await callback.answer("Not authorized.", show_alert=True)
        return
    data = callback.data.split(":")
    settings = db.get_settings(config.OWNER_ID)
    if data[0] == "action":
        action = data[1]
        if action == "queue":
            rows = db.list_jobs(config.OWNER_ID, limit=50)
            running, waiting = db.queue_counts(config.OWNER_ID)
            lines = [f"Active: {running} · Waiting: {waiting}", "Waiting capacity: unlimited (∞)", ""]
            lines.extend(f"{row['job_id']} · {row['status']} · {row['stage']} · {row['kind']}" for row in rows)
            if not rows:
                lines.append("Queue is empty.")
            await callback.message.edit_text(
                "\n".join(lines),
                reply_markup=InlineKeyboardMarkup([[button("← Home", "menu:welcome")], [button("Settings", "menu:home")]]),
            )
        elif action == "cancel":
            result = await jobs.cancel(config.OWNER_ID)
            await callback.message.edit_text(
                result,
                reply_markup=InlineKeyboardMarkup([[button("← Home", "menu:welcome")], [button("Queue", "action:queue")]]),
            )
        elif action == "help":
            await callback.message.edit_text(
                "/settings · configure the bot\n/queue · view active and waiting jobs\n/cancel · cancel the active job\n/clearqueue · cancel all waiting jobs\n/resetsettings · restore defaults\n\nSend a video to run your default action. Waiting queue: unlimited (∞).",
                reply_markup=InlineKeyboardMarkup([[button("← Home", "menu:welcome")], [button("Settings", "menu:home")]]),
            )
        await callback.answer()
        return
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
        if page == "welcome":
            brand = await brand_html(client)
            text = f"{brand} is ready.\n\nSend a video to start your default action automatically."
            keyboard = InlineKeyboardMarkup([
                [button("Settings", "menu:home"), button("Queue", "action:queue")],
                [button("Help", "action:help")],
            ])
        elif page == "home":
            text, keyboard = settings_home(settings, await brand_html(client))
        elif page == "recent":
            text, keyboard = settings_page(page, settings, AVAILABLE_ENCODERS, db.list_recent_jobs(config.OWNER_ID, limit=10))
        else:
            text, keyboard = settings_page(page, settings, AVAILABLE_ENCODERS)
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
        await callback.answer()
        return

    if data[1] == "reset" and data[2] == "yes":
        db.reset_settings(config.OWNER_ID)
        settings = db.get_settings(config.OWNER_ID)
    else:
        key, value = data[1], data[2]
        try:
            if key == "codec":
                expected_encoder = {"h264": "libx264", "h265": "libx265", "vp9": "libvpx-vp9", "av1": "libaom-av1"}.get(value)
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
            from app.media import validate_settings
            validate_settings(settings)
            db.save_settings(config.OWNER_ID, settings)
        except (ValueError, KeyError):
            await callback.answer("Invalid setting.", show_alert=True)
            return
    await callback.answer("Settings saved.")
    page_for_setting = {
        "codec": "video_quality", "crf": "video_quality", "preset": "video_quality",
        "resolution": "resolution", "fps": "resolution",
        "audio": "audio", "bitrate": "audio",
        "shots": "screenshots", "shotmode": "screenshots",
        "shotformat": "screenshots", "shotquality": "screenshots",
        "output": "output", "default_action": "default",
    }
    if data[1] == "reset":
        text, keyboard = settings_home(settings, await brand_html(client))
    else:
        page = page_for_setting.get(data[1], "home")
        if page == "home":
            text, keyboard = settings_home(settings, await brand_html(client))
        elif page == "recent":
            text, keyboard = settings_page(page, settings, AVAILABLE_ENCODERS, db.list_recent_jobs(config.OWNER_ID, limit=10))
        else:
            text, keyboard = settings_page(page, settings, AVAILABLE_ENCODERS)
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)


@app.on_message(filters.private & filters.command("crf"))
async def crf_handler(client, message):
    if not is_owner(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.reply_text(
            f"Current CRF: {db.get_settings(config.OWNER_ID)['crf']}. Use /crf 20–34."
        )
        return
    try:
        value = int(parts[1].strip())
    except ValueError:
        await message.reply_text("CRF must be a whole number from 20 to 34.")
        return
    if not 20 <= value <= 34:
        await message.reply_text("CRF must be between 20 and 34.")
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


@app.on_message(filters.private & (filters.video | filters.document))
async def media_handler(client, message):
    if not is_owner(message):
        return
    if not is_video_message(message):
        await message.reply_text("That file does not look like a video, so I skipped it.")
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
