
import asyncio
import glob
import json
import logging
import os
import re
import secrets
import tempfile
import threading
from urllib.parse import urlparse

import yt_dlp
import imageio_ffmpeg

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, BotCommand,
    InlineKeyboardButton, InlineKeyboardMarkup,
    FSInputFile
)
from aiogram.exceptions import TelegramUnauthorizedError
from aiohttp import web


# ================= SETTINGS =================

TOKEN = (os.getenv("BOT_TOKEN") or "").strip().strip("\"'")

DB_FILE = "data.json"
MAX_SIZE = 49 * 1024 * 1024
MAX_VIDEO_INPUT = 20 * 1024 * 1024

HOSTS = (
    "youtube.com", "youtu.be",
    "soundcloud.com", "instagram.com",
    "tiktok.com", "facebook.com",
    "fb.watch", "twitter.com", "x.com"
)

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

dp = Dispatcher()
limit = asyncio.Semaphore(2)

jobs = {}
tracks = {}
searches = {}


# ================= LANGUAGES =================

T = {
    "uz": {
        "start": "Assalomu alaykum! 🎵\n\n"
                 "Musiqa nomini yoki video havolasini yuboring.\n\n"
                 "/music - Musiqa qidirish\n"
                 "/video - Video yuklash\n"
                 "/history - Tarix\n"
                 "/lang - Til\n"
                 "/stop - To'xtatish",

        "music": "Qo'shiq yoki ijrochi nomini yozing:",
        "video": "Video havolasini yuboring:",
        "search": "🔎 Musiqa qidirilmoqda...",
        "wait": "⏳ Yuklanmoqda...",
        "none": "Musiqa topilmadi. Boshqa nom bilan urinib ko'ring.",
        "bad": "Bu havola qo'llab-quvvatlanmaydi.",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "big": "Fayl 49 MB dan katta.",
        "busy": "Avvalgi jarayon tugashini kuting.",
        "stopped": "Jarayon to'xtatildi.",
        "idle": "Faol jarayon yo'q.",
        "empty": "Tarix bo'sh.",
        "history": "📚 Yuklangan musiqalar tarixi:",
        "lang": "Tilni tanlang:",
        "ok": "Til o'zgartirildi.",
        "license": "Bu qo'shiqni yuklab olish uchun ruxsat tasdiqlanmagan.",
    },

    "ru": {
        "start": "Здравствуйте! 🎵\n\n"
                 "Отправьте название песни или ссылку на видео.\n\n"
                 "/music - Поиск музыки\n"
                 "/video - Скачать видео\n"
                 "/history - История\n"
                 "/lang - Язык\n"
                 "/stop - Остановить",

        "music": "Введите название песни или исполнителя:",
        "video": "Отправьте ссылку на видео:",
        "search": "🔎 Поиск музыки...",
        "wait": "⏳ Загрузка...",
        "none": "Музыка не найдена.",
        "bad": "Эта ссылка не поддерживается.",
        "error": "❌ Произошла ошибка.",
        "big": "Файл больше 49 МБ.",
        "busy": "Дождитесь завершения предыдущего процесса.",
        "stopped": "Остановлено.",
        "idle": "Нет активных задач.",
        "empty": "История пуста.",
        "history": "📚 История музыки:",
        "lang": "Выберите язык:",
        "ok": "Язык изменён.",
        "license": "Нет подтверждения разрешения на скачивание.",
    },

    "en": {
        "start": "Hello! 🎵\n\n"
                 "Send a song name or video link.\n\n"
                 "/music - Search music\n"
                 "/video - Download video\n"
                 "/history - History\n"
                 "/lang - Language\n"
                 "/stop - Stop",

        "music": "Enter a song or artist name:",
        "video": "Send a video link:",
        "search": "🔎 Searching music...",
        "wait": "⏳ Downloading...",
        "none": "No music found.",
        "bad": "This link is not supported.",
        "error": "❌ An error occurred.",
        "big": "File is larger than 49 MB.",
        "busy": "Wait for the previous process.",
        "stopped": "Stopped.",
        "idle": "No active process.",
        "empty": "History is empty.",
        "history": "📚 Music history:",
        "lang": "Choose a language:",
        "ok": "Language changed.",
        "license": "Download permission could not be verified.",
    }
}


class Mode(StatesGroup):
    music = State()
    video = State()


# ================= DATABASE =================

try:
    with open(DB_FILE, encoding="utf-8") as f:
        DB = json.load(f)
        if not isinstance(DB, dict):
            DB = {}
except (OSError, ValueError):
    DB = {}


def user(uid):
    return DB.setdefault(
        str(uid),
        {"lang": "uz", "history": []}
    )


