# تحویل مرحله ۲ — Historical Data

شاخه: feat/hpr-research-pipeline؛ مرحله ۱ منتشرشده: a0b0190eab16259d21efd65bd825384a0ff2f2ba.
مسیر داشبورد: /hpr-historical-data/research-pipeline/stages/historical_data (انتخاب یا ایجاد Job لازم است).

## عملیات و رفتار
- پیش‌فرض XAUUSD / Dukascopy BID / M1 / UTC؛ سه ماه تقویمی تا ابتدای امروز UTC (غیرشامل)، یک ماه مستقل **قبل از پژوهش** به عنوان Holdout. انتخاب یک ماه یا تاریخ دلخواه و حذف یا تغییر بازه مستقل مجاز؛ دو بازه هرگز هم‌پوشانی ندارند، مجموع حداکثر ۳۶۶ روز. Holdout قدیمی مستقل است اما آزمون پیش‌رونده محسوب نمی‌شود. اگر رزرو نشده است، مرحله ۹ باید داده مستقل جدید را درخواست کند.
- منابع: XAUUSD و EURUSD برای Dukascopy، ForexSB و CSV. ForexSB و CSV قیمت Bid/Ask تأییدشده ندارند. CSV فقط با تأیید نماد، UTC و M1، حداکثر 16 MiB و فایل خصوصی همان Job؛ هیچ داده CSV خصوصی به کش عمومی/قدیمی وارد نمی‌شود.
- Preview: تعداد کندل و روزهای ثبت‌شده، ناقص و ناسازگار. وجود اولین/آخرین کندل به تنهایی دلیل پوشش کامل نیست. خواندن کش قدیمی روزانه از همان HistoricalData، قفل مشترک با داشبورد قبلی، ذخیره اتمیک روز و علامت روز. اگر پوشش کامل است حتی HTTP client ساخته نمی‌شود. ForexSB فایل rolling است؛ روزهای کاری خارج از پوشش فایل جدید به عنوان روز خالی ثبت نمی‌شوند. مارکرهای نسخه قبلی تغییر نمی‌کنند.
- Download: worker تک‌صفی daemon (یک process سرویس)، پاسخ 429 یا خطاهای موقت با retry نمایی حداکثر پنج تلاش، Retry-After، زمان تلاش بعدی و cooldown پایدار در registry برای هر منبع در این Pipeline. cooldown قبلی همان بازار هم رعایت می‌شود. دانلودهای قدیمی خارج از Pipeline برای بازارهای دیگر rate limit مشترک ندارند. پس از شکست یا restart، Resume فقط روزهای ذخیره‌نشده را دریافت می‌کند. فایل خام CSV خصوصی برای ادامه محفوظ است.
- تکرار دقیق پارامتر/Job همان Run را برمی‌گرداند؛ بازار/منبع/بازه/فایل متفاوت قبل از ارسال اجرای تازه است. کش provider بین Jobها مشترک، Snapshot و بسته مختص Job. پس از ارسال lineage قفل می‌شود. نتیجه علمی ناکافی یک نتیجه ثبت‌شده است؛ تکرار آن نتیجه قبلی را نشان می‌دهد، برای بازآزمایی داده اصلاح‌شده Job تازه لازم است.

