
import asyncio
import logging
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
import aiosqlite
import yt_dlp

from aiohttp import web
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import (
    Message, CallbackQuery, BotCommand,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton,
    FSInputFile
)

# ==================================================
# CONFIG
# ==================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
JAMENDO_CLIENT_ID = os.getenv("JAMENDO_CLIENT_ID", "")
PORT = int(os.getenv("PORT", "10000"))
DB_PATH = os.getenv("DATABASE_PATH", "data/bot.sqlite3")

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

MAX_FILE_SIZE = 48 * 1024 * 1024
MAX_VIDEO_SECONDS = 60

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Axmadov_music")

bot = Bot(
    BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# User tasks and temporary files
active_tasks = {}
media_cache = {}
music_cache = {}

# Only public links from these platforms are accepted.
ALLOWED_DOMAINS = {
    "youtube.com", "youtu.be",
    "tiktok.com",
    "instagram.com",
    "facebook.com", "fb.watch",
    "twitter.com", "x.com",
    "vimeo.com",
    "reddit.com", "redd.it",
    "twitch.tv"
}

# ==================================================
# DATABASE
# ==================================================

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            lang TEXT DEFAULT 'uz'
        );

        CREATE TABLE IF NOT EXISTS history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            title TEXT,
            kind TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        await db.commit()


async def get_lang(user_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (user_id,)
        )
        cur = await db.execute(
            "SELECT lang FROM users WHERE user_id=?",
            (user_id,)
        )
        row = await cur.fetchone()
        await db.commit()
        return row[0] if row else "uz"


async def set_lang(user_id, lang):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO users(user_id,lang) VALUES(?,?)",
            (user_id, lang)
        )
        await db.commit()


async def save_history(user_id, title, kind):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO history(user_id,title,kind) VALUES(?,?,?)",
            (user_id, title[:200], kind)
        )
        await db.commit()


# ==================================================
# LANGUAGES
# ==================================================

TEXT = {
    "uz": {
        "welcome": "👋 <b>Axmadov_music_bot</b> ga xush kelibsiz!",
        "help": (
            "ℹ️ <b>Yordam</b>\n\n"
            "/start — Botni boshlash\n"
            "/music — Musiqa qidirish\n"
            "/video — Video yuklash\n"
            "/history — Tarix\n"
            "/lang — Tilni almashtirish\n"
            "/stop — Jarayonni to'xtatish"
        ),
        "music": "🎵 Qo'shiq nomi yoki ijrochi ismini yuboring:",
        "video": "🎬 Ochiq video havolasini yuboring:",
        "search": "🔎 Qidirilmoqda...",
        "loading": "⏳ Video tayyorlanmoqda...",
        "not_found": "❌ Hech narsa topilmadi.",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "language": "🌐 Tilni tanlang:",
        "stopped": "🛑 Jarayon to'xtatildi.",
        "no_task": "Faol jarayon yo'q.",
        "rights": "Faqat yuklashga ruxsatingiz bor videolardan foydalaning.",
        "choose": "👇 Kerakli amalni tanlang:",
        "bad_url": "Bu havola qo'llab-quvvatlanmaydi yoki ochiq emas.",
        "too_big": "Fayl Telegram uchun juda katta.",
        "history_empty": "Tarix hozircha bo'sh.",
        "music_denied": "Bu trekni MP3 qilib yuklashga ruxsat berilmagan.",
        "music_wait": "🎵 Musiqa qidirilmoqda..."
    },
    "ru": {
        "welcome": "👋 Добро пожаловать в Axmadov_music_bot!",
        "help": "/music — Музыка\n/video — Видео\n/history — История\n/lang — Язык\n/stop — Стоп",
        "music": "🎵 Введите название песни или исполнителя:",
        "video": "🎬 Отправьте публичную ссылку на видео:",
        "search": "🔎 Поиск...",
        "loading": "⏳ Подготовка видео...",
        "not_found": "❌ Ничего не найдено.",
        "error": "❌ Произошла ошибка.",
        "language": "🌐 Выберите язык:",
        "stopped": "🛑 Остановлено.",
        "no_task": "Нет активного процесса.",
        "rights": "Используйте только видео, которые разрешено скачивать.",
        "choose": "👇 Выберите действие:",
        "bad_url": "Ссылка не поддерживается или закрыта.",
        "too_big": "Файл слишком большой.",
        "history_empty": "История пуста.",
        "music_denied": "Загрузка этого трека не разрешена.",
        "music_wait": "🎵 Ищем музыку..."
    },
    "en": {
        "welcome": "👋 Welcome to Axmadov_music_bot!",
        "help": "/music — Music\n/video — Video\n/history — History\n/lang — Language\n/stop — Stop",
        "music": "🎵 Enter a song or artist name:",
        "video": "🎬 Send a public video link:",
        "search": "🔎 Searching...",
        "loading": "⏳ Preparing video...",
        "not_found": "❌ Nothing found.",
        "error": "❌ An error occurred.",
        "language": "🌐 Choose a language:",
        "stopped": "🛑 Stopped.",
        "no_task": "No active task.",
        "rights": "Only use videos you are authorized to download.",
        "choose": "👇 Choose an action:",
        "bad_url": "This link is unsupported or private.",
        "too_big": "File is too large.",
        "history_empty": "History is empty.",
        "music_denied": "Downloading this track is not allowed.",
        "music_wait": "🎵 Searching for music..."
    }
}


