"""AX MUSIC: musiqa qidirish (Creative Commons) va video yuklovchi Telegram bot.

O'rnatish:  pip install -U aiogram aiohttp imageio-ffmpeg "yt-dlp[default,deno]"
Ishga tushirish:  BOT_TOKEN=... python bot.py
"""
import asyncio
import html
import json
import logging
import os
import re
import secrets
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest, TelegramUnauthorizedError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, CallbackQuery, ErrorEvent, FSInputFile,
                           InlineKeyboardButton, InlineKeyboardMarkup, Message)
from aiohttp import web
from yt_dlp.utils import DownloadCancelled, DownloadError

log = logging.getLogger("axmusic")

# ---------------- SOZLAMALAR ----------------
TOKEN = (os.getenv("BOT_TOKEN") or "").strip().strip("\"'")
DB_FILE = Path(os.getenv("DB_FILE", "data.json"))
MAX_SIZE = 49 * 1024 * 1024
PER_PAGE = 5
URL_RE = re.compile(r"https?://\S+")
HOSTS = ("youtube.com", "youtu.be", "soundcloud.com", "instagram.com",
         "tiktok.com", "facebook.com", "fb.watch", "twitter.com", "x.com")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

dp = Dispatcher()
limit = asyncio.Semaphore(2)
jobs: dict[int, threading.Event] = {}
searches: dict[int, tuple[str, list]] = {}  # uid -> (qidiruv id, natijalar)

# ---------------- TILLAR ----------------
KEYS = ("start", "music", "video", "search", "wait", "none", "bad", "error",
        "big", "busy", "stopped", "idle", "empty", "history", "lang", "ok",
        "license", "unavailable", "old", "found", "best", "listen")

TEXTS = {
    "uz": (
        "Assalomu alaykum! 🎵\n\nMusiqa nomini yoki video havolasini yuboring.\n\n"
        "/music - Musiqa qidirish\n/video - Video yuklash\n/history - Tarix\n"
        "/lang - Til\n/stop - To'xtatish",
        "Qo'shiq yoki ijrochi nomini yozing:", "Video havolasini yuboring:",
        "🔎 Musiqa qidirilmoqda...", "⏳ Yuklanmoqda...",
        "Musiqa topilmadi. Boshqa nom yozing.",
        "Bu havola qo'llab-quvvatlanmaydi.", "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "Fayl 49 MB dan katta.", "Avvalgi jarayon tugashini kuting.",
        "Jarayon to'xtatildi.", "Faol jarayon yo'q.", "Tarix bo'sh.",
        "📚 Yuklashlar tarixi:", "Tilni tanlang:", "Til o'zgartirildi.",
        "Bu qo'shiqni yuklashga ruxsat tasdiqlanmagan.",
        "❌ Yuklab bo'lmadi: video yopiq, o'chirilgan yoki sayt botni blokladi.",
        "Qidiruv eskirgan, qaytadan yozing.", "TOPILGAN QO'SHIQLAR: {n} ta",
        "▶️ ENG MOSINI YUKLASH", "Bu qo'shiqni yuklashga ruxsat yo'q. Rasmiy sahifada tinglang:",
    ),
    "ru": (
        "Здравствуйте! 🎵\n\nОтправьте название песни или ссылку на видео.\n\n"
        "/music - Поиск музыки\n/video - Скачать видео\n/history - История\n"
        "/lang - Язык\n/stop - Остановить",
        "Введите название песни или исполнителя:", "Отправьте ссылку на видео:",
        "🔎 Поиск музыки...", "⏳ Загрузка...",
        "Музыка не найдена.",
        "Эта ссылка не поддерживается.", "❌ Произошла ошибка. Попробуйте ещё раз.",
        "Файл больше 49 МБ.", "Дождитесь завершения предыдущего процесса.",
        "Остановлено.", "Нет активных задач.", "История пуста.",
        "📚 История загрузок:", "Выберите язык:", "Язык изменён.",
        "Нет подтверждения разрешения на скачивание.",
        "❌ Не удалось скачать: видео закрыто, удалено или сайт заблокировал бота.",
        "Поиск устарел, повторите.", "НАЙДЕНО ПЕСЕН: {n}",
        "▶️ СКАЧАТЬ ЛУЧШЕЕ", "Скачивание не разрешено. Слушайте на официальной странице:",
    ),
    "en": (
        "Hello! 🎵\n\nSend a song name or a video link.\n\n"
        "/music - Search music\n/video - Download video\n/history - History\n"
        "/lang - Language\n/stop - Stop",
        "Enter a song or artist name:", "Send a video link:",
        "🔎 Searching...", "⏳ Downloading...",
        "No music found. Try another name.",
        "This link is not supported.", "❌ An error occurred. Try again.",
        "File is larger than 49 MB.", "Wait for the previous process.",
        "Stopped.", "No active process.", "History is empty.",
        "📚 Download history:", "Choose a language:", "Language changed.",
        "Download permission could not be verified.",
        "❌ Download failed: the video is private, removed, or the site blocked the bot.",
        "Search expired, send it again.", "SONGS FOUND: {n}",
        "▶️ DOWNLOAD BEST MATCH", "Download is not permitted. Listen on the official page:",
    ),
}
T = {lang: dict(zip(KEYS, values, strict=True)) for lang, values in TEXTS.items()}


