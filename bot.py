#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Videosaved Telegram bot — aiogram 3 + yt-dlp.
"""
from __future__ import annotations

import asyncio
import html
import logging
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp
from yt_dlp.utils import DownloadError

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ChatAction, ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
    TelegramUnauthorizedError,
)
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    ErrorEvent,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

BASE_DIR = Path(__file__).resolve().parent
BOT_TOKEN = os.getenv("BOT_TOKEN", "BU_YERGA_BOT_TOKENINI_YOZING").strip()
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "bot.db")))
TMP_ROOT = Path(
    os.getenv("TMP_DIR", str(Path(tempfile.gettempdir()) / "videosaved_bot"))
)
PROXY = os.getenv("PROXY_URL") or None

MAX_UPLOAD_MB = 50
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_INPUT_MB = 20
MAX_INPUT_BYTES = MAX_INPUT_MB * 1024 * 1024
MAX_VIDEO_HEIGHT = 720
MAX_VIDEO_SECONDS = 3600
MAX_AUDIO_SECONDS = 1800
MAX_PARALLEL_JOBS = 3
DOWNLOAD_TIMEOUT = 900
UPLOAD_TIMEOUT = 900
PROGRESS_INTERVAL = 2.5
SEARCH_TOTAL = 30
PAGE_SIZE = 10
SEARCH_TTL = 3600
SEARCH_CACHE_MAX = 500
HISTORY_SHOW = 10
HISTORY_KEEP = 50

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
log = logging.getLogger("videosaved")


def find_ffmpeg() -> Optional[str]:
    custom = os.getenv("FFMPEG_PATH")
    if custom:
        p = Path(custom)
        if p.is_dir():
            p = p / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if p.is_file():
            return str(p)
    return shutil.which("ffmpeg")


FFMPEG = find_ffmpeg()

LANGS = {
    "uz": "🇺🇿 O'zbekcha",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}

DEFAULT_LANG = "uz"

TEXTS = {
    "uz": {
        "btn_music": "🎵 Musiqa qidirish",
        "btn_video": "🎬 Video yuklash",
        "btn_history": "📜 Tarix",
        "btn_lang": "🌐 Til",
        "btn_help": "❓ Yordam",
        "btn_stop": "⏹️ To'xtatish",
        "btn_clear": "🗑 Tarixni tozalash",
        "placeholder": "Qo'shiq nomi yoki havola...",
        "cmd_start": "Botni boshlash",
        "cmd_music": "Musiqa qidirish",
        "cmd_video": "Video yuklash",
        "cmd_history": "Tarix",
        "cmd_lang": "Tilni almashtirish",
        "cmd_help": "Yordam",
        "cmd_stop": "Jarayonni to'xtatish",
        "welcome": "👋 Assalomu alaykum, <b>{name}</b>!\n\nMen musiqa qidirish va video yuklash botiman.\n\n🎵 Musiqa — qo'shiq yoki ijrochi nomini yozing.\n🎬 Video — havola yuboring.\n🎞 Videoni botga yuborsangiz, undan MP3 ajrataman.\n\n/help — yordam.",
        "help": "ℹ️ <b>Yordam</b>\n\n🎵 /music — musiqa qidirish.\n🎬 /video — video havolasini yuklash yoki videoni yuborib MP3 ajratish.\n📜 /history — oxirgi yuklashlar va qayta yuklash.\n🌐 /lang — tilni almashtirish.\n⏹️ /stop — jarayonni to'xtatish.\n\nHavolani to'g'ridan-to'g'ri yuborishingiz ham mumkin.\nTelegram fayl limiti: {limit} MB; kiruvchi fayl: {input_limit} MB.",
        "ask_music": "🎵 Qo'shiq yoki ijrochi nomini yozing.",
        "ask_video": "🎬 Video havolasini yuboring yoki videoni botga tashlang.",
        "send_link": "🔗 Iltimos, https:// bilan boshlanadigan to'g'ri havola yuboring.",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "no_active": "Faol jarayon yo'q.",
        "stopped": "⏹️ Jarayon to'xtatildi.",
        "busy": "⏳ Sizda faol jarayon bor. Tugashini kuting yoki /stop bosing.",
        "preparing": "⏳ Tayyorlanmoqda...",
        "downloading": "⏬ <b>Yuklanmoqda...</b>\n{bar} {percent}%",
        "processing": "⚙️ Qayta ishlanmoqda...",
        "uploading": "📤 Telegramga yuborilmoqda...",
        "extracting_audio": "🎞 Videodan audio ajratilmoqda...",
        "searching": "🔎 Qidirilmoqda...",
        "no_results": "😕 Hech narsa topilmadi.",
        "results_title": "🔎 <b>{query}</b> bo'yicha natijalar ({page}/{pages}):",
        "search_expired": "⌛ Natijalar eskirgan. Qaytadan qidiring.",
        "too_big": "⚠️ Fayl hajmi ({size}) Telegram limiti ({limit} MB) dan katta.",
        "too_long": "⚠️ Material juda uzun.",
        "live": "⚠️ Jonli efir yuklanmaydi.",
        "unsupported_url": "❌ Bu havola qo'llab-quvvatlanmaydi.",
        "private": "🔒 Video yopiq yoki login talab qiladi.",
        "unavailable": "🚫 Video mavjud emas yoki o'chirilgan.",
        "blocked": "⚠️ Manba so'rovni rad etdi. Keyinroq urinib ko'ring.",
        "no_media": "ℹ️ Yuklab olinadigan media topilmadi.",
        "timeout": "⌛ Vaqt tugadi. Qayta urinib ko'ring.",
        "video_in_big": "⚠️ Kiruvchi video {limit} MB dan oshmasligi kerak.",
        "audio_failed": "❌ Videodan audio ajratib bo'lmadi.",
        "need_ffmpeg": "⚠️ FFmpeg o'rnatilmagan.",
        "history_title": "📜 <b>Oxirgi yuklashlar:</b>",
        "history_hint": "Qayta yuklash uchun raqamni bosing.",
        "history_empty": "📭 Tarix bo'sh.",
        "history_cleared": "🗑 Tarix tozalandi.",
        "item_not_found": "❓ Yozuv topilmadi.",
        "lang_choose": "🌐 Tilni tanlang:",
        "lang_changed": "✅ Til o'zgartirildi: O'zbekcha",
        "unknown_command": "🤔 Noma'lum buyruq. /help",
        "unsupported_content": "🤷 Qo'shiq nomi, havola yoki video yuboring. /help",
    },
    "ru": {
        "btn_music": "🎵 Поиск музыки",
        "btn_video": "🎬 Скачать видео",
        "btn_history": "📜 История",
        "btn_lang": "🌐 Язык",
        "btn_help": "❓ Помощь",
        "btn_stop": "⏹️ Остановить",
        "btn_clear": "🗑 Очистить историю",
        "placeholder": "Название песни или ссылка...",
        "cmd_start": "Запустить бота",
        "cmd_music": "Поиск музыки",
        "cmd_video": "Скачать видео",
        "cmd_history": "История",
        "cmd_lang": "Сменить язык",
        "cmd_help": "Помощь",
        "cmd_stop": "Остановить процесс",
        "welcome": "👋 Здравствуйте, <b>{name}</b>!\n\nЯ ищу музыку и загружаю видео.\n\n🎵 Музыка — название песни или исполнитель.\n🎬 Видео — отправьте ссылку.\n🎞 Отправьте видео боту, чтобы извлечь MP3.\n\n/help — помощь.",
        "help": "ℹ️ <b>Помощь</b>\n\n/music — поиск музыки.\n/video — загрузить видео или извлечь MP3 из отправленного видео.\n/history — история и повторная загрузка.\n/lang — сменить язык.\n/stop — остановить процесс.\n\nМожно отправить ссылку без команды.\nЛимит отправки: {limit} МБ; входящий файл: {input_limit} МБ.",
        "ask_music": "🎵 Напишите название песни или исполнителя.",
        "ask_video": "🎬 Отправьте ссылку или видео.",
        "send_link": "🔗 Отправьте корректную ссылку https://.",
        "error": "❌ Произошла ошибка.",
        "no_active": "Активных процессов нет.",
        "stopped": "⏹️ Процесс остановлен.",
        "busy": "⏳ У вас уже есть активный процесс. Дождитесь завершения или нажмите /stop.",
        "preparing": "⏳ Подготовка...",
        "downloading": "⏬ <b>Загрузка...</b>\n{bar} {percent}%",
        "processing": "⚙️ Обработка...",
        "uploading": "📤 Отправка в Telegram...",
        "extracting_audio": "🎞 Извлекаю аудио...",
        "searching": "🔎 Поиск...",
        "no_results": "😕 Ничего не найдено.",
        "results_title": "🔎 Результаты <b>{query}</b> ({page}/{pages}):",
        "search_expired": "⌛ Результаты устарели.",
        "too_big": "⚠️ Файл ({size}) превышает лимит Telegram ({limit} МБ).",
        "too_long": "⚠️ Материал слишком длинный.",
        "live": "⚠️ Прямые трансляции нельзя скачать.",
        "unsupported_url": "❌ Ссылка не поддерживается.",
        "private": "🔒 Видео закрыто или требует входа.",
        "unavailable": "🚫 Видео недоступно или удалено.",
        "blocked": "⚠️ Источник отклонил запрос. Попробуйте позже.",
        "no_media": "ℹ️ Видео не найдено.",
        "timeout": "⌛ Время вышло.",
        "video_in_big": "⚠️ Видео не должно превышать {limit} МБ.",
        "audio_failed": "❌ Не удалось извлечь аудио.",
        "need_ffmpeg": "⚠️ FFmpeg не установлен.",
        "history_title": "📜 <b>Последние загрузки:</b>",
        "history_hint": "Нажмите номер для повтора.",
        "history_empty": "📭 История пуста.",
        "history_cleared": "🗑 История очищена.",
        "item_not_found": "❓ Запись не найдена.",
        "lang_choose": "🌐 Выберите язык:",
        "lang_changed": "✅ Язык изменён: Русский",
        "unknown_command": "🤔 Неизвестная команда. /help",
        "unsupported_content": "🤷 Отправьте название, ссылку или видео. /help",
    },
    "en": {
        "btn_music": "🎵 Search music",
        "btn_video": "🎬 Download video",
        "btn_history": "📜 History",
        "btn_lang": "🌐 Language",
        "btn_help": "❓ Help",
        "btn_stop": "⏹️ Stop",
        "btn_clear": "🗑 Clear history",
        "placeholder": "Song name or link...",
        "cmd_start": "Start bot",
        "cmd_music": "Search music",
        "cmd_video": "Download video",
        "cmd_history": "History",
        "cmd_lang": "Change language",
        "cmd_help": "Help",
        "cmd_stop": "Stop process",
        "welcome": "👋 Hello, <b>{name}</b>!\n\nI search for music and download videos.\n\n🎵 Music — enter a song or artist.\n🎬 Video — send a link.\n🎞 Send a video to extract MP3.\n\n/help — help.",
        "help": "ℹ️ <b>Help</b>\n\n/music — search music.\n/video — download video or extract MP3 from an uploaded video.\n/history — history and redownload.\n/lang — change language.\n/stop — stop process.\n\nYou can send a link directly.\nTelegram upload limit: {limit} MB; incoming file: {input_limit} MB.",
        "ask_music": "🎵 Enter a song or artist name.",
        "ask_video": "🎬 Send a video link or upload a video.",
        "send_link": "🔗 Send a valid https:// link.",
        "error": "❌ An error occurred.",
        "no_active": "No active process.",
        "stopped": "⏹️ Process stopped.",
        "busy": "⏳ You already have an active process. Wait or press /stop.",
        "preparing": "⏳ Preparing...",
        "downloading": "⏬ <b>Downloading...</b>\n{bar} {percent}%",
        "processing": "⚙️ Processing...",
        "uploading": "📤 Sending to Telegram...",
        "extracting_audio": "🎞 Extracting audio...",
        "searching": "🔎 Searching...",
        "no_results": "😕 Nothing found.",
        "results_title": "🔎 Results for <b>{query}</b> ({page}/{pages}):",
        "search_expired": "⌛ Results expired.",
        "too_big": "⚠️ File ({size}) exceeds Telegram limit ({limit} MB).",
        "too_long": "⚠️ Media is too long.",
        "live": "⚠️ Live streams cannot be downloaded.",
        "unsupported_url": "❌ This link is not supported.",
        "private": "🔒 Video is private or requires login.",
        "unavailable": "🚫 Video is unavailable or deleted.",
        "blocked": "⚠️ The source rejected the request. Try later.",
        "no_media": "ℹ️ No downloadable media found.",
        "timeout": "⌛ Operation timed out.",
        "video_in_big": "⚠️ Incoming video must not exceed {limit} MB.",
        "audio_failed": "❌ Could not extract audio.",
        "need_ffmpeg": "⚠️ FFmpeg is not installed.",
        "history_title": "📜 <b>Recent downloads:</b>",
        "history_hint": "Tap a number to download again.",
        "history_empty": "📭 History is empty.",
        "history_cleared": "🗑 History cleared.",
        "item_not_found": "❓ Entry not found.",
        "lang_choose": "🌐 Choose a language:",
        "lang_changed": "✅ Language changed: English",
        "unknown_command": "🤔 Unknown command. /help",
        "unsupported_content": "🤷 Send a song name, link, or video. /help",
    },
}


def tr(lang: str, key: str, **kwargs) -> str:
    lang = lang if lang in TEXTS else DEFAULT_LANG
    value = TEXTS[lang].get(key, TEXTS[DEFAULT_LANG].get(key, key))
    return value.format(**kwargs)


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = asyncio.Lock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                lang TEXT NOT NULL DEFAULT 'uz'
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                title TEXT,
                kind TEXT NOT NULL,
                created REAL NOT NULL
            )
        """)
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_user ON history(user_id, id DESC)"
        )
        self.conn.commit()

    async def close(self):
        async with self.lock:
            self.conn.close()

    async def get_lang(self, user_id: int) -> str:
        async with self.lock:
            row = self.conn.execute(
                "SELECT lang FROM users WHERE user_id=?", (user_id,)
            ).fetchone()
            if row:
                return row["lang"]
            self.conn.execute(
                "INSERT OR IGNORE INTO users(user_id, lang) VALUES(?, ?)",
                (user_id, DEFAULT_LANG),
            )
            self.conn.commit()
            return DEFAULT_LANG

    async def set_lang(self, user_id: int, lang: str):
        async with self.lock:
            self.conn.execute(
                "INSERT INTO users(user_id, lang) VALUES(?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang",
                (user_id, lang),
            )
            self.conn.commit()

    async def add_history(self, user_id: int, url: str, title: str, kind: str):
        async with self.lock:
            self.conn.execute(
                "INSERT INTO history(user_id,url,title,kind,created) VALUES(?,?,?,?,?)",
                (user_id, url, title, kind, time.time()),
            )
            self.conn.execute(
                """
                DELETE FROM history
                WHERE user_id=? AND id NOT IN (
                    SELECT id FROM history WHERE user_id=?
                    ORDER BY id DESC LIMIT ?
                )
                """,
                (user_id, user_id, HISTORY_KEEP),
            )
            self.conn.commit()

    async def get_history(self, user_id: int, limit: int = HISTORY_SHOW):
        async with self.lock:
            return self.conn.execute(
                "SELECT * FROM history WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()

    async def history_item(self, user_id: int, item_id: int):
        async with self.lock:
            return self.conn.execute(
                "SELECT * FROM history WHERE user_id=? AND id=?",
                (user_id, item_id),
            ).fetchone()

    async def clear_history(self, user_id: int):
        async with self.lock:
            self.conn.execute("DELETE FROM history WHERE user_id=?", (user_id,))
            self.conn.commit()


class Mode(StatesGroup):
    music = State()
    video = State()


@dataclass
class Job:
    user_id: int
    chat_id: int
    lang: str
    kind: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    task: Optional[asyncio.Task] = None
    status_message_id: Optional[int] = None
    last_progress: float = 0.0
    last_percent: int = -1


ACTIVE: dict[int, Job] = {}
POOL = ThreadPoolExecutor(max_workers=MAX_PARALLEL_JOBS)
SEM: Optional[asyncio.Semaphore] = None
BOT_USERNAME = "bot"
db: Database
router = Router()


@dataclass
class SearchState:
    query: str
    results: list[dict[str, Any]]
    created: float = field(default_factory=time.time)


SEARCH_CACHE: dict[tuple[int, int], SearchState] = {}


def keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=tr(lang, "btn_music")),
                KeyboardButton(text=tr(lang, "btn_video")),
            ],
            [
                KeyboardButton(text=tr(lang, "btn_history")),
                KeyboardButton(text=tr(lang, "btn_lang")),
            ],
            [
                KeyboardButton(text=tr(lang, "btn_help")),
                KeyboardButton(text=tr(lang, "btn_stop")),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder=tr(lang, "placeholder"),
    )


