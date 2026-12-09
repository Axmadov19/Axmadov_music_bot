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
# MUSIQA QIDIRISH — JAMENDO API
# =====================================================

async def search_jamendo(query):

    if not JAMENDO_CLIENT_ID:
        raise RuntimeError("JAMENDO_CLIENT_ID sozlanmagan")

    params = {
        "client_id": JAMENDO_CLIENT_ID,
        "format": "json",
        "limit": MAX_SEARCH_RESULTS,
        "namesearch": query,
        "audioformat": "mp32",
        "audiodlformat": "mp32",
        "include": "musicinfo",
        "order": "popularity_total",
    }

    timeout = aiohttp.ClientTimeout(total=25)

    async with aiohttp.ClientSession(timeout=timeout) as session:

        async with session.get(
            "https://api.jamendo.com/v3.0/tracks/",
            params=params,
        ) as response:

            if response.status != 200:
                raise RuntimeError(
                    f"Jamendo API xatosi: {response.status}"
                )

            data = await response.json()

    if data.get("headers", {}).get("status") != "success":
        raise RuntimeError("Musiqa qidiruv xatosi")

    results = data.get("results", [])

    # Faqat to'liq yuklab olishga ruxsat berilgan treklar
    tracks = []

    for item in results:

        download_url = item.get("audiodownload")

        if not download_url:
            continue

        if item.get("audiodownload_allowed") is False:
            continue

        tracks.append({
            "id": str(item.get("id", "")),
            "name": item.get("name") or "Noma'lum qo'shiq",
            "artist": item.get("artist_name") or "Noma'lum ijrochi",
            "download": download_url,
            "duration": item.get("duration", 0),
            "license": item.get("license_ccurl", ""),
        })

    return tracks


async def download_audio_url(url):

    filename = DOWNLOAD_DIR / f"{uuid.uuid4().hex}.mp3"

    timeout = aiohttp.ClientTimeout(
        total=120,
        connect=20,
    )

    try:

        async with aiohttp.ClientSession(timeout=timeout) as session:

            async with session.get(url) as response:

                if response.status != 200:
                    raise RuntimeError("Audio manbasi javob bermadi")

                content_length = response.headers.get("Content-Length")

                if content_length and int(content_length) > MAX_FILE_BYTES:
                    raise ValueError("Audio fayli juda katta")

                total = 0

                with open(filename, "wb") as file:

                    async for chunk in response.content.iter_chunked(64 * 1024):

                        total += len(chunk)

                        if total > MAX_FILE_BYTES:
                            raise ValueError("Audio fayli juda katta")

                        file.write(chunk)

        return filename

    except Exception:

        filename.unlink(missing_ok=True)

        raise


async def search_and_send_music(message, query):

    user_id = message.from_user.id

    status = await message.answer(
        await tr(user_id, "searching")
    )

    audio_path = None

    try:

        tracks = await search_jamendo(query)

        if not tracks:

            await status.edit_text(
                await tr(user_id, "not_found")
            )

            return

        # Eng mos birinchi trekni yuboramiz
        track = tracks[0]

        audio_path = await download_audio_url(
            track["download"]
        )

        await status.edit_text("🎵 MP3 tayyorlanmoqda...")

        await message.answer_audio(
            audio=FSInputFile(audio_path),
            title=track["name"][:64],
            performer=track["artist"][:64],
            caption=(
                f"🎵 <b>{track['name']}</b>\n"
                f"👤 {track['artist']}\n"
                f"📀 To'liq MP3"
            ),
        )

        await save_history(
            user_id,
            track["name"],
            "music",
        )

        await status.delete()

    except Exception:

        log.exception("Musiqa qidirish xatosi")

        await status.edit_text(
            await tr(user_id, "error")
        )

    finally:

        if audio_path:
            audio_path.unlink(missing_ok=True)


# =====================================================
# START VA ASOSIY BUYRUQLAR
# =====================================================

