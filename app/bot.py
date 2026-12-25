import asyncio
import shutil

from pyrogram import Client, filters, idle
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app import config
from app.database import Database
from app.queue import JobQueue

db = Database(config.DATA_DIR / "just_a_press.sqlite3")
app = Client(
    "just_a_press",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    workdir=str(config.DATA_DIR),
)
jobs = JobQueue(app, db)


def is_owner(message) -> bool:
    return bool(message.from_user and message.from_user.id == config.OWNER_ID)


def settings_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("CRF: 28", callback_data="crf:28"),
         InlineKeyboardButton("CRF: 30", callback_data="crf:30")],
        [InlineKeyboardButton("CRF: 26", callback_data="crf:26"),
         InlineKeyboardButton("CRF: 32", callback_data="crf:32")],
        [InlineKeyboardButton("Preset: ultrafast", callback_data="preset:ultrafast")],
        [InlineKeyboardButton("Preset: veryfast", callback_data="preset:veryfast")],
        [InlineKeyboardButton("Preset: faster", callback_data="preset:faster")],
        [InlineKeyboardButton("Screenshots: 1", callback_data="shots:1"), InlineKeyboardButton("Screenshots: 5", callback_data="shots:5")],
        [InlineKeyboardButton("Screenshots: 10", callback_data="shots:10"), InlineKeyboardButton("Screenshots: 25", callback_data="shots:25")],
        [InlineKeyboardButton("Screenshots: 50", callback_data="shots:50"), InlineKeyboardButton("Screenshots: 100", callback_data="shots:100")],
    ])


@app.on_message(filters.private & filters.command("start"))
async def start_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "just.a.press is ready.\n\n"
        "Send me a video to queue compression.\n"
        "/settings - change compression defaults\n"
        f"/screenshots - extract {db.get_settings(config.OWNER_ID).get('screenshot_count', 5)} frames from a replied video\n"
        "/queue - view waiting and active jobs\n"
        "/cancel - cancel the active job\n"
        "/help - show commands"
    )


@app.on_message(filters.private & filters.command("help"))
async def help_handler(client, message):
    if not is_owner(message):
        return
    await message.reply_text(
        "/settings - compression settings\n"
        "/queue - active and waiting jobs\n"
        "/cancel - cancel active job\n"
        "/cancel JOB_ID - cancel a job\n"
        "/clearqueue - cancel all waiting jobs\n"
        "/screenshots - extract screenshots from a replied video\n"
        "/compress - queue a replied video for compression\n\n"
        "You can also send a video directly. Waiting queue: unlimited."
    )


@app.on_message(filters.private & filters.command("settings"))
async def settings_handler(client, message):
    if not is_owner(message):
        return
    settings = db.get_settings(config.OWNER_ID)
    await message.reply_text(
        "Compression settings\n"
        f"Codec: H.264\nCRF: {settings['crf']}\n"
        f"Preset: {settings['preset']}\n"
        f"Audio: AAC {settings['audio_bitrate']}\n"
        f"Screenshots per request: {settings.get('screenshot_count', 5)}\n"
        "Choose a value:",
        reply_markup=settings_keyboard(),
    )


@app.on_callback_query(filters.regex(r"^(crf|preset|shots):"))
async def settings_callback(client, callback):
    if not callback.from_user or callback.from_user.id != config.OWNER_ID:
        await callback.answer("Not authorized.", show_alert=True)
        return
    key, value = callback.data.split(":", 1)
    settings = db.get_settings(config.OWNER_ID)
    if key == "crf":
        number = int(value)
        if not 18 <= number <= 40:
            await callback.answer("CRF must be 18–40.", show_alert=True)
            return
        settings["crf"] = number
    elif key == "shots":
        number = int(value)
        if not 1 <= number <= 100:
            await callback.answer("Choose 1–100 screenshots.", show_alert=True)
            return
        settings["screenshot_count"] = number
    elif key == "preset":
        if value not in {"ultrafast", "veryfast", "faster"}:
            await callback.answer("Unsupported preset.", show_alert=True)
            return
        settings["preset"] = value
    db.save_settings(config.OWNER_ID, settings)
    await callback.answer("Saved.")
    await callback.message.edit_text(
        f"Saved. CRF: {settings['crf']}, preset: {settings['preset']}, "
        f"audio: {settings['audio_bitrate']}, screenshots: {settings.get('screenshot_count', 5)}.",
        reply_markup=settings_keyboard(),
    )


@app.on_message(filters.private & filters.command("queue"))
async def queue_handler(client, message):
    if not is_owner(message):
        return
    rows = db.list_jobs(config.OWNER_ID)
    if not rows:
        await message.reply_text("Queue is empty.")
        return
    lines = ["Your jobs:"]
    for row in rows[:40]:
        lines.append(f"{row['job_id']} · {row['status']} · {row['kind']}")
    if len(rows) > 40:
        lines.append(f"…and {len(rows) - 40} more waiting jobs.")
    lines.append(f"Waiting queue: unlimited. Waiting now: {jobs.waiting.qsize()}.")
    await message.reply_text("\n".join(lines))


@app.on_message(filters.private & filters.command("cancel"))
async def cancel_handler(client, message):
    if not is_owner(message):
        return
    parts = message.text.split(maxsplit=1)
    result = await jobs.cancel(parts[1].strip() if len(parts) > 1 else None)
    await message.reply_text(result)


@app.on_message(filters.private & filters.command("clearqueue"))
async def clear_queue_handler(client, message):
    if not is_owner(message):
        return
    removed = 0
    for row in list(jobs.waiting._queue):
        jobs.waiting._queue.remove(row)
        db.set_status(row["job_id"], "cancelled")
        removed += 1
        jobs.waiting.task_done()
    await message.reply_text(f"Cancelled {removed} waiting job(s).")


@app.on_message(filters.private & filters.command("screenshots"))
async def screenshots_handler(client, message):
    if not is_owner(message):
        return
    replied = message.reply_to_message
    if not replied or not (replied.video or replied.document):
        await message.reply_text("Reply to a video with /screenshots.")
        return
    job_id, position = await jobs.submit(replied, kind="screenshots")
    await message.reply_text(f"Screenshot job {job_id} added. Queue position: {position}.")


@app.on_message(filters.private & filters.command("compress"))
async def compress_handler(client, message):
    if not is_owner(message):
        return
    replied = message.reply_to_message
    if not replied or not (replied.video or replied.document):
        await message.reply_text("Reply to a video with /compress, or send a video directly.")
        return
    job_id, position = await jobs.submit(replied, kind="compress")
    await message.reply_text(f"Compression job {job_id} added. Queue position: {position}.")


@app.on_message(filters.private & (filters.video | filters.document))
async def media_handler(client, message):
    if not is_owner(message):
        return
    media = message.video or message.document
    if message.document and not (
        (message.document.mime_type or "").startswith("video/")
        or (message.document.file_name or "").lower().endswith(
            (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v")
        )
    ):
        return
    job_id, position = await jobs.submit(message, kind="compress")
    await message.reply_text(
        f"Video queued. Job: {job_id}\n"
        f"Waiting position: {position}\n"
        "Waiting queue capacity: unlimited."
    )


async def main():
    missing = [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]
    if missing:
        raise RuntimeError("Missing required binaries: " + ", ".join(missing))
    await app.start()
    await jobs.start()
    print("just.a.press started. Unlimited waiting queue is enabled.")
    try:
        await idle()
    finally:
        if jobs.worker_task:
            jobs.worker_task.cancel()
            await asyncio.gather(jobs.worker_task, return_exceptions=True)
        await app.stop()


def run():
    asyncio.run(main())
