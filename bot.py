# -*- coding: utf-8 -*-
"""
Pleyist Bot (@Pleyist_bot) — musiqa qidirish va video yuklab olish boti.

Buyruqlar:
  /start   — botni ishga tushirish
  /music   — musiqa qidirish
  /video   — video yuklab olish
  /history — yuklashlar tarixi
  /lang    — tilni o'zgartirish (O'zbekcha / Русский / English)
  /help    — yordam
  /stop    — joriy jarayonni to'xtatish

Ishga tushirish:
  1) pip install -r requirements.txt
  2) BOT_TOKEN ni muhit o'zgaruvchisi sifatida bering (yoki pastdagi BOT_TOKEN qatoriga yozing)
  3) python bot.py

Talablar: Python 3.10+, python-telegram-bot 21+, yt-dlp (yangi versiya).
Ixtiyoriy: ffmpeg (MP3 va yuqori sifatli video uchun), Deno (YouTube uchun tavsiya etiladi),
cookies.txt (YouTube "bot" deb bloklasa), ADMIN_ID (xatolar haqida xabar olish uchun).
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

import yt_dlp
from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction, ParseMode
from telegram.error import Conflict, NetworkError, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ───────────────────────────── SOZLAMALAR ─────────────────────────────

BOT_TOKEN = os.getenv("BOT_TOKEN", "BU_YERGA_BOT_TOKENINI_YOZING")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)  # xato xabarlari shu ID ga keladi (ixtiyoriy)
PROXY_URL = os.getenv("PROXY_URL", "").strip()  # kerak bo'lsa: http://user:pass@host:port

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
DB_PATH = BASE_DIR / "bot.db"
COOKIES_FILE = BASE_DIR / "cookies.txt"

MAX_UPLOAD = 49 * 1024 * 1024  # Telegram bot uchun limit ~50 MB
MAX_AUDIO_MIN = 25  # musiqa uchun maksimal davomiylik (daqiqa)
MAX_VIDEO_MIN = 20  # video uchun maksimal davomiylik (daqiqa)
SEARCH_LIMIT = 5
HAS_FFMPEG = shutil.which("ffmpeg") is not None

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("pleyist")

esc = html.escape

# ───────────────────────────── MATNLAR ─────────────────────────────

LANGS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}

TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "start": (
            "👋 Assalomu alaykum, <b>{name}</b>!\n\n"
            "Men musiqa topish va video yuklab olishda yordam beraman.\n\n"
            "🎵 /music — musiqa qidirish\n"
            "🎬 /video — video yuklab olish\n"
            "📜 /history — yuklashlar tarixi\n"
            "🌐 /lang — tilni o'zgartirish\n"
            "❓ /help — yordam\n\n"
            "Shunchaki qo'shiq nomini yozing yoki video havolasini yuboring."
        ),
        "help": (
            "❓ <b>Yordam</b>\n\n"
            "🎵 <b>Musiqa:</b> qo'shiq yoki ijrochi nomini yozing, ro'yxatdan raqamni tanlang.\n"
            "🎬 <b>Video:</b> YouTube, Instagram, TikTok va boshqa saytlardan havola yuboring.\n"
            "⏹ <b>To'xtatish:</b> /stop yoki «To'xtatish» tugmasi.\n\n"
            "Fayl hajmi 50 MB dan oshmasligi kerak."
        ),
        "ask_music": "🎵 Qo'shiq yoki ijrochi nomini yozing:",
        "ask_video": "🎬 Video havolasini yuboring (YouTube, Instagram, TikTok va boshqalar):",
        "searching": "🔎 Qidirilmoqda...",
        "results": "🎵 <b>{query}</b> bo'yicha natijalar:\n\n{items}\n\nYuklash uchun raqamni tanlang 👇",
        "no_results": "😕 Hech narsa topilmadi. Boshqa nom bilan urinib ko'ring.",
        "downloading": "⏳ Yuklab olinmoqda...",
        "downloading_pct": "⏳ Yuklab olinmoqda... {pct}%",
        "uploading": "📤 Telegramga yuborilmoqda...",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "too_big": "⚠️ Fayl hajmi 50 MB dan katta — Telegram orqali yuborib bo'lmaydi.",
        "too_long": "⚠️ Bu juda uzun (maksimum {m} daqiqa).",
        "bad_link": "⚠️ Bu havola qo'llab-quvvatlanmaydi.",
        "login": "🔒 Bu video yopiq yoki yosh cheklovi bor, yuklab bo'lmadi.",
        "blocked": "⚠️ Sayt hozir so'rovni qabul qilmadi. Birozdan keyin qayta urinib ko'ring.",
        "unavailable": "😕 Video topilmadi yoki o'chirilgan.",
        "live": "⚠️ Jonli efirni yuklab bo'lmaydi.",
        "busy": "⏳ Sizda faol jarayon bor. Tugashini kuting yoki /stop bosing.",
        "stopped": "⏹ Jarayon to'xtatildi.",
        "no_job": "Faol jarayon yo'q.",
        "history_empty": "📜 Tarix hozircha bo'sh.",
        "history_title": "📜 <b>So'nggi yuklashlar:</b>",
        "lang_choose": "🌐 Tilni tanlang:",
        "lang_set": "✅ Til o'zgartirildi: O'zbekcha",
        "btn_music": "🎵 Musiqa",
        "btn_video": "🎬 Video",
        "btn_history": "📜 Tarix",
        "btn_lang": "🌐 Til",
        "btn_stop": "⏹ To'xtatish",
    },
    "ru": {
        "start": (
            "👋 Здравствуйте, <b>{name}</b>!\n\n"
            "Я помогу найти музыку и скачать видео.\n\n"
            "🎵 /music — поиск музыки\n"
            "🎬 /video — скачать видео\n"
            "📜 /history — история загрузок\n"
            "🌐 /lang — сменить язык\n"
            "❓ /help — помощь\n\n"
            "Просто напишите название песни или отправьте ссылку на видео."
        ),
        "help": (
            "❓ <b>Помощь</b>\n\n"
            "🎵 <b>Музыка:</b> напишите название песни или исполнителя и выберите номер из списка.\n"
            "🎬 <b>Видео:</b> отправьте ссылку с YouTube, Instagram, TikTok и других сайтов.\n"
            "⏹ <b>Остановка:</b> /stop или кнопка «Остановить».\n\n"
            "Размер файла не должен превышать 50 МБ."
        ),
        "ask_music": "🎵 Напишите название песни или исполнителя:",
        "ask_video": "🎬 Отправьте ссылку на видео (YouTube, Instagram, TikTok и др.):",
        "searching": "🔎 Идёт поиск...",
        "results": "🎵 Результаты по запросу <b>{query}</b>:\n\n{items}\n\nВыберите номер для загрузки 👇",
        "no_results": "😕 Ничего не найдено. Попробуйте другой запрос.",
        "downloading": "⏳ Загрузка...",
        "downloading_pct": "⏳ Загрузка... {pct}%",
        "uploading": "📤 Отправка в Telegram...",
        "error": "❌ Произошла ошибка. Попробуйте ещё раз.",
        "too_big": "⚠️ Файл больше 50 МБ — отправить через Telegram нельзя.",
        "too_long": "⚠️ Слишком длинное (максимум {m} мин.).",
        "bad_link": "⚠️ Эта ссылка не поддерживается.",
        "login": "🔒 Видео закрытое или с ограничением по возрасту, скачать не удалось.",
        "blocked": "⚠️ Сайт сейчас не принял запрос. Попробуйте чуть позже.",
        "unavailable": "😕 Видео не найдено или удалено.",
        "live": "⚠️ Прямые эфиры скачать нельзя.",
        "busy": "⏳ У вас уже есть активный процесс. Дождитесь окончания или нажмите /stop.",
        "stopped": "⏹ Процесс остановлен.",
        "no_job": "Нет активного процесса.",
        "history_empty": "📜 История пока пуста.",
        "history_title": "📜 <b>Последние загрузки:</b>",
        "lang_choose": "🌐 Выберите язык:",
        "lang_set": "✅ Язык изменён: Русский",
        "btn_music": "🎵 Музыка",
        "btn_video": "🎬 Видео",
        "btn_history": "📜 История",
        "btn_lang": "🌐 Язык",
        "btn_stop": "⏹ Остановить",
    },
    "en": {
        "start": (
            "👋 Hello, <b>{name}</b>!\n\n"
            "I can help you find music and download videos.\n\n"
            "🎵 /music — search music\n"
            "🎬 /video — download video\n"
            "📜 /history — download history\n"
            "🌐 /lang — change language\n"
            "❓ /help — help\n\n"
            "Just type a song name or send a video link."
        ),
        "help": (
            "❓ <b>Help</b>\n\n"
            "🎵 <b>Music:</b> type a song or artist name and pick a number from the list.\n"
            "🎬 <b>Video:</b> send a link from YouTube, Instagram, TikTok and other sites.\n"
            "⏹ <b>Stop:</b> /stop or the “Stop” button.\n\n"
            "File size must not exceed 50 MB."
        ),
        "ask_music": "🎵 Type a song or artist name:",
        "ask_video": "🎬 Send a video link (YouTube, Instagram, TikTok, etc.):",
        "searching": "🔎 Searching...",
        "results": "🎵 Results for <b>{query}</b>:\n\n{items}\n\nPick a number to download 👇",
        "no_results": "😕 Nothing found. Try a different query.",
        "downloading": "⏳ Downloading...",
        "downloading_pct": "⏳ Downloading... {pct}%",
        "uploading": "📤 Sending to Telegram...",
        "error": "❌ Something went wrong. Please try again.",
        "too_big": "⚠️ The file is larger than 50 MB and can't be sent via Telegram.",
        "too_long": "⚠️ This is too long (maximum {m} minutes).",
        "bad_link": "⚠️ This link is not supported.",
        "login": "🔒 This video is private or age-restricted and can't be downloaded.",
        "blocked": "⚠️ The site refused the request right now. Please try again a bit later.",
        "unavailable": "😕 Video not found or removed.",
        "live": "⚠️ Live streams can't be downloaded.",
        "busy": "⏳ You already have an active process. Wait for it to finish or press /stop.",
        "stopped": "⏹ Process stopped.",
        "no_job": "No active process.",
        "history_empty": "📜 History is empty for now.",
        "history_title": "📜 <b>Recent downloads:</b>",
        "lang_choose": "🌐 Choose a language:",
        "lang_set": "✅ Language changed: English",
        "btn_music": "🎵 Music",
        "btn_video": "🎬 Video",
        "btn_history": "📜 History",
        "btn_lang": "🌐 Language",
        "btn_stop": "⏹ Stop",
    },
}

# Klaviatura tugmalari matni -> amal (barcha tillar uchun)
BUTTON_ACTIONS: dict[str, str] = {}
for _tx in TEXTS.values():
    for _action in ("music", "video", "history", "lang", "stop"):
        BUTTON_ACTIONS[_tx[f"btn_{_action}"]] = _action

COMMANDS = {
    "default": {
        "start": "Start the bot",
        "music": "Search music",
        "video": "Download video",
        "history": "History",
        "lang": "Change language",
        "help": "Help",
        "stop": "Stop current process",
    },
    "uz": {
        "start": "Botni ishga tushirish",
        "music": "Musiqa qidirish",
        "video": "Video yuklab olish",
        "history": "Tarix",
        "lang": "Tilni o'zgartirish",
        "help": "Yordam",
        "stop": "Jarayonni to'xtatish",
    },
    "ru": {
        "start": "Запустить бота",
        "music": "Поиск музыки",
        "video": "Скачать видео",
        "history": "История",
        "lang": "Сменить язык",
        "help": "Помощь",
        "stop": "Остановить процесс",
    },
}


def t(lang: str, key: str, **kw) -> str:
    text = TEXTS.get(lang, TEXTS["uz"]).get(key) or TEXTS["uz"][key]
    return text.format(**kw) if kw else text


# ───────────────────────────── BAZA (SQLite) ─────────────────────────────

_db: sqlite3.Connection | None = None
_db_lock = threading.Lock()


def init_db() -> None:
    global _db
    _db = sqlite3.connect(DB_PATH, check_same_thread=False)
    with _db_lock:
        _db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                lang    TEXT NOT NULL DEFAULT 'uz',
                name    TEXT,
                created INTEGER
            );
            CREATE TABLE IF NOT EXISTS history (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                kind    TEXT NOT NULL,
                title   TEXT,
                url     TEXT,
                created INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_history_user ON history(user_id, id);
            """
        )
        _db.commit()