BTN_MUSIC = tuple(TEXTS[x]["btn_music"] for x in TEXTS)
BTN_VIDEO = tuple(TEXTS[x]["btn_video"] for x in TEXTS)
BTN_HISTORY = tuple(TEXTS[x]["btn_history"] for x in TEXTS)
BTN_LANG = tuple(TEXTS[x]["btn_lang"] for x in TEXTS)
BTN_HELP = tuple(TEXTS[x]["btn_help"] for x in TEXTS)
BTN_STOP = tuple(TEXTS[x]["btn_stop"] for x in TEXTS)


URL_RE = re.compile(r"https?://[^\s<>]+", re.I)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_url(text: str) -> Optional[str]:
    match = URL_RE.search(text or "")
    if not match:
        return None
    return match.group(0).rstrip(".,!?)]}")


def message_url(message: Message) -> Optional[str]:
    if not message.text:
        return None
    return extract_url(message.text)


def safe_filename(name: str, fallback: str = "media") -> str:
    name = re.sub(r"[^\w .()-]+", "_", name, flags=re.UNICODE)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name[:100] or fallback)


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def progress_bar(percent: int, width: int = 12) -> str:
    percent = max(0, min(100, percent))
    filled = round(width * percent / 100)
    return "█" * filled + "░" * (width - filled)


