#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🎵 Videosaved bot (@Pleyist_bot) — musiqa qidirish va video yuklash boti
=========================================================================

Buyruqlar:
    /start   – Botni boshlash
    /music   – Musiqa qidirish
    /video   – Video yuklash
    /history – Tarix
    /lang    – Tilni almashtirish
    /help    – Yordam
    /stop    – Jarayonni to'xtatish

Yashirin (faqat egasi uchun):
    /id      – Telegram ID ingizni ko'rsatadi
    /diag    – server diagnostikasi (ADMIN_IDS ga yozilgan foydalanuvchilar uchun)

Ishga tushirish:
    1) pip install -r requirements.txt
    2) BOT_TOKEN ni o'rnating:
         - muhit o'zgaruvchisi:  BOT_TOKEN=123456:ABC...   yoki
         - pastdagi BOT_TOKEN qatoriga to'g'ridan-to'g'ri yozing
    3) python bot.py

Ixtiyoriy sozlamalar (muhit o'zgaruvchilari):
    ADMIN_IDS=123456789     – xatolar haqida shu ID ga xabar keladi, /diag ishlaydi
    PROXY_URL=http://...    – yuklashlar uchun proxy (server IP si bloklangan bo'lsa)
    TELEGRAM_PROXY=http://… – Telegram API ga ulanish uchun proxy
    ALLOW_GENERIC_SITES=0   – faqat mashhur saytlarga ruxsat (standart: 1 – hamma saytga)
    cookies.txt             – bot.py yoniga qo'ying (Instagram/YouTube login talab qilsa)

Muhim:
    • Bitta token bilan faqat BITTA bot nusxasi ishlashi kerak (eski botni to'xtating).
    • yt-dlp ni muntazam yangilang:  pip install -U "yt-dlp[default]"
"""
from __future__ import annotations

import sys

if sys.version_info < (3, 9):
    raise SystemExit("❌ Python 3.9 yoki yangiroq kerak (tavsiya: 3.11+).")

import asyncio
import functools
import html
import ipaddress
import logging
import math
import os
import platform
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit

try:
    import yt_dlp
    from yt_dlp.utils import DownloadError

    try:
        from yt_dlp.utils import DownloadCancelled
    except ImportError:  # eski yt-dlp versiyalari uchun zaxira

        class DownloadCancelled(Exception):  # type: ignore[no-redef]
            """yt-dlp da DownloadCancelled bo'lmasa ishlatiladi."""

    from aiogram import Bot, Dispatcher, F, Router
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.enums import ChatAction, ParseMode
    from aiogram.exceptions import (
        TelegramBadRequest,
        TelegramForbiddenError,
        TelegramNetworkError,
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
except ImportError as _err:  # kutubxona yo'q yoki versiyasi eski
    raise SystemExit(
        f"❌ Kutubxona topilmadi yoki versiyasi eski: {_err}\n"
        "   O'rnating:  pip install -U -r requirements.txt   (aiogram 3.x kerak)"
    )

try:
    from aiogram.client.default import DefaultBotProperties
except ImportError:  # aiogram < 3.7
    DefaultBotProperties = None  # type: ignore[assignment,misc]

try:
    from aiogram import __version__ as AIOGRAM_VERSION
except ImportError:  # pragma: no cover
    AIOGRAM_VERSION = "?"

try:
    from yt_dlp.version import __version__ as YTDLP_VERSION
except ImportError:  # pragma: no cover
    YTDLP_VERSION = "?"

# ======================================================================
#  SOZLAMALAR
# ======================================================================
BOT_VERSION = "2.0"
BASE_DIR = Path(__file__).resolve().parent

# 👇 Tokenni @BotFather dan oling va shu yerga yozing (yoki BOT_TOKEN muhit o'zgaruvchisiga qo'ying)
BOT_TOKEN = os.getenv("BOT_TOKEN", "BU_YERGA_BOT_TOKENINI_YOZING")

# Admin(lar): xatolar haqida xabar oladi va /diag dan foydalana oladi. Masalan: ADMIN_IDS=123456789
ADMIN_IDS = {int(x) for x in re.split(r"[,\s;]+", os.getenv("ADMIN_IDS", "")) if x.lstrip("-").isdigit()}

DB_PATH = Path(os.getenv("DB_PATH") or BASE_DIR / "bot.db")
TMP_ROOT = Path(os.getenv("TMP_DIR") or Path(tempfile.gettempdir()) / "videosaved_bot")
COOKIES_FILE = BASE_DIR / "cookies.txt"  # ixtiyoriy
PROXY = os.getenv("PROXY_URL") or None  # yuklashlar uchun (ixtiyoriy)
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY") or None  # Telegram API uchun (ixtiyoriy)
ALLOW_GENERIC = os.getenv("ALLOW_GENERIC_SITES", "1") != "0"  # YouTube/Instagram/... dan tashqari saytlar

MAX_UPLOAD_MB = 50  # Telegram Bot API: botdan yuboriladigan fayl limiti
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_DOWNLOAD_BYTES = MAX_UPLOAD_BYTES + 10 * 1024 * 1024  # shundan oshsa yuklash to'xtatiladi
MAX_INPUT_MB = 20  # Telegram Bot API: botga yuborilgan faylni yuklab olish limiti
MAX_INPUT_BYTES = MAX_INPUT_MB * 1024 * 1024
MAX_VIDEO_HEIGHT = 720  # video sifati (balandligi, piksel)
MAX_VIDEO_SECONDS = 60 * 60  # videoning maksimal davomiyligi
MIN_AUDIO_SECONDS = 30  # qidiruvda bundan qisqa natijalar (Shorts) ko'rsatilmaydi
MAX_AUDIO_SECONDS = 30 * 60  # musiqaning maksimal davomiyligi
MAX_PARALLEL_JOBS = 3  # bir vaqtda nechta yuklash ishlashi mumkin
DOWNLOAD_TIMEOUT = 15 * 60  # bitta yuklash uchun maksimal vaqt (soniya)
UPLOAD_TIMEOUT = 900  # Telegramga fayl yuklash uchun maksimal vaqt (soniya)
PROGRESS_INTERVAL = 2.5  # progress xabarini yangilash oralig'i (soniya)

SEARCH_TOTAL = 30  # YouTube'dan nechta natija olinadi
PAGE_SIZE = 10  # bir sahifada nechta natija
SEARCH_TTL = 60 * 60  # qidiruv natijalari xotirada saqlanish muddati
SEARCH_CACHE_MAX = 500

HISTORY_SHOW = 10  # /history da nechta yozuv ko'rsatiladi
HISTORY_KEEP = 50  # bazada har bir foydalanuvchi uchun nechta yozuv saqlanadi
CACHE_FILE_IDS = True  # bir marta yuborilgan faylni Telegram file_id orqali qayta ishlatish
ADMIN_NOTICE_COOLDOWN = 300  # bir xil xato haqida adminga qayta xabar yuborish oralig'i (soniya)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logging.getLogger("aiogram.event").setLevel(logging.WARNING)
log = logging.getLogger("videosaved")


def _extend_path() -> None:
    """pip bilan o'rnatilgan dasturlar (masalan deno) PATH da topilishi uchun."""
    extra = [str(Path(sys.executable).parent)]
    with suppress(Exception):
        extra.append(str(Path.home() / ".local" / "bin"))
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    for item in extra:
        if item not in parts:
            parts.append(item)
    os.environ["PATH"] = os.pathsep.join(parts)


_extend_path()


def find_ffmpeg() -> Optional[str]:
    """ffmpeg yo'lini topadi: FFMPEG_PATH -> PATH -> imageio-ffmpeg (pip)."""
    custom = os.getenv("FFMPEG_PATH")
    if custom:
        path = Path(custom)
        if path.is_dir():
            path = path / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if path.exists():
            return str(path)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return str(exe)
    except Exception:  # noqa: BLE001
        pass
    return None


def find_js_runtime() -> Optional[str]:
    """YouTube uchun kerak bo'ladigan JavaScript runtime (deno tavsiya etiladi)."""
    for name in ("deno", "node", "bun", "qjs"):
        path = shutil.which(name)
        if path:
            return f"{name} ({path})"
    return None


FFMPEG = find_ffmpeg()

# ======================================================================
#  MATNLAR (3 til: o'zbek, rus, ingliz)
# ======================================================================
DEFAULT_LANG = "uz"
LANGS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}

TEXTS: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------------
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
        "welcome": (
            "👋 Assalomu alaykum, <b>{name}</b>!\n\n"
            "Men musiqa topib beruvchi va video yuklovchi botman.\n\n"
            "🎵 <b>Musiqa</b> — qo'shiq yoki ijrochi nomini yozing\n"
            "🎬 <b>Video</b> — havola yuboring (Instagram, TikTok, YouTube va boshqalar)\n"
            "🎞 Videoni botga tashlasangiz, undan MP3 ajratib beraman\n\n"
            "Pastdagi tugmalardan foydalaning yoki /help ni bosing."
        ),
        "help": (
            "ℹ️ <b>Yordam</b>\n\n"
            "🎵 /music — musiqa qidirish. Qo'shiq nomini yozing va ro'yxatdan raqamni tanlang.\n"
            "🎬 /video — video yuklash. Havolani yuboring yoki videoni botga tashlang "
            "(undan MP3 ajratiladi, hajmi {input_limit} MB gacha).\n"
            "📜 /history — oxirgi yuklashlar. Raqamni bosib qayta yuklab olishingiz mumkin.\n"
            "🌐 /lang — tilni almashtirish.\n"
            "⏹️ /stop — joriy jarayonni to'xtatish.\n\n"
            "💡 Havolani buyruqsiz to'g'ridan-to'g'ri yuborsangiz ham bo'ladi.\n"
            "⚠️ Telegram botlari {limit} MB gacha bo'lgan fayllarni yubora oladi."
        ),
        "ask_music": "🎵 Qo'shiq yoki ijrochi nomini yozing.\n\nMasalan: <i>Gafur Armon</i>",
        "ask_video": "🎬 Video havolasini yuboring yoki videoni botga tashlang.",
        "send_link": "🔗 Iltimos, to'g'ri havola yuboring (https:// bilan boshlanadigan).",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "no_active": "Faol yuklash jarayoni yo'q.",
        "stopped": "⏹️ Jarayon to'xtatildi.",
        "busy": "⏳ Sizda faol jarayon bor. Tugashini kuting yoki /stop ni bosing.",
        "preparing": "⏳ Tayyorlanmoqda...",
        "downloading": "⏬ <b>Yuklanmoqda...</b>\n{bar} {percent}%",
        "processing": "⚙️ Qayta ishlanmoqda...",
        "uploading": "📤 Telegramga yuborilmoqda...",
        "extracting_audio": "🎞 Videodan audio ajratilmoqda...",
        "searching": "🔎 Qidirilmoqda...",
        "no_results": "😕 Hech narsa topilmadi. Boshqacha yozib ko'ring.",
        "results_title": "🔎 <b>{query}</b> bo'yicha natijalar ({page}/{pages}):",
        "search_expired": "⌛ Natijalar eskirgan. Qaytadan qidiring.",
        "too_big": "⚠️ Fayl hajmi ({size}) Telegram limiti ({limit} MB) dan katta. Qisqaroq video yoki musiqa tanlang.",
        "too_long": "⚠️ Bu material juda uzun. Qisqaroq variantini tanlang.",
        "live": "⚠️ Jonli efirlarni yuklab bo'lmaydi.",
        "unsupported_url": "❌ Bu havola qo'llab-quvvatlanmaydi.",
        "private": "🔒 Bu video yopiq yoki kirish (login) talab qiladi.",
        "unavailable": "🚫 Video mavjud emas yoki o'chirilgan.",
        "blocked": "⚠️ Manba hozir so'rovni rad etdi. Birozdan keyin qayta urinib ko'ring.",
        "no_media": "ℹ️ Bu havolada yuklab olinadigan video topilmadi.",
        "timeout": "⌛ Vaqt tugadi. Qayta urinib ko'ring.",
        "video_in_big": "⚠️ Video hajmi {limit} MB dan oshmasligi kerak.",
        "audio_failed": "❌ Videodan audio ajratib bo'lmadi (ovoz bo'lmasligi mumkin).",
        "need_ffmpeg": "⚠️ Serverda ffmpeg o'rnatilmagan, shuning uchun bu amalni bajarib bo'lmaydi.",
        "history_title": "📜 <b>Oxirgi yuklashlar:</b>",
        "history_hint": "Qayta yuklash uchun raqamni bosing.",
        "history_empty": "📭 Tarix hozircha bo'sh.",
        "history_cleared": "🗑 Tarix tozalandi.",
        "item_not_found": "❓ Bu yozuv topilmadi.",
        "lang_choose": "🌐 Tilni tanlang:",
        "lang_changed": "✅ Til o'zgartirildi: O'zbekcha",
        "unknown_command": "🤔 Noma'lum buyruq. Yordam: /help",
        "unsupported_content": "🤷 Qo'shiq nomi, havola yoki video yuboring. Yordam: /help",
    },
    # ------------------------------------------------------------------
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
        "welcome": (
            "👋 Здравствуйте, <b>{name}</b>!\n\n"
            "Я ищу музыку и скачиваю видео.\n\n"
            "🎵 <b>Музыка</b> — напишите название песни или исполнителя\n"
            "🎬 <b>Видео</b> — отправьте ссылку (Instagram, TikTok, YouTube и др.)\n"
            "🎞 Отправьте видео боту — я достану из него MP3\n\n"
            "Пользуйтесь кнопками ниже или нажмите /help."
        ),
        "help": (
            "ℹ️ <b>Помощь</b>\n\n"
            "🎵 /music — поиск музыки. Напишите название песни и выберите номер из списка.\n"
            "🎬 /video — скачать видео. Отправьте ссылку или пришлите видео боту "
            "(из него будет извлечён MP3, размер до {input_limit} МБ).\n"
            "📜 /history — последние загрузки. Нажмите номер, чтобы скачать снова.\n"
            "🌐 /lang — сменить язык.\n"
            "⏹️ /stop — остановить текущий процесс.\n\n"
            "💡 Ссылку можно просто отправить без команды.\n"
            "⚠️ Боты Telegram могут отправлять файлы до {limit} МБ."
        ),
        "ask_music": "🎵 Напишите название песни или имя исполнителя.\n\nНапример: <i>Gafur Armon</i>",
        "ask_video": "🎬 Отправьте ссылку на видео или пришлите видео боту.",
        "send_link": "🔗 Пожалуйста, отправьте корректную ссылку (начинающуюся с https://).",
        "error": "❌ Произошла ошибка. Попробуйте ещё раз.",
        "no_active": "Активных загрузок нет.",
        "stopped": "⏹️ Процесс остановлен.",
        "busy": "⏳ У вас уже есть активный процесс. Дождитесь завершения или нажмите /stop.",
        "preparing": "⏳ Подготовка...",
        "downloading": "⏬ <b>Загрузка...</b>\n{bar} {percent}%",
        "processing": "⚙️ Обработка...",
        "uploading": "📤 Отправка в Telegram...",
        "extracting_audio": "🎞 Извлекаю аудио из видео...",
        "searching": "🔎 Поиск...",
        "no_results": "😕 Ничего не найдено. Попробуйте изменить запрос.",
        "results_title": "🔎 Результаты по запросу <b>{query}</b> ({page}/{pages}):",
        "search_expired": "⌛ Результаты устарели. Повторите поиск.",
        "too_big": "⚠️ Размер файла ({size}) превышает лимит Telegram ({limit} МБ). Выберите более короткое видео или трек.",
        "too_long": "⚠️ Этот материал слишком длинный. Выберите более короткий.",
        "live": "⚠️ Прямые трансляции скачать нельзя.",
        "unsupported_url": "❌ Эта ссылка не поддерживается.",
        "private": "🔒 Это видео закрыто или требует входа в аккаунт.",
        "unavailable": "🚫 Видео недоступно или удалено.",
        "blocked": "⚠️ Источник сейчас отклонил запрос. Попробуйте чуть позже.",
        "no_media": "ℹ️ По этой ссылке не найдено видео для скачивания.",
        "timeout": "⌛ Время вышло. Попробуйте ещё раз.",
        "video_in_big": "⚠️ Размер видео не должен превышать {limit} МБ.",
        "audio_failed": "❌ Не удалось извлечь аудио из видео (возможно, в нём нет звука).",
        "need_ffmpeg": "⚠️ На сервере не установлен ffmpeg, поэтому это действие недоступно.",
        "history_title": "📜 <b>Последние загрузки:</b>",
        "history_hint": "Нажмите номер, чтобы скачать снова.",
        "history_empty": "📭 История пока пуста.",
        "history_cleared": "🗑 История очищена.",
        "item_not_found": "❓ Запись не найдена.",
        "lang_choose": "🌐 Выберите язык:",
        "lang_changed": "✅ Язык изменён: Русский",
        "unknown_command": "🤔 Неизвестная команда. Помощь: /help",
        "unsupported_content": "🤷 Отправьте название песни, ссылку или видео. Помощь: /help",
    },
    # ------------------------------------------------------------------
    "en": {
        "btn_music": "🎵 Search music",
        "btn_video": "🎬 Download video",
        "btn_history": "📜 History",
        "btn_lang": "🌐 Language",
        "btn_help": "❓ Help",
        "btn_stop": "⏹️ Stop",
        "btn_clear": "🗑 Clear history",
        "placeholder": "Song name or link...",
        "cmd_start": "Start the bot",
        "cmd_music": "Search music",
        "cmd_video": "Download video",
        "cmd_history": "History",
        "cmd_lang": "Change language",
        "cmd_help": "Help",
        "cmd_stop": "Stop current process",
        "welcome": (
            "👋 Hello, <b>{name}</b>!\n\n"
            "I find music and download videos.\n\n"
            "🎵 <b>Music</b> — type a song or artist name\n"
            "🎬 <b>Video</b> — send a link (Instagram, TikTok, YouTube and more)\n"
            "🎞 Send a video to the bot and I'll extract its MP3\n\n"
            "Use the buttons below or tap /help."
        ),
        "help": (
            "ℹ️ <b>Help</b>\n\n"
            "🎵 /music — search music. Type a song name and pick a number from the list.\n"
            "🎬 /video — download video. Send a link or drop a video to the bot "
            "(its MP3 will be extracted, up to {input_limit} MB).\n"
            "📜 /history — recent downloads. Tap a number to download again.\n"
            "🌐 /lang — change language.\n"
            "⏹️ /stop — stop the current process.\n\n"
            "💡 You can also just send a link without any command.\n"
            "⚠️ Telegram bots can send files up to {limit} MB."
        ),
        "ask_music": "🎵 Type a song or artist name.\n\nFor example: <i>Gafur Armon</i>",
        "ask_video": "🎬 Send a video link or drop a video to the bot.",
        "send_link": "🔗 Please send a valid link (starting with https://).",
        "error": "❌ Something went wrong. Please try again.",
        "no_active": "There is no active download.",
        "stopped": "⏹️ Process stopped.",
        "busy": "⏳ You already have an active process. Wait for it to finish or press /stop.",
        "preparing": "⏳ Preparing...",
        "downloading": "⏬ <b>Downloading...</b>\n{bar} {percent}%",
        "processing": "⚙️ Processing...",
        "uploading": "📤 Sending to Telegram...",
        "extracting_audio": "🎞 Extracting audio from the video...",
        "searching": "🔎 Searching...",
        "no_results": "😕 Nothing found. Try a different query.",
        "results_title": "🔎 Results for <b>{query}</b> ({page}/{pages}):",
        "search_expired": "⌛ These results have expired. Please search again.",
        "too_big": "⚠️ File size ({size}) exceeds the Telegram limit ({limit} MB). Choose a shorter video or track.",
        "too_long": "⚠️ This item is too long. Choose a shorter one.",
        "live": "⚠️ Live streams can't be downloaded.",
        "unsupported_url": "❌ This link is not supported.",
        "private": "🔒 This video is private or requires a login.",
        "unavailable": "🚫 The video is unavailable or has been removed.",
        "blocked": "⚠️ The source rejected the request. Please try again a bit later.",
        "no_media": "ℹ️ No downloadable video was found at this link.",
        "timeout": "⌛ Timed out. Please try again.",
        "video_in_big": "⚠️ The video must not exceed {limit} MB.",
        "audio_failed": "❌ Couldn't extract audio from the video (it may have no sound).",
        "need_ffmpeg": "⚠️ ffmpeg is not installed on the server, so this action is unavailable.",
        "history_title": "📜 <b>Recent downloads:</b>",
        "history_hint": "Tap a number to download again.",
        "history_empty": "📭 History is empty for now.",
        "history_cleared": "🗑 History cleared.",
        "item_not_found": "❓ This entry was not found.",
        "lang_choose": "🌐 Choose a language:",
        "lang_changed": "✅ Language changed: English",
        "unknown_command": "🤔 Unknown command. Help: /help",
        "unsupported_content": "🤷 Send a song name, a link or a video. Help: /help",
    },
}


