import os
import uuid
import logging
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from dotenv import load_dotenv

from formatter import EitaaFormatter
from eitaayar import EitaayarClient

class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain")
        self.end_headers()
        self.wfile.write(b"PUT PR Bot is Live and Healthy! 200 OK")
    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthCheckHandler)
    server.serve_forever()

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
EITAAYAR_TOKEN = os.getenv("EITAAYAR_TOKEN", "")
EITAA_CHANNEL_ID = os.getenv("EITAA_CHANNEL_ID", "put_university")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

PENDING_POSTS: Dict[str, Dict[str, Any]] = {}
eitaa_client = EitaayarClient(token=EITAAYAR_TOKEN, channel_id=EITAA_CHANNEL_ID)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "🤖 **بات دستیار هوشمند روابط عمومی دانشگاه صنعت نفت**\n\n"
        "این بات پیام‌های ارسالی یا فروارد شده را متناسب با استانداردهای ایتا تنظیم کرده "
        "و برای تایید در اختیارتان می‌گذارد.\n\n"
        "📌 کافیست پیام یا پست رسانه رسمی را ارسال/فروارد نمایید."
    )
    await update.message.reply_text(help_text, parse_mode="Markdown")

async def handle_incoming_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return

    original_text = msg.text or msg.caption or ""
    if not original_text and not msg.photo and not msg.video and not msg.document:
        return

    formatted_text = EitaaFormatter.transform(original_text)
    post_id = str(uuid.uuid4())[:8]
    file_path = None
    media_type = "text"

    is_too_large = False
    if msg.photo:
        media_type = "photo"
        try:
            photo_file = await msg.photo[-1].get_file()
            os.makedirs("temp_media", exist_ok=True)
            file_path = f"temp_media/{post_id}.jpg"
            await photo_file.download_to_drive(file_path)
        except Exception as e:
            logger.warning(f"Could not download photo: {e}")
            file_path = None
            is_too_large = True
    elif msg.video:
        media_type = "video"
        file_size = msg.video.file_size or 0
        if file_size > 20 * 1024 * 1024:
            is_too_large = True
        else:
            try:
                video_file = await msg.video.get_file()
                os.makedirs("temp_media", exist_ok=True)
                file_path = f"temp_media/{post_id}.mp4"
                await video_file.download_to_drive(file_path)
            except Exception as e:
                logger.warning(f"Could not download video: {e}")
                file_path = None
                is_too_large = True
    elif msg.document:
        media_type = "document"
        file_size = msg.document.file_size or 0
        if file_size > 20 * 1024 * 1024:
            is_too_large = True
        else:
            try:
                doc_file = await msg.document.get_file()
                os.makedirs("temp_media", exist_ok=True)
                orig_name = msg.document.file_name or "file.dat"
                file_path = f"temp_media/{post_id}_{orig_name}"
                await doc_file.download_to_drive(file_path)
            except Exception as e:
                logger.warning(f"Could not download document: {e}")
                file_path = None
                is_too_large = True

    PENDING_POSTS[post_id] = {
        "original_text": original_text,
        "formatted_text": formatted_text,
        "media_type": media_type,
        "file_path": file_path,
        "author": msg.from_user.full_name if msg.from_user else "ادمین"
    }

    keyboard = [
        [
            InlineKeyboardButton("✅ تایید و ارسال به ایتا", callback_data=f"approve_{post_id}"),
            InlineKeyboardButton("❌ لغو", callback_data=f"reject_{post_id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    char_count = len(formatted_text)
    preview_message = (
        f"📝 پیش‌نمایش پست بهینه‌شده برای ایتا\n"
        f"▫️ تعداد کاراکتر: {char_count} (سقف مجاز ایتا: ۱۰۰۰)\n"
        f"▫️ نوع: {'متنی 📄' if media_type == 'text' else 'همراه با رسانه/تصویر 📷' if media_type == 'photo' else 'سند / فایل 📎' if media_type == 'document' else 'ویدئو 🎥'}\n"
    )
    if is_too_large:
        preview_message += "\n⚠️ توجه: حجم فایل ارسالی بیش از ۲۰ مگابایت است (محدودیت دانلود تلگرام). در صورت تایید، متن خبر منتشر شده و ویدیو را به صورت دستی در ایتا فوروارد نمایید.\n"

    preview_message += (
        f"────────────────────\n"
        f"{formatted_text}\n"
        f"────────────────────\n"
        f"👆 آیا برای انتشار در کانال ایتا مورد تایید است؟"
    )

    try:
        if file_path and os.path.exists(file_path):
            with open(file_path, "rb") as media_f:
                if media_type == "photo":
                    await msg.reply_photo(
                        photo=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup
                    )
                elif media_type == "document":
                    await msg.reply_document(
                        document=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup
                    )
                else:
                    await msg.reply_video(
                        video=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup
                    )
        else:
            await msg.reply_text(
                preview_message,
                reply_markup=reply_markup,
                disable_web_page_preview=True
            )
    except Exception as e:
        logger.error(f"Error sending preview: {e}")

async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    action, post_id = data.split("_", 1)

    if post_id not in PENDING_POSTS:
        text = "⚠️ این پیام منقضی شده یا قبلاً پردازش گردیده است."
        await query.edit_message_caption(caption=text) if query.message.caption else await query.edit_message_text(text)
        return

    post_data = PENDING_POSTS[post_id]
    user_name = query.from_user.full_name

    if action == "approve":
        load_msg = f"⏳ در حال انتشار در کانال ایتا (تایید شده توسط {user_name})..."
        await query.edit_message_caption(caption=load_msg) if query.message.caption else await query.edit_message_text(load_msg)

        formatted_text = post_data["formatted_text"]
        file_path = post_data["file_path"]

        if file_path and os.path.exists(file_path):
            resp = eitaa_client.send_file(file_path, caption=formatted_text)
        else:
            resp = eitaa_client.send_message(formatted_text)

        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

        if resp.get("status") or resp.get("ok"):
            status_text = (
                f"✅ **پست با موفقیت در کانال ایتا منتشر شد.**\n"
                f"👤 تاییدکننده: {user_name}\n"
                f"📢 کانال مقصد: ایتا روابط عمومی"
            )
        else:
            err = resp.get("error") or resp.get("message") or "خطای نامشخص"
            status_text = f"❌ **خطا در ارسال به ایتا:**\n`{err}`"

        del PENDING_POSTS[post_id]
        try:
            if query.message.caption:
                await query.edit_message_caption(caption=status_text)
            else:
                await query.edit_message_text(text=status_text)
        except Exception as e:
            logger.error(f"Error updating approve status: {e}")

    elif action == "reject":
        file_path = post_data.get("file_path")
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass
        del PENDING_POSTS[post_id]
        reject_text = f"❌ **ارسال این پست به ایتا توسط {user_name} لغو شد.**"
        try:
            if query.message.caption:
                await query.edit_message_caption(caption=reject_text)
            else:
                await query.edit_message_text(text=reject_text)
        except Exception as e:
            logger.error(f"Error updating reject status: {e}")

def main():
    if not TELEGRAM_BOT_TOKEN:
        print("❌ خطا: TELEGRAM_BOT_TOKEN در فایل .env تنظیم نشده است.")
        return

    print("🚀 در حال راه‌اندازی وب‌سرور سلامت پورت برای رندر...")
    threading.Thread(target=run_health_server, daemon=True).start()

    print("🚀 در حال راه‌اندازی بات تلگرام روابط عمومی دانشگاه صنعت نفت...")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(MessageHandler(filters.TEXT | filters.PHOTO | filters.VIDEO | filters.Document.ALL, handle_incoming_message))
    app.add_handler(CallbackQueryHandler(handle_callback_query))

    print("✅ بات آماده به کار و گوش به زنگ پیام‌های گروه است.")
    app.run_polling()

if __name__ == "__main__":
    main()