async def tr(user_id, key):
    lang = await get_lang(user_id)
    return TEXT.get(lang, TEXT["uz"]).get(key, key)


# ==================================================
# KEYBOARDS
# ==================================================

def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🎵 Musiqa qidirish"),
                KeyboardButton(text="🎬 Video yuklash")
            ],
            [
                KeyboardButton(text="ℹ️ Yordam"),
                KeyboardButton(text="🌐 Til")
            ],
            [KeyboardButton(text="⏹ To'xtatish")]
        ],
        resize_keyboard=True
    )


def language_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="lang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
        InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en")
    ]])


def media_keyboard(key):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="⭕ ROUND",
            callback_data=f"round:{key}"
        ),
        InlineKeyboardButton(
            text="🎵 MUSIC",
            callback_data=f"extract:{key}"
        )
    ]])


# ==================================================
# FFMPEG
# ==================================================

async def ffmpeg(*args):
    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        *map(str, args),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE
    )

    _, stderr = await process.communicate()

    if process.returncode != 0:
        raise RuntimeError(
            stderr.decode(errors="ignore")[-1500:]
        )


async def make_round(source, destination):
    # Convert ordinary video to a square Telegram video note.
    await ffmpeg(
        "-i", source,
        "-t", str(MAX_VIDEO_SECONDS),
        "-vf",
        "scale=640:640:force_original_aspect_ratio=increase,"
        "crop=640:640,setsar=1",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "25",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "96k",
        "-ar", "44100",
        "-movflags", "+faststart",
        destination
    )


async def make_rectangle(source, destination):
    # Convert a circular video note into a normal 16:9 video.
    # Blurred background keeps the full original picture visible.
    filter_graph = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=960:540:force_original_aspect_ratio=increase,"
        "crop=960:540,boxblur=20:10[blur];"
        "[fg]scale=960:540:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,"
        "format=yuv420p[v]"
    )

    await ffmpeg(
        "-i", source,
        "-filter_complex", filter_graph,
        "-map", "[v]",
        "-map", "0:a?",
        "-t", str(MAX_VIDEO_SECONDS),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "25",
        "-c:a", "aac",
        "-b:a", "96k",
        "-movflags", "+faststart",
        destination
    )


async def extract_mp3(source, destination):
    await ffmpeg(
        "-i", source,
        "-vn",
        "-codec:a", "libmp3lame",
        "-q:a", "3",
        destination
    )


# ==================================================
# MEDIA FILE STORAGE
# ==================================================

def store_media(user_id, path):
    key = uuid.uuid4().hex[:12]
    media_cache[key] = {
        "user_id": user_id,
        "path": str(path),
        "used": set()
    }
    return key


def get_media(user_id, key):
    item = media_cache.get(key)

    if not item or item["user_id"] != user_id:
        return None

    path = Path(item["path"])

    if not path.exists():
        media_cache.pop(key, None)
        return None

    return item


def mark_media_used(key, action):
    item = media_cache.get(key)

    if not item:
        return

    item["used"].add(action)

    if item["used"] == {"round", "extract"}:
        path = Path(item["path"])
        if path.exists():
            path.unlink()
        media_cache.pop(key, None)


# ==================================================
# VIDEO LINK DOWNLOAD
# ==================================================

def valid_video_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        host = (parsed.hostname or "").lower()

        if not host or host in ("localhost", "127.0.0.1"):
            return False

        return any(
            host == domain or host.endswith("." + domain)
            for domain in ALLOWED_DOMAINS
        )

    except Exception:
        return False


