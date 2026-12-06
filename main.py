import os
import re
import glob
import time
import sqlite3
import tempfile
import shutil
import subprocess
import requests
import telebot
import yt_dlp

from telebot import types

# =========================================================
# SOZLAMALAR: TOKENNI VA AUDD TOKENINI O'ZINGIZ KIRITING
# =========================================================
BOT_TOKEN = os.getenv("9058824254:AAEq1knROUyt5EgEGBKYxFUH_otW8Et-28c")
ADMIN_ID = 5355663188

# AudD musiqani aniqlash API tokeni. Hozircha bo'sh qoldirishingiz mumkin.
# Token bo'lmasa, qo'shiq nomi bo'yicha qidiruv ishlaydi, videodan aniqlash ishlamaydi.
AUDD_TOKEN = ""

DB_FILE = "video_bot.db"
MAX_VIDEO_MB = 49
DEFAULT_START = (
    "👋 Assalomu alaykum!\n\n"
    "🎬 Instagram, TikTok, Pinterest yoki YouTube havolasini yuboring.\n"
    "🎵 Qo'shiq qidirish uchun ijrochi yoki qo'shiq nomini yozing.\n"
    "🎥 Videoni dumaloq qilish uchun video yuboring, keyin /raund yozing.\n"
    "🎧 Videodagi musiqani aniqlash uchun video yuboring, keyin /music yozing."
)

if BOT_TOKEN == "BOTFATHER_TOKENINGIZNI_BU_YERGA":
    raise SystemExit("Avval BOT_TOKEN qatoriga BotFather tokenini kiriting.")

bot = telebot.TeleBot(BOT_TOKEN)
states = {}
last_video = {}  # user_id: Telegram file_id


# =========================================================
# MA'LUMOTLAR BAZASI
# =========================================================
def connect_db():
    return sqlite3.connect(DB_FILE)


def init_db():
    with connect_db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                invite_url TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS targets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                chat_id TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)


def add_user(user_id):
    with connect_db() as con:
        con.execute("INSERT OR IGNORE INTO users(user_id) VALUES (?)", (user_id,))


def get_setting(key, default=None):
    with connect_db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key, value):
    with connect_db() as con:
        con.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
            (key, str(value))
        )


def get_channels(kind=None):
    with connect_db() as con:
        if kind:
            return con.execute(
                "SELECT id, chat_id, invite_url FROM channels WHERE kind=? ORDER BY id",
                (kind,)
            ).fetchall()
        return con.execute(
            "SELECT id, kind, chat_id, invite_url FROM channels ORDER BY id"
        ).fetchall()


def is_admin(user_id):
    return user_id == ADMIN_ID


# =========================================================
# TUGMALAR VA OBUNA TEKSHIRUVI
# =========================================================
def make_user_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=1)

    for _, _, url in get_channels("mandatory"):
        kb.add(types.InlineKeyboardButton("📢 Majburiy kanal", url=url))

    for _, _, url in get_channels("request"):
        kb.add(types.InlineKeyboardButton("📨 Kanalga ariza yuborish", url=url))

    for _, _, url in get_channels("optional"):
        kb.add(types.InlineKeyboardButton("🔗 Ixtiyoriy kanal", url=url))

    kb.add(types.InlineKeyboardButton("✅ Tekshirish", callback_data="check_sub"))
    return kb


def check_subscription(user_id):
    # Zayavka kanali: foydalanuvchi arizasi admin tomonidan tasdiqlangandan
    # keyingina getChatMember orqali a'zo deb hisoblanadi.
    for _, chat_id, _ in get_channels("mandatory") + get_channels("request"):
        try:
            member = bot.get_chat_member(chat_id, user_id)
            if member.status not in ("creator", "administrator", "member"):
                return False
        except Exception:
            return False
    return True


def send_start(chat_id):
    custom_chat = get_setting("start_chat")
    custom_message = get_setting("start_message")
    if custom_chat and custom_message:
        try:
            bot.copy_message(
                chat_id,
                int(custom_chat),
                int(custom_message),
                reply_markup=make_user_keyboard()
            )
            return
        except Exception:
            pass

    bot.send_message(
        chat_id,
        get_setting("start_text", DEFAULT_START),
        reply_markup=make_user_keyboard()
    )