def t(lang: str, key: str, **kwargs: Any) -> str:
    """Matnni tanlangan tilda qaytaradi (topilmasa o'zbekcha)."""
    text = TEXTS.get(lang, TEXTS[DEFAULT_LANG]).get(key) or TEXTS[DEFAULT_LANG][key]
    return text.format(**kwargs) if kwargs else text


def norm_label(text: Optional[str]) -> str:
    """Tugma matnini solishtirish uchun tozalaydi (emoji variatsiya belgisi va bo'shliqlar)."""
    return " ".join((text or "").replace("\ufe0f", "").split())


def _labels(key: str) -> set[str]:
    """Barcha tillardagi tugma matnlari (tugma bosilganini aniqlash uchun)."""
    return {norm_label(TEXTS[code][key]) for code in TEXTS}


BTN_MUSIC = _labels("btn_music")
BTN_VIDEO = _labels("btn_video")
BTN_HISTORY = _labels("btn_history")
BTN_LANG = _labels("btn_lang")
BTN_HELP = _labels("btn_help")
BTN_STOP = _labels("btn_stop")

# ======================================================================
#  YORDAMCHI FUNKSIYALAR
# ======================================================================
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
BARE_URL_RE = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}/\S+$", re.IGNORECASE)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

MEDIA_EXTS = {
    ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi",
    ".mp3", ".m4a", ".aac", ".opus", ".ogg", ".oga", ".wav", ".flac",
}  # fmt: skip
VIDEO_SEND_EXTS = {".mp4", ".m4v", ".mov"}  # send_video bilan yuboriladiganlar
AUDIO_SEND_EXTS = {".mp3", ".m4a"}  # send_audio bilan yuboriladiganlar