def classify_error(exc: Exception, lang: str) -> str:
    msg = str(exc).lower()
    if "private" in msg or "sign in" in msg or "login" in msg:
        return tr(lang, "private")
    if "live" in msg or "is_live" in msg:
        return tr(lang, "live")
    if "unsupported url" in msg:
        return tr(lang, "unsupported_url")
    if "unavailable" in msg or "deleted" in msg or "not available" in msg:
        return tr(lang, "unavailable")
    if "timed out" in msg or "timeout" in msg:
        return tr(lang, "timeout")
    if "403" in msg or "429" in msg or "blocked" in msg:
        return tr(lang, "blocked")
    if isinstance(exc, DownloadError):
        return tr(lang, "no_media")
    return tr(lang, "error")


async def safe_edit(bot: Bot, chat_id: int, message_id: int, text: str,
                    reply_markup=None):
    try:
        await bot.edit_message_text(
            text,
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=reply_markup,
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            log.debug("Edit failed: %s", exc)
    except Exception:
        log.exception("Could not edit message")


async def safe_delete(bot: Bot, chat_id: int, message_id: int):
    with suppress(Exception):
        await bot.delete_message(chat_id, message_id)


def ydl_base_options(outdir: Path) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "outtmpl": str(outdir / "%(title).80s-%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "restrictfilenames": True,
        "ignoreerrors": False,
    }
    if PROXY:
        opts["proxy"] = PROXY
    return opts


def ydl_progress_hook(job: Job, loop: asyncio.AbstractEventLoop,
                      bot: Bot, lang: str):
    def hook(data: dict[str, Any]):
        if job.cancel_event.is_set():
            raise DownloadError("Download cancelled")

        if data.get("status") == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            downloaded = data.get("downloaded_bytes") or 0
            percent = int(downloaded * 100 / total) if total else 0
            now = time.monotonic()

            if (
                percent != job.last_percent
                and now - job.last_progress >= PROGRESS_INTERVAL
            ):
                job.last_percent = percent
                job.last_progress = now

                if job.status_message_id:
                    text = tr(
                        lang,
                        "downloading",
                        bar=progress_bar(percent),
                        percent=percent,
                    )
                    asyncio.run_coroutine_threadsafe(
                        safe_edit(
                            bot,
                            job.chat_id,
                            job.status_message_id,
                            text,
                        ),
                        loop,
                    )
    return hook


def download_media_sync(
    url: str,
    outdir: Path,
    job: Job,
    loop: asyncio.AbstractEventLoop,
    bot: Bot,
    lang: str,
    kind: str,
) -> tuple[Path, dict[str, Any]]:
    outdir.mkdir(parents=True, exist_ok=True)
    opts = ydl_base_options(outdir)
    opts["progress_hooks"] = [
        ydl_progress_hook(job, loop, bot, lang)
    ]

    if kind == "audio":
        if not FFMPEG:
            raise RuntimeError("FFmpeg is not installed")
        opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
            "ffmpeg_location": FFMPEG,
        })
    else:
        opts.update({
            "format": (
                f"bestvideo[height<={MAX_VIDEO_HEIGHT}]+bestaudio/"
                f"best[height<={MAX_VIDEO_HEIGHT}]/best"
            ),
            "merge_output_format": "mp4",
            "max_filesize": MAX_UPLOAD_BYTES,
        })
        if FFMPEG:
            opts["ffmpeg_location"] = FFMPEG

    if job.cancel_event.is_set():
        raise DownloadError("Download cancelled")

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    if not info:
        raise DownloadError("No media information")
    if info.get("is_live"):
        raise DownloadError("Live stream is not supported")

    duration = info.get("duration") or 0
    max_duration = MAX_AUDIO_SECONDS if kind == "audio" else MAX_VIDEO_SECONDS
    if duration and duration > max_duration:
        raise ValueError("Media is too long")

    candidates = [
        p for p in outdir.iterdir()
        if p.is_file() and p.suffix.lower() in {
            ".mp3", ".m4a", ".webm", ".mp4", ".mkv", ".opus", ".ogg"
        }
    ]
    if not candidates:
        raise DownloadError("No output file")

    path = max(candidates, key=lambda p: p.stat().st_mtime)
    return path, info