def tr(uid, key):
    lang = user(uid).get("lang", "uz")
    if lang not in T:
        lang = "uz"
    return T[lang][key]


def save():
    temp = DB_FILE + ".tmp"

    with open(temp, "w", encoding="utf-8") as f:
        json.dump(DB, f, ensure_ascii=False, indent=2)

    os.replace(temp, DB_FILE)


def add_history(uid, title, url):
    history = user(uid)["history"]
    history.append(f"{title[:60]}\n{url}")
    del history[:-10]
    save()


# ================= URL VALIDATION =================

def allowed(url):
    try:
        host = (urlparse(url).hostname or "").lower()

        return any(
            host == domain or host.endswith("." + domain)
            for domain in HOSTS
        )
    except Exception:
        return False


# ================= MUSIC SEARCH =================

def licensed(info):
    """
    Faqat Creative Commons yoki public domain
    deb aniq belgilangan materiallarni qabul qiladi.
    """

    license_name = str(info.get("license") or "").lower()
    license_url = str(info.get("license_url") or "").lower()

    allowed_names = (
        "cc-by",
        "cc-by-sa",
        "cc0",
        "creative commons",
        "public domain",
    )

    return (
        any(x in license_name for x in allowed_names)
        or "creativecommons.org/licenses/" in license_url
        or "creativecommons.org/publicdomain/" in license_url
    )


def search_music(query):
    query = query.strip()[:100]

    if not query:
        return []

    options = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "socket_timeout": 30,
        "extract_flat": False,
        "skip_download": True,
    }

    results = []
    seen = set()

    with yt_dlp.YoutubeDL(options) as ydl:
        try:
            data = ydl.extract_info(
                "scsearch30:" + query,
                download=False
            )

            if not data:
                return []

            for item in data.get("entries") or []:
                if not item:
                    continue

                title = item.get("title")
                url = item.get("webpage_url")

                if not title or not url:
                    continue

                if not licensed(item):
                    continue

                if item.get("duration") and item["duration"] > 900:
                    continue

                if item.get("duration") and item["duration"] < 30:
                    continue

                if url in seen:
                    continue

                seen.add(url)

                results.append({
                    "title": title,
                    "artist": (
                        item.get("artist")
                        or item.get("uploader")
                        or item.get("channel")
                        or "Unknown"
                    ),
                    "duration": item.get("duration"),
                    "url": url,
                    "license": item.get("license"),
                    "license_url": item.get("license_url"),
                })

        except Exception:
            logging.exception("Music search error")

    return results[:20]


# ================= MUSIC DOWNLOAD =================

def download_mp3(url, folder, stop):
    def hook(data):
        if stop.is_set():
            raise yt_dlp.utils.DownloadCancelled()

        if data.get("downloaded_bytes", 0) > MAX_SIZE:
            raise yt_dlp.utils.DownloadCancelled()

    options = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(folder, "music.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "max_filesize": MAX_SIZE,
        "progress_hooks": [hook],
        "ffmpeg_location": FFMPEG,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)

        if not licensed(info):
            raise PermissionError("Download permission not verified")

        ydl.download([url])

    files = glob.glob(os.path.join(folder, "*.mp3"))

    if not files:
        raise RuntimeError("MP3 file not created")

    path = files[0]

    if os.path.getsize(path) > MAX_SIZE:
        raise ValueError("File too large")

    return path


# ================= VIDEO DOWNLOAD =================