def esc(value: Any) -> str:
    """HTML parse_mode uchun matnni xavfsiz qiladi."""
    return html.escape(str(value or ""), quote=False)


def shorten(text: Any, limit: int = 60) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def fmt_duration(seconds: Any) -> str:
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def fmt_size(num: float) -> str:
    for unit in ("B", "KB", "MB"):
        if num < 1024:
            return f"{int(num)} B" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def progress_bar(percent: float, width: int = 10) -> str:
    filled = max(0, min(width, int(round(percent / 100 * width))))
    return "▰" * filled + "▱" * (width - filled)


def safe_filename(name: str, default: str = "file", limit: int = 80) -> str:
    name = _BAD_FILENAME_CHARS.sub("", name or "").strip(" .")
    return name[:limit].strip() or default


def extract_url(text: str) -> Optional[str]:
    match = URL_RE.search(text or "")
    return match.group(0).rstrip(".,;:!?)]}") if match else None


def url_from_message(message: Message) -> Optional[str]:
    """Xabardan havolani oladi (matn ichidagi, yashirin yoki https:// siz yozilgan)."""
    for entity in message.entities or []:
        if entity.type == "text_link" and entity.url:
            return entity.url
    text = (message.text or "").strip()
    url = extract_url(text)
    if url:
        return url
    if BARE_URL_RE.match(text):  # masalan: instagram.com/reel/abc
        return "https://" + text
    return None


def is_public_url(url: str) -> bool:
    """Ichki tarmoq manzillariga (localhost, 192.168.x.x ...) so'rov yuborilishini oldini oladi."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme not in ("http", "https") or not host:
            return False
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                addresses = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)]
            except OSError:
                return True  # DNS ishlamayapti: yt-dlp o'zi xatoni qaytaradi
        return all(addr.is_global for addr in addresses)
    except Exception:  # noqa: BLE001
        return False


def first_entry(info: dict) -> dict:
    """Playlist bo'lsa birinchi elementni, aks holda o'zini qaytaradi."""
    for entry in info.get("entries") or []:
        if entry:
            return entry
    return info


def entry_title(entry: dict, default: str = "Video") -> str:
    return (entry.get("track") or entry.get("title") or "").strip() or default


def audio_meta(entry: dict) -> tuple[str, str]:
    """(ijrochi, nom) juftligini qaytaradi."""
    title = (entry.get("track") or entry.get("title") or "Audio").strip()
    performer = (entry.get("artist") or entry.get("creator") or "").strip()
    if not performer and " - " in title:
        left, right = title.split(" - ", 1)
        performer, title = left.strip(), right.strip()
    if not performer:
        performer = (entry.get("uploader") or entry.get("channel") or "").replace(" - Topic", "").strip()
    return performer[:100], (title or "Audio")[:100]


def media_dims(entry: dict) -> tuple[Optional[int], Optional[int]]:
    download = (entry.get("requested_downloads") or [{}])[0]
    width = int(download.get("width") or entry.get("width") or 0) or None
    height = int(download.get("height") or entry.get("height") or 0) or None
    return width, height


def find_output_file(workdir: Path, entry: dict) -> Optional[Path]:
    """Yuklangan fayl yo'lini topadi."""
    for item in entry.get("requested_downloads") or []:
        path = item.get("filepath")
        if path and Path(path).is_file():
            return Path(path)
    candidates = [p for p in workdir.iterdir() if p.is_file() and p.suffix.lower() in MEDIA_EXTS]
    return max(candidates, key=lambda p: p.stat().st_size) if candidates else None


def estimate_size(info: dict) -> int:
    """yt-dlp ma'lumotidan fayl hajmini (taxminan) aniqlaydi; noma'lum bo'lsa 0."""
    size = info.get("filesize") or info.get("filesize_approx")
    if size:
        return int(size)
    parts = [f.get("filesize") or f.get("filesize_approx") for f in info.get("requested_formats") or []]
    return int(sum(parts)) if parts and all(parts) else 0


def classify_error(message: str) -> str:
    """yt-dlp xato matnini foydalanuvchiga tushunarli matn kalitiga aylantiradi."""
    m = (message or "").lower()
    if any(s in m for s in ("not a bot", "ip address is blocked", "http error 429", "too many requests")):
        return "blocked"
    if "unsupported url" in m or "no suitable infoextractor" in m:
        return "unsupported_url"
    if "requested format is not available" in m:
        return "error"
    if any(
        s in m
        for s in (
            "login required", "log in", "sign in", "private", "cookies",
            "confirm your age", "age-restricted", "members-only", "rate-limit reached",
        )
    ):  # fmt: skip
        return "private"
    if any(s in m for s in ("no video formats found", "no video could be found", "there is no video")):
        return "no_media"
    if any(
        s in m
        for s in (
            "video unavailable", "not available", "unavailable",
            "has been removed", "deleted", "does not exist", "http error 404",
        )
    ):  # fmt: skip
        return "unavailable"
    if "ffmpeg" in m or "ffprobe" in m:
        return "need_ffmpeg"
    return "error"


def parse_search_entries(entries: list) -> list[dict]:
    """YouTube qidiruv natijalaridan musiqaga mos bo'lganlarini ajratib oladi."""
    found: list[dict] = []
    seen: set[str] = set()
    for entry in entries or []:
        if not entry:
            continue
        video_id = entry.get("id") or ""
        if not VIDEO_ID_RE.match(video_id) or video_id in seen:
            continue
        if entry.get("is_live") or entry.get("live_status") in ("is_live", "is_upcoming"):
            continue
        duration = entry.get("duration")
        if duration:  # davomiyligi ma'lum bo'lsa filtrlaymiz; noma'lum bo'lsa ham ko'rsatamiz
            if duration > MAX_AUDIO_SECONDS or duration < MIN_AUDIO_SECONDS:
                continue
            duration = int(duration)
        else:
            duration = 0
        seen.add(video_id)
        found.append({"id": video_id, "title": entry.get("title") or "—", "duration": duration})
    return found


# ======================================================================
#  MA'LUMOTLAR BAZASI (SQLite)
# ======================================================================
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    lang       TEXT    NOT NULL DEFAULT 'uz',
    username   TEXT,
    first_name TEXT,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    kind       TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    url        TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_user ON history (user_id, id DESC);