def extract_audio_sync(input_path: Path, outdir: Path, job: Job) -> Path:
    if not FFMPEG:
        raise RuntimeError("FFmpeg is not installed")
    if job.cancel_event.is_set():
        raise DownloadError("Cancelled")

    import subprocess

    outdir.mkdir(parents=True, exist_ok=True)
    output = outdir / (safe_filename(input_path.stem) + ".mp3")

    command = [
        FFMPEG, "-y", "-i", str(input_path),
        "-vn", "-codec:a", "libmp3lame", "-b:a", "192k",
        str(output),
    ]

    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    while process.poll() is None:
        if job.cancel_event.is_set():
            process.terminate()
            with suppress(Exception):
                process.wait(timeout=5)
            if process.poll() is None:
                process.kill()
            raise DownloadError("Cancelled")
        time.sleep(0.2)

    if process.returncode != 0 or not output.exists():
        raise RuntimeError("Audio extraction failed")

    return output


def search_sync(query: str) -> list[dict[str, Any]]:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "default_search": "ytsearch",
        "noplaylist": True,
    }
    if PROXY:
        opts["proxy"] = PROXY

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(
            f"ytsearch{SEARCH_TOTAL}:{query}",
            download=False,
        )

    results = []
    for item in (info or {}).get("entries") or []:
        if not item:
            continue
        video_id = item.get("id")
        if not video_id or not VIDEO_ID_RE.fullmatch(video_id):
            continue
        results.append({
            "id": video_id,
            "title": item.get("title") or "Untitled",
            "duration": item.get("duration"),
            "url": item.get("url") or (
                f"https://www.youtube.com/watch?v={video_id}"
            ),
        })

    return results