def db_query(sql: str, params: tuple = ()) -> list:
    assert _db is not None, "DB ochilmagan"
    with _db_lock:
        cur = _db.execute(sql, params)
        rows = cur.fetchall()
        _db.commit()
        return rows


def touch_user(user) -> None:
    name = user.full_name or user.first_name or ""
    db_query(
        "INSERT OR IGNORE INTO users(user_id, lang, name, created) VALUES (?, 'uz', ?, ?)",
        (user.id, name, int(time.time())),
    )
    db_query("UPDATE users SET name=? WHERE user_id=?", (name, user.id))


def get_lang(user_id: int) -> str:
    rows = db_query("SELECT lang FROM users WHERE user_id=?", (user_id,))
    lang = rows[0][0] if rows else "uz"
    return lang if lang in LANGS else "uz"


def set_lang(user_id: int, lang: str) -> None:
    db_query(
        "INSERT INTO users(user_id, lang, created) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang",
        (user_id, lang, int(time.time())),
    )


def add_history(user_id: int, kind: str, title: str, url: str) -> None:
    db_query(
        "INSERT INTO history(user_id, kind, title, url, created) VALUES (?, ?, ?, ?, ?)",
        (user_id, kind, title, url, int(time.time())),
    )


# ───────────────────────────── YORDAMCHI FUNKSIYALAR ─────────────────────────────

URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
VIDEO_ID_RE = re.compile(r"[\w-]{6,20}")
SKIP_SUFFIXES = {".part", ".ytdl", ".json", ".jpg", ".jpeg", ".png", ".webp", ".temp", ".vtt", ".srt", ".description"}


def shorten(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def fmt_duration(sec) -> str:
    if not sec:
        return "?"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "").strip()
    return name[:80] or "file"


def main_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [t(lang, "btn_music"), t(lang, "btn_video")],
            [t(lang, "btn_history"), t(lang, "btn_lang")],
            [t(lang, "btn_stop")],
        ],
        resize_keyboard=True,
    )


def stop_inline(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(t(lang, "btn_stop"), callback_data="stop")]])


async def safe_edit(message, text: str, markup=None) -> None:
    try:
        await message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except TelegramError as e:
        log.debug("edit_text xatosi: %s", e)


async def safe_delete(message) -> None:
    try:
        await message.delete()
    except TelegramError as e:
        log.debug("delete xatosi: %s", e)


async def notify_admin(context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    if not ADMIN_ID:
        return
    try:
        await context.bot.send_message(ADMIN_ID, text[:3500])
    except TelegramError:
        pass


# ───────────────────────────── YUKLASH (yt-dlp) ─────────────────────────────


class TooBigError(Exception):
    pass


class TooLongError(Exception):
    def __init__(self, minutes: int):
        super().__init__(f"too long (> {minutes} min)")
        self.minutes = minutes


class LiveError(Exception):
    pass


# yt-dlp ichidagi "to'xtatish" istisnosi — shu bois u to'g'ri o'tib ketadi
_CancelBase = getattr(yt_dlp.utils, "DownloadCancelled", Exception)


class JobCancelled(_CancelBase):  # type: ignore[misc, valid-type]
    pass


class Job:
    """Foydalanuvchining joriy yuklash jarayoni."""

    def __init__(self, kind: str):
        self.kind = kind
        self.cancel = threading.Event()
        self.progress = 0
        self.stage = "download"  # download | upload
        self.task: asyncio.Task | None = None


JOBS: dict[int, Job] = {}


def base_opts() -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "restrictfilenames": True,
        "geo_bypass": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 3,
        "cachedir": str(BASE_DIR / ".cache"),
    }
    if COOKIES_FILE.exists():
        opts["cookiefile"] = str(COOKIES_FILE)
    if PROXY_URL:
        opts["proxy"] = PROXY_URL
    return opts