def admin_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=2)
    buttons = [
        ("📢 Foydalanuvchilarga xabar", "bc_users"),
        ("👥 Guruh/kanallarga xabar", "bc_targets"),
        ("➕ Majburiy kanal", "add_mandatory"),
        ("➕ Zayavka kanali", "add_request"),
        ("➕ Ixtiyoriy kanal", "add_optional"),
        ("➖ Kanalni o'chirish", "delete_channel"),
        ("➕ Guruh/kanal qo'shish", "add_target"),
        ("➖ Guruh/kanal o'chirish", "delete_target"),
        ("✏️ Start xabarini o'zgartirish", "change_start"),
        ("📊 Statistika", "stats"),
    ]
    for label, data in buttons:
        kb.add(types.InlineKeyboardButton(label, callback_data=data))
    return kb


# =========================================================
# START VA ADMIN BUYRUQLARI
# =========================================================
@bot.message_handler(commands=["start"])
def start_cmd(message):
    uid = message.from_user.id
    add_user(uid)

    if is_admin(uid):
        bot.send_message(
            message.chat.id,
            "👑 Siz adminsiz.\nAdmin panel: /admin",
        )
        return

    if not check_subscription(uid):
        bot.send_message(
            message.chat.id,
            "❗ Botdan foydalanish uchun avval quyidagi kanallarga obuna bo'ling:",
            reply_markup=make_user_keyboard()
        )
        return

    send_start(message.chat.id)


@bot.message_handler(commands=["admin"])
def admin_cmd(message):
    if not is_admin(message.from_user.id):
        return
    bot.send_message(
        message.chat.id,
        "👑 ADMIN PANEL\nKerakli bo'limni tanlang:",
        reply_markup=admin_keyboard()
    )


@bot.message_handler(commands=["cancel"])
def cancel_cmd(message):
    if is_admin(message.from_user.id):
        states.pop(message.from_user.id, None)
        bot.send_message(message.chat.id, "❌ Amal bekor qilindi.")