## Dataset package v1
Engine: historical-data-1، نوع: dataset. Payload:
- symbol, source, period=M1, timezone=UTC, price_side, dataset_version=1, csv_sha (اختیاری)، holdout_policy، quality_scope.
- partitions.research و (اختیاری) partitions.holdout: start و end_exclusive (تاریخ UTC)، first / last (Unix seconds)، count، bytes، sha256، format=hpr-m1-jsonl-v1، تعداد روزهای دارای کندل/خالی، weekday_empty_days، gaps، missing_minutes، leading/trailing، largest gap، coverage_basis، issues و quality.
- فایل: data-dir/research-pipeline/snapshots/<job-id>/<sha256>.jsonl؛ هر سطر آرایه canonical JSON `[unix_seconds,open,high,low,close,tick_volume]` و newline. ردیف‌ها مرتب، یکتا و بسته؛ هیچ مسیر دلخواه کاربر پذیرفته نیست. فایل جدا برای هر partition، ساخت اتمیک و immutable (mode 0400 + content addressing). برای خواندن، فقط سرور و تابع `verified_snapshot(root, job, descriptor)` سپس parser معتبر در consumer. مسیر خام فایل HTTP عمومی ندارد. پیش از ارسال hash/size/count هر Snapshot بررسی می‌شود.
- داده CSV خام در data-dir/research-pipeline/uploads/<job-id>/<sha256>.csv؛ اختیار فقط Job و مالک آن. فایل‌ها هیچ‌گاه در Git ثبت نشوند.
- کیفیت مرحله ۲: OHLC، M1 بسته، ترتیب زمانی، پوشش روزانه و نداشتن روز کاری کاملاً خالی در هر partition. تصمیم passed به معنی کنترل ساختاری و پوشش روزانه است؛ **به معنی صحت کامل یا قابل‌اتکا بودن استراتژی نیست**. روزهای شنبه/یکشنبه خالی می‌توانند تعطیل باشند؛ روز کاری خالی حتی اگر تعطیل رسمی باشد بدون تقویم معتبر به صورت محافظه‌کارانه insufficient_data و فقط قابل ارسال به Final Report است. شکاف‌های درون روز و ابتدا/انتها گزارش می‌شوند، تضمین بازار یا تشخیص تمام گپ‌های واقعی در این فاز وجود ندارد. فاز ۴ باید تقویم و معیار کامل را پیاده کند.
- داده Holdout فقط در Snapshot مجزا ذخیره می‌شود؛ UI تنها متادیتا را نشان می‌دهد. مرحله ۳ تا ۸ حق بارگیری کندل‌های Holdout را ندارند؛ فاز ۹ باید قفل دسترسی و جلوگیری از leakage بین Jobها را تکمیل کند. نگهداری و پاک‌سازی فایل‌های یتیم هنوز در فاز ۱۲ است.

## API و تست
- GET research-pipeline/api/historical/defaults
- POST research-pipeline/api/jobs/{job}/historical/preview|start (JSON: symbol,source,start,end_exclusive,holdout_start,holdout_end_exclusive,csv_sha,confirmed)
- POST .../historical/upload (text/csv خام)؛ POST .../historical/{run}/resume
- GET .../jobs/{job} برای وضعیت و بسته؛ handoff همان قرارداد مرحله ۱. کلاینت حق صدور مستقیم بسته ندارد.
- تست‌های اختصاصی tests/test_pipeline_historical.py؛ Playwright tests/browser_research_pipeline.py.
- آزمون provider با fixture و خطای شبیه‌سازی‌شده، نه اتصال زنده Dukascopy/ForexSB. نصب VPS یا ورود SSO production انجام نگرفته؛ داده فعلی تولید دست‌نخورده است.

## مرحله ۳ (فقط با تأیید کاربر) — Strategy Configuration
1. از همین شاخه و قرارداد بسته dataset استفاده کن. ورودی فقط بسته ارسال‌شده با decision=passed؛ hash متادیتا و Snapshot پژوهش را کنترل کن، نه داده قیمت Holdout.
2. فرم مستقل Strategy Configuration، اول Range Breakout مطابق تأیید کاربر؛ گزینه انتخاب استراتژی و schema نسخه‌دار برای توسعه سایر استراتژی‌ها. SL بر مبنای منطق استراتژی، محاسبه در زمان ورود، TP از RR؛ نه SL ثابت یا TP مستقل.
3. دسته‌بندی تنظیمات Signal/Entry، SL based + RR، Trade Management؛ دامنه پارامتر و تعداد ترکیب‌های معتبر را قبل از اجرا نمایش بده. پیش‌فرض‌های مورد تأیید کاربر 5,6,10,20 کندل؛ حداکثر ارتفاع 200,300,500 pip؛ فاصله شکست 0,5,10,20؛ بدنه 50,60,80%؛ RR 0.5,1,1.5,2,2.5,3,4,0.25,0.75,1.25,5؛ 1584 ترکیب پایه. سایر تنظیمات ثابت دقیق طبق گفتگو (min range=0، confirmation=1، Both، trend off، SL buffer=1 tick، BE off، max duration unlimited).
4. خروجی immutable strategy_spec به Backtest Quality & Execution؛ هیچ optimization در این مرحله اجرا نشود. تکرار، مقادیر معتبر grid، count، خطا، دسترسی حساب، دریافت/ارسال بسته و مرورگر تست شود.
5. مستندات و AGENTS.md به‌روز، commit و SHA، سپس سؤال ادامه/واگذاری.

## نتایج اعتبارسنجی تحویل
- کل pytest: 320 passed, 1 skipped؛ 1 هشدار deprecation مربوط به Starlette TestClient.
- Chromium/Playwright: ایجاد Job، Preview کش، تولید Dataset واقعی از fixture کش، هشدار duplicate، reload، ارسال، همان Package ID در Strategy Configuration، 390px/1280px بدون overflow و خطای JS.
- آزمون چارت موجود، node --check فایل‌های JS و git diff --check: موفق.