def search_blocking(query: str, limit: int = SEARCH_LIMIT) -> list[dict]:
    opts = base_opts()
    opts.update({"extract_flat": "in_playlist", "skip_download": True})
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    results = []
    for e in (info or {}).get("entries") or []:
        if not e or not e.get("id"):
            continue
        results.append(
            {
                "id": e["id"],
                "title": e.get("title") or "—",
                "duration": e.get("duration"),
            }
        )
    return results


def probe(url: str) -> dict:
    opts = base_opts()
    opts["skip_download"] = True
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info and info.get("entries"):
        entries = [e for e in info["entries"] if e]
        info = entries[0] if entries else None
    if not info:
        raise yt_dlp.utils.DownloadError("Video unavailable (no info)")
    return info


def find_output(workdir: Path) -> Path | None:
    files = [
        p
        for p in workdir.iterdir()
        if p.is_file() and p.suffix.lower() not in SKIP_SUFFIXES and ".part" not in p.name
    ]
    return max(files, key=lambda p: p.stat().st_size) if files else None


def clean_dir(workdir: Path) -> None:
    for p in workdir.iterdir():
        try:
            p.unlink() if p.is_file() else shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def video_format(height: int) -> str:
    if HAS_FFMPEG:
        return (
            f"bv*[height<={height}][vcodec^=avc]+ba[ext=m4a]/b[height<={height}][ext=mp4]/"
            f"bv*[height<={height}]+ba/b[height<={height}]/b"
        )
    return f"b[height<={height}][ext=mp4]/b[height<={height}]/b"


