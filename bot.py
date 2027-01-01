import asyncio
import glob
import html
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlparse

import yt_dlp
from aiogram import Bot, Dispatcher, F
from aiohttp import web
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, CallbackQuery, FSInputFile,
                           InlineKeyboardButton, InlineKeyboardMarkup, Message)

try:
    from shazamio import Shazam
except Exception:  # o'rnatilmasa ham bot ishlayveradi
    Shazam = None

# Ortiqcha bo'sh joy va qo'shtirnoqlar olib tashlanadi
TOKEN = (os.getenv("BOT_TOKEN") or "").strip().strip("\"'").strip()
# yt-dlp pip orqali o'rnatilgan deno'ni topa olishi uchun
os.environ["PATH"] += os.pathsep + os.path.dirname(sys.executable)

# Tizimda ffmpeg bo'lsa (Termux) o'shani, bo'lmasa (Render) paketdagini ishlatamiz
FFMPEG = shutil.which("ffmpeg")
if not FFMPEG:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

MAX_SIZE = 49 * 1024 * 1024  # Telegram bot limiti 50 MB
DB_FILE = "data.json"
HOSTS = ("instagram.com", "tiktok.com", "youtube.com", "youtu.be",
         "facebook.com", "fb.watch", "soundcloud.com",
         "pinterest.com", "pin.it", "snapchat.com", "reddit.com", "vk.com", "likee.video", "twitter.com", "x.com")

T = {
    "uz": {
        "start": "Assalomu alaykum, Axmadovning botiga xush kelibsiz!\n\nVideo havolasini yoki qo'shiq nomini yuboring.",
        "help": "/music - musiqa qidirish\n/video - video yuklash\n/history - tarix\n/lang - til\n/stop - to'xtatish",
        "ask_music": "Qo'shiq yoki ijrochi nomini yozing.",
        "ask_video": "Video havolasini yuboring.",
        "wait": "⏳ Yuklanmoqda...", "search": "🔎 Qidirilmoqda...",
        "bad": "Bu havola qo'llab-quvvatlanmaydi.",
        "big": "Fayl 50 MB dan katta.",
        "error": "❌ Yuklab bo'lmadi. Havola yopiq yoki sayt bloklagan bo'lishi mumkin.",
        "none": "Hech narsa topilmadi.", "empty": "Tarix bo'sh.",
        "stopped": "To'xtatildi.", "idle": "Faol jarayon yo'q.",
        "busy": "Avvalgi yuklash tugashini kuting yoki /stop bosing.",
        "lang": "Tilni tanlang:", "ok": "✅ Til o'zgardi.",
    },
    "ru": {
        "start": "Здравствуйте, добро пожаловать в бот Axmadov!\n\nОтправьте ссылку на видео или название песни.",
        "help": "/music - поиск музыки\n/video - скачать видео\n/history - история\n/lang - язык\n/stop - остановить",
        "ask_music": "Напишите название песни или исполнителя.",
        "ask_video": "Отправьте ссылку на видео.",
        "wait": "⏳ Загрузка...", "search": "🔎 Поиск...",
        "bad": "Эта ссылка не поддерживается.",
        "big": "Файл больше 50 МБ.",
        "error": "❌ Не удалось скачать. Ссылка закрыта или сайт блокирует.",
        "none": "Ничего не найдено.", "empty": "История пуста.",
        "stopped": "Остановлено.", "idle": "Нет активных задач.",
        "busy": "Дождитесь окончания загрузки или нажмите /stop.",
        "lang": "Выберите язык:", "ok": "✅ Язык изменён.",
    },
    "en": {
        "start": "Hello, welcome to Axmadov's bot!\n\nSend a video link or a song name.",
        "help": "/music - search music\n/video - download video\n/history - history\n/lang - language\n/stop - stop",
        "ask_music": "Type a song or artist name.",
        "ask_video": "Send a video link.",
        "wait": "⏳ Downloading...", "search": "🔎 Searching...",
        "bad": "This link is not supported.",
        "big": "The file is over 50 MB.",
        "error": "❌ Download failed. The link is private or the site blocks it.",
        "none": "Nothing found.", "empty": "History is empty.",
        "stopped": "Stopped.", "idle": "Nothing is running.",
        "busy": "Wait for the current download or press /stop.",
        "lang": "Choose a language:", "ok": "✅ Language changed.",
    },
}