def duration_text(seconds: Optional[int]) -> str:
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def render_results(lang: str, state: SearchState, page: int):
    total = len(state.results)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    start = page * PAGE_SIZE
    subset = state.results[start:start + PAGE_SIZE]

    lines = [
        tr(
            lang,
            "results_title",
            query=html.escape(state.query[:80]),
            page=page + 1,
            pages=pages,
        ),
        "",
    ]
    rows = []

    for index, item in enumerate(subset, start=start + 1):
        title = html.escape(str(item["title"])[:70])
        lines.append(
            f"{index}. <b>{title}</b> "
            f"<i>({duration_text(item.get('duration'))})</i>"
        )
        rows.append([
            InlineKeyboardButton(
                text=f"🎵 {index}",
                callback_data=f"m:{item['id']}",
            )
        ])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(
            text="⬅️",
            callback_data=f"pg:{page - 1}",
        ))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(
            text="➡️",
            callback_data=f"pg:{page + 1}",
        ))
    if nav:
        rows.append(nav)

    rows.append([
        InlineKeyboardButton(
            text="✖️",
            callback_data="close",
        )
    ])

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def stop_job(bot: Bot, user_id: int) -> bool:
    job = ACTIVE.get(user_id)
    if not job:
        return False
    job.cancel_event.set()
    if job.task and not job.task.done():
        job.task.cancel()
    return True


async def execute_job(
    bot: Bot,
    chat_id: int,
    user_id: int,
    lang: str,
    kind: str,
    work: Callable,
    initial_text: str = "preparing",
):
    if user_id in ACTIVE:
        await bot.send_message(chat_id, tr(lang, "busy"))
        return

    status = await bot.send_message(
        chat_id,
        tr(lang, initial_text),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text=tr(lang, "btn_stop"),
                    callback_data="stop",
                )
            ]]
        ),
    )

    job = Job(
        user_id=user_id,
        chat_id=chat_id,
        lang=lang,
        kind=kind,
        status_message_id=status.message_id,
    )
    ACTIVE[user_id] = job
    job.task = asyncio.current_task()

    assert SEM is not None
    loop = asyncio.get_running_loop()
    temp_dir = TMP_ROOT / f"{user_id}_{uuid.uuid4().hex[:10]}"
    worker_future = None

    try:
        async with SEM:
            if job.cancel_event.is_set():
                raise asyncio.CancelledError

            worker_future = loop.run_in_executor(POOL, work, job)
            result = await asyncio.wait_for(
                worker_future,
                timeout=DOWNLOAD_TIMEOUT + UPLOAD_TIMEOUT,
            )

            if job.cancel_event.is_set():
                raise asyncio.CancelledError

            if isinstance(result, tuple):
                file_path, info = result
                title = info.get("title") or file_path.stem
            else:
                file_path = result
                title = file_path.stem

            if not file_path.exists():
                raise FileNotFoundError("Output file not found")

            size = file_path.stat().st_size
            if size > MAX_UPLOAD_BYTES:
                await bot.send_message(
                    chat_id,
                    tr(
                        lang,
                        "too_big",
                        size=format_size(size),
                        limit=MAX_UPLOAD_MB,
                    ),
                )
                return

            await safe_edit(
                bot,
                chat_id,
                status.message_id,
                tr(lang, "uploading"),
            )

            if kind in ("audio", "convert"):
                await bot.send_audio(
                    chat_id,
                    FSInputFile(file_path),
                    title=title[:64],
                    timeout=UPLOAD_TIMEOUT,
                )
            else:
                await bot.send_video(
                    chat_id,
                    FSInputFile(file_path),
                    caption=html.escape(title[:900]),
                    supports_streaming=True,
                    timeout=UPLOAD_TIMEOUT,
                )

            if kind in ("audio", "video"):
                url = (
                    info.get("webpage_url")
                    or info.get("original_url")
                    or ""
                )
                if url:
                    await db.add_history(user_id, url, title, kind)

            await safe_delete(bot, chat_id, status.message_id)

    except asyncio.CancelledError:
        job.cancel_event.set()
        if worker_future is not None:
            with suppress(Exception):
                await asyncio.shield(worker_future)
        await safe_edit(
            bot, chat_id, status.message_id, tr(lang, "stopped")
        )
    except asyncio.TimeoutError:
        job.cancel_event.set()
        if worker_future is not None:
            with suppress(Exception):
                await asyncio.shield(worker_future)
        await safe_edit(
            bot, chat_id, status.message_id, tr(lang, "timeout")
        )
    except Exception as exc:
        log.exception("Job failed")
        await safe_edit(
            bot, chat_id, status.message_id,
            classify_error(exc, lang),
        )
    finally:
        job.cancel_event.set()
        if worker_future is not None and not worker_future.done():
            with suppress(Exception):
                await asyncio.shield(worker_future)
        ACTIVE.pop(user_id, None)
        shutil.rmtree(temp_dir, ignore_errors=True)


