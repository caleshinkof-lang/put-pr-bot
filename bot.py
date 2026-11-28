import os
import re
import uuid
import shutil
import asyncio
import logging
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any, List, Optional, Tuple

from telegram import Update, Message, InlineKeyboardButton, InlineKeyboardMarkup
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
MEDIA_GROUPS: Dict[str, Dict[str, Any]] = {}
MEDIA_GROUP_DEBOUNCE_SECONDS = 1.5
MAX_TELEGRAM_DOWNLOAD_BYTES = 20 * 1024 * 1024  # سقف دانلود getFile در API تلگرام (۲۰ مگابایت)
MAX_BOT_FILE_BYTES = 50 * 1024 * 1024           # سقف ۵۰ مگابایت فایل

eitaa_client = EitaayarClient(token=EITAAYAR_TOKEN, channel_id=EITAA_CHANNEL_ID)


def sanitize_filename(filename: Optional[str]) -> str:
    """
    حفظ نام اصلی فایل (از جمله حروف فارسی و پسوند) همراه با حذف کاراکترهای غیرمجاز سیستم‌فایل
    """
    if not filename:
        return "file.dat"
    name = os.path.basename(filename).strip()
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    name = name.strip(" .")
    return name or "file.dat"


async def download_message_media(msg: Message, post_dir: str) -> Tuple[str, Optional[str], Optional[float]]:
    """
    دانلود رسانه یا سند پیام در مسیر اختصاصی پست با حفظ نام اصلی سند
    خروجی: (media_type, file_path, too_large_mb)
    """
    if msg.photo:
        file_size = msg.photo[-1].file_size or 0
        size_mb = file_size / (1024 * 1024)
        if file_size > MAX_TELEGRAM_DOWNLOAD_BYTES:
            if file_size <= MAX_BOT_FILE_BYTES:
                logger.warning(
                    f"Photo ({size_mb:.1f} MB) exceeds Telegram 20 MB download limit (within 50 MB threshold); skipping download."
                )
            else:
                logger.warning(f"Photo ({size_mb:.1f} MB) exceeds 50 MB limit; skipping download.")
            return "photo", None, round(size_mb, 1)
        try:
            photo_file = await msg.photo[-1].get_file()
            os.makedirs(post_dir, exist_ok=True)
            file_path = os.path.join(post_dir, f"photo_{msg.message_id}.jpg")
            await photo_file.download_to_drive(file_path)
            return "photo", file_path, None
        except Exception as e:
            logger.warning(f"Could not download photo ({size_mb:.1f} MB): {e}")
            return "photo", None, round(size_mb, 1)

    if msg.video:
        file_size = msg.video.file_size or 0
        size_mb = file_size / (1024 * 1024)
        if file_size > MAX_TELEGRAM_DOWNLOAD_BYTES:
            if file_size <= MAX_BOT_FILE_BYTES:
                logger.warning(
                    f"Video ({size_mb:.1f} MB) exceeds Telegram 20 MB download limit (up to 50 MB threshold); skipping download."
                )
            else:
                logger.warning(f"Video ({size_mb:.1f} MB) exceeds 50 MB limit; skipping download.")
            return "video", None, round(size_mb, 1)
        try:
            video_file = await msg.video.get_file()
            os.makedirs(post_dir, exist_ok=True)
            file_path = os.path.join(post_dir, f"video_{msg.message_id}.mp4")
            await video_file.download_to_drive(file_path)
            return "video", file_path, None
        except Exception as e:
            logger.warning(f"Could not download video ({size_mb:.1f} MB): {e}")
            return "video", None, round(size_mb, 1)

    if msg.document:
        file_size = msg.document.file_size or 0
        size_mb = file_size / (1024 * 1024)
        if file_size > MAX_TELEGRAM_DOWNLOAD_BYTES:
            if file_size <= MAX_BOT_FILE_BYTES:
                logger.warning(
                    f"Document '{msg.document.file_name}' ({size_mb:.1f} MB) exceeds Telegram 20 MB download limit (up to 50 MB threshold); skipping download."
                )
            else:
                logger.warning(
                    f"Document '{msg.document.file_name}' ({size_mb:.1f} MB) exceeds 50 MB limit; skipping download."
                )
            return "document", None, round(size_mb, 1)
        try:
            doc_file = await msg.document.get_file()
            os.makedirs(post_dir, exist_ok=True)
            safe_name = sanitize_filename(msg.document.file_name)
            file_path = os.path.join(post_dir, safe_name)
            if os.path.exists(file_path):
                stem, ext = os.path.splitext(safe_name)
                file_path = os.path.join(post_dir, f"{stem}_{msg.message_id}{ext}")
            await doc_file.download_to_drive(file_path)
            return "document", file_path, None
        except Exception as e:
            logger.warning(f"Could not download document ({size_mb:.1f} MB): {e}")
            return "document", None, round(size_mb, 1)

    return "text", None, None