class Mode(StatesGroup):
    music = State()


dp = Dispatcher()
jobs = {}  # user_id -> (asyncio task, stop event)
limit = asyncio.Semaphore(2)

try:
    with open(DB_FILE, encoding="utf-8") as f:
        DB = json.load(f)
except (OSError, ValueError):
    DB = {}


VIDEO_BUTTONS = InlineKeyboardMarkup(inline_keyboard=[[
    InlineKeyboardButton(text="🎵 Musiqa", callback_data="conv:music"),
    InlineKeyboardButton(text="⭕ Round", callback_data="conv:round"),
]])


def user(uid):
    return DB.setdefault(str(uid), {"lang": "uz", "history": []})


def tr(uid, key):
    return T[user(uid)["lang"]][key]


def save():
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(DB, f, ensure_ascii=False)


def allowed(url):
    host = (urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in HOSTS)


def download(url, folder, audio, stop):
    def hook(d):
        if stop.is_set() or d.get("downloaded_bytes", 0) > MAX_SIZE:
            raise yt_dlp.utils.DownloadCancelled()

    opts = {
        "outtmpl": os.path.join(folder, "%(id)s.%(ext)s"),
        "format": "bestaudio[protocol^=http]/bestaudio/best" if audio
        else "b[ext=mp4][height<=720]/bv*[height<=720]+ba/b",
        "merge_output_format": "mp4",  # ovoz va tasvir alohida bo'lsa birlashtiriladi
        "noplaylist": True, "quiet": True,
        "ffmpeg_location": FFMPEG, "socket_timeout": 30,
        "max_filesize": MAX_SIZE, "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = [p for p in glob.glob(os.path.join(folder, "*"))
             if not p.endswith((".part", ".ytdl"))]
    return (files[0] if files else None), info.get("title") or "video"


links = {}  # qo'shiq id -> (havola, nom)


CYR = dict(zip("абвгдежзийклмнопрстуфхцчшъыьэюяёўқғҳ",
               ["a", "b", "v", "g", "d", "e", "j", "z", "i", "y", "k", "l", "m",
                "n", "o", "p", "r", "s", "t", "u", "f", "x", "ts", "ch", "sh", "",
                "i", "", "e", "yu", "ya", "yo", "o", "q", "g", "h"]))


def norm(text):
    text = "".join(CYR.get(c, c) for c in (text or "").lower())
    text = text.replace("x", "h")  # Shaxzoda va Shahzoda bir xil hisoblanadi
    return re.sub(r"[\W_]+", " ", re.sub(r"['`ʻʼ‘’]", "", text)).strip()


def score(query, r):
    words = norm(query).split()
    text = norm(f"{r.get('title')} {r.get('channel') or r.get('uploader') or ''}")
    return sum(w in text for w in words) / len(words) if words else 0


cache = {}  # so'rov -> natijalar


def search(query):
    key = norm(query)
    if key not in cache:
        found = find_songs(query)
        if not found:
            return found
        if len(cache) >= 100:
            cache.pop(next(iter(cache)))
        cache[key] = found
    return cache[key]