async def start_download(
    bot: Bot,
    chat_id: int,
    user_id: int,
    lang: str,
    url: str,
    kind: str,
):
    if user_id in ACTIVE:
        await bot.send_message(chat_id, tr(lang, "busy"))
        return

    if not url.startswith(("http://", "https://")):
        await bot.send_message(chat_id, tr(lang, "send_link"))
        return

    async def work(job: Job):
        loop = asyncio.get_running_loop()
        temp_dir = TMP_ROOT / f"{user_id}_{uuid.uuid4().hex[:10]}"
        return await asyncio.to_thread(
            download_media_sync,
            url,
            temp_dir,
            job,
            loop,
            bot,
            lang,
            kind,
        )

    await execute_job(
        bot, chat_id, user_id, lang, kind, work
    )


async def start_search(
    bot: Bot,
    chat_id: int,
    lang: str,
    query: str,
):
    query = query.strip()
    if not query:
        return

    status = await bot.send_message(
        chat_id,
        tr(lang, "searching"),
    )

    try:
        loop = asyncio.get_running_loop()
        results = await asyncio.wait_for(
            loop.run_in_executor(POOL, search_sync, query),
            timeout=90,
        )

        if not results:
            await safe_edit(
                bot, chat_id, status.message_id,
                tr(lang, "no_results"),
            )
            return

        state = SearchState(query=query, results=results)
        text, markup = render_results(lang, state, 0)

        await safe_edit(
            bot, chat_id, status.message_id, text, markup
        )

        SEARCH_CACHE[(chat_id, status.message_id)] = state

        if len(SEARCH_CACHE) > SEARCH_CACHE_MAX:
            oldest = min(
                SEARCH_CACHE,
                key=lambda key: SEARCH_CACHE[key].created,
            )
            SEARCH_CACHE.pop(oldest, None)

    except asyncio.TimeoutError:
        await safe_edit(
            bot, chat_id, status.message_id,
            tr(lang, "timeout"),
        )
    except Exception:
        log.exception("Search failed")
        await safe_edit(
            bot, chat_id, status.message_id,
            tr(lang, "error"),
        )


async def extract_uploaded_video(
    bot: Bot,
    job: Job,
    media: Any,
):
    temp_dir = TMP_ROOT / f"{job.user_id}_{uuid.uuid4().hex[:10]}"
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        file = await bot.get_file(media.file_id)
        input_path = temp_dir / "input_video"

        await bot.download_file(
            file.file_path,
            destination=input_path,
            timeout=UPLOAD_TIMEOUT,
        )

        if job.cancel_event.is_set():
            raise asyncio.CancelledError

        output = await asyncio.to_thread(
            extract_audio_sync,
            input_path,
            temp_dir,
            job,
        )

        if output.stat().st_size > MAX_UPLOAD_BYTES:
            raise ValueError("Output file too large")

        await safe_edit(
            bot, job.chat_id, job.status_message_id,
            tr(job.lang, "uploading"),
        )

        await bot.send_audio(
            job.chat_id,
            FSInputFile(output),
            title=safe_filename(output.stem),
            timeout=UPLOAD_TIMEOUT,
        )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


async def show_history(
    bot: Bot,
    chat_id: int,
    user_id: int,
    lang: str,
):
    rows = await db.get_history(user_id)

    if not rows:
        await bot.send_message(
            chat_id,
            tr(lang, "history_empty"),
        )
        return

    lines = [
        tr(lang, "history_title"),
        tr(lang, "history_hint"),
        "",
    ]
    buttons = []

    for index, row in enumerate(rows, start=1):
        title = html.escape((row["title"] or "Media")[:65])
        lines.append(f"{index}. <b>{title}</b>")
        buttons.append([
            InlineKeyboardButton(
                text=f"⬇️ {index}",
                callback_data=f"hr:{row['id']}",
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text=tr(lang, "btn_clear"),
            callback_data="hclear",
        )
    ])

    await bot.send_message(
        chat_id,
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=buttons
        ),
    )
    # ----------------------------- HANDLERS ---------------------------------

@router.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user
    lang = await db.get_lang(user.id)
    name = html.escape(user.first_name or "User")

    await message.answer(
        tr(lang, "welcome", name=name),
        reply_markup=keyboard(lang),
    )


@router.message(Command("help"))
@router.message(F.text.in_(BTN_HELP))
async def cmd_help(message: Message):
    lang = await db.get_lang(message.from_user.id)

    await message.answer(
        tr(
            lang,
            "help",
            limit=MAX_UPLOAD_MB,
            input_limit=MAX_INPUT_MB,
        ),
        reply_markup=keyboard(lang),
    )


