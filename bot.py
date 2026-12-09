import asyncio
import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
import aiosqlite
import yt_dlp
from aiohttp import web

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.filters import Command
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# =====================================================
# AXMADOV MUSIC BOT
# =====================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
JAMENDO_CLIENT_ID = os.getenv("JAMENDO_CLIENT_ID", "").strip()

PORT = int(os.getenv("PORT", "10000"))

DATABASE_PATH = Path(
    os.getenv("DATABASE_PATH", "data/bot.sqlite3")
)

DOWNLOAD_DIR = Path(
    os.getenv("DOWNLOAD_DIR", "downloads")
)

MAX_FILE_BYTES = 48 * 1024 * 1024
MAX_VIDEO_SECONDS = 60
MAX_SEARCH_RESULTS = 8

DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

log = logging.getLogger("axmadov_music")

router = Router()
dp = Dispatcher()
dp.include_router(router)

user_modes = {}
active_tasks = {}

media_cache = {}
music_cache = {}

ALLOWED_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "fb.watch",
    "twitter.com",
    "x.com",
    "vimeo.com",
    "reddit.com",
    "redd.it",
    "twitch.tv",
}


# =====================================================
# TILLAR
# =====================================================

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
        "music_prompt": "🎵 Qo'shiq nomi yoki ijrochi ismini yuboring:",
        "video_prompt": "🎬 Video havolasini yuboring yoki videoni botga tashlang.",
        "searching": "🔎 Musiqa qidirilmoqda...",
        "downloading": "⏳ Video tayyorlanmoqda...",
        "not_found": "❌ Yuklab olishga ruxsatli trek topilmadi.",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "language": "🌐 Tilni tanlang:",
        "stopped": "🛑 Jarayon bekor qilindi.",
        "no_task": "Faol yuklash jarayoni yo'q.",
        "rights": "Faqat o'zingizga tegishli yoki yuklashga ruxsatli videolardan foydalaning.",
        "bad_url": "❌ Havola qo'llab-quvvatlanmaydi yoki ochiq emas.",
        "too_big": "❌ Fayl hajmi bot limitidan katta.",
        "history_empty": "🕘 Tarix hozircha bo'sh.",
        "music_denied": "Bu trekni to'liq MP3 qilib yuklashga ruxsat yo'q.",
        "round_work": "⭕ Dumaloq video tayyorlanmoqda...",
        "rect_work": "🎬 Oddiy video tayyorlanmoqda...",
        "mp3_work": "🎵 Videodan MP3 ajratilmoqda...",
    },

    "ru": {
        "welcome": "👋 Добро пожаловать в <b>Axmadov_music_bot</b>!",
        "help": "/start — Старт\n/music — Музыка\n/video — Видео\n/history — История\n/lang — Язык\n/stop — Стоп",
        "music_prompt": "🎵 Введите название песни или исполнителя:",
        "video_prompt": "🎬 Отправьте ссылку или видеофайл.",
        "searching": "🔎 Ищем музыку...",
        "downloading": "⏳ Подготавливаем видео...",
        "not_found": "❌ Не найдено треков с разрешённой загрузкой.",
        "error": "❌ Произошла ошибка.",
        "language": "🌐 Выберите язык:",
        "stopped": "🛑 Процесс остановлен.",
        "no_task": "Нет активной загрузки.",
        "rights": "Используйте только медиа, которые разрешено скачивать.",
        "bad_url": "❌ Ссылка не поддерживается.",
        "too_big": "❌ Файл слишком большой.",
        "history_empty": "🕘 История пуста.",
        "music_denied": "Загрузка этого трека не разрешена.",
        "round_work": "⭕ Создаём круглое видео...",
        "rect_work": "🎬 Создаём обычное видео...",
        "mp3_work": "🎵 Извлекаем MP3...",
    },

    "en": {
        "welcome": "👋 Welcome to <b>Axmadov_music_bot</b>!",
        "help": "/start — Start\n/music — Music\n/video — Video\n/history — History\n/lang — Language\n/stop — Stop",
        "music_prompt": "🎵 Send a song title or artist name:",
        "video_prompt": "🎬 Send a video link or video file.",
        "searching": "🔎 Searching for music...",
        "downloading": "⏳ Preparing video...",
        "not_found": "❌ No downloadable tracks found.",
        "error": "❌ An error occurred.",
        "language": "🌐 Choose a language:",
        "stopped": "🛑 Process stopped.",
        "no_task": "No active download.",
        "rights": "Only use media you are authorized to download.",
        "bad_url": "❌ Unsupported link.",
        "too_big": "❌ File is too large.",
        "history_empty": "🕘 History is empty.",
        "music_denied": "This track is not available for full MP3 download.",
        "round_work": "⭕ Creating round video...",
        "rect_work": "🎬 Creating regular video...",
        "mp3_work": "🎵 Extracting MP3...",
    },
}