CREATE TABLE IF NOT EXISTS files (
    url        TEXT    NOT NULL,
    kind       TEXT    NOT NULL,
    media      TEXT    NOT NULL,
    file_id    TEXT    NOT NULL,
    title      TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (url, kind)
);
"""


class Database:
    """Oddiy va xavfsiz SQLite o'rami (threadlar orasida lock bilan)."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._lang_cache: dict[int, str] = {}
        self.path = path
        try:
            self._conn = self._open(path)
        except sqlite3.OperationalError:  # papka faqat o'qish uchun bo'lsa
            fallback = Path(tempfile.gettempdir()) / "videosaved_bot.db"
            log.warning("Bazani %s ga yozib bo'lmadi, %s ishlatiladi", path, fallback)
            self.path = fallback
            self._conn = self._open(fallback)

    @staticmethod
    def _open(path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(path), check_same_thread=False)
        conn.executescript(SCHEMA)
        conn.commit()
        conn.row_factory = sqlite3.Row
        return conn

    def _run(self, sql: str, params: tuple = (), fetch: Optional[str] = None) -> Any:
        with self._lock:
            cur = self._conn.execute(sql, params)
            result = None
            if fetch == "one":
                result = cur.fetchone()
            elif fetch == "all":
                result = cur.fetchall()
            self._conn.commit()
            return result

    # --- foydalanuvchilar -------------------------------------------------
    async def ensure_user(self, user_id: int, username: Optional[str], first_name: Optional[str]) -> None:
        def work() -> None:
            with self._lock:
                self._conn.execute(
                    "INSERT OR IGNORE INTO users (user_id, created_at) VALUES (?, ?)",
                    (user_id, int(time.time())),
                )
                self._conn.execute(
                    "UPDATE users SET username = ?, first_name = ? WHERE user_id = ?",
                    (username, first_name, user_id),
                )
                self._conn.commit()

        await asyncio.to_thread(work)

    async def get_lang(self, user_id: int) -> str:
        if user_id in self._lang_cache:
            return self._lang_cache[user_id]
        row = await asyncio.to_thread(self._run, "SELECT lang FROM users WHERE user_id = ?", (user_id,), "one")
        lang = row["lang"] if row and row["lang"] in TEXTS else DEFAULT_LANG
        self._lang_cache[user_id] = lang
        return lang

    async def set_lang(self, user_id: int, lang: str) -> None:
        self._lang_cache[user_id] = lang

        def work() -> None:
            with self._lock:
                self._conn.execute(
                    "INSERT OR IGNORE INTO users (user_id, created_at) VALUES (?, ?)",
                    (user_id, int(time.time())),
                )
                self._conn.execute("UPDATE users SET lang = ? WHERE user_id = ?", (lang, user_id))
                self._conn.commit()

        await asyncio.to_thread(work)

    async def count(self, table: str) -> int:
        assert table in ("users", "history", "files")
        row = await asyncio.to_thread(self._run, f"SELECT COUNT(*) AS c FROM {table}", (), "one")
        return int(row["c"]) if row else 0

    # --- tarix ------------------------------------------------------------
    async def add_history(self, user_id: int, kind: str, title: str, url: Optional[str]) -> None:
        def work() -> None:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO history (user_id, kind, title, url, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, kind, title[:200], url, int(time.time())),
                )
                self._conn.execute(
                    "DELETE FROM history WHERE user_id = ? AND id NOT IN "
                    "(SELECT id FROM history WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
                    (user_id, user_id, HISTORY_KEEP),
                )
                self._conn.commit()

        await asyncio.to_thread(work)

    async def get_history(self, user_id: int, limit: int = HISTORY_SHOW) -> list[sqlite3.Row]:
        return await asyncio.to_thread(
            self._run,
            "SELECT id, kind, title, url FROM history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
            "all",
        )

    async def get_history_item(self, user_id: int, item_id: int) -> Optional[sqlite3.Row]:
        return await asyncio.to_thread(
            self._run,
            "SELECT id, kind, title, url FROM history WHERE id = ? AND user_id = ?",
            (item_id, user_id),
            "one",
        )

    async def clear_history(self, user_id: int) -> None:
        await asyncio.to_thread(self._run, "DELETE FROM history WHERE user_id = ?", (user_id,))

    # --- yuborilgan fayllar keshi (Telegram file_id) ----------------------
    async def get_file(self, url: str, kind: str) -> Optional[sqlite3.Row]:
        return await asyncio.to_thread(
            self._run,
            "SELECT media, file_id, title FROM files WHERE url = ? AND kind = ?",
            (url, kind),
            "one",
        )

    async def put_file(self, url: str, kind: str, media: str, file_id: str, title: str) -> None:
        await asyncio.to_thread(
            self._run,
            "INSERT OR REPLACE INTO files (url, kind, media, file_id, title, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (url, kind, media, file_id, title[:200], int(time.time())),
        )

    async def drop_file(self, url: str, kind: str) -> None:
        await asyncio.to_thread(self._run, "DELETE FROM files WHERE url = ? AND kind = ?", (url, kind))


db: Optional[Database] = None  # main() ichida yaratiladi

# ======================================================================
#  JARAYONLAR (yuklashlar) HOLATI
# ======================================================================


class Runtime:
    bot_username: str = "bot"
    sem: Optional[asyncio.Semaphore] = None
    bot: Optional[Bot] = None


RT = Runtime()
YTDLP_POOL = ThreadPoolExecutor(max_workers=MAX_PARALLEL_JOBS + 4, thread_name_prefix="ytdlp")


class JobCancelled(Exception):
    """Foydalanuvchi jarayonni to'xtatdi."""


class JobAbort(Exception):
    """Jarayonni foydalanuvchiga ko'rsatiladigan xabar bilan to'xtatish."""

    def __init__(self, key: str, **fmt: Any) -> None:
        super().__init__(key)
        self.key = key
        self.fmt = fmt


@dataclass
class Job:
    user_id: int
    chat_id: int
    lang: str
    kind: str  # "video" | "audio" | "convert"
    phase: str = "preparing"
    url: str = ""
    percent: float = 0.0
    streams_done: int = 0
    bytes_prev: int = 0
    status_id: Optional[int] = None
    workdir: Optional[Path] = None
    reject_reason: Optional[str] = None
    reject_size: int = 0
    cancel_event: threading.Event = field(default_factory=threading.Event)
    process: Optional[asyncio.subprocess.Process] = None
    io_task: Optional[asyncio.Future] = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        self.cancel_event.set()
        if self.io_task is not None and not self.io_task.done():
            self.io_task.cancel()
        if self.process is not None and self.process.returncode is None:
            with suppress(ProcessLookupError):
                self.process.kill()


ACTIVE_JOBS: dict[int, Job] = {}  # user_id -> faol jarayon


@dataclass
class SearchState:
    query: str
    results: list[dict]
    created: float = field(default_factory=time.time)


SEARCH_CACHE: dict[tuple[int, int], SearchState] = {}  # (chat_id, message_id) -> natijalar
ADMIN_LAST: dict[str, float] = {}  # adminga xabar yuborish vaqtlari (spamdan saqlanish)


def remember_search(key: tuple[int, int], state: SearchState) -> None:
    now = time.time()
    for old in [k for k, v in SEARCH_CACHE.items() if now - v.created > SEARCH_TTL]:
        SEARCH_CACHE.pop(old, None)
    while len(SEARCH_CACHE) >= SEARCH_CACHE_MAX:
        SEARCH_CACHE.pop(next(iter(SEARCH_CACHE)))
    SEARCH_CACHE[key] = state


async def run_blocking(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Og'ir (sinxron) ishni alohida threadda bajaradi."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(YTDLP_POOL, functools.partial(func, *args, **kwargs))


async def cancellable(job: Job, awaitable: Awaitable[Any]) -> Any:
    """Awaitable ni bajaradi; /stop bosilsa darhol bekor qiladi."""
    task = asyncio.ensure_future(awaitable)
    job.io_task = task
    try:
        return await task
    except asyncio.CancelledError:
        if job.cancelled:
            raise JobCancelled() from None
        raise
    finally:
        job.io_task = None


async def with_flood_retry(factory: Callable[[], Awaitable[Any]], tries: int = 3) -> Any:
    """Telegram "too many requests" (flood) xatosida kutib, qayta urinadi."""
    for attempt in range(1, tries + 1):
        try:
            return await factory()
        except TelegramRetryAfter as exc:
            if attempt == tries:
                raise
            await asyncio.sleep(min(exc.retry_after + 1, 30))


# ======================================================================
#  TELEGRAM YORDAMCHILARI
# ======================================================================
async def safe_edit(
    bot: Bot,
    chat_id: int,
    message_id: Optional[int],
    text: str,
    markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    if message_id is None:
        return
    for _ in range(2):
        try:
            await bot.edit_message_text(text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup)
            return
        except TelegramRetryAfter as exc:
            await asyncio.sleep(min(exc.retry_after, 5))
        except TelegramBadRequest:
            return  # "message is not modified" yoki xabar o'chirilgan
        except Exception as exc:  # noqa: BLE001
            log.debug("Xabarni tahrirlashda xato: %s", exc)
            return


async def safe_delete(bot: Bot, chat_id: int, message_id: Optional[int]) -> None:
    if message_id is None:
        return
    with suppress(Exception):
        await bot.delete_message(chat_id=chat_id, message_id=message_id)


def stop_markup(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_stop"), callback_data="stop")]]
    )


def main_keyboard(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "btn_music")), KeyboardButton(text=t(lang, "btn_video"))],
            [KeyboardButton(text=t(lang, "btn_history")), KeyboardButton(text=t(lang, "btn_lang"))],
            [KeyboardButton(text=t(lang, "btn_help")), KeyboardButton(text=t(lang, "btn_stop"))],
        ],
        resize_keyboard=True,
        input_field_placeholder=t(lang, "placeholder"),
    )


def commands_for(lang: str) -> list[BotCommand]:
    keys = ("start", "music", "video", "history", "lang", "help", "stop")
    return [BotCommand(command=k, description=t(lang, f"cmd_{k}")) for k in keys]


async def setup_commands(bot: Bot) -> None:
    """Telegramdagi 'Menu' (buyruqlar ro'yxati) ni sozlaydi."""
    await bot.set_my_commands(commands_for("uz"))
    for code in ("ru", "en"):
        await bot.set_my_commands(commands_for(code), language_code=code)


def status_text(job: Job) -> str:
    if job.phase == "downloading":
        return t(job.lang, "downloading", bar=progress_bar(job.percent), percent=int(job.percent))
    return t(job.lang, job.phase)


