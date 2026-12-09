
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

# ================= CONFIG =================

BOT_TOKEN = os.getenv("BOT_TOKEN", "TOKENINGIZNI_BU_YERGA_QOYING")
PORT = int(os.getenv("PORT", "10000"))
DB_PATH = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
MAX_SIZE = 48 * 1024 * 1024

Path("downloads").mkdir(exist_ok=True)
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(
    BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()
router = Router()
dp.include_router(router)

active_tasks = {}

# ================= DATABASE =================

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
            kind TEXT,
            title TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS favorites(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            title TEXT,
            url TEXT,
            UNIQUE(user_id,url)
        );
        """)
        await db.commit()


async def language(user_id):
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
        return row[0]


async def save_history(user_id, kind, title):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO history(user_id,kind,title) VALUES(?,?,?)",
            (user_id, kind, title[:200])
        )
        await db.commit()


# ================= TEXTS =================

TEXTS = {
    "uz": {
        "welcome": "👋 <b>Axmadov_music</b> botiga xush kelibsiz!\n\n🎵 Musiqa qidiring.\n🎬 Video yuklang.\n❤️ Sevimlilaringizni saqlang.\n🕘 Tarixni ko'ring.",
        "help": "ℹ️ <b>Yordam</b>\n\n/music — Musiqa qidirish\n/video — Video yuklash\n/playlist — Sevimlilar\n/history — Tarix\n/stats — Statistika\n/lang — Til\n/stop — To'xtatish",
        "music": "🎵 Qo'shiq yoki ijrochi nomini yuboring:",
        "video": "🎬 Ruxsatingiz bor video havolasini yuboring:",
        "search": "🔎 Qidirilmoqda...",
        "loading": "⏳ Yuklanmoqda...",
        "error": "❌ Xatolik yuz berdi. Qayta urinib ko'ring.",
        "empty": "Hech narsa topilmadi.",
        "stopped": "🛑 Jarayon to'xtatildi.",
        "no_task": "Faol jarayon mavjud emas.",
        "lang": "Tilni tanlang:",
        "saved": "❤️ Sevimlilarga saqlandi!",
        "history_empty": "Tarix hozircha bo'sh.",
        "playlist_empty": "Sevimlilar hozircha bo'sh.",
        "rights": "⚠️ Faqat yuklashga ruxsatingiz bo'lgan videolardan foydalaning."
    },
    "ru": {
        "welcome": "👋 Добро пожаловать в Axmadov_music!",
        "help": "ℹ️ Помощь\n/music — Музыка\n/video — Видео\n/playlist — Избранное\n/history — История\n/stats — Статистика\n/lang — Язык\n/stop — Стоп",
        "music": "🎵 Введите название песни:",
        "video": "🎬 Отправьте разрешённую ссылку:",
        "search": "🔎 Поиск...",
        "loading": "⏳ Загрузка...",
        "error": "❌ Произошла ошибка.",
        "empty": "Ничего не найдено.",
        "stopped": "🛑 Остановлено.",
        "no_task": "Нет активного процесса.",
        "lang": "Выберите язык:",
        "saved": "❤️ Сохранено!",
        "history_empty": "История пуста.",
        "playlist_empty": "Избранное пусто.",
        "rights": "⚠️ Загружайте только разрешённые материалы."
    },
    "en": {
        "welcome": "👋 Welcome to Axmadov_music!",
        "help": "ℹ️ Help\n/music — Music\n/video — Video\n/playlist — Favorites\n/history — History\n/stats — Statistics\n/lang — Language\n/stop — Stop",
        "music": "🎵 Enter a song name:",
        "video": "🎬 Send an authorized video link:",
        "search": "🔎 Searching...",
        "loading": "⏳ Downloading...",
        "error": "❌ An error occurred.",
        "empty": "Nothing found.",
        "stopped": "🛑 Stopped.",
        "no_task": "No active task.",
        "lang": "Choose language:",
        "saved": "❤️ Saved!",
        "history_empty": "History is empty.",
        "playlist_empty": "Favorites are empty.",
        "rights": "⚠️ Only download content you are authorized to use."
    }
}


async def t(user_id, key):
    lang = await language(user_id)
    return TEXTS.get(lang, TEXTS["uz"]).get(key, key)


# ================= KEYBOARDS =================

def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="🎵 Music Search"),
                KeyboardButton(text="🎬 Video Download")
            ],
            [
                KeyboardButton(text="❤️ My Playlist"),
                KeyboardButton(text="🕘 History")
            ],
            [
                KeyboardButton(text="📊 My Stats"),
                KeyboardButton(text="🌐 Language")
            ],
            [KeyboardButton(text="ℹ️ Help")]
        ],
        resize_keyboard=True
    )


def lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="lang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
        InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en")
    ]])


# ================= START =================

@router.message(Command("start"))
async def start(message: Message):
    await message.answer(
        await t(message.from_user.id, "welcome"),
        reply_markup=main_menu()
    )


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Help")
async def help_cmd(message: Message):
    await message.answer(await t(message.from_user.id, "help"))


@router.message(Command("lang"))
@router.message(F.text == "🌐 Language")
async def lang_cmd(message: Message):
    await message.answer(
        await t(message.from_user.id, "lang"),
        reply_markup=lang_keyboard()
    )


@router.callback_query(F.data.startswith("lang:"))
async def change_lang(callback: CallbackQuery):
    lang = callback.data.split(":")[1]
    if lang not in TEXTS:
        await callback.answer("Invalid language")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO users(user_id,lang) VALUES(?,?)",
            (callback.from_user.id, lang)
        )
        await db.commit()

    await callback.message.edit_text(TEXTS[lang]["welcome"])
    await callback.answer("Language updated")


# ================= MUSIC SEARCH =================

async def music_search(query):
    async with aiohttp.ClientSession() as session:
        async with session.get(
            "https://itunes.apple.com/search",
            params={
                "term": query,
                "entity": "song",
                "limit": 5
            },
            timeout=aiohttp.ClientTimeout(total=20)
        ) as response:
            response.raise_for_status()
            data = await response.json()
            return data.get("results", [])


@router.message(Command("music"))
@router.message(F.text == "🎵 Music Search")
async def music_cmd(message: Message):
    await message.answer(await t(message.from_user.id, "music"))


async def show_music(message, query):
    results = await music_search(query)

    if not results:
        await message.answer(await t(message.from_user.id, "empty"))
        return

    for item in results:
        title = item.get("trackName", "Unknown")
        artist = item.get("artistName", "Unknown")
        preview = item.get("previewUrl")

        if not preview:
            continue

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="❤️ Saqlash",
                callback_data=f"fav:{item.get('trackId')}"
            )
        ]])

        await message.answer_audio(
            audio=preview,
            title=title,
            performer=artist,
            caption=f"🎵 <b>{title}</b>\n👤 {artist}\n\n<i>30 soniyalik preview</i>",
            reply_markup=kb
        )

        await save_history(
            message.from_user.id,
            "music",
            title
        )


@router.callback_query(F.data.startswith("fav:"))
async def add_favorite(callback: CallbackQuery):
    track_id = callback.data.split(":")[1]

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://itunes.apple.com/lookup",
                params={"id": track_id},
                timeout=aiohttp.ClientTimeout(total=15)
            ) as response:
                data = await response.json()

        item = data.get("results", [{}])[0]
        title = item.get("trackName", "Unknown")
        url = item.get("previewUrl")

        if not url:
            await callback.answer("Preview topilmadi", show_alert=True)
            return

        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT OR IGNORE INTO favorites(user_id,title,url) VALUES(?,?,?)",
                (callback.from_user.id, title, url)
            )
            await db.commit()

        await callback.answer(await t(callback.from_user.id, "saved"))

    except Exception:
        logger.exception("Favorite error")
        await callback.answer("Xatolik", show_alert=True)


# ================= VIDEO =================

@router.message(Command("video"))
@router.message(F.text == "🎬 Video Download")
async def video_cmd(message: Message):
    await message.answer(await t(message.from_user.id, "video"))


ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "youtu.be",
    "m.youtube.com", "instagram.com", "www.instagram.com",
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com"
}


async def download_video(url):
    filename = f"downloads/{uuid.uuid4().hex}.%(ext)s"

    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": filename,
        "noplaylist": True,
        "quiet": True,
        "max_filesize": MAX_SIZE,
        "socket_timeout": 20,
        "retries": 2
    }

    def worker():
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(info)
            return path, info.get("title", "Video")

    return await asyncio.to_thread(worker)


async def process_video(message, url, status):
    user_id = message.from_user.id
    path = None

    try:
        path, title = await download_video(url)

        if not os.path.exists(path):
            raise FileNotFoundError("File not found")

        if os.path.getsize(path) > MAX_SIZE:
            raise ValueError("File too large")

        await message.answer_video(
            FSInputFile(path),
            caption=f"🎬 {title}\n\n@Axmadov_music_bot",
            supports_streaming=True
        )

        await save_history(user_id, "video", title)
        await status.delete()

    except asyncio.CancelledError:
        await status.edit_text(await t(user_id, "stopped"))
        raise

    except Exception:
        logger.exception("Video error")
        await status.edit_text(await t(user_id, "error"))

    finally:
        if path and os.path.exists(path):
            os.remove(path)
        active_tasks.pop(user_id, None)


# ================= VIDEO NOTE =================

@router.message(F.video_note)
async def video_note(message: Message):
    status = await message.answer(
        await t(message.from_user.id, "loading")
    )

    path = f"downloads/{uuid.uuid4().hex}.mp4"

    try:
        file = await bot.get_file(message.video_note.file_id)
        await bot.download_file(file.file_path, destination=path)

        if os.path.getsize(path) > MAX_SIZE:
            await status.edit_text("Fayl juda katta.")
            return

        await message.answer_video(
            FSInputFile(path),
            caption="📹 Axmadov_music"
        )

        await save_history(
            message.from_user.id,
            "video",
            "Video note"
        )

        await status.delete()

    except Exception:
        logger.exception("Video note error")
        await status.edit_text(await t(message.from_user.id, "error"))

    finally:
        if os.path.exists(path):
            os.remove(path)


# ================= HISTORY =================

@router.message(Command("history"))
@router.message(F.text == "🕘 History")
async def history_cmd(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT kind,title,created_at FROM history WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (message.from_user.id,)
        )
        rows = await cur.fetchall()

    if not rows:
        await message.answer(
            await t(message.from_user.id, "history_empty")
        )
        return

    text = "🕘 <b>Oxirgi amallar</b>\n\n"

    for kind, title, date in rows:
        icon = "🎵" if kind == "music" else "🎬"
        text += f"{icon} {title}\n<small>{date}</small>\n\n"

    await message.answer(text)


# ================= PLAYLIST =================

@router.message(Command("playlist"))
@router.message(F.text == "❤️ My Playlist")
async def playlist_cmd(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id,title,url FROM favorites WHERE user_id=? ORDER BY id DESC LIMIT 20",
            (message.from_user.id,)
        )
        rows = await cur.fetchall()

    if not rows:
        await message.answer(
            await t(message.from_user.id, "playlist_empty")
        )
        return

    for fav_id, title, url in rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="▶️ Tinglash", url=url),
            InlineKeyboardButton(
                text="🗑 O'chirish",
                callback_data=f"delfav:{fav_id}"
            )
        ]])

        await message.answer(
            f"❤️ <b>{title}</b>",
            reply_markup=kb
        )


@router.callback_query(F.data.startswith("delfav:"))
async def delete_favorite(callback: CallbackQuery):
    fav_id = int(callback.data.split(":")[1])

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM favorites WHERE id=? AND user_id=?",
            (fav_id, callback.from_user.id)
        )
        await db.commit()

    await callback.message.edit_text("🗑 Sevimlilardan o'chirildi.")
    await callback.answer()


# ================= STATISTICS =================

@router.message(Command("stats"))
@router.message(F.text == "📊 My Stats")
async def stats_cmd(message: Message):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM history WHERE user_id=?",
            (message.from_user.id,)
        )
        total = (await cur.fetchone())[0]

        cur = await db.execute(
            "SELECT COUNT(*) FROM history WHERE user_id=? AND kind='music'",
            (message.from_user.id,)
        )
        music = (await cur.fetchone())[0]

        cur = await db.execute(
            "SELECT COUNT(*) FROM history WHERE user_id=? AND kind='video'",
            (message.from_user.id,)
        )
        video = (await cur.fetchone())[0]

    await message.answer(
        f"📊 <b>Sizning statistikangiz</b>\n\n"
        f"Jami: {total}\n"
        f"Musiqa: {music}\n"
        f"Video: {video}"
    )


# ================= STOP =================

@router.message(Command("stop"))
async def stop_cmd(message: Message):
    task = active_tasks.get(message.from_user.id)

    if task and not task.done():
        task.cancel()
        await message.answer(await t(message.from_user.id, "stopped"))
    else:
        await message.answer(await t(message.from_user.id, "no_task"))


# ================= MAIN TEXT HANDLER =================

@router.message(F.text)
async def text_handler(message: Message):
    text = message.text.strip()

    if text.startswith("/"):
        return

    if text in (
        "🎵 Music Search", "🎬 Video Download",
        "❤️ My Playlist", "🕘 History",
        "📊 My Stats", "🌐 Language", "ℹ️ Help"
    ):
        return

    if re.match(r"^https?://", text, re.I):
        host = (urlparse(text).hostname or "").lower()

        if host not in ALLOWED_HOSTS:
            await message.answer("Bu havola qo'llab-quvvatlanmaydi.")
            return

        user_id = message.from_user.id

        if user_id in active_tasks and not active_tasks[user_id].done():
            await message.answer("Avvalgi jarayonni /stop orqali to'xtating.")
            return

        await message.answer(await t(user_id, "rights"))

        status = await message.answer(await t(user_id, "loading"))

        task = asyncio.create_task(
            process_video(message, text, status)
        )

        active_tasks[user_id] = task

    else:
        status = await message.answer(
            await t(message.from_user.id, "search")
        )

        try:
            await show_music(message, text)
            await status.delete()
        except Exception:
            logger.exception("Music search error")
            await status.edit_text(
                await t(message.from_user.id, "error")
            )


# ================= RENDER HEALTH SERVER =================

async def health(request):
    return web.json_response({
        "status": "online",
        "bot": "Axmadov_music"
    })


async def main():
    if not BOT_TOKEN or BOT_TOKEN == "TOKENINGIZNI_BU_YERGA_QOYING":
        raise RuntimeError("BOT_TOKEN ni Render Environment Variables ga kiriting.")

    await init_db()

    await bot.set_my_commands([
        BotCommand(command="start", description="Botni ishga tushirish"),
        BotCommand(command="music", description="Musiqa qidirish"),
        BotCommand(command="video", description="Video yuklash"),
        BotCommand(command="playlist", description="Sevimli musiqalar"),
        BotCommand(command="history", description="Yuklashlar tarixi"),
        BotCommand(command="stats", description="Statistika"),
        BotCommand(command="lang", description="Tilni o'zgartirish"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="stop", description="Jarayonni to'xtatish"),
    ])

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    try:
        logger.info("Axmadov_music ishga tushdi!")
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