@router.message(Command("start"))
async def start_handler(message: Message):

    user_id = message.from_user.id

    await message.answer(
        await tr(user_id, "welcome"),
        reply_markup=main_keyboard(await lang_of(user_id)),
    )


@router.message(Command("help"))
async def help_handler(message: Message):

    user_id = message.from_user.id

    await message.answer(
        await tr(user_id, "help"),
        reply_markup=main_keyboard(await lang_of(user_id)),
    )


@router.message(Command("music"))
async def music_command(message: Message):

    user_id = message.from_user.id

    user_modes[user_id] = "music"

    await message.answer(
        await tr(user_id, "music_prompt")
    )


@router.message(Command("video"))
async def video_command(message: Message):

    user_id = message.from_user.id

    user_modes[user_id] = "video"

    await message.answer(
        await tr(user_id, "video_prompt")
    )


@router.message(Command("lang"))
async def language_command(message: Message):

    await message.answer(
        await tr(message.from_user.id, "language"),
        reply_markup=language_keyboard(),
    )


@router.callback_query(F.data.startswith("lang:"))
async def language_callback(callback: CallbackQuery):

    lang = callback.data.split(":", 1)[1]

    if lang not in ("uz", "ru", "en"):
        await callback.answer("Noto'g'ri til")
        return

    await set_lang(callback.from_user.id, lang)

    await callback.message.edit_text(
        TEXT[lang]["welcome"]
    )

    await callback.message.answer(
        "✅ Til o'zgartirildi.",
        reply_markup=main_keyboard(lang),
    )

    await callback.answer()


# =====================================================
# TARIX
# =====================================================

@router.message(Command("history"))
async def history_handler(message: Message):

    user_id = message.from_user.id

    async with aiosqlite.connect(DATABASE_PATH) as db:

        cursor = await db.execute(
            """
            SELECT title, kind, created_at
            FROM history
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 10
            """,
            (user_id,),
        )

        rows = await cursor.fetchall()

    if not rows:

        await message.answer(
            await tr(user_id, "history_empty")
        )

        return

    lines = ["🕘 <b>Oxirgi 10 ta amal:</b>\n"]

    for index, row in enumerate(rows, start=1):

        title, kind, created_at = row

        emoji = "🎵" if kind == "music" else "🎬"

        lines.append(
            f"{index}. {emoji} {title[:100]}"
        )

    await message.answer("\n".join(lines))


# =====================================================
# VIDEO HAVOLASINI QABUL QILISH
# =====================================================

@router.message(F.text)
async def text_handler(message: Message):

    user_id = message.from_user.id

    text = (message.text or "").strip()

    if text.startswith("/"):
        return

    lang = await lang_of(user_id)

    if text in (
        "🎵 Musiqa qidirish",
        "🎵 Поиск музыки",
        "🎵 Search music",
    ):

        user_modes[user_id] = "music"

        await message.answer(
            await tr(user_id, "music_prompt")
        )

        return

    if text in (
        "🎬 Video yuklash",
        "🎬 Видео",
        "🎬 Video",
    ):

        user_modes[user_id] = "video"

        await message.answer(
            await tr(user_id, "video_prompt")
        )

        return

    if text in (
        "ℹ️ Yordam",
        "ℹ️ Помощь",
        "ℹ️ Help",
    ):

        await message.answer(
            await tr(user_id, "help")
        )

        return

    if text in (
        "🌐 Til",
        "🌐 Язык",
        "🌐 Language",
    ):

        await message.answer(
            await tr(user_id, "language"),
            reply_markup=language_keyboard(),
        )

        return

    if text in (
        "⏹ To'xtatish",
        "⏹ Стоп",
        "⏹ Stop",
    ):

        await stop_user_task(message)

        return

    mode = user_modes.get(user_id)

    if mode == "music":

        await search_and_send_music(
            message,
            text,
        )

        return

    if mode == "video":

        if not valid_video_url(text):

            await message.answer(
                await tr(user_id, "bad_url")
            )

            return

        status = await message.answer(
            await tr(user_id, "downloading")
        )

        task = asyncio.create_task(
            process_link(
                message,
                text,
                status,
            )
        )

        active_tasks[user_id] = task

        return

    # Havola yuborilgan, lekin foydalanuvchi video rejimini tanlamagan
    if re.match(r"^https?://", text, re.I):

        await message.answer(
            await tr(user_id, "video_prompt")
        )

        return

    await message.answer(
        "Menyudan kerakli xizmatni tanlang.",
        reply_markup=main_keyboard(lang),
    )