# =====================================================
# TUGMALAR
# =====================================================

def main_keyboard(lang="uz"):

    labels = {
        "uz": (
            "🎵 Musiqa qidirish",
            "🎬 Video yuklash",
            "ℹ️ Yordam",
            "🌐 Til",
            "⏹ To'xtatish",
        ),

        "ru": (
            "🎵 Поиск музыки",
            "🎬 Видео",
            "ℹ️ Помощь",
            "🌐 Язык",
            "⏹ Стоп",
        ),

        "en": (
            "🎵 Search music",
            "🎬 Video",
            "ℹ️ Help",
            "🌐 Language",
            "⏹ Stop",
        ),
    }

    a, b, c, d, e = labels.get(lang, labels["uz"])

    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=a),
                KeyboardButton(text=b),
            ],
            [
                KeyboardButton(text=c),
                KeyboardButton(text=d),
            ],
            [
                KeyboardButton(text=e),
            ],
        ],
        resize_keyboard=True,
    )


def language_keyboard():

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🇺🇿 O'zbekcha",
                    callback_data="lang:uz",
                ),
                InlineKeyboardButton(
                    text="🇷🇺 Русский",
                    callback_data="lang:ru",
                ),
                InlineKeyboardButton(
                    text="🇬🇧 English",
                    callback_data="lang:en",
                ),
            ]
        ]
    )


def media_keyboard(key):

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⭕ ROUND",
                    callback_data=f"round:{key}",
                ),
                InlineKeyboardButton(
                    text="🎵 MUSIC",
                    callback_data=f"extract:{key}",
                ),
            ]
        ]
    )


# =====================================================
# DATABASE
# =====================================================

async def lang_of(user_id):

    async with aiosqlite.connect(DATABASE_PATH) as db:

        await db.execute(
            "INSERT OR IGNORE INTO users(user_id, lang) VALUES(?, 'uz')",
            (user_id,),
        )

        cur = await db.execute(
            "SELECT lang FROM users WHERE user_id=?",
            (user_id,),
        )

        row = await cur.fetchone()

        await db.commit()

    return row[0] if row else "uz"


async def tr(user_id, key):

    lang = await lang_of(user_id)

    return TEXT.get(
        lang,
        TEXT["uz"],
    ).get(key, key)


async def set_lang(user_id, lang):

    async with aiosqlite.connect(DATABASE_PATH) as db:

        await db.execute(
            """
            INSERT INTO users(user_id, lang)
            VALUES(?, ?)
            ON CONFLICT(user_id)
            DO UPDATE SET lang=excluded.lang
            """,
            (user_id, lang),
        )

        await db.commit()


async def init_db():

    async with aiosqlite.connect(DATABASE_PATH) as db:

        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                lang TEXT NOT NULL DEFAULT 'uz'
            );

            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                kind TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        await db.commit()


async def save_history(user_id, title, kind):

    async with aiosqlite.connect(DATABASE_PATH) as db:

        await db.execute(
            """
            INSERT INTO history(user_id, title, kind)
            VALUES(?, ?, ?)
            """,
            (user_id, title[:180], kind),
        )

        await db.commit()


# =====================================================
# FFMPEG
# =====================================================

def ensure_ffmpeg():

    if not shutil.which("ffmpeg"):

        raise RuntimeError(
            "FFmpeg topilmadi. Render uchun apt.txt ichiga ffmpeg yozing."
        )


async def run_ffmpeg(*args):

    ensure_ffmpeg()

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *map(str, args),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await proc.communicate()

    if proc.returncode != 0:

        raise RuntimeError(
            stderr.decode("utf-8", "ignore")[-1800:]
        )