async def download_video(url):
    prefix = uuid.uuid4().hex
    output_template = str(DOWNLOAD_DIR / f"{prefix}.%(ext)s")

    options = {
        "format": (
            "best[ext=mp4]/best"
        ),
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "max_filesize": MAX_FILE_SIZE,
        "socket_timeout": 25,
        "retries": 2,
        "merge_output_format": "mp4"
    }

    def worker():
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get("title", "Video")

        candidates = list(DOWNLOAD_DIR.glob(prefix + ".*"))
        candidates = [
            p for p in candidates
            if p.is_file() and not p.name.endswith(".part")
        ]

        if not candidates:
            raise FileNotFoundError("Downloaded file not found")

        path = max(candidates, key=lambda p: p.stat().st_size)

        if path.stat().st_size > MAX_FILE_SIZE:
            path.unlink(missing_ok=True)
            raise ValueError("File too large")

        return str(path), title

    return await asyncio.to_thread(worker)


async def send_video_result(message, path, title):
    key = store_media(message.from_user.id, path)

    await message.answer_video(
        FSInputFile(path),
        caption=f"📥 <b>Video tayyor!</b>\n{title[:150]}",
        supports_streaming=True,
        reply_markup=media_keyboard(key)
    )

    await save_history(
        message.from_user.id,
        title,
        "video"
    )


async def process_video_link(message, url, status):
    user_id = message.from_user.id
    path = None

    try:
        path, title = await download_video(url)

        if not Path(path).exists():
            raise FileNotFoundError("File not found")

        await send_video_result(message, path, title)
        await status.delete()

    except asyncio.CancelledError:
        await status.edit_text(await tr(user_id, "stopped"))
        raise

    except Exception:
        logger.exception("Video download failed")
        await status.edit_text(await tr(user_id, "error"))

        if path:
            Path(path).unlink(missing_ok=True)

    finally:
        active_tasks.pop(user_id, None)


# ==================================================
# VIDEO BUTTON ACTIONS
# ==================================================

@router.callback_query(F.data.startswith("round:"))
async def round_callback(callback: CallbackQuery):
    user_id = callback.from_user.id
    key = callback.data.split(":", 1)[1]
    item = get_media(user_id, key)

    if not item:
        await callback.answer("Video topilmadi. Qayta yuboring.", show_alert=True)
        return

    source = item["path"]
    output = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_round.mp4"
    status = await callback.message.answer("⭕ Dumaloq video tayyorlanmoqda...")

    try:
        await make_round(source, output)

        if output.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("File too large")

        await bot.send_video_note(
            chat_id=callback.message.chat.id,
            video_note=FSInputFile(output)
        )

        await save_history(user_id, "Round video", "round")
        mark_media_used(key, "round")
        await status.delete()
        await callback.answer("Tayyor!")

    except Exception:
        logger.exception("Round conversion failed")
        await status.edit_text(await tr(user_id, "error"))
        await callback.answer("Xatolik yuz berdi")

    finally:
        output.unlink(missing_ok=True)


@router.callback_query(F.data.startswith("extract:"))
async def extract_callback(callback: CallbackQuery):
    user_id = callback.from_user.id
    key = callback.data.split(":", 1)[1]
    item = get_media(user_id, key)

    if not item:
        await callback.answer("Video topilmadi. Qayta yuboring.", show_alert=True)
        return

    output = DOWNLOAD_DIR / f"{uuid.uuid4().hex}.mp3"
    status = await callback.message.answer("🎵 MP3 tayyorlanmoqda...")

    try:
        await extract_mp3(item["path"], output)

        if output.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("MP3 file too large")

        await bot.send_audio(
            chat_id=callback.message.chat.id,
            audio=FSInputFile(output),
            title="Videodan ajratilgan audio",
            performer="Axmadov_music"
        )

        await save_history(user_id, "Video audio", "music")
        mark_media_used(key, "extract")
        await status.delete()
        await callback.answer("MP3 tayyor!")

    except Exception:
        logger.exception("MP3 extraction failed")
        await status.edit_text(await tr(user_id, "error"))
        await callback.answer("Xatolik yuz berdi")

    finally:
        output.unlink(missing_ok=True)


# ==================================================
# INCOMING TELEGRAM VIDEO
# ==================================================

@router.message(F.video)
async def incoming_video(message: Message):
    if not message.video:
        return

    if message.video.file_size and message.video.file_size > MAX_FILE_SIZE:
        await message.answer(await tr(message.from_user.id, "too_big"))
        return

    status = await message.answer("⏳ Video qabul qilindi...")

    source = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_input.mp4"

    try:
        telegram_file = await bot.get_file(message.video.file_id)
        await bot.download_file(
            telegram_file.file_path,
            destination=source
        )

        key = store_media(message.from_user.id, source)

        await message.answer(
            "🎬 <b>Video tayyor!</b>\n\n"
            "Kerakli amalni tanlang:",
            reply_markup=media_keyboard(key)
        )

        await status.delete()

    except Exception:
        logger.exception("Incoming video failed")
        await status.edit_text(await tr(message.from_user.id, "error"))
        source.unlink(missing_ok=True)


