
import asyncio
import os
import re
import tempfile
import logging
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove
)

from yt_dlp import YoutubeDL


# =========================
# CONFIGURATION
# =========================

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN .env faylida mavjud emas!")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = 45 * 1024 * 1024

user_states = {}
user_languages = {}
active_tasks = {}


# =========================
# TRANSLATIONS
# =========================

TEXTS = {
    "uz": {
        "welcome": "👋 Assalomu alaykum!\nAxmadov Music botga xush kelibsiz!",
        "music": "🎵 Qo'shiq nomini yuboring:",
        "video": "📥 Video havolasini yuboring:",
        "help": "📚 Bot buyruqlari:\n/start - Boshlash\n/music - Musiqa qidirish\n/video - Video yuklash\n/help - Yordam\n/lang - Tilni o'zgartirish\n/stop - To'xtatish",
        "cancel": "❌ Jarayon bekor qilindi.",
        "searching": "🔎 Qidirilmoqda...",
        "not_found": "❌ Natija topilmadi.",
        "invalid": "⚠️ Havola noto'g'ri yoki qo'llab-quvvatlanmaydi.",
        "downloading": "⏳ Video tayyorlanmoqda...",
        "done": "✅ Tayyor!",
        "error": "❌ Xatolik yuz berdi.",
        "language": "🌐 Tilni tanlang:",
        "large": "⚠️ Fayl hajmi juda katta."
    },
    "ru": {
        "welcome": "👋 Добро пожаловать в Axmadov Music!",
        "music": "🎵 Отправьте название песни:",
        "video": "📥 Отправьте ссылку на видео:",
        "help": "📚 Команды:\n/start\n/music\n/video\n/help\n/lang\n/stop",
        "cancel": "❌ Операция отменена.",
        "searching": "🔎 Поиск...",
        "not_found": "❌ Ничего не найдено.",
        "invalid": "⚠️ Неверная или неподдерживаемая ссылка.",
        "downloading": "⏳ Подготовка видео...",
        "done": "✅ Готово!",
        "error": "❌ Произошла ошибка.",
        "language": "🌐 Выберите язык:",
        "large": "⚠️ Файл слишком большой."
    },
    "en": {
        "welcome": "👋 Welcome to Axmadov Music!",
        "music": "🎵 Send a song name:",
        "video": "📥 Send a video URL:",
        "help": "📚 Commands:\n/start\n/music\n/video\n/help\n/lang\n/stop",
        "cancel": "❌ Operation cancelled.",
        "searching": "🔎 Searching...",
        "not_found": "❌ Nothing found.",
        "invalid": "⚠️ Invalid or unsupported URL.",
        "downloading": "⏳ Preparing video...",
        "done": "✅ Done!",
        "error": "❌ An error occurred.",
        "language": "🌐 Choose language:",
        "large": "⚠️ File is too large."
    }
}


def tr(user_id, key):
    lang = user_languages.get(user_id, "uz")
    return TEXTS[lang][key]


# =========================
# KEYBOARDS
# =========================

def main_keyboard(lang="uz"):
    labels = {
        "uz": [
            ["🎵 Musiqa qidirish", "📥 Video yuklash"],
            ["📚 Yordam", "🌐 Tilni o'zgartirish"]
        ],
        "ru": [
            ["🎵 Поиск музыки", "📥 Скачать видео"],
            ["📚 Помощь", "🌐 Язык"]
        ],
        "en": [
            ["🎵 Search music", "📥 Download video"],
            ["📚 Help", "🌐 Language"]
        ]
    }

    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=x) for x in row]
            for row in labels[lang]
        ],
        resize_keyboard=True
    )


# =========================
# START
# =========================

@dp.message(Command("start"))
async def start(message: Message):
    uid = message.from_user.id

    user_states.pop(uid, None)

    await message.answer(
        tr(uid, "welcome"),
        reply_markup=main_keyboard(
            user_languages.get(uid, "uz")
        )
    )


# =========================
# HELP
# =========================

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(tr(message.from_user.id, "help"))


# =========================
# MUSIC SEARCH
# =========================

@dp.message(Command("music"))
async def music_command(message: Message):
    uid = message.from_user.id
    user_states[uid] = "music"

    await message.answer(tr(uid, "music"))


async def search_music(query):
    url = "https://itunes.apple.com/search"

    params = {
        "term": query,
        "entity": "song",
        "limit": 5
    }

    timeout = aiohttp.ClientTimeout(total=20)

    async with aiohttp.ClientSession(
        timeout=timeout
    ) as session:

        async with session.get(
            url,
            params=params
        ) as response:

            response.raise_for_status()
            data = await response.json()

            return data.get("results", [])