async def make_round(source, destination):

    await run_ffmpeg(
        "-i", str(source),
        "-t", str(MAX_VIDEO_SECONDS),

        "-vf",
        "scale=640:640:force_original_aspect_ratio=increase,"
        "crop=640:640,setsar=1,fps=30",

        "-map", "0:v:0",
        "-map", "0:a?",

        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "25",

        "-pix_fmt", "yuv420p",

        "-c:a", "aac",
        "-b:a", "96k",

        "-movflags", "+faststart",

        str(destination),
    )


async def make_rectangle(source, destination):

    graph = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=960:540:force_original_aspect_ratio=increase,"
        "crop=960:540,boxblur=22:10[blur];"
        "[fg]scale=960:540:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,"
        "setsar=1,format=yuv420p[v]"
    )

    await run_ffmpeg(
        "-i", str(source),

        "-filter_complex", graph,

        "-map", "[v]",
        "-map", "0:a?",

        "-t", str(MAX_VIDEO_SECONDS),

        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "25",

        "-c:a", "aac",
        "-b:a", "96k",

        "-movflags", "+faststart",

        str(destination),
    )


async def extract_mp3(source, destination):

    await run_ffmpeg(
        "-i", str(source),
        "-vn",
        "-codec:a", "libmp3lame",
        "-q:a", "3",
        str(destination),
    )


# =====================================================
# VIDEO LINK
# =====================================================

def valid_video_url(url):

    try:

        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        host = parsed.hostname.lower().rstrip(".")

        return any(
            host == domain or host.endswith("." + domain)
            for domain in ALLOWED_DOMAINS
        )

    except Exception:

        return False


async def download_video(url):

    prefix = uuid.uuid4().hex

    template = str(
        DOWNLOAD_DIR / f"{prefix}.%(ext)s"
    )

    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "max_filesize": MAX_FILE_BYTES,
        "socket_timeout": 25,
        "retries": 2,
        "merge_output_format": "mp4",
    }

    def worker():

        with yt_dlp.YoutubeDL(options) as ydl:

            info = ydl.extract_info(
                url,
                download=True,
            )

            title = info.get("title") or "Video"

        candidates = [
            p for p in DOWNLOAD_DIR.glob(prefix + ".*")
            if p.is_file()
            and not p.name.endswith((".part", ".ytdl"))
        ]

        if not candidates:
            raise FileNotFoundError("Video fayli topilmadi")

        path = max(
            candidates,
            key=lambda p: p.stat().st_size,
        )

        if path.stat().st_size > MAX_FILE_BYTES:

            path.unlink(missing_ok=True)

            raise ValueError("Video juda katta")

        return path, title

    return await asyncio.to_thread(worker)


def cache_media(user_id, path):

    key = uuid.uuid4().hex[:12]

    media_cache[key] = {
        "user_id": user_id,
        "path": path,
        "used": set(),
    }

    return key


def get_cached_media(user_id, key):

    item = media_cache.get(key)

    if not item:
        return None

    if item["user_id"] != user_id:
        return None

    if not item["path"].exists():

        media_cache.pop(key, None)

        return None

    return item


def finish_media_action(key, action):

    item = media_cache.get(key)

    if not item:
        return

    item["used"].add(action)

    if item["used"] >= {"round", "extract"}:

        item["path"].unlink(missing_ok=True)

        media_cache.pop(key, None)


async def send_video_with_actions(message, path, title):

    key = cache_media(
        message.from_user.id,
        path,
    )

    await message.answer_video(
        video=FSInputFile(path),
        caption=f"📥 <b>Video tayyor!</b>\n{title[:160]}",
        supports_streaming=True,
        reply_markup=media_keyboard(key),
    )

    await save_history(
        message.from_user.id,
        title,
        "video",
    )


async def process_link(message, url, status):

    user_id = message.from_user.id

    downloaded_path = None

    try:

        downloaded_path, title = await download_video(url)

        await send_video_with_actions(
            message,
            downloaded_path,
            title,
        )

        downloaded_path = None

        await status.delete()

    except asyncio.CancelledError:

        await status.edit_text(
            await tr(user_id, "stopped")
        )

        raise

    except Exception:

        log.exception("Video yuklash xatosi")

        await status.edit_text(
            await tr(user_id, "error")
        )

    finally:

        if downloaded_path:
            downloaded_path.unlink(missing_ok=True)

        active_tasks.pop(user_id, None)


# =====================================================
# 2-QISM KEYINGI XABARDA DAVOM ETADI
# =====================================================