async def progress_updater(bot: Bot, job: Job) -> None:
    """Holat xabarini vaqti-vaqti bilan yangilab turadi."""
    last = status_text(job)
    while not job.cancelled:
        await asyncio.sleep(PROGRESS_INTERVAL)
        if job.cancelled:
            break
        text = status_text(job)
        if text != last:
            last = text
            await safe_edit(bot, job.chat_id, job.status_id, text, stop_markup(job.lang))


async def stop_user_job(bot: Bot, user_id: int) -> bool:
    """Foydalanuvchining faol jarayonini to'xtatadi. Jarayon bo'lmasa False."""
    job = ACTIVE_JOBS.pop(user_id, None)
    if job is None:
        return False
    job.cancel()
    await safe_delete(bot, job.chat_id, job.status_id)
    return True


# ---------------------------- adminga xabarlar -------------------------
ADMIN_HINTS = {
    "blocked": "Server IP si bloklangan bo'lishi mumkin: cookies.txt yoki PROXY_URL qo'shing, yt-dlp va deno ni yangilang.",
    "private": "Login talab qilinmoqda: brauzerdan cookies.txt eksport qilib bot.py yoniga qo'ying.",
    "error": "yt-dlp ni yangilang (pip install -U \"yt-dlp[default]\") va /diag ni ishga tushiring.",
    "need_ffmpeg": "ffmpeg o'rnating (pip install imageio-ffmpeg yoki apt install ffmpeg).",
    "timeout": "Server sekin yoki manba javob bermayapti.",
}


async def notify_admins(bot: Bot, key: str, text: str, *, force: bool = False) -> None:
    """Adminlarga xabar yuboradi (bir xil xato uchun ADMIN_NOTICE_COOLDOWN oralig'ida bir marta)."""
    if not ADMIN_IDS:
        return
    now = time.time()
    if not force and now - ADMIN_LAST.get(key, 0.0) < ADMIN_NOTICE_COOLDOWN:
        return
    ADMIN_LAST[key] = now
    for admin_id in ADMIN_IDS:
        with suppress(Exception):
            await bot.send_message(admin_id, text[:3900])


async def report_download_error(bot: Bot, job: Job, key: str, detail: str) -> None:
    if key not in ADMIN_HINTS:  # "unavailable", "unsupported_url" kabi oddiy holatlar haqida xabar bermaymiz
        return
    host = urlsplit(job.url).hostname or "?"
    text = (
        f"⚠️ <b>Yuklash xatosi</b> [{esc(key)}]\n"
        f"🌐 {esc(host)} · {esc(job.kind)} · user {job.user_id}\n"
        f"🔗 {esc(shorten(job.url, 200))}\n"
        f"<pre>{esc(shorten(detail, 700))}</pre>\n"
        f"💡 {esc(ADMIN_HINTS[key])}"
    )
    await notify_admins(bot, f"{key}:{host}", text)


async def report_exception(bot: Bot, job: Job, exc: BaseException) -> None:
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    text = (
        f"🐞 <b>Kutilmagan xato</b> · {esc(job.kind)} · user {job.user_id}\n"
        f"🔗 {esc(shorten(job.url, 200))}\n"
        f"<pre>{esc(tb[-900:])}</pre>"
    )
    await notify_admins(bot, f"exc:{type(exc).__name__}", text)


async def execute_job(
    bot: Bot,
    *,
    chat_id: int,
    user_id: int,
    lang: str,
    kind: str,
    work: Callable[[Job], Awaitable[None]],
    phase: str = "preparing",
) -> None:
    """Yuklash jarayonining umumiy "qobig'i": holat xabari, navbat, xatolar, tozalash."""
    if user_id in ACTIVE_JOBS:
        await bot.send_message(chat_id, t(lang, "busy"))
        return

    job = Job(user_id=user_id, chat_id=chat_id, lang=lang, kind=kind, phase=phase)
    ACTIVE_JOBS[user_id] = job
    updater: Optional[asyncio.Task] = None
    try:
        status = await bot.send_message(chat_id, status_text(job), reply_markup=stop_markup(lang))
        job.status_id = status.message_id

        assert RT.sem is not None
        async with RT.sem:
            if job.cancelled:
                raise JobCancelled()
            job.workdir = TMP_ROOT / uuid.uuid4().hex
            job.workdir.mkdir(parents=True, exist_ok=True)
            updater = asyncio.create_task(progress_updater(bot, job))
            await work(job)

        await safe_delete(bot, chat_id, job.status_id)

    except (JobCancelled, DownloadCancelled):
        await safe_delete(bot, chat_id, job.status_id)
    except JobAbort as exc:
        await safe_edit(bot, chat_id, job.status_id, t(lang, exc.key, **exc.fmt))
    except TelegramForbiddenError:
        log.info("Foydalanuvchi botni bloklagan: %s", user_id)
    except DownloadError as exc:
        if job.cancelled:
            await safe_delete(bot, chat_id, job.status_id)
        else:
            key = classify_error(str(exc))
            log.warning("yt-dlp xatosi [%s] (user=%s): %s", key, user_id, exc)
            await safe_edit(bot, chat_id, job.status_id, t(lang, key))
            await report_download_error(bot, job, key, str(exc))
    except Exception as exc:  # noqa: BLE001
        if job.cancelled:
            await safe_delete(bot, chat_id, job.status_id)
        else:
            log.exception("Kutilmagan xato (user=%s)", user_id)
            await safe_edit(bot, chat_id, job.status_id, t(lang, "error"))
            await report_exception(bot, job, exc)
    finally:
        if updater is not None:
            updater.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await updater
        if ACTIVE_JOBS.get(user_id) is job:
            ACTIVE_JOBS.pop(user_id, None)
        if job.workdir is not None:
            await asyncio.to_thread(shutil.rmtree, job.workdir, True)


# ======================================================================
#  YT-DLP: YUKLASH VA QIDIRISH
# ======================================================================
class YtdlpLogger:
    """yt-dlp xabarlarini bizning logga yo'naltiradi (xatolarni ko'rish uchun)."""

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        log.error("yt-dlp: %s", msg)


YTDLP_LOGGER = YtdlpLogger()


def base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "logger": YTDLP_LOGGER,
        "quiet": True,
        "noprogress": True,
        "no_color": True,
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 2,
        "noplaylist": True,
        "playlist_items": "1",
    }
    if PROXY:
        opts["proxy"] = PROXY
    if FFMPEG:
        opts["ffmpeg_location"] = FFMPEG
    if not ALLOW_GENERIC:
        opts["allowed_extractors"] = ["default", "-generic"]
    return opts


def _size_filter(mb: int) -> str:
    return f"[filesize<?{mb}M][filesize_approx<?{mb}M]"


def video_format_selector() -> str:
    """Telegram uchun mos (H.264 + AAC, mp4) va 50 MB dan oshmaydigan formatni tanlaydi."""
    height = f"[height<={MAX_VIDEO_HEIGHT}]"
    whole = MAX_UPLOAD_MB - 2
    if FFMPEG:  # video va audio alohida yuklanib, ffmpeg bilan birlashtiriladi
        return (
            f"bv*[vcodec^=avc1]{height}{_size_filter(whole - 8)}+ba[ext=m4a]{_size_filter(8)}"
            f"/b[ext=mp4]{height}{_size_filter(whole)}"
            f"/bv*{height}{_size_filter(whole - 8)}+ba{_size_filter(8)}"
            f"/b{height}{_size_filter(whole)}"
            f"/b{_size_filter(whole)}"
            "/b"
        )
    # ffmpeg yo'q: faqat tayyor (video+audio) bitta fayl
    return f"b[ext=mp4]{height}{_size_filter(whole)}/b{height}{_size_filter(whole)}/b{_size_filter(whole)}/b"


def make_progress_hook(job: Job) -> Callable[[dict], None]:
    def hook(d: dict) -> None:
        if job.cancelled:
            raise DownloadCancelled("to'xtatildi")
        status = d.get("status")
        if status == "downloading":
            job.phase = "downloading"
            done = d.get("downloaded_bytes") or 0
            if job.bytes_prev + done > MAX_DOWNLOAD_BYTES:  # juda katta fayl: yuklashni to'xtatamiz
                job.reject_reason = "too_big"
                job.reject_size = job.bytes_prev + done
                raise DownloadCancelled("fayl juda katta")
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            fraction: Optional[float] = None
            if total:
                fraction = min(done / total, 1.0)
            elif d.get("fragment_count"):
                fraction = min((d.get("fragment_index") or 0) / d["fragment_count"], 1.0)
            if fraction is not None:
                streams = len((d.get("info_dict") or {}).get("requested_formats") or []) or 1
                overall = (job.streams_done + fraction) / streams * 100
                job.percent = max(job.percent, min(overall, 99.0))
        elif status == "finished":
            job.streams_done += 1
            job.bytes_prev += d.get("total_bytes") or d.get("downloaded_bytes") or 0
            job.phase = "processing"

    return hook


def make_match_filter(job: Job, kind: str) -> Callable[..., Optional[str]]:
    """Jonli efir, juda uzun yoki juda katta materiallarni yuklab o'tirmaslik uchun filtr."""
    limit = MAX_AUDIO_SECONDS if kind == "audio" else MAX_VIDEO_SECONDS

    def match(info: dict, *, incomplete: bool = False) -> Optional[str]:
        if info.get("is_live"):
            job.reject_reason = "live"
            return "jonli efir"
        duration = info.get("duration")
        if duration and duration > limit:
            job.reject_reason = "too_long"
            return "juda uzun"
        if not incomplete and kind == "video":  # format tanlangandan keyingi taxminiy hajm
            size = estimate_size(info)
            if size > MAX_UPLOAD_BYTES * 1.08:
                job.reject_reason = "too_big"
                job.reject_size = size
                return "juda katta"
        return None

    return match