@router.message(F.video_note)
async def incoming_video_note(message: Message):
    if not message.video_note:
        return

    status = await message.answer("⏳ Dumaloq video to'rtburchakka aylantirilmoqda...")

    source = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_note.mp4"
    output = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_rectangle.mp4"

    try:
        telegram_file = await bot.get_file(message.video_note.file_id)

        await bot.download_file(
            telegram_file.file_path,
            destination=source
        )

        await make_rectangle(source, output)

        if output.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("File too large")

        await message.answer_video(
            FSInputFile(output),
            caption="✅ Dumaloq video oddiy videoga aylantirildi.",
            supports_streaming=True
        )

        await save_history(
            message.from_user.id,
            "Round to rectangle",
            "convert"
        )

        await status.delete()

    except Exception:
        logger.exception("Video note conversion failed")
        await status.edit_text(await tr(message.from_user.id, "error"))

    finally:
        source.unlink(missing_ok=True)
        output.unlink(missing_ok=True)


# ==================================================
# JAMENDO MUSIC SEARCH
# ==================================================

async def search_music(query):
    if not JAMENDO_CLIENT_ID:
        raise RuntimeError("JAMENDO_CLIENT_ID is missing")

    params = {
        "client_id": JAMENDO_CLIENT_ID,
        "format": "json",
        "namesearch": query,
        "limit": 10,
        "audioformat": "mp32",
        "audiodlformat": "mp32"
    }

    timeout = aiohttp.ClientTimeout(total=25)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            "https://api.jamendo.com/v3.0/tracks/",
            params=params
        ) as response:
            response.raise_for_status()
            data = await response.json()

    results = data.get("results", [])

    # Only tracks that explicitly allow downloading.
    return [
        track for track in results
        if track.get("audiodownload_allowed") is True
        and track.get("audiodownload")
    ]


async def download_music(url, destination):
    timeout = aiohttp.ClientTimeout(total=120)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, allow_redirects=True) as response:
            response.raise_for_status()

            total = 0

            with open(destination, "wb") as file:
                async for chunk in response.content.iter_chunked(64 * 1024):
                    total += len(chunk)

                    if total > MAX_FILE_SIZE:
                        raise ValueError("Music file too large")

                    file.write(chunk)


@router.callback_query(F.data.startswith("song:"))
async def send_music(callback: CallbackQuery):
    user_id = callback.from_user.id
    track_id = callback.data.split(":", 1)[1]
    track = music_cache.get(track_id)

    if not track:
        await callback.answer("Natija eskirgan. Qayta qidiring.", show_alert=True)
        return

    if not track.get("audiodownload_allowed"):
        await callback.answer(await tr(user_id, "music_denied"), show_alert=True)
        return

    url = track.get("audiodownload")

    if not url:
        await callback.answer(await tr(user_id, "music_denied"), show_alert=True)
        return

    output = DOWNLOAD_DIR / f"{uuid.uuid4().hex}.mp3"
    status = await callback.message.answer("🎵 To'liq MP3 yuklanmoqda...")

    try:
        await download_music(url, output)

        await bot.send_audio(
            chat_id=callback.message.chat.id,
            audio=FSInputFile(output),
            title=track.get("name", "Unknown"),
            performer=track.get("artist_name", "Unknown"),
            duration=int(track.get("duration") or 0),
            caption=(
                "🎵 <b>To'liq audio</b>\n"
                f"🎤 {track.get('artist_name', 'Unknown')}\n"
                f"📄 Litsenziya: {track.get('license_ccurl', 'Jamendo')}"
            )
        )

        await save_history(
            user_id,
            track.get("name", "Music"),
            "music"
        )

        await status.delete()
        await callback.answer("MP3 yuborildi!")

    except Exception:
        logger.exception("Music download failed")
        await status.edit_text(await tr(user_id, "error"))
        await callback.answer("Yuklab bo'lmadi")

    finally:
        output.unlink(missing_ok=True)


