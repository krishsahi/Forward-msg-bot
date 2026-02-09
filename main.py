# pip install -U aiogram aiosqlite pillow

import asyncio
import aiosqlite
import os
from PIL import Image

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, User, FSInputFile
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

# ======================
# CONFIG
# ======================
BOT_TOKEN = "8542501544:AAEPl5f1rGR64RaXNkURDSwOewXGXdrPs2g"
ADMIN_ID = 6442992043  # your Telegram numeric id
DB_PATH = "inbox.db"

DELETE_AFTER = 2  # seconds

dp = Dispatcher()


# ======================
# DB
# ======================
async def db_init():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS links (
                admin_chat_id INTEGER NOT NULL,
                fwd_msg_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (admin_chat_id, fwd_msg_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS banned (
                user_id INTEGER PRIMARY KEY
            )
        """)
        await db.commit()


async def link_save(admin_chat_id: int, fwd_msg_id: int, user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO links(admin_chat_id, fwd_msg_id, user_id) VALUES (?,?,?)",
            (admin_chat_id, fwd_msg_id, user_id),
        )
        await db.commit()


async def link_get(admin_chat_id: int, fwd_msg_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT user_id FROM links WHERE admin_chat_id=? AND fwd_msg_id=?",
            (admin_chat_id, fwd_msg_id),
        )
        row = await cur.fetchone()
        return row[0] if row else None


async def is_banned(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM banned WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return bool(row)


async def ban_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO banned(user_id) VALUES (?)", (user_id,))
        await db.commit()


async def unban_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM banned WHERE user_id=?", (user_id,))
        await db.commit()


# ======================
# WELCOME PANEL (YOUR STYLE)
# ======================
def welcome_panel(user: User) -> str:
    mention = user.mention_html(user.full_name)
    username = f"@{user.username}" if user.username else "None"

    return (
        f"<b>Welcome {mention}</b>\n\n"
        f"<b>User Info</b>\n"
        f"• ID:<blockquote><code>{user.id}</code></blockquote>\n"
        f"• Username: <code>{username}</code>\n\n"
        f"<blockquote>Admin is ready to receive your <b>[Messages,photos,links etc]</b></blockquote>\n"
    )


# Option A: send Telegram profile photo + caption (recommended)
async def send_profile_photo_with_panel(bot: Bot, message: Message):
    user = message.from_user
    photos = await bot.get_user_profile_photos(user.id, limit=1)

    if photos.total_count != 0:
        photo = photos.photos[0][-1]
        await bot.send_photo(
            chat_id=message.chat.id,
            photo=photo.file_id,
            caption=welcome_panel(user),
            parse_mode="HTML"
        )
    else:
        await message.answer(welcome_panel(user), parse_mode="HTML")


# Option B: PNG download (only if you really need PNG)
async def send_profile_png(bot: Bot, chat_id: int, user_id: int) -> bool:
    photos = await bot.get_user_profile_photos(user_id, limit=1)
    if photos.total_count == 0:
        return False

    photo = photos.photos[0][-1]
    file = await bot.get_file(photo.file_id)
    file_data = await bot.download_file(file.file_path)

    img = Image.open(file_data).convert("RGBA")
    path = f"profile_{user_id}.png"
    img.save(path, "PNG")

    await bot.send_photo(chat_id, FSInputFile(path))
    os.remove(path)
    return True


# ======================
# START
# ======================
@dp.message(Command("start"))
async def start_cmd(message: Message, bot: Bot):
    # Use Option A:
    await send_profile_photo_with_panel(bot, message)

    # If you want PNG version instead, use this:
    # user = message.from_user
    # ok = await send_profile_png(bot, message.chat.id, user.id)
    # await message.answer(welcome_panel(user), parse_mode="HTML")


# ======================
# USER -> ADMIN FORWARD
# ======================
@dp.message(F.chat.type == "private", F.from_user.id != ADMIN_ID)
async def user_inbox(message: Message, bot: Bot):
    uid = message.from_user.id

    if await is_banned(uid):
        blocked = await message.answer("⛔ You are banned from using this bot.")
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(message.chat.id, blocked.message_id)
        except Exception as e:
            print("Delete failed (blocked msg):", e)
        return

    fwd = await message.forward(ADMIN_ID)
    await link_save(ADMIN_ID, fwd.message_id, uid)

    confirm = await message.answer("✅ Sent to admin. Please wait for a reply.")
    await asyncio.sleep(DELETE_AFTER)
    try:
        await bot.delete_message(message.chat.id, confirm.message_id)
    except Exception as e:
        print("Delete failed (confirm msg):", e)


# ======================
# ADMIN REPLY -> USER
# ======================
@dp.message(F.from_user.id == ADMIN_ID, F.reply_to_message)
async def admin_reply(message: Message, bot: Bot):
    replied_to_id = message.reply_to_message.message_id
    user_id = await link_get(message.chat.id, replied_to_id)

    if not user_id:
        warn = await message.reply("⚠️ Reply to a forwarded user message (the forwarded one).")
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(message.chat.id, warn.message_id)
        except:
            pass
        return

    # send admin reply to user (DO NOT DELETE THIS)
    await message.copy_to(chat_id=user_id)

    # delivered status in admin chat (delete after 2 sec)
    status = await message.reply("✅ Delivered")
    await asyncio.sleep(DELETE_AFTER)
    try:
        await bot.delete_message(message.chat.id, status.message_id)
    except:
        pass

# ======================
# ADMIN: BAN / UNBAN
# ======================
@dp.message(F.from_user.id == ADMIN_ID, Command("ban"))
async def ban_cmd(message: Message, bot: Bot):
    # Reply to forwarded message then /ban
    if not message.reply_to_message:
        m = await message.reply("Reply to a forwarded user message, then type /ban")
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(message.chat.id, m.message_id)
        except:
            pass
        return

    user_id = await link_get(message.chat.id, message.reply_to_message.message_id)
    if not user_id:
        m = await message.reply("⚠️ Can't find user for that forwarded message.")
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(message.chat.id, m.message_id)
        except:
            pass
        return

    await ban_user(user_id)
    done = await message.reply(f"🚫 Banned user: <code>{user_id}</code>", parse_mode="HTML")
    await asyncio.sleep(DELETE_AFTER)
    try:
        await bot.delete_message(message.chat.id, done.message_id)
    except:
        pass


@dp.message(F.from_user.id == ADMIN_ID, Command("unban"))
async def unban_cmd(message: Message, bot: Bot):
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        m = await message.reply("Usage: /unban <user_id>")
        await asyncio.sleep(DELETE_AFTER)
        try:
            await bot.delete_message(message.chat.id, m.message_id)
        except:
            pass
        return

    user_id = int(parts[1])
    await unban_user(user_id)
    done = await message.reply(f"✅ Unbanned user: <code>{user_id}</code>", parse_mode="HTML")
    await asyncio.sleep(DELETE_AFTER)
    try:
        await bot.delete_message(message.chat.id, done.message_id)
    except:
        pass


# ======================
# RUN
# ======================
async def main():
    await db_init()
    bot = Bot(BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())