# =========================================================
# CALLBACKLAR
# =========================================================
@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    uid = call.from_user.id
    data = call.data

    if data == "check_sub":
        if check_subscription(uid):
            bot.answer_callback_query(call.id, "Obuna tasdiqlandi!")
            send_start(call.message.chat.id)
        else:
            bot.answer_callback_query(
                call.id,
                "Hamma majburiy kanallarga a'zo bo'ling. Zayavka kanali bo'lsa, arizangiz tasdiqlanishini kuting.",
                show_alert=True
            )
        return

    if not is_admin(uid):
        bot.answer_callback_query(call.id, "Bu bo'lim faqat admin uchun.", show_alert=True)
        return

    bot.answer_callback_query(call.id)

    if data == "stats":
        with connect_db() as con:
            users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            channels = con.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
            targets = con.execute("SELECT COUNT(*) FROM targets").fetchone()[0]
        bot.send_message(
            uid,
            f"📊 STATISTIKA\n\n👤 Foydalanuvchilar: {users}\n"
            f"📢 Obuna kanallari: {channels}\n👥 Guruh/kanal manzillari: {targets}"
        )

    elif data in ("add_mandatory", "add_request", "add_optional"):
        kind = {
            "add_mandatory": "mandatory",
            "add_request": "request",
            "add_optional": "optional"
        }[data]
        states[uid] = {"step": "channel_id", "kind": kind}
        bot.send_message(
            uid,
            "Kanal username yoki ID sini yuboring.\n"
            "Masalan: @kanal_nomi yoki -1001234567890\n\n"
            "Bot o'sha kanalda admin bo'lishi kerak."
        )

    elif data == "add_target":
        states[uid] = {"step": "target_kind"}
        kb = types.InlineKeyboardMarkup()
        kb.add(
            types.InlineKeyboardButton("👥 Guruh", callback_data="target_group"),
            types.InlineKeyboardButton("📢 Kanal", callback_data="target_channel")
        )
        bot.send_message(uid, "Qaysi manzilni qo'shamiz?", reply_markup=kb)

    elif data in ("target_group", "target_channel"):
        states[uid] = {
            "step": "target_id",
            "kind": "group" if data == "target_group" else "channel"
        }
        bot.send_message(uid, "Guruh yoki kanal ID sini yuboring (masalan, -1001234567890).")

    elif data == "delete_channel":
        rows = get_channels()
        if not rows:
            bot.send_message(uid, "Hozircha kanallar qo'shilmagan.")
            return
        kb = types.InlineKeyboardMarkup()
        for channel_id, kind, chat_id, _ in rows:
            kb.add(types.InlineKeyboardButton(
                f"❌ {kind}: {chat_id}",
                callback_data=f"delch:{channel_id}"
            ))
        bot.send_message(uid, "O'chiriladigan kanalni tanlang:", reply_markup=kb)

    elif data.startswith("delch:"):
        channel_id = int(data.split(":", 1)[1])
        with connect_db() as con:
            con.execute("DELETE FROM channels WHERE id=?", (channel_id,))
        bot.send_message(uid, "✅ Kanal ro'yxatdan o'chirildi.")

    elif data == "delete_target":
        with connect_db() as con:
            rows = con.execute("SELECT id, kind, chat_id FROM targets").fetchall()
        if not rows:
            bot.send_message(uid, "Hozircha guruh yoki kanallar qo'shilmagan.")
            return
        kb = types.InlineKeyboardMarkup()
        for target_id, kind, chat_id in rows:
            kb.add(types.InlineKeyboardButton(
                f"❌ {kind}: {chat_id}",
                callback_data=f"deltg:{target_id}"
            ))
        bot.send_message(uid, "O'chiriladigan manzilni tanlang:", reply_markup=kb)

    elif data.startswith("deltg:"):
        target_id = int(data.split(":", 1)[1])
        with connect_db() as con:
            con.execute("DELETE FROM targets WHERE id=?", (target_id,))
        bot.send_message(uid, "✅ Manzil o'chirildi.")

    elif data == "change_start":
        states[uid] = {"step": "start_message"}
        bot.send_message(
            uid,
            "Yangi start xabarini yuboring (matn, rasm, video, stiker va boshqalar).\n"
            "Yuborgan xabaringiz nusxalanadi. Bekor qilish: /cancel"
        )

    elif data in ("bc_users", "bc_targets"):
        states[uid] = {"step": data}
        bot.send_message(
            uid,
            "Tarqatiladigan xabarni yuboring. Matn, rasm, video, stiker va boshqa "
            "Telegram xabarlarini yuborishingiz mumkin.\nBekor qilish: /cancel"
        )


# =========================================================
# ADMIN XABARLARI: KANAL QO'SHISH, TARQATISH, START XABARI
# =========================================================
def broadcast(message, recipients):
    sent = 0
    failed = 0
    for target in recipients:
        try:
            bot.copy_message(target, message.chat.id, message.message_id)
            sent += 1
            time.sleep(0.05)
        except Exception:
            failed += 1
    return sent, failed