class Mode(StatesGroup):
    music = State()
    video = State()


class TooBig(Exception):
    pass


# ---------------- BAZA ----------------
def load_db() -> dict:
    try:
        data = json.loads(DB_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


DB = load_db()


def user(uid: int) -> dict:
    record = DB.setdefault(str(uid), {})
    record.setdefault("lang", "uz")
    record.setdefault("history", [])
    return record


def tr(uid: int, key: str) -> str:
    return T.get(user(uid)["lang"], T["uz"])[key]


def save() -> None:
    try:
        temp = DB_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps(DB, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(DB_FILE)
    except OSError:
        log.exception("Bazani saqlab bo'lmadi")


# ---------------- YT-DLP ----------------
def base_options(**extra) -> dict:
    options = {"quiet": True, "no_warnings": True, "noplaylist": True,
               "socket_timeout": 30, "retries": 3, "ffmpeg_location": FFMPEG}
    cookies = os.getenv("COOKIES_FILE")  # ixtiyoriy: o'z cookies.txt faylingiz
    if cookies and os.path.isfile(cookies):
        options["cookiefile"] = cookies
    options.update(extra)
    return options


def licensed(info: dict) -> bool:
    name = str(info.get("license") or "").lower()
    link = str(info.get("license_url") or "").lower()
    return (name.startswith(("cc-", "cc0"))
            or "creative commons" in name or "public domain" in name
            or "creativecommons.org/" in link)


def search_music(query: str) -> list[dict]:
    with yt_dlp.YoutubeDL(base_options(ignoreerrors=True)) as ydl:
        data = ydl.extract_info(f"scsearch10:{query}", download=False) or {}
    results = OrderedDict()
    for item in data.get("entries") or []:
        if not item:
            continue
        url, title = item.get("webpage_url"), item.get("title")
        duration = item.get("duration") or 0
        if url and title and (not duration or 30 <= duration <= 900):
            results[url] = {"url": url, "title": title,
                            "artist": item.get("uploader") or "Unknown",
                            "duration": int(duration), "free": licensed(item)}
    return list(results.values())


def download(url: str, folder: str, stop: threading.Event, audio: bool):
    def hook(data):
        if stop.is_set():
            raise DownloadCancelled()
        if data.get("downloaded_bytes", 0) > MAX_SIZE:
            raise TooBig()

    options = base_options(
        outtmpl=os.path.join(folder, "media.%(ext)s"),
        progress_hooks=[hook],
        max_filesize=MAX_SIZE,
    )
    if audio:
        options.update(
            format="bestaudio/best",
            postprocessors=[{"key": "FFmpegExtractAudio",
                             "preferredcodec": "mp3", "preferredquality": "192"}],
        )
    else:
        options.update(
            format="bv*[filesize_approx<?40M]+ba/b[filesize_approx<?48M]/wv*+wa/w",
            format_sort=["res:720", "vcodec:h264", "acodec:aac"],
            merge_output_format="mp4",
        )

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
        if audio and not licensed(info):
            raise PermissionError
        if info.get("is_live"):
            raise DownloadError("live stream")
        info = ydl.extract_info(url, download=True)

    # Faqat tayyor fayl: media.mp4 (media.f137.mp4 kabi bo'laklar emas)
    files = [p for p in Path(folder).glob("media.*")
             if p.name.count(".") == 1 and p.suffix not in (".part", ".ytdl")]
    if audio:
        files = [p for p in files if p.suffix == ".mp3"]
    if not files:
        size = info.get("filesize") or info.get("filesize_approx") or 0
        if size > MAX_SIZE:
            raise TooBig()
        raise RuntimeError("Tayyor fayl yaratilmadi")
    if files[0].stat().st_size > MAX_SIZE:
        raise TooBig()
    return files[0], info.get("title") or "Media"


# ---------------- YUKLASH ----------------
async def run_download(message: Message, uid: int, url: str, audio: bool, artist: str = ""):
    if uid in jobs:
        await message.answer(tr(uid, "busy"))
        return
    stop = jobs[uid] = threading.Event()
    status = None
    try:
        status = await message.answer(tr(uid, "wait"))
        async with limit:
            if stop.is_set():
                return
            with tempfile.TemporaryDirectory() as folder:
                path, title = await asyncio.to_thread(download, url, folder, stop, audio)
                if stop.is_set():
                    return
                file = FSInputFile(path)
                if audio:
                    await message.answer_audio(file, title=title[:64],
                                               performer=artist[:64] or None,
                                               caption=f"🎵 {url}"[:1024],
                                               request_timeout=300)
                elif path.suffix == ".mp4":
                    await message.answer_video(file, caption=title[:200],
                                               supports_streaming=True,
                                               request_timeout=300)
                else:
                    await message.answer_document(file, caption=title[:200],
                                                  request_timeout=300)
        history = user(uid)["history"]
        history.append(f"{title[:60]}\n{url[:250]}")
        del history[:-10]
        save()
    except DownloadCancelled:
        pass  # /stop javobi allaqachon yuborilgan
    except TooBig:
        await message.answer(tr(uid, "big"))
    except PermissionError:
        await message.answer(tr(uid, "license"))
    except DownloadError as error:
        log.warning("yt-dlp: %s", error)
        await message.answer(tr(uid, "unavailable"))
    except Exception:
        log.exception("Yuklashda xato")
        await message.answer(tr(uid, "error"))
    finally:
        jobs.pop(uid, None)
        if status:
            try:
                await status.delete()
            except TelegramBadRequest:
                pass


async def handle_link(message: Message):
    uid = message.from_user.id
    match = URL_RE.search(message.text)
    url = match.group().rstrip(".,!?)") if match else ""
    host = (urlparse(url).hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in HOSTS):
        await message.answer(tr(uid, "bad"))
        return
    await run_download(message, uid, url, audio=host.endswith("soundcloud.com"))


# ---------------- QIDIRUV ----------------
def results_text(uid: int, page: int) -> str:
    items = searches[uid][1]
    lines = [f"<b>{tr(uid, 'found').format(n=len(items))}</b>", ""]
    start = page * PER_PAGE
    for i, item in enumerate(items[start:start + PER_PAGE], start + 1):
        minutes, seconds = divmod(item["duration"], 60)
        lines.append(f"<b>{i:02}.</b> {html.escape(item['title'][:80])}")
        lines.append(f"      <i>{html.escape(item['artist'][:40])} · {minutes}:{seconds:02}</i>")
    return "\n".join(lines)


def keyboard(uid: int, page: int) -> InlineKeyboardMarkup:
    token, items = searches[uid]
    pages = (len(items) + PER_PAGE - 1) // PER_PAGE
    start = page * PER_PAGE
    best = next((i for i, item in enumerate(items) if item["free"]), 0)
    rows = [
        [InlineKeyboardButton(text=tr(uid, "best"), callback_data=f"song:{token}:{best}")],
        [InlineKeyboardButton(text=str(i + 1), callback_data=f"song:{token}:{i}")
         for i in range(start, min(start + PER_PAGE, len(items)))],
    ]
    if pages > 1:
        rows.append([
            InlineKeyboardButton(text="◀️", callback_data=f"page:{token}:{(page - 1) % pages}"),
            InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"),
            InlineKeyboardButton(text="▶️", callback_data=f"page:{token}:{(page + 1) % pages}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def handle_search(message: Message):
    uid = message.from_user.id
    query = " ".join(message.text.split())[:100]
    status = await message.answer(tr(uid, "search"))
    try:
        results = await asyncio.wait_for(asyncio.to_thread(search_music, query), 120)
        if not results:
            await status.edit_text(tr(uid, "none"))
            return
        searches[uid] = (secrets.token_hex(4), results)
        await status.edit_text(results_text(uid, 0), parse_mode="HTML",
                               reply_markup=keyboard(uid, 0))
    except Exception:
        log.exception("Qidiruvda xato")
        await status.edit_text(tr(uid, "error"))


# ---------------- BUYRUQLAR ----------------
@dp.message(CommandStart())
@dp.message(Command("help"))
async def start(message: Message, state: FSMContext):
    await state.clear()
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
    text = tr(uid, "history") + "\n\n" + "\n\n".join(reversed(items))
    await message.answer(text[:4096], disable_web_page_preview=True)


@dp.message(Command("lang"))
async def language_command(message: Message):
    buttons = [InlineKeyboardButton(text=text, callback_data=f"lang:{code}")
               for code, text in (("uz", "🇺🇿 O'zbek"), ("ru", "🇷🇺 Русский"),
                                  ("en", "🇬🇧 English"))]
    await message.answer(tr(message.from_user.id, "lang"),
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]))


@dp.message(Command("stop"))
async def stop_command(message: Message, state: FSMContext):
    uid = message.from_user.id
    await state.clear()
    if uid in jobs:
        jobs[uid].set()
        await message.answer(tr(uid, "stopped"))
    else:
        await message.answer(tr(uid, "idle"))


# ---------------- TUGMALAR ----------------
@dp.callback_query(F.data.startswith("lang:"))
async def change_language(call: CallbackQuery):
    code = call.data.split(":")[1]
    if code in T:
        user(call.from_user.id)["lang"] = code
        save()
    await call.answer()
    await call.message.answer(tr(call.from_user.id, "ok"))


@dp.callback_query(F.data.startswith(("page:", "song:")))
async def search_buttons(call: CallbackQuery):
    uid = call.from_user.id
    action, token, number = call.data.split(":")
    saved = searches.get(uid)
    if not saved or saved[0] != token:
        await call.answer(tr(uid, "old"), show_alert=True)
        return
    await call.answer()
    if action == "page":
        try:
            page = int(number)
            await call.message.edit_text(results_text(uid, page), parse_mode="HTML",
                                         reply_markup=keyboard(uid, page))
        except TelegramBadRequest:
            pass  # sahifa o'zgarmagan
        return
    item = saved[1][int(number)]
    if not item["free"]:
        await call.message.answer(f"{tr(uid, 'listen')}\n{item['url']}")
        return
    await run_download(call.message, uid, item["url"], audio=True, artist=item["artist"])


@dp.callback_query(F.data == "noop")
async def noop(call: CallbackQuery):
    await call.answer()


# ---------------- MATNLAR ----------------
@dp.message(F.text.regexp(URL_RE, mode="search"))
async def link_message(message: Message, state: FSMContext):
    await state.clear()
    await handle_link(message)


@dp.message(Mode.video, F.text)
async def not_a_link(message: Message):
    await message.answer(tr(message.from_user.id, "bad"))


@dp.message(F.text)
async def text_message(message: Message, state: FSMContext):
    await state.clear()
    await handle_search(message)


@dp.message()
async def other_message(message: Message):
    await message.answer(tr(message.from_user.id, "start"))


@dp.errors()
async def on_error(event: ErrorEvent):
    log.error("Kutilmagan xato", exc_info=event.exception)
    return True


# ---------------- ISHGA TUSHIRISH ----------------
async def start_web_server() -> web.AppRunner:
    app = web.Application()

    async def health(_):
        return web.Response(text="OK")

    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ["PORT"])).start()
    return runner


async def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)s | %(message)s")
    if not TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. Environment variables ga kiriting.")

    runner = await start_web_server() if os.getenv("PORT") else None
    bot = Bot(TOKEN)
    try:
        await bot.get_me()
        await bot.set_my_commands([
            BotCommand(command=c, description=d) for c, d in (
                ("start", "Start the bot"), ("music", "Search music"),
                ("video", "Download video"), ("history", "History"),
                ("lang", "Change language"), ("help", "Help"),
                ("stop", "Stop current process"))
        ])
        await bot.delete_webhook(drop_pending_updates=True)
        log.info("AX MUSIC ishga tushdi (yt-dlp %s)", yt_dlp.version.__version__)
        await dp.start_polling(bot)
    except TelegramUnauthorizedError:
        raise SystemExit("BOT_TOKEN noto'g'ri!")
    finally:
        await bot.session.close()
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
