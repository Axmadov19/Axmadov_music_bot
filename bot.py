import asyncio
import logging
import os
import re
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import (
    BotCommand,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
)
import yt_dlp

# Bot tokenini @BotFather dan olib shu yerga qo'ying
BOT_TOKEN = "SIZNING_BOT_TOKENINGIZ"

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

user_langs = {}
active_downloads = {}

TEXTS = {
    "uz": {
        "start": "👋 Salom! Men **Axmadov_music** botiman.\n\n"
                 "• Qo'shiq nomini yozing yoki Instagram, YouTube, TikTok havolasini yuboring — yuklab beraman!\n"
                 "• Dumaloq video tashlasangiz — oddiy to'rtburchak video qilib qaytaraman!",
        "help": "ℹ️ **Yordam bo'limi:**\n\n"
                "• `/start` - Botni ishga tushirish\n"
                "• `/music` - Musiqa qidirish\n"
                "• `/video` - Video yuklash\n"
                "• `/lang` - Tilni o'zgartirish\n"
                "• `/stop` - Jarayonni to'xtatish\n\n"
                "Shunchaki havola, qo'shiq nomi yoki dumaloq video yuboring!",
        "ask_music": "🎵 Qidirmoqchi bo'lgan musiqa yoki ijrochi nomini yozing:",
        "ask_video": "🎬 Yuklamoqchi bo'lgan video havolasini (Instagram, TikTok, YouTube) yuboring:",
        "choose_lang": "🌐 Tilni tanlang / Выберите язык / Choose language:",
        "lang_changed": "✅ Til O'zbek tiliga o'zgartirildi!",
        "stopped": "🛑 Faol yuklash jarayoni bekor qilindi.",
        "no_active": "ℹ️ Hozirda faol yuklash jarayoni mavjud emas.",
        "downloading": "⏳ Yuklanmoqda, biroz kuting...",
        "searching": "🔎 Musiqa qidirilmoqda...",
        "converting_vnote": "🔄 Dumaloq video oddiy videoga aylantirilmoqda...",
        "error": "❌ Xatolik yuz berdi. Havola noto'g'ri yoki fayl hajmi juda katta.",
    },
    "ru": {
        "start": "👋 Привет! Я бот **Axmadov_music**.\n\n"
                 "• Отправьте название песни или ссылку на Instagram, YouTube, TikTok — я скачаю!\n"
                 "• Отправьте видеосообщение (кружок) — я превращу его в обычное видео!",
        "help": "ℹ️ **Помощь:**\n\n"
                "• `/start` - Запустить бота\n"
                "• `/music` - Поиск музыки\n"
                "• `/video` - Скачать видео\n"
                "• `/lang` - Изменить язык\n"
                "• `/stop` - Остановить загрузку\n\n"
                "Просто отправьте ссылку, название песни или кружок!",
        "ask_music": "🎵 Напишите название песни или исполнителя:",
        "ask_video": "🎬 Отправьте ссылку на видео (Instagram, TikTok, YouTube):",
        "choose_lang": "🌐 Tilni tanlang / Выберите язык / Choose language:",
        "lang_changed": "✅ Язык изменен на Русский!",
        "stopped": "🛑 Активная загрузка отменена.",
        "no_active": "ℹ️ Сейчас нет активных загрузок.",
        "downloading": "⏳ Скачивание, подождите немного...",
        "searching": "🔎 Поиск музыки...",
        "converting_vnote": "🔄 Преобразование кружка в обычное видео...",
        "error": "❌ Произошла ошибка. Неверная ссылка или файл слишком большой.",
    },
    "en": {
        "start": "👋 Hello! I am **Axmadov_music** bot.\n\n"
                 "• Send a song name or an Instagram, YouTube, TikTok link — I'll download it!\n"
                 "• Send a round video note — I'll convert it into a regular rectangular video!",
        "help": "ℹ️ **Help section:**\n\n"
                "• `/start` - Start the bot\n"
                "• `/music` - Search music\n"
                "• `/video` - Download video\n"
                "• `/lang` - Change language\n"
                "• `/stop` - Stop downloading\n\n"
                "Just send a link, song title, or video note!",
        "ask_music": "🎵 Type the song or artist name you want to search:",
        "ask_video": "🎬 Send the video link (Instagram, TikTok, YouTube):",
        "choose_lang": "🌐 Tilni tanlang / Выберите язык / Choose language:",
        "lang_changed": "✅ Language changed to English!",
        "stopped": "🛑 Active download cancelled.",
        "no_active": "ℹ️ No active downloads at the moment.",
        "downloading": "⏳ Downloading, please wait...",
        "searching": "🔎 Searching for music...",
        "converting_vnote": "🔄 Converting video note to regular video...",
        "error": "❌ An error occurred. Invalid link or file size too large.",
    },
}