def download_media(url: str, kind: str, job: Job, workdir: Path) -> dict:
    """Bu funksiya alohida oqimda ishlaydi (asyncio.to_thread)."""

    def hook(d: dict) -> None:
        if job.cancel.is_set():
            raise JobCancelled("cancelled")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            if total:
                job.progress = max(0, min(99, int(done * 100 / total)))

    info = probe(url)
    if job.cancel.is_set():
        raise JobCancelled("cancelled")
    if info.get("is_live"):
        raise LiveError()

    duration = info.get("duration") or 0
    limit_min = MAX_AUDIO_MIN if kind == "music" else MAX_VIDEO_MIN
    if duration and duration > limit_min * 60:
        raise TooLongError(limit_min)

    target = info.get("webpage_url") or info.get("original_url") or url
    title = info.get("track") or info.get("title") or "file"
    performer = info.get("artist") or info.get("uploader") or info.get("channel") or ""
    performer = re.sub(r"\s*-\s*Topic$", "", performer)

    if kind == "music":
        attempts = [{"format": "bestaudio[ext=m4a]/bestaudio/best"}]
        if HAS_FFMPEG:
            attempts[0]["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
            ]
    else:
        attempts = [{"format": video_format(h), "merge_output_format": "mp4"} for h in (720, 480, 360)]

    for extra in attempts:
        clean_dir(workdir)
        job.progress = 0
        opts = base_opts()
        opts.update(extra)
        opts["outtmpl"] = str(workdir / "%(id)s.%(ext)s")
        opts["progress_hooks"] = [hook]
        opts["postprocessor_hooks"] = [hook]
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(target, download=True)

        if job.cancel.is_set():
            raise JobCancelled("cancelled")
        path = find_output(workdir)
        if path is None:
            raise RuntimeError("Yuklangan fayl topilmadi")
        if path.stat().st_size <= MAX_UPLOAD:
            return {
                "path": path,
                "title": title,
                "performer": performer,
                "duration": info.get("duration"),
                "width": info.get("width"),
                "height": info.get("height"),
                "url": target,
            }
    raise TooBigError()


def classify_error(message: str) -> str:
    s = (message or "").lower()
    if "sign in to confirm" in s or ("confirm" in s and "not a bot" in s):
        return "blocked"
    if "unsupported url" in s:
        return "bad_link"
    if "requested format" in s:
        return "error"
    if any(k in s for k in ("private video", "members-only", "age-restricted", "confirm your age", "login required", "sign in", "log in")):
        return "login"
    if any(k in s for k in ("video unavailable", "not available", "has been removed", "does not exist", "no video could be found", "404")):
        return "unavailable"
    if "is live" in s or "live event" in s:
        return "live"
    return "error"


def explain_error(e: Exception) -> tuple[str, dict]:
    if isinstance(e, TooBigError):
        return "too_big", {}
    if isinstance(e, TooLongError):
        return "too_long", {"m": e.minutes}
    if isinstance(e, LiveError):
        return "live", {}
    if isinstance(e, yt_dlp.utils.DownloadError):
        return classify_error(str(e)), {}
    return "error", {}