# =====================================================
# TELEGRAM VIDEO FAYLINI YUKLAB OLISH
# =====================================================

async def download_telegram_file(file_id):

    if bot is None:
        raise RuntimeError("Bot hali ishga tushmagan")

    filename = DOWNLOAD_DIR / f"{uuid.uuid4().hex}.mp4"

    await bot.download(
        file=file_id,
        destination=filename,
    )

    if not filename.exists():
        raise FileNotFoundError("Telegram fayli topilmadi")

    if filename.stat().st_size > MAX_FILE_BYTES:

        filename.unlink(missing_ok=True)

        raise ValueError("Fayl hajmi juda katta")

    return filename


# =====================================================
# FOYDALANUVCHI YUBORGAN ODDIY VIDEO
# =====================================================

@router.message(F.video)
async def incoming_video_handler(message: Message):

    user_id = message.from_user.id

    status = await message.answer(
        "⏳ Video qabul qilindi..."
    )

    source = None

    try:

        if message.video.file_size and message.video.file_size > MAX_FILE_BYTES:

            await status.edit_text(
                await tr(user_id, "too_big")
            )

            return

        source = await download_telegram_file(
            message.video.file_id
        )

        await send_video_with_actions(
            message,
            source,
            message.video.file_name or "Telegram video",
        )

        source = None

        await status.delete()

    except Exception:

        log.exception("Telegram video qabul qilish xatosi")

        await status.edit_text(
            await tr(user_id, "error")
        )

    finally:

        if source:
            source.unlink(missing_ok=True)


# =====================================================
# FOYDALANUVCHI YUBORGAN DUMALOQ VIDEO
# UNI TO'RTBURCHAK QILISH
# =====================================================

@router.message(F.video_note)
async def incoming_video_note_handler(message: Message):

    user_id = message.from_user.id

    status = await message.answer(
        await tr(user_id, "rect_work")
    )

    source = None
    destination = None

    try:

        source = await download_telegram_file(
            message.video_note.file_id
        )

        destination = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_rectangle.mp4"

        await make_rectangle(
            source,
            destination,
        )

        await message.answer_video(
            video=FSInputFile(destination),
            caption="🎬 <b>To'rtburchak video tayyor!</b>",
            supports_streaming=True,
        )

        await save_history(
            user_id,
            "Dumaloq videodan oddiy video",
            "video",
        )

        await status.delete()

    except Exception:

        log.exception("Video note aylantirish xatosi")

        await status.edit_text(
            await tr(user_id, "error")
        )

    finally:

        if source:
            source.unlink(missing_ok=True)

        if destination:
            destination.unlink(missing_ok=True)


# =====================================================
# ROUND TUGMASI
# =====================================================

@router.callback_query(F.data.startswith("round:"))
async def round_callback(callback: CallbackQuery):

    user_id = callback.from_user.id

    key = callback.data.split(":", 1)[1]

    item = get_cached_media(user_id, key)

    if not item:

        await callback.answer(
            "Video topilmadi. Qaytadan yuboring.",
            show_alert=True,
        )

        return

    if "round" in item["used"]:

        await callback.answer(
            "ROUND allaqachon tayyorlangan.",
            show_alert=True,
        )

        return

    await callback.answer(
        "Dumaloq video tayyorlanmoqda..."
    )

    source = item["path"]

    destination = DOWNLOAD_DIR / f"{uuid.uuid4().hex}_round.mp4"

    try:

        await make_round(
            source,
            destination,
        )

        await callback.message.answer_video_note(
            video=FSInputFile(destination),
        )

        finish_media_action(
            key,
            "round",
        )

    except Exception:

        log.exception("ROUND xatosi")

        await callback.message.answer(
            await tr(user_id, "error")
        )

    finally:

        destination.unlink(missing_ok=True)