@router.message(Command("music"))
async def cmd_music(
    message: Message,
    state: FSMContext,
):
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.music)
    await message.answer(tr(lang, "ask_music"))


@router.message(F.text.in_(BTN_MUSIC))
async def btn_music(
    message: Message,
    state: FSMContext,
):
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.music)
    await message.answer(tr(lang, "ask_music"))


@router.message(Command("video"))
async def cmd_video(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    bot: Bot,
):
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.video)

    url = extract_url(command.args or "")

    if url:
        await start_download(
            bot,
            message.chat.id,
            message.from_user.id,
            lang,
            url,
            "video",
        )
    else:
        await message.answer(tr(lang, "ask_video"))


@router.message(F.text.in_(BTN_VIDEO))
async def btn_video(
    message: Message,
    state: FSMContext,
):
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.video)
    await message.answer(tr(lang, "ask_video"))


@router.message(Command("history"))
@router.message(F.text.in_(BTN_HISTORY))
async def cmd_history(
    message: Message,
    bot: Bot,
):
    lang = await db.get_lang(message.from_user.id)

    await show_history(
        bot,
        message.chat.id,
        message.from_user.id,
        lang,
    )


@router.message(Command("lang"))
@router.message(F.text.in_(BTN_LANG))
async def cmd_lang(message: Message):
    lang = await db.get_lang(message.from_user.id)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"lang:{code}",
                )
            ]
            for code, name in LANGS.items()
        ]
    )

    await message.answer(
        tr(lang, "lang_choose"),
        reply_markup=kb,
    )


@router.message(Command("stop"))
@router.message(F.text.in_(BTN_STOP))
async def cmd_stop(
    message: Message,
    state: FSMContext,
    bot: Bot,
):
    lang = await db.get_lang(message.from_user.id)
    await state.clear()

    if await stop_job(bot, message.from_user.id):
        await message.answer(tr(lang, "stopped"))
    else:
        await message.answer(tr(lang, "no_active"))


@router.message(F.video | F.video_note | F.animation | F.document)
async def on_media(
    message: Message,
    bot: Bot,
):
    lang = await db.get_lang(message.from_user.id)

    media = (
        message.video
        or message.video_note
        or message.animation
        or message.document
    )

    if message.document and not (
        message.document.mime_type or ""
    ).startswith("video/"):
        await message.answer(
            tr(lang, "unsupported_content")
        )
        return

    if (media.file_size or 0) > MAX_INPUT_BYTES:
        await message.answer(
            tr(
                lang,
                "video_in_big",
                limit=MAX_INPUT_MB,
            )
        )
        return

    if not FFMPEG:
        await message.answer(tr(lang, "need_ffmpeg"))
        return

    async def work(job):
        await extract_uploaded_video(
            bot,
            job,
            media,
        )

    await execute_job(
        bot,
        message.chat.id,
        message.from_user.id,
        lang,
        "convert",
        work,
        "extracting_audio",
    )


@router.message(F.text.startswith("/"))
async def unknown_command(message: Message):
    lang = await db.get_lang(message.from_user.id)
    await message.answer(tr(lang, "unknown_command"))


@router.message(F.text)
async def on_text(
    message: Message,
    state: FSMContext,
    bot: Bot,
):
    user = message.from_user
    lang = await db.get_lang(user.id)
    mode = await state.get_state()
    url = message_url(message)

    if url:
        kind = (
            "audio"
            if mode == Mode.music.state
            else "video"
        )

        await start_download(
            bot,
            message.chat.id,
            user.id,
            lang,
            url,
            kind,
        )

    elif mode == Mode.video.state:
        await message.answer(tr(lang, "send_link"))

    else:
        await start_search(
            bot,
            message.chat.id,
            lang,
            message.text or "",
        )


@router.message()
async def other_message(message: Message):
    lang = await db.get_lang(message.from_user.id)

    await message.answer(
        tr(lang, "unsupported_content")
    )


# ----------------------------- CALLBACKS --------------------------------

@router.callback_query(F.data.startswith("m:"))
async def cb_music(
    cb: CallbackQuery,
    bot: Bot,
):
    vid = (cb.data or "")[2:]

    if (
        cb.message is None
        or not VIDEO_ID_RE.fullmatch(vid)
    ):
        await cb.answer()
        return

    lang = await db.get_lang(cb.from_user.id)

    if cb.from_user.id in ACTIVE:
        await cb.answer(
            tr(lang, "busy"),
            show_alert=True,
        )
        return

    await cb.answer()

    await start_download(
        bot,
        cb.message.chat.id,
        cb.from_user.id,
        lang,
        f"https://www.youtube.com/watch?v={vid}",
        "audio",
    )


@router.callback_query(F.data.startswith("pg:"))
async def cb_page(
    cb: CallbackQuery,
    bot: Bot,
):
    lang = await db.get_lang(cb.from_user.id)

    if cb.message is None:
        await cb.answer()
        return

    key = (
        cb.message.chat.id,
        cb.message.message_id,
    )

    state = SEARCH_CACHE.get(key)

    if (
        not state
        or time.time() - state.created > SEARCH_TTL
    ):
        SEARCH_CACHE.pop(key, None)

        await cb.answer(
            tr(lang, "search_expired"),
            show_alert=True,
        )
        return

    try:
        page = int(
            (cb.data or "").split(":", 1)[1]
        )
    except (ValueError, IndexError):
        await cb.answer()
        return

    text, markup = render_results(
        lang,
        state,
        page,
    )

    await safe_edit(
        bot,
        key[0],
        key[1],
        text,
        markup,
    )

    await cb.answer()