# ───────────────────────────── JARAYONNI BOSHQARISH ─────────────────────────────


async def progress_updater(status, job: Job, lang: str) -> None:
    last = ""
    try:
        while True:
            await asyncio.sleep(3)
            text = t(lang, "downloading_pct", pct=job.progress) if job.progress else t(lang, "downloading")
            if text != last:
                await safe_edit(status, text, stop_inline(lang))
                last = text
    except asyncio.CancelledError:
        return


async def send_result(context: ContextTypes.DEFAULT_TYPE, chat_id: int, kind: str, res: dict) -> None:
    path: Path = res["path"]
    filename = safe_filename(res["title"]) + path.suffix
    bot_username = context.bot.username or "Pleyist_bot"
    caption = f"{'🎵' if kind == 'music' else '🎬'} {esc(shorten(res['title'], 200))}\n\n@{bot_username}"
    duration = int(res["duration"]) if res.get("duration") else None
    common = dict(
        chat_id=chat_id,
        caption=caption,
        parse_mode=ParseMode.HTML,
        read_timeout=600,
        write_timeout=600,
        connect_timeout=30,
        pool_timeout=30,
    )
    with open(path, "rb") as f:
        if kind == "music":
            await context.bot.send_audio(
                audio=f,
                title=shorten(res["title"], 100),
                performer=shorten(res["performer"], 100) or None,
                duration=duration,
                filename=filename,
                **common,
            )
        elif path.suffix.lower() == ".mp4":
            await context.bot.send_video(
                video=f,
                duration=duration,
                width=res.get("width"),
                height=res.get("height"),
                supports_streaming=True,
                filename=filename,
                **common,
            )
        else:
            await context.bot.send_document(document=f, filename=filename, **common)


async def run_job(
    context: ContextTypes.DEFAULT_TYPE,
    job: Job,
    chat_id: int,
    user_id: int,
    lang: str,
    url: str,
    kind: str,
    status,
) -> None:
    workdir = DOWNLOAD_DIR / f"{user_id}_{uuid.uuid4().hex[:8]}"
    workdir.mkdir(parents=True, exist_ok=True)
    updater = asyncio.create_task(progress_updater(status, job, lang))
    try:
        job.stage = "download"
        res = await asyncio.to_thread(download_media, url, kind, job, workdir)
        if job.cancel.is_set():
            raise JobCancelled("cancelled")

        updater.cancel()
        job.stage = "upload"
        await safe_edit(status, t(lang, "uploading"), stop_inline(lang))
        try:
            await context.bot.send_chat_action(
                chat_id, ChatAction.UPLOAD_VOICE if kind == "music" else ChatAction.UPLOAD_VIDEO
            )
        except TelegramError:
            pass
        await send_result(context, chat_id, kind, res)

        add_history(user_id, kind, res["title"], res["url"])
        await safe_delete(status)

    except asyncio.CancelledError:
        if not job.cancel.is_set():
            raise  # bot o'chirilyapti — o'z holiga qo'yamiz
        await safe_delete(status)
    except Exception as e:  # noqa: BLE001
        if job.cancel.is_set() or isinstance(e, JobCancelled):
            await safe_delete(status)
        else:
            key, kw = explain_error(e)
            if key == "error":
                log.exception("Yuklashda kutilmagan xato (%s)", url)
                await notify_admin(context, f"⚠️ Xato ({kind})\n{url}\n{type(e).__name__}: {e}")
            else:
                log.warning("Yuklash bajarilmadi [%s]: %s", key, e)
            await safe_edit(status, t(lang, key, **kw))
    finally:
        updater.cancel()
        if JOBS.get(user_id) is job:
            del JOBS[user_id]
        shutil.rmtree(workdir, ignore_errors=True)


async def start_download(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int, lang: str, url: str, kind: str
) -> None:
    if user_id in JOBS:
        await context.bot.send_message(chat_id, t(lang, "busy"))
        return
    job = Job(kind)
    JOBS[user_id] = job  # await dan oldin band qilamiz — poyga holatlarining oldini oladi
    try:
        status = await context.bot.send_message(chat_id, t(lang, "downloading"), reply_markup=stop_inline(lang))
    except Exception:
        JOBS.pop(user_id, None)
        raise
    job.task = asyncio.create_task(run_job(context, job, chat_id, user_id, lang, url, kind, status))