# =====================================================
# MUSIC TUGMASI — VIDEODAN MP3 AJRATISH
# =====================================================

@router.callback_query(F.data.startswith("extract:"))
async def extract_callback(callback: CallbackQuery):

    user_id = callback.from_user.id

    key = callback.data.split(":", 1)[1]

    item = get_cached_media(user_id, key)

    if not item:

        await callback.answer(
            "Video topilmadi. Qaytadan yuboring.",
            show_alert=True,
        )

        return

    if "extract" in item["used"]:

        await callback.answer(
            "MP3 allaqachon tayyorlangan.",
            show_alert=True,
        )

        return

    await callback.answer(
        "MP3 tayyorlanmoqda..."
    )

    source = item["path"]

    destination = DOWNLOAD_DIR / f"{uuid.uuid4().hex}.mp3"

    try:

        await extract_mp3(
            source,
            destination,
        )

        await callback.message.answer_audio(
            audio=FSInputFile(destination),
            title="Videodan ajratilgan musiqa",
            caption="🎵 <b>MP3 tayyor!</b>",
        )

        finish_media_action(
            key,
            "extract",
        )

    except Exception:

        log.exception("MP3 ajratish xatosi")

        await callback.message.answer(
            await tr(user_id, "error")
        )

    finally:

        destination.unlink(missing_ok=True)


# =====================================================
# STOP
# =====================================================

async def stop_user_task(message: Message):

    user_id = message.from_user.id

    task = active_tasks.get(user_id)

    if task and not task.done():

        task.cancel()

        await message.answer(
            await tr(user_id, "stopped")
        )

    else:

        await message.answer(
            await tr(user_id, "no_task")
        )


@router.message(Command("stop"))
async def stop_command(message: Message):

    await stop_user_task(message)


# =====================================================
# BOT VA RENDER SERVER
# =====================================================

bot = None


async def health_handler(request):

    return web.json_response({
        "status": "ok",
        "bot": "Axmadov_music_bot",
    })


async def start_web_server():

    app = web.Application()

    app.router.add_get(
        "/",
        health_handler,
    )

    app.router.add_get(
        "/health",
        health_handler,
    )

    runner = web.AppRunner(app)

    await runner.setup()

    site = web.TCPSite(
        runner,
        "0.0.0.0",
        PORT,
    )

    await site.start()

    log.info(
        "Health server ishga tushdi: %s",
        PORT,
    )

    return runner


async def main():

    global bot

    if not BOT_TOKEN:

        raise RuntimeError(
            "BOT_TOKEN topilmadi. Render Environment Variables ga qo'shing."
        )

    await init_db()

    runner = await start_web_server()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
        ),
    )

    try:

        # Token to'g'riligini tekshirish
        me = await bot.get_me()

        log.info(
            "Telegram token accepted. Bot username: @%s",
            me.username,
        )

        await bot.set_my_commands([
            BotCommand(
                command="start",
                description="Botni boshlash",
            ),
            BotCommand(
                command="music",
                description="Musiqa qidirish",
            ),
            BotCommand(
                command="video",
                description="Video yuklash",
            ),
            BotCommand(
                command="history",
                description="Tarix",
            ),
            BotCommand(
                command="lang",
                description="Tilni almashtirish",
            ),
            BotCommand(
                command="help",
                description="Yordam",
            ),
            BotCommand(
                command="stop",
                description="Jarayonni to'xtatish",
            ),
        ])

        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )

    finally:

        await bot.session.close()

        await runner.cleanup()


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except TelegramUnauthorizedError:

        log.critical(
            "Telegram token noto'g'ri yoki bekor qilingan. BOT_TOKEN ni tekshiring."
        )

    except KeyboardInterrupt:

        log.info("Bot to'xtatildi.")

    except Exception:

        log.exception("Bot ishga tushishida jiddiy xatolik")