def download_video(url, folder, stop):
    def hook(data):
        if stop.is_set():
            raise yt_dlp.utils.DownloadCancelled()

        if data.get("downloaded_bytes", 0) > MAX_SIZE:
            raise yt_dlp.utils.DownloadCancelled()

    options = {
        "format": "best[ext=mp4][height<=720]/best[height<=720]",
        "outtmpl": os.path.join(folder, "video.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "max_filesize": MAX_SIZE,
        "progress_hooks": [hook],
        "ffmpeg_location": FFMPEG,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)

    files = [
        p for p in glob.glob(os.path.join(folder, "video.*"))
        if not p.endswith((".part", ".ytdl"))
    ]

    if not files:
        raise RuntimeError("Video not downloaded")

    path = files[0]

    if os.path.getsize(path) > MAX_SIZE:
        raise ValueError("File too large")

    return path, info.get("title") or "Video"


# ================= JOB MANAGEMENT =================

async def run_download(message, uid, url, audio, title=None, artist=None):
    if uid in jobs:
        await message.answer(tr(uid, "busy"))
        return

    stop = threading.Event()
    jobs[uid] = (asyncio.current_task(), stop)

    status = None

    try:
        status = await message.answer(tr(uid, "wait"))

        async with limit:
            with tempfile.TemporaryDirectory() as folder:

                if audio:
                    path = await asyncio.to_thread(
                        download_mp3, url, folder, stop
                    )

                    if stop.is_set():
                        raise yt_dlp.utils.DownloadCancelled()

                    await message.answer_audio(
                        FSInputFile(path),
                        title=(title or "Music")[:64],
                        performer=(artist or "Unknown")[:64],
                        caption="🎵 MP3"
                    )

                else:
                    path, video_title = await asyncio.to_thread(
                        download_video, url, folder, stop
                    )

                    if stop.is_set():
                        raise yt_dlp.utils.DownloadCancelled()

                    await message.answer_video(
                        FSInputFile(path),
                        caption=video_title[:200]
                    )

        add_history(uid, title or video_title, url)

    except asyncio.CancelledError:
        stop.set()

    except yt_dlp.utils.DownloadCancelled:
        if stop.is_set():
            await message.answer(tr(uid, "stopped"))
        else:
            await message.answer(tr(uid, "big"))

    except PermissionError:
        await message.answer(tr(uid, "license"))

    except Exception:
        logging.exception("Download error")
        await message.answer(tr(uid, "error"))

    finally:
        jobs.pop(uid, None)

        if status:
            try:
                await status.delete()
            except Exception:
                pass


# ================= SEARCH KEYBOARDS =================

def make_keyboard(uid, page):
    items = searches.get(uid, [])

    per_page = 5
    total = len(items)
    pages = max(1, (total + per_page - 1) // per_page)

    page = max(0, min(page, pages - 1))

    buttons = []

    start = page * per_page
    end = min(start + per_page, total)

    for index in range(start, end):
        item = items[index]
        key = secrets.token_urlsafe(6)

        tracks[key] = {
            "uid": uid,
            **item
        }

        buttons.append([
            InlineKeyboardButton(
                text=f"🎵 {item['title'][:45]}",
                callback_data=f"song:{key}"
            )
        ])

    navigation = []

    if pages > 1:
        navigation = [
            InlineKeyboardButton(
                text="◀️",
                callback_data=f"page:{page - 1}:{uid}"
            ),
            InlineKeyboardButton(
                text=f"{page + 1}/{pages}",
                callback_data="noop"
            ),
            InlineKeyboardButton(
                text="▶️",
                callback_data=f"page:{page + 1}:{uid}"
            )
        ]

        buttons.append(navigation)

    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ================= COMMANDS =================

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(tr(message.from_user.id, "start"))


@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(tr(message.from_user.id, "start"))


@dp.message(Command("music"))
async def music_command(message: Message, state: FSMContext):
    await state.set_state(Mode.music)
    await message.answer(tr(message.from_user.id, "music"))


@dp.message(Command("video"))
async def video_command(message: Message, state: FSMContext):
    await state.set_state(Mode.video)
    await message.answer(tr(message.from_user.id, "video"))


@dp.message(Command("history"))
async def history_command(message: Message):
    uid = message.from_user.id
    items = user(uid)["history"]

    if not items:
        await message.answer(tr(uid, "empty"))
        return

    await message.answer(
        tr(uid, "history") + "\n\n" + "\n\n".join(reversed(items)),
        disable_web_page_preview=True
    )


@dp.message(Command("lang"))
async def language_command(message: Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🇺🇿 O'zbek", callback_data="lang:uz"
        ),
        InlineKeyboardButton(
            text="🇷🇺 Русский", callback_data="lang:ru"
        ),
        InlineKeyboardButton(
            text="🇬🇧 English", callback_data="lang:en"
        )
    ]])

    await message.answer(
        tr(message.from_user.id, "lang"),
        reply_markup=keyboard
    )


@dp.message(Command("stop"))
async def stop_command(message: Message, state: FSMContext):
    uid = message.from_user.id
    await state.clear()

    job = jobs.get(uid)

    if job:
        job[1].set()
        await message.answer(tr(uid, "stopped"))
    else:
        await message.answer(tr(uid, "idle"))


# ================= LANGUAGE CALLBACK =================

@dp.callback_query(F.data.startswith("lang:"))
async def change_language(call: CallbackQuery):
    code = call.data.split(":")[1]

    if code in T:
        user(call.from_user.id)["lang"] = code
        save()

    await call.answer()
    await call.message.answer(tr(call.from_user.id, "ok"))


# ================= SEARCH HANDLER =================

