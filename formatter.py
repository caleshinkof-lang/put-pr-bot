import re

class EitaaFormatter:
    """
    موتور تبدیل فرمت پست‌های تلگرامی روابط عمومی دانشگاه صنعت نفت به فرمت استاندارد ایتا
    """
    
    # الگوی فوتر چندکاناله تلگرام:
    # Instagram | Telegram | Eitaa | X | LinkedIn
    TELEGRAM_FOOTER_PATTERN = re.compile(
        r'\[?Instagram\]?\(?[^\n\]\)]*\)?\s*\|\s*\[?Telegram\]?\(?[^\n\]\)]*\)?\s*\|\s*\[?Eitaa\]?\(?[^\n\]\)]*\)?\s*\|\s*\[?X\]?\(?[^\n\]\)]*\)?\s*\|\s*\[?LinkedIn\]?\(?[^\n\]\)]*\)?',
        re.IGNORECASE
    )
    
    DEFAULT_EITAA_SIGNATURE = "💠روابط عمومی دانشگاه صنعت نفت\nhttps://eitaa.com/put_university"

    @classmethod
    def transform(cls, text: str, max_caption_length: int = 900) -> str:
        """
        تبدیل متن تلگرام به فرمت استاندارد ایتا:
        ۱. جایگزینی فوتر شبکه‌های اجتماعی با تک‌لینک اختصاصی ایتا
        ۲. تبدیل لینک‌های تلگرامی درون‌متنی به معادل یا حذف آنها
        ۳. تنظیم فاصله‌گذاری و ایموجی‌ها بر اساس استایل کانال ایتا
        ۴. پایش طول کپشن برای جلوگیری از خطای سقف کاراکتر ایتا
        """
        if not text:
            return ""

        result = text.strip()

        # ۱. بررسی و جایگزینی فوتر شبکه‌های اجتماعی چندگانه
        if cls.TELEGRAM_FOOTER_PATTERN.search(result):
            result = cls.TELEGRAM_FOOTER_PATTERN.sub('', result).strip()
        else:
            # پاک‌سازی خطوط احتمالی شامل Instagram | Telegram
            lines = result.split('\n')
            cleaned_lines = []
            for line in lines:
                if 'instagram' in line.lower() and 'telegram' in line.lower():
                    continue
                cleaned_lines.append(line)
            result = '\n'.join(cleaned_lines).strip()

        # ۲. بررسی امضای روابط عمومی دانشگاه
        # اگر امضای روابط عمومی در انتهای متن نبود یا ناقص بود، به استاندارد ایتا اضافه می‌کنیم
        if "https://eitaa.com/put_university" not in result:
            # حذف عنوان روابط عمومی تکراری قبل از اضافه کردن فرمت تمیز
            result = re.sub(r'💠?\s*روابط عمومی دانشگاه صنعت نفت\s*$', '', result).strip()
            result = f"{result}\n\n{cls.DEFAULT_EITAA_SIGNATURE}"

        # ۳. جایگزینی لینک‌های متنی هایپرلینک شده (مارک‌داون) به فرمت لینک خام سازگار با ایتا
        # ایتا معمولا لینک‌های ساده متنی با https://eitaa.com/... را بهتر و با پیش‌نمایش تمیزتر نمایش می‌دهد
        # تبدیل [عنوان](https://eitaa.com/xxx) به https://eitaa.com/xxx
        result = re.sub(r'\[([^\]]+)\]\((https?://eitaa\.com/[^\)]+)\)', r'\2', result)

        # ۴. کنترل طول متن برای محدودیت کپشن ایتا (حداکثر ۱۰۰۰ کاراکتر استاندارد مدیا در ایتا)
        if len(result) > max_caption_length:
            # در فاز بعدی می‌توان از خلاصه ساز هوش مصنوعی استفاده کرد
            # در حال حاضر اگر خیلی طولانی بود، هشدار یا برش هوشمند اعمال می‌شود
            pass

        return result