def prepare_cookies(workdir: Path) -> Optional[str]:
    """cookies.txt nusxasini ish papkasiga ko'chiradi (parallel yozishdan saqlanish uchun)."""
    if not COOKIES_FILE.is_file():
        return None
    target = workdir / "cookies.txt"
    shutil.copyfile(COOKIES_FILE, target)
    return str(target)


def build_download_opts(job: Job, kind: str) -> dict[str, Any]:
    assert job.workdir is not None
    opts = base_ydl_opts()
    opts.update(
        {
            "outtmpl": str(job.workdir / "%(id)s.%(ext)s"),
            "restrictfilenames": True,
            "overwrites": True,
            "progress_hooks": [make_progress_hook(job)],
            "match_filter": make_match_filter(job, kind),
        }
    )
    cookies = prepare_cookies(job.workdir)
    if cookies:
        opts["cookiefile"] = cookies

    if kind == "video":
        opts["format"] = video_format_selector()
        opts["merge_output_format"] = "mp4"
    elif FFMPEG:  # MP3 (192 kbps)
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
        ]
    else:  # ffmpeg yo'q: M4A ni to'g'ridan-to'g'ri yuboramiz
        opts["format"] = "ba[ext=m4a]/ba/b"
    return opts


def ydl_extract(url: str, opts: dict) -> dict:
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.sanitize_info(info) if info else {}


def ytdlp_search(query: str) -> list[dict]:
    """YouTube'dan qidiradi va musiqaga mos natijalarni qaytaradi."""
    opts: dict[str, Any] = {
        "logger": YTDLP_LOGGER,
        "quiet": True,
        "no_color": True,
        "skip_download": True,
        "extract_flat": True,
        "socket_timeout": 15,
        "retries": 2,
    }
    if PROXY:
        opts["proxy"] = PROXY
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{SEARCH_TOTAL}:{query}", download=False)
    return parse_search_entries((info or {}).get("entries") or [])


async def ffmpeg_to_mp3(job: Job, src: Path, dst: Path) -> bool:
    """Videodan MP3 ajratib oladi (ffmpeg)."""
    assert FFMPEG is not None
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-nostdin", "-y", "-i", str(src),
        "-vn", "-sn", "-dn", "-c:a", "libmp3lame", "-b:a", "192k", str(dst),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    job.process = proc
    try:
        code = await asyncio.wait_for(proc.wait(), timeout=600)
    except asyncio.TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        return False
    finally:
        job.process = None
    return code == 0 and dst.is_file() and dst.stat().st_size > 0


# ======================================================================
#  ISHLAR: video/audio yuklash, videodan MP3 ajratish
# ======================================================================
def abort_for(job: Job) -> JobAbort:
    """match_filter yoki yuklash paytida rad etilgan holat uchun xabar tayyorlaydi."""
    if job.reject_reason == "too_big":
        size = fmt_size(job.reject_size) if job.reject_size else f">{MAX_UPLOAD_MB} MB"
        return JobAbort("too_big", size=size, limit=MAX_UPLOAD_MB)
    return JobAbort(job.reject_reason or "error")


async def remember_file(url: str, kind: str, sent: Any, title: str) -> None:
    """Yuborilgan fayl file_id sini keshga saqlaydi (keyingi safar qayta yuklamaslik uchun)."""
    if not CACHE_FILE_IDS:
        return
    for media in ("video", "audio", "document"):
        obj = getattr(sent, media, None)
        file_id = getattr(obj, "file_id", None) if obj is not None else None
        if file_id:
            with suppress(Exception):
                await db.put_file(url, kind, media, file_id, title)
            return


async def send_cached(bot: Bot, job: Job, url: str, kind: str) -> bool:
    """Oldin yuborilgan bo'lsa, faylni qayta yuklamasdan file_id orqali yuboradi."""
    if not CACHE_FILE_IDS:
        return False
    row = await db.get_file(url, kind)
    if row is None:
        return False
    file_id, media = row["file_id"], row["media"]
    title = row["title"] or ""
    tail = f"📥 @{RT.bot_username}"
    caption = f"🎬 {esc(shorten(title, 150))}\n\n{tail}" if kind == "video" and title else tail

    def factory() -> Awaitable[Any]:
        if media == "video":
            return bot.send_video(job.chat_id, video=file_id, caption=caption, supports_streaming=True)
        if media == "audio":
            return bot.send_audio(job.chat_id, audio=file_id, caption=tail)
        return bot.send_document(job.chat_id, document=file_id, caption=caption)

    job.phase = "uploading"
    try:
        await cancellable(job, with_flood_retry(factory))
    except TelegramBadRequest:  # file_id eskirgan: qaytadan yuklaymiz
        await db.drop_file(url, kind)
        job.phase = "preparing"
        return False
    await db.add_history(job.user_id, kind, title or "—", url)
    return True


async def work_download(bot: Bot, job: Job, url: str, kind: str) -> None:
    assert job.workdir is not None
    job.url = url

    # 0) xavfsizlik: ichki tarmoq manzillari
    if not PROXY and not await asyncio.to_thread(is_public_url, url):
        raise JobAbort("unsupported_url")

    # 1) kesh: oldin yuborilgan bo'lsa, qayta yuklamaymiz
    if await send_cached(bot, job, url, kind):
        return

    # 2) yuklab olish
    opts = build_download_opts(job, kind)
    try:
        info = await asyncio.wait_for(run_blocking(ydl_extract, url, opts), timeout=DOWNLOAD_TIMEOUT)
    except asyncio.TimeoutError:
        job.cancel_event.set()  # yt-dlp threadini to'xtatadi
        raise JobAbort("timeout") from None
    except DownloadCancelled:
        if job.reject_reason and not job.cancelled:
            raise abort_for(job) from None
        raise JobCancelled() from None

    if job.cancelled:
        raise JobCancelled()
    if job.reject_reason:
        raise abort_for(job)

    entry = first_entry(info)
    path = find_output_file(job.workdir, entry)
    if path is None:
        raise JobAbort("no_media")
    size = path.stat().st_size
    if size > MAX_UPLOAD_BYTES:
        raise JobAbort("too_big", size=fmt_size(size), limit=MAX_UPLOAD_MB)
    if job.cancelled:
        raise JobCancelled()

    # 3) Telegramga yuborish
    job.phase = "uploading"
    suffix = path.suffix.lower()
    title = entry_title(entry)
    duration = int(entry.get("duration") or 0) or None
    tail = f"📥 @{RT.bot_username}"

    with suppress(Exception):
        await bot.send_chat_action(
            job.chat_id, ChatAction.UPLOAD_VIDEO if kind == "video" else ChatAction.UPLOAD_VOICE
        )

    if kind == "video":
        history_title = title
        file = FSInputFile(path, filename=f"{safe_filename(title, 'video')}{suffix}")
        caption = f"🎬 {esc(shorten(title, 150))}\n\n{tail}"
        if suffix in VIDEO_SEND_EXTS:
            width, height = media_dims(entry)

            def factory() -> Awaitable[Any]:
                return bot.send_video(
                    job.chat_id, video=file, caption=caption, duration=duration,
                    width=width, height=height, supports_streaming=True,
                    request_timeout=UPLOAD_TIMEOUT,
                )  # fmt: skip
        else:

            def factory() -> Awaitable[Any]:
                return bot.send_document(
                    job.chat_id, document=file, caption=caption, request_timeout=UPLOAD_TIMEOUT
                )
    else:
        performer, track = audio_meta(entry)
        history_title = f"{performer} - {track}" if performer else track
        file = FSInputFile(path, filename=f"{safe_filename(history_title, 'audio')}{suffix}")
        if suffix in AUDIO_SEND_EXTS:

            def factory() -> Awaitable[Any]:
                return bot.send_audio(
                    job.chat_id, audio=file, caption=tail, duration=duration,
                    performer=performer or None, title=track, request_timeout=UPLOAD_TIMEOUT,
                )  # fmt: skip
        else:

            def factory() -> Awaitable[Any]:
                return bot.send_document(
                    job.chat_id, document=file, caption=tail, request_timeout=UPLOAD_TIMEOUT
                )

    sent = await cancellable(job, with_flood_retry(factory))
    await remember_file(url, kind, sent, history_title)
    await db.add_history(job.user_id, kind, history_title, url)


async def work_convert(bot: Bot, job: Job, media: Any) -> None:
    """Foydalanuvchi yuborgan videodan MP3 ajratib beradi."""
    assert job.workdir is not None
    src = job.workdir / "input.bin"
    dst = job.workdir / "audio.mp3"

    try:
        await cancellable(job, bot.download(media, destination=src, timeout=300))
    except TelegramBadRequest:
        raise JobAbort("video_in_big", limit=MAX_INPUT_MB) from None
    if job.cancelled:
        raise JobCancelled()

    job.phase = "extracting_audio"
    ok = await ffmpeg_to_mp3(job, src, dst)
    if job.cancelled:
        raise JobCancelled()
    if not ok:
        raise JobAbort("audio_failed")
    size = dst.stat().st_size
    if size > MAX_UPLOAD_BYTES:
        raise JobAbort("too_big", size=fmt_size(size), limit=MAX_UPLOAD_MB)

    job.phase = "uploading"
    title = Path(getattr(media, "file_name", None) or "").stem.strip() or "Audio"
    duration = getattr(media, "duration", None)
    file = FSInputFile(dst, filename=f"{safe_filename(title, 'audio')}.mp3")

    def factory() -> Awaitable[Any]:
        return bot.send_audio(
            job.chat_id, audio=file, title=title[:100],
            duration=int(duration) if duration else None,
            caption=f"📥 @{RT.bot_username}", request_timeout=UPLOAD_TIMEOUT,
        )  # fmt: skip

    await cancellable(job, with_flood_retry(factory))


async def start_download(bot: Bot, chat_id: int, user_id: int, lang: str, url: str, kind: str) -> None:
    async def work(job: Job) -> None:
        await work_download(bot, job, url, kind)

    await execute_job(bot, chat_id=chat_id, user_id=user_id, lang=lang, kind=kind, work=work)