async def do_stop(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int, lang: str) -> None:
    job = JOBS.get(user_id)
    if job is None:
        await context.bot.send_message(chat_id, t(lang, "no_job"))
        return
    job.cancel.set()
    if job.stage == "upload" and job.task and not job.task.done():
        job.task.cancel()
    await context.bot.send_message(chat_id, t(lang, "stopped"))


# ───────────────────────────── BUYRUQLAR ─────────────────────────────


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    context.user_data.pop("mode", None)
    await update.effective_message.reply_text(
        t(lang, "start", name=esc(user.first_name or "👤")),
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(lang),
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    await update.effective_message.reply_text(
        t(lang, "help"), parse_mode=ParseMode.HTML, reply_markup=main_keyboard(lang)
    )


async def cmd_music(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    query = " ".join(context.args or []).strip()
    if query:
        await do_search(update, context, query, lang)
        return
    context.user_data["mode"] = "music"
    await update.effective_message.reply_text(t(lang, "ask_music"), reply_markup=main_keyboard(lang))


async def cmd_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    args = " ".join(context.args or [])
    m = URL_RE.search(args)
    if m:
        await start_download(
            context, update.effective_chat.id, user.id, lang, m.group(0).rstrip(".,)"), "video"
        )
        return
    context.user_data["mode"] = "video"
    await update.effective_message.reply_text(t(lang, "ask_video"), reply_markup=main_keyboard(lang))


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    rows = db_query(
        "SELECT kind, title, url FROM history WHERE user_id=? ORDER BY id DESC LIMIT 10", (user.id,)
    )
    if not rows:
        await update.effective_message.reply_text(t(lang, "history_empty"))
        return
    lines = []
    for i, (kind, title, url) in enumerate(rows, 1):
        icon = "🎵" if kind == "music" else "🎬"
        lines.append(f'{i}. {icon} <a href="{esc(url or "")}">{esc(shorten(title or "—", 60))}</a>')
    await update.effective_message.reply_text(
        t(lang, "history_title") + "\n\n" + "\n".join(lines),
        parse_mode=ParseMode.HTML,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


async def cmd_lang(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    touch_user(user)
    lang = get_lang(user.id)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(name, callback_data=f"lang:{code}")] for code, name in LANGS.items()])
    await update.effective_message.reply_text(t(lang, "lang_choose"), reply_markup=kb)


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    lang = get_lang(user.id)
    context.user_data.pop("mode", None)
    await do_stop(context, update.effective_chat.id, user.id, lang)


# ───────────────────────────── QIDIRUV ─────────────────────────────


async def do_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str, lang: str) -> None:
    query = query.strip()[:200]
    context.user_data.pop("mode", None)
    wait = await update.effective_message.reply_text(t(lang, "searching"))
    try:
        results = await asyncio.wait_for(asyncio.to_thread(search_blocking, query), timeout=60)
    except Exception as e:  # noqa: BLE001
        log.warning("Qidiruvda xato (%r): %s", query, e)
        await safe_edit(wait, t(lang, "error"))
        return
    if not results:
        await safe_edit(wait, t(lang, "no_results"))
        return
    items = "\n".join(
        f"{i}. {esc(shorten(r['title'], 70))} — <i>{fmt_duration(r['duration'])}</i>"
        for i, r in enumerate(results, 1)
    )
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton(str(i), callback_data=f"m:{r['id']}") for i, r in enumerate(results, 1)]]
    )
    await safe_edit(wait, t(lang, "results", query=esc(query), items=items), kb)