async def search_handler(message: Message):
    uid = message.from_user.id

    status = await message.answer(tr(uid, "search"))

    try:
        results = await asyncio.to_thread(
            search_music, message.text[:100]
        )

        if not results:
            await status.edit_text(tr(uid, "none"))
            return

        searches[uid] = results

        if len(tracks) > 1000:
            tracks.clear()

        keyboard = make_keyboard(uid, 0)

        await status.edit_text(
            f"🎧 AX MUSIC\n\n"
            f"Topilgan ruxsatli qo'shiqlar: {len(results)} ta\n\n"
            f"Kerakli musiqani tanlang:",
            reply_markup=keyboard
        )

    except Exception:
        logging.exception("Search handler error")
        await status.edit_text(tr(uid, "error"))


@dp.message(Mode.music, F.text)
async def music_text(message: Message, state: FSMContext):
    await state.clear()
    await search_handler(message)


# ================= PAGE CALLBACK =================

@dp.callback_query(F.data.startswith("page:"))
async def page_callback(call: CallbackQuery):
    try:
        _, page_text, owner_text = call.data.split(":")
        page = int(page_text)
        owner = int(owner_text)

        if owner != call.from_user.id:
            await call.answer("Bu sizning qidiruvingiz emas.", show_alert=True)
            return

        if owner not in searches:
            await call.answer("Qidiruvni qaytadan yozing.", show_alert=True)
            return

        keyboard = make_keyboard(owner, page)

        await call.message.edit_reply_markup(
            reply_markup=keyboard
        )
        await call.answer()

    except Exception:
        logging.exception("Page error")
        await call.answer("Xatolik", show_alert=True)


@dp.callback_query(F.data == "noop")
async def noop(call: CallbackQuery):
    await call.answer()


# ================= SONG CALLBACK =================

@dp.callback_query(F.data.startswith("song:"))
async def song_callback(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    item = tracks.get(key)

    await call.answer()

    if not item or item["uid"] != call.from_user.id:
        await call.message.answer(
            "Qidiruvni qaytadan boshlang."
        )
        return

    await run_download(
        call.message,
        call.from_user.id,
        item["url"],
        audio=True,
        title=item["title"],
        artist=item["artist"]
    )


# ================= VIDEO HANDLER =================

@dp.message(Mode.video, F.text)
async def video_text(message: Message, state: FSMContext):
    await state.clear()

    uid = message.from_user.id
    match = re.search(r"https?://\S+", message.text)

    if not match:
        await message.answer(tr(uid, "bad"))
        return

    url = match.group().rstrip(".,!?")

    if not allowed(url):
        await message.answer(tr(uid, "bad"))
        return

    await run_download(
        message,
        uid,
        url,
        audio=False
    )


# ================= GENERAL TEXT =================

@dp.message(F.text.regexp(r"https?://\S+"))
async def link_handler(message: Message, state: FSMContext):
    await state.clear()

    uid = message.from_user.id
    match = re.search(r"https?://\S+", message.text)

    if not match:
        return

    url = match.group().rstrip(".,!?")

    if not allowed(url):
        await message.answer(tr(uid, "bad"))
        return

    await run_download(
        message,
        uid,
        url,
        audio=False
    )


@dp.message(F.text)
async def general_text(message: Message):
    await search_handler(message)


@dp.message()
async def other_message(message: Message):
    await message.answer(tr(message.from_user.id, "start"))


# ================= HEALTH SERVER =================

async def health(request):
    return web.Response(text="OK")


async def start_web_server():
    port = int(os.getenv("PORT", "10000"))

    app = web.Application()
    app.router.add_get("/", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(
        runner,
        "0.0.0.0",
        port
    )

    await site.start()

    logging.info("Web server started on port %s", port)


# ================= MAIN =================

async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s"
    )

    if not TOKEN:
        raise SystemExit(
            "BOT_TOKEN topilmadi. Environment variables ga token kiriting."
        )

    bot = Bot(TOKEN)

    try:
        await bot.get_me()

    except TelegramUnauthorizedError:
        await bot.session.close()
        raise SystemExit("BOT_TOKEN noto'g'ri!")

    await bot.set_my_commands([
        BotCommand(command="start", description="Start"),
        BotCommand(command="music", description="Search music"),
        BotCommand(command="video", description="Download video"),
        BotCommand(command="history", description="History"),
        BotCommand(command="lang", description="Language"),
        BotCommand(command="help", description="Help"),
        BotCommand(command="stop", description="Stop")
    ])

    if os.getenv("PORT"):
        await start_web_server()

    await bot.delete_webhook(drop_pending_updates=True)

    logging.info("AX MUSIC BOT IS RUNNING")

    try:
        await dp.start_polling(bot)

    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