# ======================================================================
#  QIDIRUV NATIJALARI, TARIX
# ======================================================================
def render_results(lang: str, state: SearchState, page: int) -> tuple[str, InlineKeyboardMarkup]:
    total = len(state.results)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    start = page * PAGE_SIZE
    chunk = state.results[start : start + PAGE_SIZE]

    lines = [t(lang, "results_title", query=esc(shorten(state.query, 40)), page=page + 1, pages=pages), ""]
    buttons: list[InlineKeyboardButton] = []
    for number, item in enumerate(chunk, start=start + 1):
        lines.append(
            f"<b>{number}.</b> {esc(shorten(item['title'], 55))} · <i>{fmt_duration(item['duration'])}</i>"
        )
        buttons.append(InlineKeyboardButton(text=str(number), callback_data=f"m:{item['id']}"))

    rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"pg:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"pg:{page + 1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton(text="❌", callback_data="close")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def start_search(bot: Bot, chat_id: int, lang: str, raw_query: str) -> None:
    query = " ".join((raw_query or "").split())[:100]
    if len(query) < 2:
        await bot.send_message(chat_id, t(lang, "ask_music"))
        return

    status = await bot.send_message(chat_id, t(lang, "searching"))
    try:
        results = await asyncio.wait_for(run_blocking(ytdlp_search, query), timeout=60)
    except Exception as exc:  # noqa: BLE001
        log.warning("Qidiruvda xato (%r): %s", query, exc)
        await safe_edit(bot, chat_id, status.message_id, t(lang, "error"))
        await notify_admins(
            bot,
            "search",
            f"⚠️ <b>Qidiruv xatosi</b>\n<pre>{esc(shorten(str(exc) or repr(exc), 700))}</pre>\n"
            f"💡 {esc(ADMIN_HINTS['error'])}",
        )
        return
    if not results:
        await safe_edit(bot, chat_id, status.message_id, t(lang, "no_results"))
        return

    state = SearchState(query=query, results=results)
    remember_search((chat_id, status.message_id), state)
    text, markup = render_results(lang, state, 0)
    await safe_edit(bot, chat_id, status.message_id, text, markup)


async def show_history(bot: Bot, chat_id: int, user_id: int, lang: str) -> None:
    rows = await db.get_history(user_id)
    if not rows:
        await bot.send_message(chat_id, t(lang, "history_empty"))
        return
    lines = [t(lang, "history_title"), ""]
    buttons: list[InlineKeyboardButton] = []
    for number, row in enumerate(rows, start=1):
        icon = "🎵" if row["kind"] == "audio" else "🎬"
        lines.append(f"<b>{number}.</b> {icon} {esc(shorten(row['title'], 55))}")
        buttons.append(InlineKeyboardButton(text=str(number), callback_data=f"hr:{row['id']}"))
    keyboard = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
    keyboard.append([InlineKeyboardButton(text=t(lang, "btn_clear"), callback_data="hclear")])
    lines += ["", t(lang, "history_hint")]
    await bot.send_message(chat_id, "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))


# ======================================================================
#  DIAGNOSTIKA (admin uchun)
# ======================================================================
def env_summary() -> list[str]:
    js = find_js_runtime()
    return [
        f"🤖 Bot v{BOT_VERSION} · Python {platform.python_version()}",
        f"📦 aiogram {AIOGRAM_VERSION} · yt-dlp {YTDLP_VERSION}",
        f"🎞 ffmpeg: {FFMPEG or 'YOQ (MP3 va sifatli video cheklangan)'}",
        f"⚙️ JS runtime: {js or 'YOQ (YouTube uchun: pip install deno)'}",
        f"🍪 cookies.txt: {'bor' if COOKIES_FILE.is_file() else 'yoq'}",
        f"🌐 proxy: {'bor' if PROXY else 'yoq'} · generic saytlar: {'ha' if ALLOW_GENERIC else 'yoq'}",
        f"📁 baza: {db.path if db else '?'}",
    ]


def selftest_sync() -> list[str]:
    """YouTube bilan aloqani tekshiradi (serverdan turib)."""
    lines: list[str] = []
    opts = base_ydl_opts()
    opts.update({"skip_download": True})
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info("https://www.youtube.com/watch?v=jNQXAC9IVRw", download=False)
        formats = (info or {}).get("formats") or []
        audio_only = [f for f in formats if f.get("vcodec") == "none"]
        lines.append(f"✅ YouTube: {len(formats)} ta format ({len(audio_only)} ta audio)")
        if not audio_only:
            lines.append("⚠️ Audio formatlar yo'q — JS runtime (deno) yoki cookies kerak bo'lishi mumkin")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"❌ YouTube: {shorten(str(exc) or repr(exc), 350)}")
    try:
        found = ytdlp_search("test")
        lines.append(f"✅ Qidiruv: {len(found)} ta natija")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"❌ Qidiruv: {shorten(str(exc) or repr(exc), 350)}")
    return lines


# ======================================================================
#  HANDLERLAR
# ======================================================================
router = Router(name="main")
router.message.filter(F.chat.type == "private")  # bot faqat shaxsiy chatda ishlaydi


class Mode(StatesGroup):
    music = State()  # /music bosilgan: matn = qo'shiq nomi, havola = MP3
    video = State()  # /video bosilgan: havola = video


def label_filter(labels: set[str]) -> Callable[[Message], Awaitable[bool]]:
    """Reply-tugma bosilganini aniqlaydi (emoji va bo'shliqlardan qat'i nazar)."""

    async def check(msg: Message) -> bool:
        return bool(msg.text) and norm_label(msg.text) in labels

    return check


# ---------------------------- buyruqlar --------------------------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    user = message.from_user
    await state.clear()
    await db.ensure_user(user.id, user.username, user.first_name)
    lang = await db.get_lang(user.id)
    await message.answer(t(lang, "welcome", name=esc(user.first_name or "")), reply_markup=main_keyboard(lang))


@router.message(Command("help"))
@router.message(label_filter(BTN_HELP))
async def cmd_help(message: Message) -> None:
    lang = await db.get_lang(message.from_user.id)
    await message.answer(t(lang, "help", limit=MAX_UPLOAD_MB, input_limit=MAX_INPUT_MB))


@router.message(Command("music"))
async def cmd_music(message: Message, command: CommandObject, state: FSMContext, bot: Bot) -> None:
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.music)
    if command.args:  # /music Gafur Armon
        await start_search(bot, message.chat.id, lang, command.args)
    else:
        await message.answer(t(lang, "ask_music"))


@router.message(label_filter(BTN_MUSIC))
async def btn_music(message: Message, state: FSMContext) -> None:
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.music)
    await message.answer(t(lang, "ask_music"))


@router.message(Command("video"))
async def cmd_video(message: Message, command: CommandObject, state: FSMContext, bot: Bot) -> None:
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.video)
    url = extract_url(command.args or "")
    if url:  # /video https://...
        await start_download(bot, message.chat.id, message.from_user.id, lang, url, "video")
    else:
        await message.answer(t(lang, "ask_video"))


@router.message(label_filter(BTN_VIDEO))
async def btn_video(message: Message, state: FSMContext) -> None:
    lang = await db.get_lang(message.from_user.id)
    await state.set_state(Mode.video)
    await message.answer(t(lang, "ask_video"))


@router.message(Command("history"))
@router.message(label_filter(BTN_HISTORY))
async def cmd_history(message: Message, bot: Bot) -> None:
    lang = await db.get_lang(message.from_user.id)
    await show_history(bot, message.chat.id, message.from_user.id, lang)


@router.message(Command("lang"))
@router.message(label_filter(BTN_LANG))
async def cmd_lang(message: Message) -> None:
    lang = await db.get_lang(message.from_user.id)
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=name, callback_data=f"lang:{code}")] for code, name in LANGS.items()
        ]
    )
    await message.answer(t(lang, "lang_choose"), reply_markup=markup)


@router.message(Command("stop"))
@router.message(label_filter(BTN_STOP))
async def cmd_stop(message: Message, state: FSMContext, bot: Bot) -> None:
    lang = await db.get_lang(message.from_user.id)
    await state.clear()
    if await stop_user_job(bot, message.from_user.id):
        await message.answer(t(lang, "stopped"))
    else:
        await message.answer(t(lang, "no_active"))


# ------------------------ yashirin (admin) buyruqlar -------------------
@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    await message.answer(f"🆔 Telegram ID: <code>{message.from_user.id}</code>")


@router.message(Command("diag"))
async def cmd_diag(message: Message) -> None:
    user_id = message.from_user.id
    if not ADMIN_IDS:
        await message.answer(
            f"ℹ️ Admin sozlanmagan. ADMIN_IDS={user_id} muhit o'zgaruvchisini o'rnatib, botni qayta ishga tushiring."
        )
        return
    if user_id not in ADMIN_IDS:
        return
    status = await message.answer("🩺 Tekshirilmoqda...")
    lines = env_summary()
    lines.append(
        f"👥 foydalanuvchilar: {await db.count('users')} · faol jarayonlar: {len(ACTIVE_JOBS)} · "
        f"fayl keshi: {await db.count('files')}"
    )
    try:
        lines += await asyncio.wait_for(run_blocking(selftest_sync), timeout=120)
    except Exception as exc:  # noqa: BLE001
        lines.append(f"❌ Test bajarilmadi: {shorten(repr(exc), 300)}")
    await safe_edit(RT.bot, message.chat.id, status.message_id, esc("\n".join(lines)))


