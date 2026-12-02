# هم‌کلاسی | Hamkelasi

پلتفرم فارسی RTL برای یادگیری، اشتراک عکس و ویدئو و کلاس‌های آموزشی.

## نسخه فعلی: 0.3.0

### فرانت‌اند
- داشبورد واکنش‌گرا برای موبایل و دسکتاپ.
- صفحه تمام‌صفحه ورود/ثبت‌نام؛ تجربه اصلی دیگر با عنوان «کاربر مهمان» آغاز نمی‌شود.
- اکسپلورر برای عکس و ویدئوی کوتاه؛ بخش جدا برای ویدئوهای بلند.
- لایک قابل لغو، قلب شناور با دوبار ضربه و توقف ویدئو با نگه‌داشتن لمس.
- PWA و Service Worker.

### بک‌اند Python
در مسیر backend یک API مبتنی بر FastAPI قرار دارد:
- ثبت‌نام و ورود با رمز هش‌شده و توکن JWT.
- ذخیره اطلاعات حساب و پست‌ها در PostgreSQL (SQLite فقط برای توسعه محلی).
- آپلود عکس و ویدئو و نگهداری در فضای S3-compatible.
- فید عمومی و لایک یکتا برای هر کاربر؛ لایک دوم همان کاربر را حذف می‌کند.
- فایل‌های خصوصی با کنترل دسترسی سمت سرور.

## اجرای محلی

فرانت‌اند را با یک وب‌سرور استاتیک اجرا کن:

    python -m http.server 5500

سپس API را در ترمینال جدا اجرا کن:

    cd backend
    python -m venv .venv
    # Windows: .venv\Scripts\activate
    # Linux/macOS: source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn main:app --reload --host 0.0.0.0 --port 8000

برای اتصال محلی، مقدار api-base در index.html را روی http://localhost:8000 بگذار. چون GitHub Pages از HTTPS استفاده می‌کند، مرورگر ممکن است درخواست به API محلی HTTP را به‌عنوان محتوای ناامن مسدود کند؛ برای تست واقعی سایت منتشرشده، API باید HTTPS داشته باشد.

## استقرار API

فایل render.yaml سرویس Python را آماده می‌کند. در زمان ساخت سرویس باید این متغیرها را تنظیم کنی:

- DATABASE_URL: آدرس PostgreSQL پایدار.
- SECRET_KEY: کلید تصادفی قوی (Blueprint آن را تولید می‌کند).
- S3_BUCKET, S3_ENDPOINT_URL, S3_REGION, S3_ACCESS_KEY, S3_SECRET_KEY: مشخصات فضای ذخیره‌سازی شیء.
- ALLOWED_ORIGINS: دامنه دقیق فرانت‌اند.

پس از Deploy، آدرس HTTPS سرویس را در مقدار api-base داخل index.html قرار بده و فایل را commit کن تا فرانت‌اند به API وصل شود.

**محدودیت میزبان رایگان:** سرویس رایگان Render بعد از ۱۵ دقیقه بی‌درخواستی خاموش می‌شود و فایل‌سیستم محلی آن ماندگار نیست. دیتابیس رایگان Render نیز ۳۰ روزه است. به همین دلیل این پروژه در production به PostgreSQL و فضای S3-compatible مستقل نیاز دارد؛ فایل‌های آپلودی را روی دیسک موقت Render ذخیره نکن.

## API routes

- GET /healthz
- POST /api/auth/register
- POST /api/auth/login
- GET /api/auth/me
- GET /api/posts
- POST /api/posts
- POST /api/posts/{id}/like
- DELETE /api/posts/{id}
- GET /api/media/{key}

## وضعیت و محدودیت‌ها

API و اتصال فرانت‌اند آماده‌سازی شده‌اند اما هنوز سرویس API روی میزبان خارجی راه‌اندازی نشده است؛ در نتیجه فید مشترک بین کاربران تا ثبت مشخصات PostgreSQL و Object Storage و آدرس API فعال نمی‌شود. در حالت بدون API، داده‌ها فقط در مرورگر همان دستگاه ذخیره می‌شوند.

این نسخه هنوز پیش‌نیازهای انتشار عمومی نهایی را ندارد: تأیید ایمیل، بازیابی رمز، محدودیت نرخ، migration رسمی، moderation، backup/restore و بازبینی امنیتی باید پیش از انتشار گسترده اضافه شوند.