@router.callback_query(F.data.startswith("hr:"))
async def cb_history(
    cb: CallbackQuery,
    bot: Bot,
):
    lang = await db.get_lang(cb.from_user.id)

    if cb.message is None:
        await cb.answer()
        return

    try:
        item_id = int(
            (cb.data or "").split(":", 1)[1]
        )
    except (ValueError, IndexError):
        await cb.answer()
        return

    row = await db.history_item(
        cb.from_user.id,
        item_id,
    )

    if not row or not row["url"]:
        await cb.answer(
            tr(lang, "item_not_found"),
            show_alert=True,
        )
        return

    if cb.from_user.id in ACTIVE:
        await cb.answer(
            tr(lang, "busy"),
            show_alert=True,
        )
        return

    await cb.answer()

    await start_download(
        bot,
        cb.message.chat.id,
        cb.from_user.id,
        lang,
        row["url"],
        row["kind"],
    )


@router.callback_query(F.data == "hclear")
async def cb_clear_history(
    cb: CallbackQuery,
    bot: Bot,
):
    lang = await db.get_lang(cb.from_user.id)

    await db.clear_history(cb.from_user.id)

    await cb.answer(
        tr(lang, "history_cleared")
    )

    if cb.message:
        await safe_edit(
            bot,
            cb.message.chat.id,
            cb.message.message_id,
            tr(lang, "history_cleared"),
        )


@router.callback_query(F.data.startswith("lang:"))
async def cb_lang(
    cb: CallbackQuery,
    bot: Bot,
):
    code = (cb.data or "").split(":", 1)[-1]

    if code not in LANGS or cb.message is None:
        await cb.answer()
        return

    await db.set_lang(
        cb.from_user.id,
        code,
    )

    await cb.answer()

    chat = cb.message.chat.id

    await safe_delete(
        bot,
        chat,
        cb.message.message_id,
    )

    await bot.send_message(
        chat,
        tr(code, "lang_changed"),
        reply_markup=keyboard(code),
    )


@router.callback_query(F.data == "stop")
async def cb_stop(
    cb: CallbackQuery,
    bot: Bot,
):
    lang = await db.get_lang(cb.from_user.id)

    if await stop_job(bot, cb.from_user.id):
        await cb.answer()

        if cb.message:
            await bot.send_message(
                cb.message.chat.id,
                tr(lang, "stopped"),
            )
    else:
        await cb.answer(
            tr(lang, "no_active"),
            show_alert=True,
        )


@router.callback_query(F.data == "close")
async def cb_close(cb: CallbackQuery):
    if cb.message:
        SEARCH_CACHE.pop(
            (
                cb.message.chat.id,
                cb.message.message_id,
            ),
            None,
        )

        await safe_delete(
            cb.bot,
            cb.message.chat.id,
            cb.message.message_id,
        )

    await cb.answer()


@router.callback_query()
async def cb_unknown(cb: CallbackQuery):
    await cb.answer()


# ----------------------------- ERROR HANDLER ----------------------------

@router.error()
async def on_error(event: ErrorEvent):
    log.error(
        "Update handler error: %r",
        event.exception,
        exc_info=event.exception,
    )

    upd = event.update
    chat_id = None
    user_id = None

    if upd.message:
        chat_id = upd.message.chat.id

        if upd.message.from_user:
            user_id = upd.message.from_user.id

    elif upd.callback_query:
        user_id = upd.callback_query.from_user.id

        if upd.callback_query.message:
            chat_id = upd.callback_query.message.chat.id

    if chat_id:
        try:
            lang = (
                await db.get_lang(user_id)
                if user_id
                else DEFAULT_LANG
            )

            await event.bot.send_message(
                chat_id,
                tr(lang, "error"),
            )
        except Exception:
            log.exception("Could not send error message")

    return True


# ----------------------------- STARTUP ----------------------------------

async def main():
    global db, SEM, BOT_USERNAME

    if (
        not BOT_TOKEN
        or ":" not in BOT_TOKEN
        or BOT_TOKEN.startswith("BU_")
    ):
        raise SystemExit(
            "BOT_TOKEN sozlanmagan. "
            "BotFather tokenini BOT_TOKEN ga kiriting."
        )

    TMP_ROOT.mkdir(
        parents=True,
        exist_ok=True,
    )

    db = Database(DB_PATH)
    SEM = asyncio.Semaphore(
        MAX_PARALLEL_JOBS
    )

    bot = Bot(
        BOT_TOKEN,
        session=AiohttpSession(timeout=120),
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
        ),
    )

    dp = Dispatcher(
        storage=MemoryStorage()
    )

    dp.include_router(router)

    try:
        me = await bot.get_me()
        BOT_USERNAME = me.username or "bot"

        commands = [
            BotCommand(
                command=k,
                description=TEXTS["uz"][f"cmd_{k}"],
            )
            for k in (
                "start",
                "music",
                "video",
                "history",
                "lang",
                "help",
                "stop",
            )
        ]

        await bot.set_my_commands(commands)

        for code in ("ru", "en"):
            await bot.set_my_commands(
                [
                    BotCommand(
                        command=k,
                        description=TEXTS[code][f"cmd_{k}"],
                    )
                    for k in (
                        "start",
                        "music",
                        "video",
                        "history",
                        "lang",
                        "help",
                        "stop",
                    )
                ],
                language_code=code,
            )

        await bot.delete_webhook(
            drop_pending_updates=True
        )

        log.info(
            "Bot @%s started | ffmpeg=%s",
            BOT_USERNAME,
            FFMPEG or "not found",
        )

        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )

    finally:
        for user_id in list(ACTIVE):
            await stop_job(bot, user_id)

        await db.close()
        POOL.shutdown(
            wait=False,
            cancel_futures=True,
        )
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Bot stopped by user.")