async def build_and_send_preview(messages: List[Message]):
    if not messages:
        return

    messages = sorted(messages, key=lambda m: m.message_id)
    primary_msg = messages[0]

    original_text = ""
    for m in messages:
        candidate = (m.text or m.caption or "").strip()
        if candidate:
            original_text = candidate
            break

    has_any_media = any(m.photo or m.video or m.document for m in messages)
    if not original_text and not has_any_media:
        return

    post_id = str(uuid.uuid4())[:8]
    post_dir = os.path.join("temp_media", post_id)

    file_paths: List[str] = []
    media_type = "text"
    is_too_large = False
    too_large_sizes: List[float] = []

    for m in messages:
        m_type, f_path, too_large_mb = await download_message_media(m, post_dir)
        if media_type == "text" and m_type != "text":
            media_type = m_type
        if f_path:
            file_paths.append(f_path)
        if too_large_mb is not None:
            is_too_large = True
            too_large_sizes.append(too_large_mb)

    formatted_text = EitaaFormatter.transform(original_text)

    PENDING_POSTS[post_id] = {
        "original_text": original_text,
        "formatted_text": formatted_text,
        "media_type": media_type,
        "file_path": file_paths[0] if file_paths else None,
        "file_paths": file_paths,
        "temp_dir": post_dir,
        "author": primary_msg.from_user.full_name if primary_msg.from_user else "ادمین",
    }

    keyboard = [
        [
            InlineKeyboardButton("✅ تایید و ارسال به ایتا", callback_data=f"approve_{post_id}"),
            InlineKeyboardButton("❌ لغو", callback_data=f"reject_{post_id}"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    char_count = len(formatted_text)
    if len(messages) > 1 and media_type == "photo":
        type_label = f"آلبوم تصاویر 📷 ({len(messages)} عکس)"
    elif len(messages) > 1:
        type_label = f"آلبوم رسانه 📎 ({len(messages)} فایل)"
    elif media_type == "text":
        type_label = "متنی 📄"
    elif media_type == "photo":
        type_label = "همراه با رسانه/تصویر 📷"
    elif media_type == "document":
        type_label = "سند / فایل 📎"
    else:
        type_label = "ویدئو 🎥"

    preview_message = (
        f"📝 پیش‌نمایش پست بهینه‌شده برای ایتا\n"
        f"▫️ تعداد کاراکتر: {char_count} (سقف مجاز ایتا: ۱۰۰۰)\n"
        f"▫️ نوع: {type_label}\n"
    )
    if is_too_large:
        max_mb = max(too_large_sizes) if too_large_sizes else 0.0
        size_info = f" ({max_mb:.1f} مگابایت)" if max_mb > 0 else ""
        if max_mb > 50.0:
            preview_message += (
                f"\n⚠️ توجه: حجم فایل ارسالی{size_info} بیش از سقف ۵۰ مگابایت است و امکان دانلود خودکار آن وجود ندارد. "
                "در صورت تایید، متن خبر منتشر شده و فایل را به صورت دستی در ایتا فوروارد نمایید.\n"
            )
        else:
            preview_message += (
                f"\n⚠️ توجه: حجم فایل ارسالی{size_info} بیش از سقف ۲۰ مگابایت دانلود ربات تلگرام (تا سقف ۵۰ مگابایت) است. "
                "در صورت تایید، متن خبر منتشر شده و فایل را به صورت دستی در ایتا فوروارد نمایید.\n"
            )

    preview_body = formatted_text if formatted_text else "(بدون کپشن)"
    preview_message += (
        f"────────────────────\n"
        f"{preview_body}\n"
        f"────────────────────\n"
        f"👆 آیا برای انتشار در کانال ایتا مورد تایید است؟"
    )

    first_file = file_paths[0] if file_paths else None
    try:
        if first_file and os.path.exists(first_file) and len(preview_message) <= 1024:
            with open(first_file, "rb") as media_f:
                if media_type == "photo":
                    await primary_msg.reply_photo(
                        photo=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup,
                    )
                elif media_type == "document":
                    await primary_msg.reply_document(
                        document=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup,
                    )
                else:
                    await primary_msg.reply_video(
                        video=media_f,
                        caption=preview_message,
                        reply_markup=reply_markup,
                    )
        else:
            await primary_msg.reply_text(
                preview_message,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
    except Exception as e:
        logger.error(f"Error sending media preview, falling back to text preview: {e}")
        try:
            await primary_msg.reply_text(
                preview_message,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        except Exception as fallback_err:
            logger.error(f"Error sending text fallback preview: {fallback_err}")


async def _flush_media_group(group_id: str):
    try:
        await asyncio.sleep(MEDIA_GROUP_DEBOUNCE_SECONDS)
        group_data = MEDIA_GROUPS.pop(group_id, None)
        if not group_data:
            return
        await build_and_send_preview(group_data.get("messages", []))
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.exception(f"Error processing media group {group_id}: {e}")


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

    if msg.media_group_id:
        group_id = str(msg.media_group_id)
        group_entry = MEDIA_GROUPS.setdefault(group_id, {"messages": [], "task": None})
        group_entry["messages"].append(msg)
        prev_task = group_entry.get("task")
        if prev_task and not prev_task.done():
            prev_task.cancel()
        group_entry["task"] = asyncio.create_task(_flush_media_group(group_id))
        return

    await build_and_send_preview([msg])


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
        file_paths = post_data.get("file_paths") or (
            [post_data["file_path"]] if post_data.get("file_path") else []
        )
        existing_files = [p for p in file_paths if p and os.path.exists(p)]

        if existing_files:
            resp = await asyncio.to_thread(eitaa_client.send_file, existing_files[0], formatted_text)
            if (resp.get("status") or resp.get("ok")) and len(existing_files) > 1:
                for extra_file in existing_files[1:]:
                    await asyncio.to_thread(eitaa_client.send_file, extra_file, "")
        elif formatted_text:
            resp = await asyncio.to_thread(eitaa_client.send_message, formatted_text)
        else:
            resp = {
                "status": False,
                "error": "فایل بیش از سقف دانلود ۲۰ مگابایت تلگرام بود و متنی برای انتشار وجود ندارد. لطفاً فایل را مستقیماً در ایتا ارسال نمایید.",
            }

        temp_dir = post_data.get("temp_dir")
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
        for p in existing_files:
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

        if resp.get("status") or resp.get("ok"):
            status_text = (
                f"✅ پست با موفقیت در کانال ایتا منتشر شد.\n"
                f"👤 تاییدکننده: {user_name}\n"
                f"📢 کانال مقصد: ایتا روابط عمومی"
            )
        else:
            err = resp.get("error") or resp.get("message") or "خطای نامشخص"
            status_text = f"❌ خطا در ارسال به ایتا:\n{err}"

        del PENDING_POSTS[post_id]
        try:
            if query.message.caption:
                await query.edit_message_caption(caption=status_text)
            else:
                await query.edit_message_text(text=status_text)
        except Exception as e:
            logger.error(f"Error updating approve status: {e}")

    elif action == "reject":
        temp_dir = post_data.get("temp_dir")
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
        file_paths = post_data.get("file_paths") or (
            [post_data["file_path"]] if post_data.get("file_path") else []
        )
        for p in file_paths:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        del PENDING_POSTS[post_id]
        reject_text = f"❌ ارسال این پست به ایتا توسط {user_name} لغو شد."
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
    app.add_handler(
        MessageHandler(filters.TEXT | filters.PHOTO | filters.VIDEO | filters.Document.ALL, handle_incoming_message)
    )
    app.add_handler(CallbackQueryHandler(handle_callback_query))

    print("✅ بات آماده به کار و گوش به زنگ پیام‌های گروه است.")
    app.run_polling()


if __name__ == "__main__":
    main()