def find_songs(query):
    opts = {"quiet": True, "extract_flat": True, "socket_timeout": 30}
    for prefix in ("ytsearch", "scsearch"):
        entries = []
        # Avval oddiy qidiruv, kam chiqsa o'zbekcha
        for q in (query, f"{query} uzbek qo'shiq"):
            # 5 ta mos natija topilgan bo'lsa, ikkinchi so'rov kerak emas
            if sum(1 for r in entries if r and score(query, r) >= 0.6) >= 5:
                break
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    entries += ydl.extract_info(f"{prefix}15:{q}", download=False)["entries"]
            except Exception:
                logging.exception("%s ishlamadi", prefix)
        results, seen = [], set()
        entries = sorted((r for r in entries if r), key=lambda r: -score(query, r))
        for r in entries:
            if r["id"] in seen or score(query, r) < 0.6 or (r.get("duration") or 0) > 900:
                continue
            seen.add(r["id"])
            url = r.get("webpage_url") or r.get("url")
            links[str(r["id"])] = (url, r.get("title") or query)
            results.append(r)
        if results:
            return results[:10]
    return []


def download_song(url, name, folder, stop):
    try:
        return download(url, tempfile.mkdtemp(dir=folder), True, stop)
    except yt_dlp.utils.DownloadCancelled:
        raise
    except Exception:
        logging.exception("Asosiy manba ishlamadi, SoundCloud sinaladi")
    query = re.sub(r"\(.*?\)|\[.*?\]", "", name.split("|")[0]).strip() or name
    opts = {"quiet": True, "ignoreerrors": True, "socket_timeout": 30}
    with yt_dlp.YoutubeDL(opts) as ydl:
        entries = ydl.extract_info(f"scsearch5:{query}", download=False)["entries"]
    for r in entries:
        if r and score(query, r) >= 0.8 and 45 <= (r.get("duration") or 0) <= 900:
            return download(r["webpage_url"], tempfile.mkdtemp(dir=folder), True, stop)
    raise RuntimeError("YouTube bermadi, SoundCloud'da ham mos qo'shiq yo'q (Logs'ga qarang)")


async def send_media(message, uid, url, audio, name=""):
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
                    path, title = await asyncio.to_thread(download_song, url, name, folder, stop)
                else:
                    path, title = await asyncio.to_thread(download, url, folder, audio, stop)
                if not path or os.path.getsize(path) > MAX_SIZE:
                    await message.answer(tr(uid, "big"))
                    return
                file = FSInputFile(path)
                if audio:
                    await message.answer_audio(file, title=title[:64])
                else:
                    await message.answer_video(file, caption=title[:200],
                                               reply_markup=VIDEO_BUTTONS)
        history = user(uid)["history"]
        history.append(f"{title[:60]}\n{url}")
        del history[:-10]
        save()
    except asyncio.CancelledError:
        stop.set()
    except yt_dlp.utils.DownloadCancelled:
        if not stop.is_set():
            await message.answer(tr(uid, "big"))
    except Exception as e:
        logging.exception("Yuklashda xato")
        # Sababni ko'rsatamiz, shunda muammoni aniqlash oson bo'ladi
        await message.answer(f"{tr(uid, 'error')}\n\nSabab: {str(e)[:250]}")
    finally:
        jobs.pop(uid, None)
        if status:
            try:
                await status.delete()
            except Exception:
                pass


async def ffmpeg(*args):
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-y", "-loglevel", "error", *args)
    try:
        code = await asyncio.wait_for(proc.wait(), 180)
    finally:
        if proc.returncode is None:
            proc.kill()
    if code != 0:
        raise RuntimeError("ffmpeg xatosi")