async def send_music(message, query):
    uid = message.from_user.id

    await message.answer(tr(uid, "searching"))

    try:
        results = await search_music(query)

        if not results:
            await message.answer(tr(uid, "not_found"))
            return

        for track in results[:5]:

            name = track.get("trackName", "Unknown")
            artist = track.get("artistName", "Unknown")
            album = track.get("collectionName", "Unknown")
            preview = track.get("previewUrl")

            caption = (
                f"🎵 {name}\n"
                f"👤 {artist}\n"
                f"💿 {album}"
            )

            if preview:
                await message.answer_audio(
                    audio=preview,
                    caption=caption
                )
            else:
                await message.answer(caption)

    except Exception:
        logging.exception("Music search error")
        await message.answer(tr(uid, "error"))


# =========================
# VIDEO
# =========================

ALLOWED_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "youtu.be",
    "m.youtube.com",
    "tiktok.com",
    "www.tiktok.com",
    "instagram.com",
    "www.instagram.com",
    "facebook.com",
    "www.facebook.com"
}


def valid_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme != "https":
            return False

        if parsed.username or parsed.password:
            return False

        host = (parsed.hostname or "").lower()

        return (
            host in ALLOWED_DOMAINS
            or any(
                host.endswith("." + domain)
                for domain in ALLOWED_DOMAINS
            )
        )

    except Exception:
        return False


def download_video(url, folder):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(folder / "%(title).80s.%(ext)s"),
        "max_filesize": MAX_FILE_SIZE,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 20,
        "retries": 2
    }

    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = Path(ydl.prepare_filename(info))

        if not filename.exists():
            raise FileNotFoundError("Video file not found")

        if filename.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("File is too large")

        return filename


@dp.message(Command("video"))
async def video_command(message: Message):
    uid = message.from_user.id

    user_states[uid] = "video"

    await message.answer(tr(uid, "video"))


async def process_video(message, url):
    uid = message.from_user.id

    if not valid_url(url):
        await message.answer(tr(uid, "invalid"))
        return

    status = await message.answer(
        tr(uid, "downloading")
    )

    try:
        with tempfile.TemporaryDirectory(
            dir=DOWNLOAD_DIR
        ) as temp:

            filename = await asyncio.to_thread(
                download_video,
                url,
                Path(temp)
            )

            if filename.stat().st_size > MAX_FILE_SIZE:
                await message.answer(tr(uid, "large"))
                return

            await message.answer_video(
                video=filename,
                caption=tr(uid, "done")
            )

    except Exception:
        logging.exception("Video download error")
        await message.answer(tr(uid, "error"))

    finally:
        await status.delete()


# =========================
# LANGUAGE
# =========================

@dp.message(Command("lang"))
async def language_command(message: Message):
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🇺🇿 O'zbekcha")],
            [KeyboardButton(text="🇷🇺 Русский")],
            [KeyboardButton(text="🇬🇧 English")]
        ],
        resize_keyboard=True
    )

    await message.answer(
        tr(message.from_user.id, "language"),
        reply_markup=keyboard
    )


@dp.message(F.text.in_([
    "🇺🇿 O'zbekcha",
    "🇷🇺 Русский",
    "🇬🇧 English"
]))
async def change_language(message: Message):
    uid = message.from_user.id

    languages = {
        "🇺🇿 O'zbekcha": "uz",
        "🇷🇺 Русский": "ru",
        "🇬🇧 English": "en"
    }

    lang = languages[message.text]
    user_languages[uid] = lang

    await message.answer(
        TEXTS[lang]["welcome"],
        reply_markup=main_keyboard(lang)
    )


# =========================
# STOP
# =========================

@dp.message(Command("stop"))
async def stop_command(message: Message):
    uid = message.from_user.id

    user_states.pop(uid, None)

    task = active_tasks.get(uid)

    if task and not task.done():
        task.cancel()

    await message.answer(tr(uid, "cancel"))


# =========================
# MENU BUTTONS
# =========================

@dp.message(F.text)
async def menu_handler(message: Message):
    uid = message.from_user.id
    text = message.text.strip()

    if text in [
        "🎵 Musiqa qidirish",
        "🎵 Поиск музыки",
        "🎵 Search music"
    ]:
        user_states[uid] = "music"
        await message.answer(tr(uid, "music"))
        return

    if text in [
        "📥 Video yuklash",
        "📥 Скачать видео",
        "📥 Download video"
    ]:
        user_states[uid] = "video"
        await message.answer(tr(uid, "video"))
        return

    if text in [
        "📚 Yordam",
        "📚 Помощь",
        "📚 Help"
    ]:
        await message.answer(tr(uid, "help"))
        return

    if text in [
        "🌐 Tilni o'zgartirish",
        "🌐 Язык",
        "🌐 Language"
    ]:
        await language_command(message)
        return

    state = user_states.get(uid)

    if state == "music":
        await send_music(message, text)
        return

    if state == "video":
        user_states.pop(uid, None)

        task = asyncio.create_task(
            process_video(message, text)
        )

        active_tasks[uid] = task

        try:
            await task
        except asyncio.CancelledError:
            pass
        finally:
            if active_tasks.get(uid) is task:
                active_tasks.pop(uid, None)

        return


# =========================
# RUN BOT
# =========================

async def main():
    print("Axmadov Music Bot ishga tushdi!")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