# ───────────────────────────── MATN VA TUGMALAR ─────────────────────────────


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    user = update.effective_user
    if msg is None or user is None or not msg.text:
        return
    touch_user(user)
    lang = get_lang(user.id)
    text = msg.text.strip()

    action = BUTTON_ACTIONS.get(text)
    if action == "stop":
        context.user_data.pop("mode", None)
        await do_stop(context, update.effective_chat.id, user.id, lang)
        return
    if action == "music":
        await cmd_music(update, context)
        return
    if action == "video":
        await cmd_video(update, context)
        return
    if action == "history":
        await cmd_history(update, context)
        return
    if action == "lang":
        await cmd_lang(update, context)
        return

    mode = context.user_data.get("mode")
    m = URL_RE.search(text)
    if m:
        context.user_data.pop("mode", None)
        kind = "music" if mode == "music" else "video"
        await start_download(context, update.effective_chat.id, user.id, lang, m.group(0).rstrip(".,)"), kind)
        return

    if mode == "video":
        await msg.reply_text(t(lang, "ask_video"))
        return
    await do_search(update, context, text, lang)


async def cb_music(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    user = q.from_user
    lang = get_lang(user.id)
    vid = (q.data or "").split(":", 1)[-1]
    if not VIDEO_ID_RE.fullmatch(vid):
        await q.answer()
        return
    if user.id in JOBS:
        await q.answer(t(lang, "busy"), show_alert=True)
        return
    await q.answer()
    await start_download(
        context, update.effective_chat.id, user.id, lang, f"https://www.youtube.com/watch?v={vid}", "music"
    )


async def cb_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    lang = get_lang(q.from_user.id)
    await q.answer()
    await do_stop(context, update.effective_chat.id, q.from_user.id, lang)


async def cb_lang(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    code = (q.data or "").split(":", 1)[-1]
    if code not in LANGS:
        await q.answer()
        return
    set_lang(q.from_user.id, code)
    await q.answer()
    if q.message:
        await safe_delete(q.message)
    await context.bot.send_message(update.effective_chat.id, t(code, "lang_set"), reply_markup=main_keyboard(code))


# ───────────────────────────── XATOLARNI USHLASH ─────────────────────────────


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    err = context.error
    if isinstance(err, Conflict):
        log.error("CONFLICT: bot boshqa joyda ham ishlayapti. Faqat bitta nusxa ishlashi kerak!")
        return
    if isinstance(err, NetworkError):  # TimedOut ham shu yerga kiradi — vaqtinchalik
        log.warning("Tarmoq xatosi: %s", err)
        return
    log.error("Ushlanmagan xato:", exc_info=err)
    await notify_admin(context, f"⚠️ Ushlanmagan xato:\n{type(err).__name__}: {err}")
    if isinstance(update, Update) and update.effective_chat and update.effective_user:
        try:
            lang = get_lang(update.effective_user.id)
            await context.bot.send_message(update.effective_chat.id, t(lang, "error"))
        except TelegramError:
            pass


async def post_init(app: Application) -> None:
    try:
        await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS["default"].items()])
        for code in ("uz", "ru"):
            await app.bot.set_my_commands(
                [BotCommand(c, d) for c, d in COMMANDS[code].items()], language_code=code
            )
    except TelegramError as e:
        log.warning("Buyruqlar menyusini o'rnatib bo'lmadi: %s", e)
    me = await app.bot.get_me()
    log.info("Bot ishga tushdi: @%s | ffmpeg: %s | cookies: %s", me.username, HAS_FFMPEG, COOKIES_FILE.exists())


def main() -> None:
    if ":" not in BOT_TOKEN:
        print("XATO: BOT_TOKEN topilmadi. Uni muhit o'zgaruvchisi sifatida bering yoki bot.py ichiga yozing.")
        sys.exit(1)

    shutil.rmtree(DOWNLOAD_DIR, ignore_errors=True)  # oldingi ishdan qolgan fayllarni tozalaymiz
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    init_db()

    builder = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)  # yuklash paytida /stop ishlashi uchun shart
        .connect_timeout(30)
        .read_timeout(60)
        .write_timeout(120)
        .pool_timeout(30)
        .post_init(post_init)
    )
    app = builder.build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("music", cmd_music))
    app.add_handler(CommandHandler("video", cmd_video))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("lang", cmd_lang))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CallbackQueryHandler(cb_music, pattern=r"^m:"))
    app.add_handler(CallbackQueryHandler(cb_stop, pattern=r"^stop$"))
    app.add_handler(CallbackQueryHandler(cb_lang, pattern=r"^lang:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    app.run_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=True)


if __name__ == "__main__":
    main()