@bot.message_handler(
    content_types=["text", "photo", "video", "document", "audio", "voice",
                   "video_note", "animation", "sticker"]
)
def all_messages(message):
    uid = message.from_user.id

    if is_admin(uid) and uid in states:
        state = states[uid]
        step = state["step"]

        if step == "start_message":
            set_setting("start_chat", message.chat.id)
            set_setting("start_message", message.message_id)
            states.pop(uid, None)
            bot.send_message(uid, "✅ Yangi start xabari saqlandi.")
            return

        if step in ("bc_users", "bc_targets"):
            states.pop(uid, None)
            if step == "bc_users":
                with connect_db() as con:
                    recipients = [row[0] for row in con.execute(
                        "SELECT user_id FROM users"
                    ).fetchall()]
            else:
                with connect_db() as con:
                    recipients = [row[0] for row in con.execute(
                        "SELECT chat_id FROM targets"
                    ).fetchall()]

            sent, failed = broadcast(message, recipients)
            bot.send_message(
                uid,
                f"📊 Tarqatish tugadi.\n\n✅ Yuborildi: {sent}\n❌ Yuborilmadi: {failed}"
            )
            return

        if step == "channel_id":
            if message.content_type != "text":
                bot.send_message(uid, "Kanal username yoki ID sini matn ko'rinishida yuboring.")
                return
            chat_id = message.text.strip()
            try:
                chat = bot.get_chat(chat_id)
                # Bot kanalga a'zo/admin ekanini tekshirish.
                me = bot.get_me()
                member = bot.get_chat_member(chat.id, me.id)
                if member.status not in ("administrator", "creator"):
                    bot.send_message(uid, "Bot bu kanalda admin emas. Avval botni admin qiling.")
                    return
            except Exception as e:
                bot.send_message(uid, f"Kanalni tekshirib bo'lmadi: {e}")
                return

            states[uid] = {
                "step": "channel_url",
                "kind": state["kind"],
                "chat_id": str(chat.id)
            }
            bot.send_message(
                uid,
                "Kanal havolasini yuboring.\n"
                "Ochiq kanal: https://t.me/kanal\n"
                "Yopiq/zayavka kanali: kanal admini yaratgan invite link."
            )
            return

        if step == "channel_url":
            if message.content_type != "text":
                bot.send_message(uid, "Havolani matn ko'rinishida yuboring.")
                return
            url = message.text.strip()
            if not re.match(r"^https?://t\\.me/", url):
                bot.send_message(uid, "Telegram havolasini https://t.me/... ko'rinishida yuboring.")
                return
            with connect_db() as con:
                con.execute(
                    "INSERT INTO channels(kind, chat_id, invite_url) VALUES (?, ?, ?)",
                    (state["kind"], state["chat_id"], url)
                )
            states.pop(uid, None)
            bot.send_message(uid, "✅ Kanal qo'shildi.")
            return

        if step == "target_id":
            if message.content_type != "text":
                bot.send_message(uid, "ID ni matn ko'rinishida yuboring.")
                return
            chat_id = message.text.strip()
            try:
                bot.get_chat(chat_id)
            except Exception as e:
                bot.send_message(uid, f"Manzil topilmadi. Botni guruh/kanalga qo'shib, ID ni tekshiring.\n{e}")
                return
            with connect_db() as con:
                con.execute(
                    "INSERT INTO targets(kind, chat_id) VALUES (?, ?)",
                    (state["kind"], chat_id)
                )
            states.pop(uid, None)
            bot.send_message(uid, "✅ Guruh/kanal manzili qo'shildi.")
            return

    # Har bir foydalanuvchi yuborgan videoni /raund va /music uchun eslab qolamiz.
    if message.content_type == "video":
        last_video[uid] = message.video.file_id
        if not is_admin(uid):
            add_user(uid)
            if not check_subscription(uid):
                bot.reply_to(message, "Avval majburiy kanallarga obuna bo'ling.", reply_markup=make_user_keyboard())
                return
        bot.reply_to(message, "Video qabul qilindi. Dumaloq qilish: /raund\nMusiqani aniqlash: /music")
        return

    if message.content_type != "text":
        return

    text = message.text.strip()
    if text.startswith("/"):
        return

    if is_admin(uid):
        return

    add_user(uid)
    if not check_subscription(uid):
        bot.send_message(message.chat.id, "❗ Avval majburiy kanallarga obuna bo'ling:", reply_markup=make_user_keyboard())
        return

    if text.startswith(("https://", "http://")):
        download_video(message, text)
    else:
        search_song(message.chat.id, text)