def get_text(user_id: int, key: str) -> str:
    lang = user_langs.get(user_id, "uz")
    return TEXTS[lang][key]


async def set_bot_commands():
    commands = [
        BotCommand(command="start", description="Botni ishga tushirish"),
        BotCommand(command="music", description="Musiqa qidirish"),
        BotCommand(command="video", description="Video yuklash"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="lang", description="Tilni o'zgartirish"),
        BotCommand(command="stop", description="Yuklashni to'xtatish"),
    ]
    await bot.set_my_commands(commands)


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(get_text(message.from_user.id, "start"), parse_mode="Markdown")


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(get_text(message.from_user.id, "help"), parse_mode="Markdown")


@dp.message(Command("music"))
async def cmd_music(message: types.Message):
    await message.answer(get_text(message.from_user.id, "ask_music"))


@dp.message(Command("video"))
async def cmd_video(message: types.Message):
    await message.answer(get_text(message.from_user.id, "ask_video"))


@dp.message(Command("lang"))
async def cmd_lang(message: types.Message):
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="lang_uz"),
                InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang_ru"),
                InlineKeyboardButton(text="🇬🇧 English", callback_data="lang_en"),
            ]
        ]
    )
    await message.answer(
        get_text(message.from_user.id, "choose_lang"), reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("lang_"))
async def process_lang_callback(callback: types.CallbackQuery):
    lang_code = callback.data.split("_")[1]
    user_langs[callback.from_user.id] = lang_code
    await callback.message.edit_text(get_text(callback.from_user.id, "lang_changed"))
    await callback.answer()


@dp.message(Command("stop"))
async def cmd_stop(message: types.Message):
    user_id = message.from_user.id
    if active_downloads.get(user_id):
        active_downloads[user_id] = False
        await message.answer(get_text(user_id, "stopped"))
    else:
        await message.answer(get_text(user_id, "no_active"))


# YANGI FUNKSIYA: Dumaloq videoni (video_note) oddiy videoga aylantirish
@dp.message(F.video_note)
async def handle_video_note(message: types.Message):
    user_id = message.from_user.id
    status_msg = await message.answer(get_text(user_id, "converting_vnote"))

    os.makedirs("downloads", exist_ok=True)
    file_path = f"downloads/vnote_{message.video_note.file_unique_id}.mp4"

    try:
        # Dumaloq videoni serverga yuklab olamiz
        await bot.download(message.video_note, destination=file_path)

        # Oddiy to'rtburchak video sifatida qaytaramiz
        video_file = FSInputFile(file_path)
        await message.answer_video(
            video=video_file,
            width=message.video_note.length,
            height=message.video_note.length,
            duration=message.video_note.duration,
            caption="📹 @Axmadov_music_bot",
        )
        await status_msg.delete()

    except Exception as e:
        logging.error(f"Dumaloq videoni o'girishda xatolik: {e}")
        await status_msg.edit_text(get_text(user_id, "error"))
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


def download_media(query: str, is_audio: bool = False):
    os.makedirs("downloads", exist_ok=True)
    if is_audio:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": "downloads/%(title)s.%(ext)s",
            "default_search": "ytsearch1",
            "noplaylist": True,
            "quiet": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
    else:
        ydl_opts = {
            "format": "best[ext=mp4]/best",
            "outtmpl": "downloads/%(id)s.%(ext)s",
            "noplaylist": True,
            "quiet": True,
        }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(query, download=True)
        if "entries" in info:
            info = info["entries"][0]
        filename = ydl.prepare_filename(info)
        if is_audio:
            filename = os.path.splitext(filename)[0] + ".mp3"
        return filename, info.get("title", "Media")


@dp.message(F.text)
async def handle_text_or_link(message: types.Message):
    user_id = message.from_user.id
    text = message.text.strip()
    is_url = re.match(r"https?://\S+", text) is not None

    active_downloads[user_id] = True
    status_msg = await message.answer(
        get_text(user_id, "downloading" if is_url else "searching")
    )

    try:
        loop = asyncio.get_event_loop()
        file_path, title = await loop.run_in_executor(
            None, download_media, text, not is_url
        )

        if not active_downloads.get(user_id):
            if os.path.exists(file_path):
                os.remove(file_path)
            return

        media_file = FSInputFile(file_path)
        if is_url:
            await message.answer_video(
                video=media_file, caption=f"🎬 {title}\n\n@Axmadov_music_bot"
            )
        else:
            await message.answer_audio(
                audio=media_file, title=title, caption="@Axmadov_music_bot"
            )

        await status_msg.delete()

        if os.path.exists(file_path):
            os.remove(file_path)

    except Exception as e:
        logging.error(f"Yuklashda xatolik: {e}")
        await status_msg.edit_text(get_text(user_id, "error"))
    finally:
        active_downloads[user_id] = False


async def main():
    await set_bot_commands()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
