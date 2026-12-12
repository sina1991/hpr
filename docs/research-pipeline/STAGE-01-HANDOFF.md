# تحویل مرحله ۱ — Core Architecture

Branch: feat/hpr-research-pipeline. مبنا: شاخه feat/hpr-workflow-stages، commit منتشرشده 0a9e5de3d3337e5cc4657a520f93fa24501c289f.
مسیر جدید: /hpr-historical-data/research-pipeline/. نسخه schema=1. مسیر دیتابیس registry مستقل از DB کندل. تغییرات core در hpr/research_pipeline/ و اتصال در historical.py و dashboard.py. تست اختصاصی tests/test_research_pipeline.py. دستور بررسی همان AGENTS.md.

مرحله بعد (فقط پس از تأیید): Historical Data.
1. کد فعلی hpr/historical.py، منبع Dukascopy/ForexSB/CSV و تست تاریخی را بررسی کن.
2. فرم مستقل Stage 02 برای XAUUSD، Dukascopy، M1، سه ماه، UTC؛ بازه یک/سه ماه و بازه دلخواه و جداسازی holdout.
3. بازه نسبی را به تاریخ UTC دقیق تبدیل و مشخصات را نرمال کن. پوشش واقعی روزها و ثبت روزهای بدون کندل، retry 429، دریافت فقط روزهای ناقص. اگر داده موجود است هشدار بده و از دریافت مجدد جلوگیری کن. تکرار Job و cache مشترک دو مفهوم جدا هستند.
4. snapshot غیرقابل تغییر با hash، متادیتا، بازه و تعداد کندل و کیفیت بساز. مسیرهای فایل توسط سرور کنترل شوند. پیش از ارسال به Strategy Configuration، داده و کیفیت را بررسی و تصمیم علمی را ثبت کن. API ساخت نتیجه نباید از مرورگر در دسترس باشد.
5. progress/duplicate/resume را به فرم وصل کن. بسته واقعی را در هدر مشترک نشان بده؛ کلیک ارسال مقصد را باز کند.
6. آزمون پوشش کامل/ناقص، خرابی فایل، retry، isolation حساب و Job، restart، عدم تغییر مسیر قدیمی و مرورگر. سپس مستندات و AGENTS.md را به‌روز کن و در پایان از کاربر درباره ادامه یا واگذاری سؤال کن.

فاز ۱ هیچ دانلود جدید، Optimization یا آزمون علمی واقعی اجرا نمی‌کند. داده‌های قبلی مهاجرت خودکار نشده‌اند و دست‌نخورده‌اند.

## اعتبارسنجی مرحله ۱
- `python -m pytest -q`: 315 passed, 1 skipped؛ یک هشدار deprecation مربوط به Starlette TestClient.
- `node tests/test_chart_controls.cjs` و `node --check hpr/research_pipeline/page.js`: موفق.
- مرورگر Chromium واقعی با Playwright: ایجاد Job، ۱۰ مرحله، reload با prefix واقعی، بستهٔ تست صادرشده توسط رجیستری سرور، ارسال و مشاهده همان ID در مرحله بعد، چیدمان موبایل 390px و دسکتاپ 1280px، بدون خطای JS. برای تکرار: `PYTHONPATH=. CHROMIUM=/path/to/chromium python tests/browser_research_pipeline.py` (نیازمند playwright و Chromium). داده تست از API عمومی ایجاد نشده و در پوشه موقت بوده است.
- نصب و آزمون production VPS انجام نشده؛ آزمون انتهابه‌انتها با داده واقعی در فازهای بعد.