# =========================================================
# VIDEO YUKLASH (yt-dlp)
# =========================================================
def download_video(message, url):
    status = bot.send_message(message.chat.id, "⏳ Video yuklanmoqda...")
    try:
        with tempfile.TemporaryDirectory() as folder:
            opts = {
                "format": "bestvideo+bestaudio/best",
                "merge_output_format": "mp4",
                "outtmpl": os.path.join(folder, "download.%(ext)s"),
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 30,
                "retries": 2,
                "max_filesize": MAX_VIDEO_MB * 1024 * 1024
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])

            files = [
                f for f in glob.glob(os.path.join(folder, "download.*"))
                if os.path.isfile(f) and not f.endswith((".part", ".ytdl"))
            ]
            if not files:
                raise Exception("Yuklangan video fayli topilmadi.")

            path = max(files, key=os.path.getsize)
            if os.path.getsize(path) > MAX_VIDEO_MB * 1024 * 1024:
                raise Exception("Video Telegram yuborish chegarasidan katta.")

            with open(path, "rb") as f:
                bot.send_video(message.chat.id, f, caption="✅ Video tayyor!", supports_streaming=True)

        bot.delete_message(message.chat.id, status.message_id)
    except Exception as e:
        print("DOWNLOAD ERROR:", repr(e))
        try:
            bot.edit_message_text(
                "❌ Videoni yuklab bo'lmadi. Havolani tekshiring yoki boshqa video yuboring.",
                message.chat.id,
                status.message_id
            )
        except Exception:
            pass


# =========================================================
# /RAUND - VIDEONI DUMALOQ VIDEO QILISH
# FFmpeg Android/Pydroid ichida o'rnatilgan bo'lishi shart.
# =========================================================
def get_video_file(file_id, folder):
    info = bot.get_file(file_id)
    data = bot.download_file(info.file_path)
    path = os.path.join(folder, "input_video")
    with open(path, "wb") as f:
        f.write(data)
    return path


@bot.message_handler(commands=["raund"])
def round_video(message):
    uid = message.from_user.id
    if not is_admin(uid) and not check_subscription(uid):
        bot.reply_to(message, "Avval majburiy kanallarga obuna bo'ling.", reply_markup=make_user_keyboard())
        return

    file_id = last_video.get(uid)
    if not file_id:
        bot.reply_to(message, "Avval menga video yuboring, keyin /raund yozing.")
        return

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        bot.reply_to(
            message,
            "❌ FFmpeg topilmadi. Dumaloq video funksiyasi uchun Pydroid 3 da "
            "ishlaydigan FFmpeg dasturi kerak. ffmpeg-python kutubxonasi o'zi yetarli emas."
        )
        return

    status = bot.reply_to(message, "⏳ Dumaloq video tayyorlanmoqda...")
    try:
        with tempfile.TemporaryDirectory() as folder:
            source = get_video_file(file_id, folder)
            output = os.path.join(folder, "round.mp4")
            cmd = [
                ffmpeg, "-y", "-i", source,
                "-vf", "crop=min(iw\\,ih):min(iw\\,ih),scale=640:640",
                "-t", "60",
                "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                output
            ]
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if result.returncode != 0 or not os.path.exists(output):
                raise Exception(result.stderr.decode("utf-8", "ignore")[-1200:])

            if os.path.getsize(output) > MAX_VIDEO_MB * 1024 * 1024:
                raise Exception("Tayyor dumaloq video 49 MB dan katta.")

            with open(output, "rb") as f:
                bot.send_video_note(message.chat.id, f, length=640)

        bot.delete_message(message.chat.id, status.message_id)
    except Exception as e:
        print("ROUND ERROR:", repr(e))
        bot.edit_message_text(
            "❌ Dumaloq video tayyorlashda xatolik. Video formati yoki FFmpeg sozlamasini tekshiring.",
            message.chat.id,
            status.message_id
        )


