import os
import uuid
import logging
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

# بارگذاری متغیرهای محیطی
load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
EITAAYAR_TOKEN = os.getenv("EITAAYAR_TOKEN", "")
EITAA_CHANNEL_ID = os.getenv("EITAA_CHANNEL_ID", "put_university")
ALLOWED_GROUP_ID = os.getenv("ALLOWED_GROUP_ID", "")  # اختیاری: فقط پیام‌های گروه ادمین بررسی شود

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# حافظه موقت برای نگهداری پست‌های در انتظار تایید
# در محیط عملیاتی می‌توان از دیتابیس یا فایل استفاده کرد
PENDING_POSTS: Dict[str, Dict[str, Any]] = {}

eitaa_client = EitaayarClient(token=EITAAYAR_TOKEN, channel_id=EITAA_CHANNEL_ID)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دستور راهنما برای ادمین‌ها"""
    help_text = (
        "🤖 **بات دستیار هوشمند روابط عمومی دانشگاه صنعت نفت**\n\n"
        "این بات پیام‌های ارسالی یا فروارد شده از کانال دانشگاه را دریافت کرده، "
        "آن‌ها را متناسب با استانداردهای ایتا (تنظیم فوتر، لینک ایتا و اندازه کاراکتر) "
        "بازنویسی می‌کند و پیش‌نمایش آن را برای تایید نهایی در اختیارتان می‌گذارد.\n\n"
        "📌 کافیست پیام یا پست رسانه رسمی را به این گروه ارسال/فروارد نمایید."
    )
    await update.message.reply_text(help_text, parse_mode="Markdown")

async def handle_incoming_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مدیریت پیام‌های متنی و چندرسانه‌ای دریافتی در گروه ادمین‌ها"""
    msg = update.effective_message
    if not msg:
        return

    # استخراج متن (یا کپشن مدیا)
    original_text = msg.text or msg.caption or ""
    if not original_text and not msg.photo and not msg.video:
        return

    # تبدیل هوشمند فرمت برای ایتا
    formatted_text = EitaaFormatter.transform(original_text)

    # ایجاد شناسه منحصر‌به‌فرد برای کارتابل تایید
    post_id = str(uuid.uuid4())[:8]
    
    file_path = None
    media_type = "text"

    # اگر پیام دارای تصویر باشد، تصویر را برای ایتا دانلود و ذخیره می‌کنیم
    if msg.photo:
        media_type = "photo"
        photo_file = await msg.photo[-1].get_file()
        os.makedirs("temp_media", exist_ok=True)
        file_path = f"temp_media/{post_id}.jpg"
        await photo_file.download_to_drive(file_path)
    elif msg.video:
        media_type = "video"
        video_file = await msg.video.get_file()
        os.makedirs("temp_media", exist_ok=True)
        file_path = f"temp_media/{post_id}.mp4"
        await video_file.download_to_drive(file_path)

    # ذخیره در صف تایید
    PENDING_POSTS[post_id] = {
        "original_text": original_text,
        "formatted_text": formatted_text,
        "media_type": media_type,
        "file_path": file_path,
        "author": msg.from_user.full_name if msg.from_user else "ادمین"
    }

    # ساخت دکمه‌های تایید / لغو
    keyboard = [
        [
            InlineKeyboardButton("✅ تایید و ارسال به ایتا", callback_data=f"approve_{post_id}"),
            InlineKeyboardButton("❌ لغو", callback_data=f"reject_{post_id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    char_count = len(formatted_text)
    preview_message = (
        f"📝 **پیش‌نمایش پست بهینه‌شده برای ایتا**\n"
        f"▫️ تعداد کاراکتر: {char_count} (سقف مجاز کپشن ایتا: ۱۰۰۰)\n"
        f"▫️ نوع پیام: {'متنی' if media_type == 'text' else 'همراه با رسانه/تصویر'}\n\n"
        f"────────────────────\n"
        f"{formatted_text}\n"
        f"────────────────────\n"
        f"👆 آیا برای انتشار در کانال ایتا مورد تایید است؟"
    )

    if file_path and os.path.exists(file_path):
        with open(file_path, "rb") as media_f:
            if media_type == "photo":
                await msg.reply_photo(
                    photo=media_f,
                    caption=preview_message,
                    reply_markup=reply_markup,
                    parse_mode="Markdown"
                )
            else:
                await msg.reply_video(
                    video=media_f,
                    caption=preview_message,
                    reply_markup=reply_markup,
                    parse_mode="Markdown"
                )
    else:
        await msg.reply_text(
            preview_message,
            reply_markup=reply_markup,
            parse_mode="Markdown",
            disable_web_page_preview=True
        )

async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مدیریت کلیک روی دکمه‌های تایید یا لغو"""
    query = update.callback_query
    await query.answer()

    data = query.data
    action, post_id = data.split("_", 1)

    if post_id not in PENDING_POSTS:
        await query.edit_message_caption(
            caption="⚠️ این پیام منقضی شده یا قبلاً پردازش گردیده است."
        ) if query.message.caption else await query.edit_message_text("⚠️ این پیام منقضی شده یا قبلاً پردازش گردیده است.")
        return

    post_data = PENDING_POSTS[post_id]
    user_name = query.from_user.full_name

    if action == "approve":
        # ارسال به ایتا از طریق ایتایار
        await query.edit_message_caption(
            caption=f"⏳ در حال ارسال به کانال ایتا (تایید شده توسط {user_name})..."
        ) if query.message.caption else await query.edit_message_text(f"⏳ در حال ارسال به کانال ایتا (تایید شده توسط {user_name})...")

        formatted_text = post_data["formatted_text"]
        file_path = post_data["file_path"]

        if file_path and os.path.exists(file_path):
            resp = eitaa_client.send_file(file_path, caption=formatted_text)
        else:
            resp = eitaa_client.send_message(formatted_text)

        # پاکسازی فایل موقت
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

        if resp.get("status") or resp.get("ok"):
            status_text = (
                f"✅ **پست با موفقیت در کانال ایتا منتشر شد.**\n"
                f"👤 تاییدکننده: {user_name}\n"
                f"📢 مقصد: @{EITAA_CHANNEL_ID}"
            )
        else:
            err = resp.get("error") or resp.get("message") or "خطای نامشخص"
            status_text = (
                f"❌ **خطا در ارسال به ایتا:**\n"
                f"`{err}`\n\n"
                f"💡 در نسخه دمو، لطفا توکن ایتایار را در فایل `.env` بررسی کنید."
            )

        # حذف از صف انتظار
        del PENDING_POSTS[post_id]

        if query.message.caption:
            await query.edit_message_caption(caption=status_text, parse_mode="Markdown")
        else:
            await query.edit_message_text(text=status_text, parse_mode="Markdown")

    elif action == "reject":
        file_path = post_data.get("file_path")
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

        del PENDING_POSTS[post_id]
        reject_text = f"❌ **ارسال این پست به ایتا توسط {user_name} لغو شد.**"
        if query.message.caption:
            await query.edit_message_caption(caption=reject_text, parse_mode="Markdown")
        else:
            await query.edit_message_text(text=reject_text, parse_mode="Markdown")

def main():
    if not TELEGRAM_BOT_TOKEN:
        print("❌ خطا: TELEGRAM_BOT_TOKEN در فایل .env تنظیم نشده است.")
        return

    print("🚀 در حال راه‌اندازی بات تلگرام روابط عمومی دانشگاه صنعت نفت...")
    proxy_url = os.getenv("TELEGRAM_PROXY_URL")
    builder = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN)
    if proxy_url:
        print(f"🌐 استفاده از پروکسی: {proxy_url}")
        builder = builder.proxy(proxy_url).get_updates_proxy(proxy_url)
    
    app = builder.build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(MessageHandler(filters.TEXT | filters.PHOTO | filters.VIDEO, handle_incoming_message))
    app.add_handler(CallbackQueryHandler(handle_callback_query))

    print("✅ بات آماده به کار و گوش به زنگ پیام‌های گروه است.")
    app.run_polling()

if __name__ == "__main__":
    main()