async def show_music_results(message, query):
    results = await search_music(query)

    if not results:
        await message.answer(await tr(message.from_user.id, "not_found"))
        return

    for track in results[:8]:
        track_id = str(track["id"])
        music_cache[track_id] = track

        title = track.get("name", "Unknown")
        artist = track.get("artist_name", "Unknown")
        duration = int(track.get("duration") or 0)

        minutes, seconds = divmod(duration, 60)

        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="⬇️ To'liq MP3",
                callback_data=f"song:{track_id}"
            )
        ]])

        await message.answer(
            f"🎵 <b>{title}</b>\n"
            f"🎤 {artist}\n"
            f"⏱ {minutes}:{seconds:02d}",
            reply_markup=keyboard
        )


# ==================================================
# COMMANDS
# ==================================================

@router.message(Command("start"))
async def start(message: Message):
    await get_lang(message.from_user.id)
    await message.answer(
        await tr(message.from_user.id, "welcome"),
        reply_markup=main_keyboard()
    )


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Yordam")
async def help_command(message: Message):
    await message.answer(await tr(message.from_user.id, "help"))


@router.message(Command("music"))
@router.message(F.text == "🎵 Musiqa qidirish")
async def music_command(message: Message):
    await message.answer(await tr(message.from_user.id, "music"))


@router.message(Command("video"))
@router.message(F.text == "🎬 Video yuklash")
async def video_command(message: Message):
    await message.answer(await tr(message.from_user.id, "video"))


@router.message(Command("lang"))
@router.message(F.text == "🌐 Til")
async def language_command(message: Message):
    await message.answer(
        await tr(message.from_user.id, "language"),
        reply_markup=language_keyboard()
    )


@router.callback_query(F.data.startswith("lang:"))
async def change_language(callback: CallbackQuery):
    lang = callback.data.split(":")[1]

    if lang not in TEXT:
        await callback.answer("Invalid language")
        return

    await set_lang(callback.from_user.id, lang)
    await callback.message.edit_text(TEXT[lang]["welcome"])
    await callback.answer("Til o'zgartirildi")


@router.message(Command("history"))
async def history_command(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT title,kind,created_at FROM history "
            "WHERE user_id=? ORDER BY id DESC LIMIT 15",
            (message.from_user.id,)
        )
        rows = await cur.fetchall()

    if not rows:
        await message.answer(await tr(message.from_user.id, "history_empty"))
        return

    result = "🕘 <b>Oxirgi amallar</b>\n\n"

    for title, kind, date in rows:
        result += f"• {title} — {kind}\n"

    await message.answer(result)


@router.message(Command("stop"))
@router.message(F.text == "⏹ To'xtatish")
async def stop_command(message: Message):
    task = active_tasks.get(message.from_user.id)

    if task and not task.done():
        task.cancel()
        await message.answer(await tr(message.from_user.id, "stopped"))
    else:
        await message.answer(await tr(message.from_user.id, "no_task"))


# ==================================================
# TEXT HANDLER
# ==================================================

@router.message(F.text)
async def text_handler(message: Message):
    text = message.text.strip()
    user_id = message.from_user.id

    if text.startswith("/"):
        return

    if text in {
        "🎵 Musiqa qidirish",
        "🎬 Video yuklash",
        "ℹ️ Yordam",
        "🌐 Til",
        "⏹ To'xtatish"
    }:
        return

    if re.match(r"^https?://", text, re.I):
        if not valid_video_url(text):
            await message.answer(await tr(user_id, "bad_url"))
            return

        if user_id in active_tasks and not active_tasks[user_id].done():
            await message.answer("Avvalgi jarayonni /stop bilan to'xtating.")
            return

        await message.answer(await tr(user_id, "rights"))
        status = await message.answer(await tr(user_id, "loading"))

        task = asyncio.create_task(
            process_video_link(message, text, status)
        )
        active_tasks[user_id] = task

    else:
        status = await message.answer(await tr(user_id, "music_wait"))

        try:
            await show_music_results(message, text)
            await status.delete()

        except Exception:
            logger.exception("Music search failed")
            await status.edit_text(await tr(user_id, "error"))


# ==================================================
# RENDER HEALTH CHECK
# ==================================================

async def health(request):
    return web.json_response({
        "status": "online",
        "bot": "Axmadov_music_bot"
    })


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing")

    await init_db()

    commands = [
        BotCommand(command="start", description="Botni boshlash"),
        BotCommand(command="music", description="Musiqa qidirish"),
        BotCommand(command="video", description="Video yuklash"),
        BotCommand(command="history", description="Tarix"),
        BotCommand(command="lang", description="Tilni almashtirish"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="stop", description="To'xtatish")
    ]

    await bot.set_my_commands(commands)

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    logger.info("Axmadov_music_bot started")

    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