# ------------------- foydalanuvchi yuborgan video ----------------------
@router.message(F.video | F.video_note | F.animation | F.document)
async def on_media(message: Message, bot: Bot) -> None:
    lang = await db.get_lang(message.from_user.id)
    media = message.video or message.video_note or message.animation or message.document
    if message.document and not (message.document.mime_type or "").startswith("video/"):
        await message.answer(t(lang, "unsupported_content"))
        return
    if (media.file_size or 0) > MAX_INPUT_BYTES:
        await message.answer(t(lang, "video_in_big", limit=MAX_INPUT_MB))
        return
    if not FFMPEG:
        await message.answer(t(lang, "need_ffmpeg"))
        return

    async def work(job: Job) -> None:
        await work_convert(bot, job, media)

    await execute_job(
        bot, chat_id=message.chat.id, user_id=message.from_user.id, lang=lang,
        kind="convert", work=work, phase="extracting_audio",
    )  # fmt: skip


# --------------------------- oddiy matnlar -----------------------------
@router.message(F.text.startswith("/"))
async def on_unknown_command(message: Message) -> None:
    lang = await db.get_lang(message.from_user.id)
    await message.answer(t(lang, "unknown_command"))


@router.message(F.text)
async def on_text(message: Message, state: FSMContext, bot: Bot) -> None:
    user = message.from_user
    lang = await db.get_lang(user.id)
    mode = await state.get_state()
    url = url_from_message(message)

    if url:  # havola: musiqa rejimida MP3, aks holda video
        kind = "audio" if mode == Mode.music.state else "video"
        await start_download(bot, message.chat.id, user.id, lang, url, kind)
    elif mode == Mode.video.state:
        await message.answer(t(lang, "send_link"))
    else:  # oddiy matn: qo'shiq qidirish
        await start_search(bot, message.chat.id, lang, message.text)


@router.message()
async def on_other(message: Message) -> None:
    lang = await db.get_lang(message.from_user.id)
    await message.answer(t(lang, "unsupported_content"))


# ----------------------- inline tugmalar (callback) --------------------
@router.callback_query(F.data.startswith("m:"))
async def cb_music(cb: CallbackQuery, bot: Bot) -> None:
    video_id = (cb.data or "")[2:]
    if cb.message is None or not VIDEO_ID_RE.match(video_id):
        await cb.answer()
        return
    lang = await db.get_lang(cb.from_user.id)
    if cb.from_user.id in ACTIVE_JOBS:
        await cb.answer(t(lang, "busy"), show_alert=True)
        return
    await cb.answer()
    url = f"https://www.youtube.com/watch?v={video_id}"
    await start_download(bot, cb.message.chat.id, cb.from_user.id, lang, url, "audio")


@router.callback_query(F.data.startswith("pg:"))
async def cb_page(cb: CallbackQuery, bot: Bot) -> None:
    lang = await db.get_lang(cb.from_user.id)
    if cb.message is None:
        await cb.answer()
        return
    chat_id, message_id = cb.message.chat.id, cb.message.message_id
    state = SEARCH_CACHE.get((chat_id, message_id))
    if state is None:
        await cb.answer(t(lang, "search_expired"), show_alert=True)
        return
    try:
        page = int((cb.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer()
        return
    text, markup = render_results(lang, state, page)
    await safe_edit(bot, chat_id, message_id, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("hr:"))
async def cb_history_redo(cb: CallbackQuery, bot: Bot) -> None:
    lang = await db.get_lang(cb.from_user.id)
    if cb.message is None:
        await cb.answer()
        return
    try:
        item_id = int((cb.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await cb.answer()
        return
    row = await db.get_history_item(cb.from_user.id, item_id)
    if row is None or not row["url"]:
        await cb.answer(t(lang, "item_not_found"), show_alert=True)
        return
    if cb.from_user.id in ACTIVE_JOBS:
        await cb.answer(t(lang, "busy"), show_alert=True)
        return
    await cb.answer()
    await start_download(bot, cb.message.chat.id, cb.from_user.id, lang, row["url"], row["kind"])


@router.callback_query(F.data == "hclear")
async def cb_history_clear(cb: CallbackQuery, bot: Bot) -> None:
    lang = await db.get_lang(cb.from_user.id)
    await db.clear_history(cb.from_user.id)
    await cb.answer(t(lang, "history_cleared"))
    if cb.message is not None:
        await safe_edit(bot, cb.message.chat.id, cb.message.message_id, t(lang, "history_cleared"))


@router.callback_query(F.data.startswith("lang:"))
async def cb_lang(cb: CallbackQuery, bot: Bot) -> None:
    code = (cb.data or "").split(":", 1)[1] if ":" in (cb.data or "") else ""
    if code not in LANGS or cb.message is None:
        await cb.answer()
        return
    await db.set_lang(cb.from_user.id, code)
    await cb.answer()
    chat_id = cb.message.chat.id
    await safe_delete(bot, chat_id, cb.message.message_id)
    await bot.send_message(chat_id, t(code, "lang_changed"), reply_markup=main_keyboard(code))
    with suppress(Exception):  # shu chat uchun buyruqlar ro'yxatini ham yangi tilda ko'rsatamiz
        await bot.set_my_commands(commands_for(code), scope=BotCommandScopeChat(chat_id=chat_id))


@router.callback_query(F.data == "stop")
async def cb_stop(cb: CallbackQuery, bot: Bot) -> None:
    lang = await db.get_lang(cb.from_user.id)
    if await stop_user_job(bot, cb.from_user.id):
        await cb.answer()
        if cb.message is not None:
            await bot.send_message(cb.message.chat.id, t(lang, "stopped"))
    else:
        await cb.answer(t(lang, "no_active"), show_alert=True)


@router.callback_query(F.data == "close")
async def cb_close(cb: CallbackQuery, bot: Bot) -> None:
    if cb.message is not None:
        SEARCH_CACHE.pop((cb.message.chat.id, cb.message.message_id), None)
        await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
    await cb.answer()


@router.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery) -> None:
    await cb.answer()


# ---------------------------- xatolar ----------------------------------
@router.error()
async def on_error(event: ErrorEvent) -> bool:
    log.error("Handlerda xato: %r", event.exception, exc_info=event.exception)
    update = event.update
    chat_id: Optional[int] = None
    user_id: Optional[int] = None
    if update.message:
        chat_id = update.message.chat.id
        user_id = update.message.from_user.id if update.message.from_user else None
    elif update.callback_query and update.callback_query.message:
        chat_id = update.callback_query.message.chat.id
        user_id = update.callback_query.from_user.id
    if chat_id and RT.bot is not None:
        with suppress(Exception):
            lang = await db.get_lang(user_id) if user_id else DEFAULT_LANG
            await RT.bot.send_message(chat_id, t(lang, "error"))
        with suppress(Exception):
            tb = "".join(traceback.format_exception(type(event.exception), event.exception, event.exception.__traceback__))
            await notify_admins(
                RT.bot, f"handler:{type(event.exception).__name__}",
                f"🐞 <b>Handler xatosi</b>\n<pre>{esc(tb[-900:])}</pre>",
            )  # fmt: skip
    return True


# ======================================================================
#  ISHGA TUSHIRISH
# ======================================================================
def make_bot() -> Bot:
    """Bot obyektini yaratadi (aiogram 3.0+ versiyalarining hammasi bilan mos)."""
    session_kwargs: dict[str, Any] = {"timeout": 120}
    if TELEGRAM_PROXY:
        session_kwargs["proxy"] = TELEGRAM_PROXY
    session = AiohttpSession(**session_kwargs)
    if DefaultBotProperties is not None:
        return Bot(token=BOT_TOKEN, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    return Bot(token=BOT_TOKEN, session=session, parse_mode=ParseMode.HTML)  # aiogram < 3.7


async def cleanup_loop() -> None:
    """Xatolik tufayli qolib ketgan vaqtinchalik papkalarni vaqti-vaqti bilan tozalaydi."""
    while True:
        await asyncio.sleep(1800)
        with suppress(Exception):
            active = {str(j.workdir) for j in ACTIVE_JOBS.values() if j.workdir}
            cutoff = time.time() - 2 * 3600
            for item in TMP_ROOT.iterdir():
                if str(item) not in active and item.stat().st_mtime < cutoff:
                    shutil.rmtree(item, ignore_errors=True)


async def main() -> None:
    global db

    if ":" not in BOT_TOKEN:
        raise SystemExit(
            "❌ BOT_TOKEN topilmadi!\n"
            "   bot.py ichidagi BOT_TOKEN qatoriga tokenni yozing yoki BOT_TOKEN muhit o'zgaruvchisini o'rnating."
        )

    shutil.rmtree(TMP_ROOT, ignore_errors=True)  # oldingi ishdan qolgan vaqtinchalik fayllar
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    db = Database(DB_PATH)
    RT.sem = asyncio.Semaphore(MAX_PARALLEL_JOBS)

    bot = make_bot()
    RT.bot = bot
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    try:
        me = await bot.get_me()
    except TelegramUnauthorizedError:
        await bot.session.close()
        raise SystemExit("❌ BOT_TOKEN noto'g'ri! @BotFather dan olingan tokenni tekshiring.")
    except TelegramNetworkError as exc:
        await bot.session.close()
        raise SystemExit(
            f"❌ Telegram API ga ulanib bo'lmadi: {exc}\n"
            "   Internet/proxy sozlamalarini tekshiring (kerak bo'lsa TELEGRAM_PROXY ni o'rnating)."
        )
    RT.bot_username = me.username or "bot"

    await setup_commands(bot)
    await bot.delete_webhook(drop_pending_updates=True)

    summary = env_summary()
    log.info("✅ @%s ishga tushdi", RT.bot_username)
    for line in summary:
        log.info("   %s", line)
    if not ADMIN_IDS:
        log.info("   ℹ️ ADMIN_IDS sozlanmagan: xatolar faqat logda ko'rinadi. Botga /id yozib ID ni bilib oling.")
    else:
        await notify_admins(
            bot, "startup", "✅ <b>Bot ishga tushdi</b>\n" + "\n".join(esc(x) for x in summary), force=True
        )

    cleaner = asyncio.create_task(cleanup_loop())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        cleaner.cancel()
        await bot.session.close()
        YTDLP_POOL.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Bot to'xtatildi.")