async def find_song(message, source, folder):
    sound = os.path.join(folder, "sound.mp3")
    await ffmpeg("-i", source, "-vn", "-b:a", "128k", sound)
    track = None
    try:
        result = await asyncio.wait_for(Shazam().recognize(sound), 40)
        track = result.get("track")
    except Exception:
        logging.exception("Shazam xatosi")
    if not track:
        await message.answer("Qo'shiq aniqlanmadi. Videodagi ovozning o'zi:")
        await message.answer_audio(FSInputFile(sound), title="Videodagi ovoz")
        return
    name = f"{track.get('subtitle', '')} - {track.get('title', '')}"
    results = []
    try:
        results = await asyncio.to_thread(search, name)
    except Exception:
        logging.exception("Qidiruvda xato")
    buttons = [[InlineKeyboardButton(
        text=(r.get("title") or r["id"])[:60],
        callback_data=f"song:{r['id']}")] for r in results[:5]]
    await message.answer(
        f"🎵 {name}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None)


@dp.callback_query(F.data.startswith("conv:"))
async def convert(call: CallbackQuery, bot: Bot):
    await call.answer()
    video = getattr(call.message, "video", None)
    await run_convert(call.message, call.from_user.id, video, call.data, bot)


@dp.message(F.video)
async def user_video(message: Message, bot: Bot):
    await run_convert(message, message.from_user.id, message.video, "conv:round", bot)


async def run_convert(message, uid, video, kind, bot):
    if not video:
        await message.answer(tr(uid, "error"))
        return
    if (video.file_size or 0) > 20 * 1024 * 1024:  # bot faqat 20 MB gacha yuklab oladi
        await message.answer("⚠️ Video 20 MB dan katta.")
        return
    if uid in jobs:
        await message.answer(tr(uid, "busy"))
        return
    jobs[uid] = (asyncio.current_task(), threading.Event())
    status = None
    try:
        status = await message.answer(tr(uid, "wait"))
        async with limit:
            with tempfile.TemporaryDirectory() as folder:
                source = os.path.join(folder, "in.mp4")
                await bot.download(video.file_id, destination=source)
                if kind == "conv:music":
                    await find_song(message, source, folder)
                else:
                    out = os.path.join(folder, "round.mp4")
                    await ffmpeg("-i", source, "-t", "59",
                                 "-vf", "crop='min(iw,ih)':'min(iw,ih)',scale=384:384",
                                 "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                                 "-pix_fmt", "yuv420p", "-threads", "1", "-c:a", "aac", out)
                    await message.answer_video_note(FSInputFile(out), length=384)
    except asyncio.CancelledError:
        pass
    except Exception:
        logging.exception("Konvertatsiya xatosi")
        await message.answer("❌ Bo'lmadi. Videoda ovoz bo'lmasligi mumkin.")
    finally:
        jobs.pop(uid, None)
        if status:
            try:
                await status.delete()
            except Exception:
                pass


@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(tr(message.from_user.id, "start"))


@dp.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer(tr(message.from_user.id, "help"))


@dp.message(Command("music"))
async def music(message: Message, state: FSMContext):
    await state.set_state(Mode.music)
    await message.answer(tr(message.from_user.id, "ask_music"))


@dp.message(Command("video"))
async def video(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(tr(message.from_user.id, "ask_video"))


@dp.message(Command("history"))
async def history(message: Message):
    uid = message.from_user.id
    items = user(uid)["history"]
    await message.answer("\n\n".join(reversed(items)) if items else tr(uid, "empty"),
                         disable_web_page_preview=True)


@dp.message(Command("lang"))
async def lang(message: Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="lang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
        InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en"),
    ]])
    await message.answer(tr(message.from_user.id, "lang"), reply_markup=keyboard)


@dp.message(Command("stop"))
async def stop_cmd(message: Message, state: FSMContext):
    uid = message.from_user.id
    await state.clear()
    job = jobs.get(uid)
    if job:
        job[1].set()
        job[0].cancel()
    await message.answer(tr(uid, "stopped" if job else "idle"))


@dp.callback_query(F.data.startswith("lang:"))
async def set_lang(call: CallbackQuery):
    code = call.data.split(":")[1]
    if code in T:
        user(call.from_user.id)["lang"] = code
        save()
    await call.answer()
    await call.message.answer(tr(call.from_user.id, "ok"))


@dp.callback_query(F.data.startswith("song:"))
async def song(call: CallbackQuery):
    await call.answer()
    item = links.get(call.data.split(":", 1)[1])
    if not item:
        await call.message.answer("Qidiruvni qaytadan yozing.")
        return
    await send_media(call.message, call.from_user.id, item[0], audio=True, name=item[1])


@dp.message(F.text.regexp(r"https?://"))
async def link(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    url = re.search(r"https?://\S+", message.text).group()
    if not allowed(url):
        await message.answer(tr(uid, "bad"))
        return
    await send_media(message, uid, url, audio=False)


PER_PAGE = 5
searches = {}  # (chat_id, message_id) -> natijalar


def clock(seconds):
    if not seconds:
        return "--:--"
    m, sec = divmod(int(seconds), 60)
    return f"{m}:{sec:02d}"


def card(results, page):
    pages = (len(results) - 1) // PER_PAGE + 1
    top = results[0]

    def info(r):
        name = html.escape((r.get("title") or r["id"])[:55])
        artist = html.escape((r.get("channel") or r.get("uploader") or "Musiqa")[:30])
        return name, f"{artist} · {clock(r.get('duration'))}"

    name, meta = info(top)
    lines = ["🎧 <b>AX MUSIC</b>", "",
             "🔎 ENG MOS NATIJA", f"<b>{name}</b>", meta, "",
             f"<b>TOPILGAN QO'SHIQLAR</b>: {len(results)} ta", ""]
    first = page * PER_PAGE
    numbers = []
    for i, r in enumerate(results[first:first + PER_PAGE], first + 1):
        name, meta = info(r)
        lines += [f"<b>{i:02d}.</b> {name}", f"      <i>{meta}</i>"]
        numbers.append(InlineKeyboardButton(text=f"{i:02d}", callback_data=f"song:{r['id']}"))
    nav = [InlineKeyboardButton(text="◀️", callback_data=f"page:{(page - 1) % pages}"),
           InlineKeyboardButton(text=f"{page + 1:02d} / {pages:02d}", callback_data="noop"),
           InlineKeyboardButton(text="▶️", callback_data=f"page:{(page + 1) % pages}")]
    play = [InlineKeyboardButton(text="▶️ ENG MOSINI YUKLASH", callback_data=f"song:{top['id']}")]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=[play, numbers, nav])


@dp.callback_query(F.data == "noop")
async def noop(call: CallbackQuery):
    await call.answer()


@dp.callback_query(F.data.startswith("page:"))
async def turn_page(call: CallbackQuery):
    results = searches.get((call.message.chat.id, call.message.message_id))
    if not results:
        await call.answer("Qidiruvni qaytadan yozing.", show_alert=True)
        return
    text, keyboard = card(results, int(call.data.split(":")[1]))
    await call.answer()
    await call.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")


@dp.message(F.text & ~F.text.startswith("/"))
async def find(message: Message):
    uid = message.from_user.id
    status = await message.answer(tr(uid, "search"))
    try:
        results = await asyncio.to_thread(search, message.text[:100])
        if not results:
            await status.edit_text(tr(uid, "none"))
            return
        searches[(status.chat.id, status.message_id)] = results
        if len(searches) > 200:
            searches.pop(next(iter(searches)))
        text, keyboard = card(results, 0)
        await status.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        logging.exception("Qidiruvda xato")
        await status.edit_text(tr(uid, "error"))


@dp.message()
async def other(message: Message):
    await message.answer(tr(message.from_user.id, "help"))


async def health(request):
    return web.Response(text="OK")


async def main():
    logging.basicConfig(level=logging.INFO)
    if not TOKEN:
        raise SystemExit("BOT_TOKEN o'zgaruvchisi kiritilmagan")
    bot = Bot(TOKEN)
    try:
        await bot.get_me()
    except TelegramUnauthorizedError:
        await bot.session.close()
        raise SystemExit("BOT_TOKEN noto'g'ri: @BotFather'dan yangi token olib, Render Environment'ga qo'ying")
    names = {"start": "Start the bot", "music": "Search music",
             "video": "Download video", "history": "History",
             "lang": "Change language", "help": "Help",
             "stop": "Stop current process"}
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in names.items()])
    # Render Web Service ochiq port talab qiladi
    if os.getenv("PORT"):
        app = web.Application()
        app.router.add_get("/", health)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT"))).start()
    await bot.delete_webhook()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