# =========================================================
# /MUSIC - VIDEODAGI MUSIQANI AUDD ORQALI ANIQLASH
# =========================================================
@bot.message_handler(commands=["music"])
def identify_music(message):
    uid = message.from_user.id
    if not is_admin(uid) and not check_subscription(uid):
        bot.reply_to(message, "Avval majburiy kanallarga obuna bo'ling.", reply_markup=make_user_keyboard())
        return

    if not AUDD_TOKEN:
        bot.reply_to(
            message,
            "🎵 Videodagi musiqani aniqlash uchun AudD API tokeni kerak.\n"
            "Hozircha qo'shiq nomi yoki ijrochi ismini yozib qidirishingiz mumkin."
        )
        return

    file_id = last_video.get(uid)
    if not file_id:
        bot.reply_to(message, "Avval video yuboring, keyin /music yozing.")
        return

    status = bot.reply_to(message, "🎧 Videodagi musiqa aniqlanmoqda...")
    try:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise Exception("FFmpeg topilmadi.")

        with tempfile.TemporaryDirectory() as folder:
            source = get_video_file(file_id, folder)
            audio = os.path.join(folder, "audio.mp3")
            result = subprocess.run(
                [ffmpeg, "-y", "-i", source, "-vn", "-t", "90",
                 "-ac", "1", "-ar", "44100", "-b:a", "128k", audio],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            if result.returncode != 0:
                raise Exception("Videodan audio ajratib bo'lmadi.")

            with open(audio, "rb") as f:
                response = requests.post(
                    "https://api.audd.io/",
                    data={"api_token": AUDD_TOKEN, "return": "apple_music,spotify"},
                    files={"file": f},
                    timeout=60
                )
            response.raise_for_status()
            data = response.json()

        if data.get("status") != "success" or not data.get("result"):
            bot.edit_message_text("😕 Musiqa aniqlanmadi.", message.chat.id, status.message_id)
            return

        song = data["result"]
        title = song.get("title", "Noma'lum")
        artist = song.get("artist", "Noma'lum")
        link = song.get("song_link", "")
        answer = f"🎵 Musiqa topildi!\n\n🎼 Qo'shiq: {title}\n🎤 Ijrochi: {artist}"
        if link:
            answer += f"\n\n🔗 Tinglash: {link}"
        bot.edit_message_text(answer, message.chat.id, status.message_id, disable_web_page_preview=True)

    except Exception as e:
        print("MUSIC ERROR:", repr(e))
        bot.edit_message_text(
            "❌ Musiqani aniqlashda xatolik. FFmpeg yoki AudD API tokenini tekshiring.",
            message.chat.id,
            status.message_id
        )


# =========================================================
# QO'SHIQ NOMI / IJROCHI BO'YICHA QIDIRISH
# iTunes API faqat rasmiy 30 soniyalik preview beradi.
# To'liq mualliflik huquqi bilan himoyalangan audio tarqatilmaydi.
# =========================================================
def search_song(chat_id, query):
    try:
        response = requests.get(
            "https://itunes.apple.com/search",
            params={"term": query, "entity": "song", "limit": 5},
            timeout=20
        )
        response.raise_for_status()
        results = response.json().get("results", [])

        if not results:
            bot.send_message(chat_id, "😕 Bu nom bo'yicha qo'shiq topilmadi. Boshqa nom bilan urinib ko'ring.")
            return

        for item in results[:5]:
            title = item.get("trackName", "Noma'lum")
            artist = item.get("artistName", "Noma'lum")
            preview = item.get("previewUrl")
            link = item.get("trackViewUrl", "")
            caption = f"🎵 {title}\n🎤 {artist}"
            if link:
                caption += f"\n🔗 {link}"

            if preview:
                try:
                    bot.send_audio(
                        chat_id,
                        preview,
                        caption=caption,
                        title=title,
                        performer=artist
                    )
                except Exception:
                    bot.send_message(chat_id, caption, disable_web_page_preview=True)
            else:
                bot.send_message(chat_id, caption, disable_web_page_preview=True)

    except Exception as e:
        print("SEARCH ERROR:", repr(e))
        bot.send_message(chat_id, "❌ Qo'shiq qidirishda xatolik yuz berdi.")


# =========================================================
# ISHGA TUSHIRISH
# =========================================================
if __name__ == "__main__":
    init_db()
    print("Bot ishga tushdi...")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
