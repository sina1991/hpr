# HPR Historical Data

داشبورد مستقل بر پایهٔ موتور و رابط HPR Test و مجموعهٔ ۱۵۴ پیکربندی استراتژی موجود در شاخهٔ `feat/hpr-strategy-library` است. پیش‌فرض XAUUSD، Dukascopy، M1، سه ماه و Backtest است. EURUSD، دانلود خودکار ForexSB و CSV نیز در همان صفحه انتخاب می‌شوند.

## نصب روی VPS

```bash
clear
git clone --branch feat/hpr-historical-data --single-branch https://github.com/sina1991/hpr.git /opt/hpr-historical-data
bash /opt/hpr-historical-data/scripts/install-hpr-historical-data.sh
```

ثبت کارت در درگاه ورود مشترک موجود:

```bash
clear
git clone --branch feat/hpr-historical-data-project --single-branch https://github.com/sina1991/login.git /opt/hpr-historical-login
historical_domain=$(sed -n 's/^domain=//p' /etc/30na-login/local/installation)
historical_operator=$(sed -n 's/^operator=//p' /etc/30na-login/local/installation)
bash /opt/hpr-historical-login/install.sh "$historical_domain" "" "$historical_operator" --hpr-historical-data
```

## استفاده

1. از صفحهٔ Projects کارت HPR Historical Data را باز کنید.
2. بازار و منبع را انتخاب کنید. در Dukascopy یا ForexSB روی «دریافت داده» بزنید. ForexSB منبع خودکار جایگزین مستقل است. بازه از تاریخ UTC امروز به عقب است و تا پایان آخرین روز کامل دانلود می‌شود.
3. برای ForexSB، فرمت MetaTrader CSV و timezone UTC را انتخاب کنید. فایل M1 متعلق به نماد انتخاب‌شده (مانند `XAUUSD1.csv`) را بگیرید. در داشبورد منبع CSV Upload را انتخاب، فایل را بارگذاری و صحت نماد و UTC را تأیید کنید. CSV با سرستون timestamp/open/high/low/close نیز قابل استفاده است. داده‌های بدون سرستون می‌توانند تاریخ و زمان را در یک ستون (فرمت جدید ForexSB) یا دو ستون جداگانه داشته باشند. داده‌هایی که صراحتاً `tick_volume` یا `tickvol` نامیده شده‌اند به عنوان تعداد تیک پذیرفته می‌شوند؛ حجم عمومی CSV یا Dukascopy معادل تعداد تیک فرض نمی‌شود. منبع و تایم‌فریم فایل باید توسط کاربر تأیید شود.
4. بازهٔ یک یا سه ماه را از دادهٔ موجود انتخاب کنید یا تاریخ شروع و پایان UTC را دستی تغییر دهید. تاریخ واقعی پوشش داده و تعداد کندل در بالای صفحه مشخص است.
5. تنظیمات استراتژی را به‌دلخواه و هزینهٔ Spread، Slippage و Commission را با شرایط بروکر تنظیم و ذخیره کنید. Backtest تکی یا مقایسهٔ جزئیات تا چهار استراتژی هم‌زمان در تب مقایسه قابل اجراست. «اجرای رتبه‌بندی همه» همهٔ پیکربندی‌ها را با همان موتور روی یک snapshot داده، یک‌به‌یک اجرا می‌کند و پیشرفت، رتبه‌بندی و JSON را نشان می‌دهد. رتبه‌بندی بر مبنای سود خالص شبیه‌سازی و تنظیمات ذخیره‌شدهٔ هر استراتژی است. دو استراتژی VWAP در نبود Tick Volume با وضعیت skipped مشخص می‌شوند. برای بررسی معاملات و نمودار هر استراتژی، تست تکی آن را اجرا کنید. نتیجهٔ رتبه‌بندی آخر هر حساب در حافظهٔ سرویس نگه داشته می‌شود (تا ۱۶ حساب برای هر مجموعهٔ داده)؛ برای نگهداری دائمی خروجی JSON را دانلود کنید.
6. Replay برای بازهٔ حداکثر هفت‌روزه و Backtest حداکثر ۹۳ روزه است. تایم‌فریم ورودی M1 است؛ تایم‌فریم‌های دیگر چارت از M1 ساخته می‌شوند. در EURUSD مقدار quantity تعداد واحد ارز پایه است؛ در XAUUSD اونس. Spread و Slippage واحد قیمت و Commission دلار به ازای هر اجرا هستند. دادهٔ Dukascopy از قیمت BID است، هزینه‌ها مدل شبیه‌سازی هستند و ترتیب لمس SL/TP داخل کندل ممکن است نامعلوم بماند.

داده در `/var/lib/hpr-historical-data/` به تفکیک نماد و منبع نگهداری می‌شود. فایل‌های SQLite زنده و Collector مستقل‌اند. داده‌های روزهای دریافت‌شده در Cache نگه داشته می‌شوند و import تکراری بدون ایجاد کندل تکراری است. تضاد OHLC یا حجم روی timestamp یکسان، کل import را رد می‌کند. در خطای دریافت، داده‌های قبلی محفوظ‌اند. روزهای بدون کندل در پاسخ منبع شمارش می‌شوند؛ پوشش واقعی و وقفه‌ها هنگام Backtest قابل مشاهده‌اند. داده به Git commit نمی‌شود. تنظیمات حساب در فضای مستقل هر بازار و منبع ذخیره می‌شوند.

## وضعیت و به‌روزرسانی

```bash
clear
systemctl is-active hpr-historical-data.service
curl -fsS http://127.0.0.1:8769/historical/status
journalctl -u hpr-historical-data.service -n 40 --no-pager
```

```bash
clear
git -C /opt/hpr-historical-data pull --ff-only origin feat/hpr-historical-data
bash /opt/hpr-historical-data/scripts/install-hpr-historical-data.sh
```

روی سرور محیط عملیاتی، دسترسی به Dukascopy باید بررسی شود. یک درخواست دریافت نمونه در محیط توسعه HTTP 429 دریافت کرد. هنگام بروز همین خطا در VPS می‌توانید دانلود خودکار ForexSB یا مسیر CSV را انتخاب کنید.
