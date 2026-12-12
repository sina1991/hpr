# تحویل مرحلهٔ ۱ اجرای دسته‌ای — دادهٔ تاریخی مشترک و نسخه‌دار

- شاخه: `feat/versioned-historical-data`
- مبنای صریح کاربر: `v3.1.0`، برابر `50b060404b756ffa9150dd7f0c0280cab7870be1`.
- commit پیاده‌سازی و آزمون‌ها: `eec4193954ec30178af981febde368523ffd0b85`؛ commit مستندات پس از آن روی همین شاخه است.
- دامنه فقط مرحلهٔ ۱ درخواست جدید است. مراحل 01 تا 12 مستندات قدیمی، مراحل گردش پژوهش نسخهٔ 3.1.0 هستند و شماره‌گذاری آن‌ها با این تحویل متفاوت است.

## بررسی مبنا و تصمیم‌ها

AGENTS، RELEASE-V3.1.0، معماری، قرارداد پژوهش مشترک، مستندهای تحویل و راهنمای موتور بررسی شدند. رجیستری `strategy_settings` و `replay.STRATEGIES` استراتژی‌های داشبورد را به اجرای مشترک وصل می‌کنند؛ رجیستری Strategy Configuration فعلاً فقط Range Breakout و Optimization فقط grid همین موتور را پشتیبانی می‌کند. کاتالوگ گستردهٔ detectorها معادل پشتیبانی Optimization نیست. تغییر خانواده‌ها و قابلیت اجرا مربوط به مرحلهٔ ۲ درخواست جدید است و در این تحویل انجام نشده است.

کش مشترک provider، دریافت فقط روزهای کسری، retry/cooldown، Snapshot محتواآدرس و کنترل کیفیت جداگانهٔ Training/OOS/Holdout از نسخهٔ مبنا حفظ شدند. نسخه‌بندی روی قرارداد موجود اضافه شد؛ فرمت فایل Snapshot و بسته‌های قبلی بازنویسی نشده‌اند. برای نسخهٔ جدید باید OOS و معیارهای کیفیت پیش از دریافت مشخص باشند؛ در حالت خصوصی گزینهٔ ثبت کیفیت در تنظیمات پیشرفته قابل انتخاب است و در حالت مشترک الزام قبلی حفظ می‌شود.

## استفاده از داشبورد

۱. در Historical Data پژوهشی برای آماده‌سازی داده بسازید. نماد، منبع، بازهٔ پژوهش و Holdout مستقل را مشخص کنید. در تنظیمات پیشرفته ثبت کیفیت Training/OOS و مرز OOS را تعیین کنید. «فقط بررسی کش» موجودی را نشان می‌دهد؛ «دریافت و ساخت بسته» روزهای لازم را دریافت و کیفیت را ثبت می‌کند.
۲. پس از passed شدن Dataset و گزارش‌های کیفیت، «ثبت به‌عنوان نسخهٔ پیشنهادی» را بزنید. این کار هیچ نسخه‌ای را فعال نمی‌کند.
۳. در «نسخه‌های دادهٔ مشترک» نسخه را باز کنید؛ بازه، منبع، نماد، کیفیت هر بخش، شناسه و SHA256 را ببینید. «تأیید و فعال‌سازی نسخه» تأیید صریح جداگانه دارد. لغو آن اثری روی نسخهٔ فعال ندارد.
۴. یک پژوهش جدیدِ بدون اجرا بسازید و «شروع با همین نسخهٔ ثابت» را تأیید کنید. همان نسخه به Job متصل می‌شود و Dataset سازگار با مراحل فعلی تولید می‌شود. از این پس تغییر دادهٔ آن Job ممنوع است. درخواست یکسان همان Run را برمی‌گرداند.
۵. Dataset را طبق گردش موجود به Strategy Configuration ارسال کنید. شناسه و هش نسخه همراه dataset reference در Strategy، Execution، Optimization و مراحل مصرف‌کننده منتقل می‌شود؛ گزارش نهایی نیز sources ثابت را نگه می‌دارد.

این تحویل هنوز مدل Batch و گروه A/B یا هماهنگ‌کنندهٔ چنداستراتژی را ایجاد نمی‌کند. مرز اتصال فعلی Job است؛ هماهنگ‌کنندهٔ آینده باید هنگام تأیید دسته یک بار `start_version` را فراخوانی کند و همهٔ کارهای دسته همان Dataset/نسخه را مصرف کنند. مراجعه به active pointer در هر استراتژی یا هنگام Resume ممنوع است.

## قرارداد نسخه و اتصال ثابت

`DatasetVersions` در `hpr/research_pipeline/dataset_versions.py`:

- manifest نسخهٔ ۱ شامل source_job، package_id، package_sha256، engine_version و payload کامل Dataset است. `id == sha256 == SHA256(canonical(manifest))`. خود manifest کندل ندارد؛ descriptorهای فایل‌ها و گزارش‌های کیفیت را دارد.
- نسخهٔ فعال برای هر `(scope, symbol, source)` جداست؛ scope در فضای مشترک `shared` و در حالت خصوصی حساب مالک است. نسخهٔ خصوصی حساب دیگر نمایش داده یا فعال نمی‌شود. فعال‌سازی در فضای مشترک توسط حساب احرازشده طبق قرارداد دسترسی موجود انجام می‌شود و actor آن در audit ثبت می‌شود.
- فعال‌سازی نیازمند `confirmed=true`، `expected_sha256` مطابق manifest و `expected_active` مطابق نسخهٔ فعال مشاهده‌شده است. تغییر هم‌زمان active pointer باعث 409 می‌شود تا کاربر نسخهٔ تازه را ببیند و دوباره تأیید کند. تکرار فعال‌سازی همان نسخه idempotent است.
- پیشنهاد، فعال‌سازی و worker صحت بسته و checksum فایل‌ها را کنترل می‌کنند؛ فایل خراب به نتیجهٔ ساختگی تبدیل نمی‌شود. ثبت نسخه به passed بودن گزارش‌های Training، OOS و Holdout رزروشده وابسته است.
- reserve اجرا و ثبت binding در یک تراکنش `BEGIN IMMEDIATE` انجام می‌شوند. فقط نسخهٔ فعالِ صریحاً انتخاب‌شده و Job بدون اجرای قبلی پذیرفته می‌شود. یک Job فقط یک binding دارد؛ درخواست متفاوت یا تلاش برای تعویض داده 409 می‌گیرد.
- در شروع، شناسه/هش نسخه در parameters ذخیره می‌شود. متادیتای source/ranges اصلی نیز حفظ می‌شود، زیرا guardهای مستقل Holdout و Paper تمام درخواست‌های تاریخی را بررسی می‌کنند.
- worker به active pointer مراجعه نمی‌کند؛ source Dataset ثابت را کنترل و فایل‌های محتواآدرس آن را در مسیر خصوصی همان Job materialize می‌کند. کپی‌ها همان bytes/hash هستند، دانلود یا برداشت دوباره از کش نیستند. payload خروجی فقط فیلد افزودهٔ `data_version={id,sha256}` دارد؛ قرارداد dataset v1 و historical-data-1 موجود حفظ شده‌اند.
- restart، Run را paused می‌کند؛ Resume همان نسخه، همان بازه‌ها، همان کیفیت و همان فایل‌ها را مصرف می‌کند. بسته‌های قبلی، نتایج ثبت‌شده و اجرای نیمه‌تمام از تغییر active pointer یا تعمیر کش اثر نمی‌گیرند.
- materialize یک عملیات عامل داده است و ممکن است bytes Holdout را برای کپی/صحت‌سنجی بخواند؛ مجوز ارزیابی استراتژی روی Holdout ایجاد نمی‌کند. مراحل استراتژی همچنان فقط partition مجاز خود را می‌خوانند؛ claimهای Holdout و قفل‌های معیارها حفظ شده‌اند. نسخه‌بندی ادعای استقلال تازه ایجاد نمی‌کند و مصرف Holdout را پاک نمی‌کند.

## ذخیره‌سازی و API

سه جدول افزوده در همان `research-pipeline.sqlite3`: `dataset_versions`، `dataset_active` و `dataset_bindings`. تغییرات additive هستند. audit شامل `dataset:propose`، `dataset:activate` و `dataset:pin` است. هیچ CSV، SQLite یا Snapshot وارد Git نشده است.

تمام APIها پشت کنترل حساب موجود و زیر `/research-pipeline/api` هستند:

| روش | مسیر | کاربرد |
|---|---|---|
| GET | `/historical/versions` | نسخه‌های قابل دسترسی و active pointerها |
| POST | `/jobs/{job}/historical/versions/{package}/propose` | پیشنهاد Dataset دارای کیفیت تأییدشده |
| POST | `/historical/versions/{version}/activate` | فعال‌سازی صریح با hash و expected_active |
| POST | `/jobs/{job}/historical/versions/{version}/start` | ثبت اتمیک binding و شروع worker با نسخهٔ ثابت |

بدنهٔ فعال‌سازی: `expected_sha256`, `confirmed`, `expected_active`؛ بدنهٔ شروع: `expected_sha256`, `confirmed`. مسیر Resume موجود Historical Data بدون تغییر استفاده می‌شود. API کندل خام یا مسیر فایل در این تحویل اضافه نشده است.

## اعتبارسنجی نهایی

- `.venv/bin/python -m pytest -q`: **436 passed, 1 skipped**؛ هشدار deprecation موجود Starlette/httpx.
- ۹ آزمون اختصاصی در `tests/test_dataset_versions.py`: پیشنهاد بدون فعال‌سازی، تأیید و hash، compare-and-swap، جداسازی حساب/اشتراک و audit، درخواست هم‌زمان تکراری، منع اتصال Job دارای اجرا، تغییر active pointer و تعمیر کش هنگام اجرای نیمه‌تمام، restart/Resume، فساد فایل، حفظ guards و منع خواندن Holdout توسط Strategy Configuration.
- دو سناریوی واقعی موتور (initial/equity sizing) از Dataset اصلی و نسخهٔ متصل‌شده اجرا شدند؛ تمام ردیف‌های نتیجه دقیقاً برابر بودند، نه فقط hash داده یا تعداد کندل.
- `tests/browser_dataset_versions.py` با Chromium: فرم کیفیت، کش، پیشنهاد، لغو/تأیید فعال‌سازی، اتصال نسخه در Job تازه، reload، قفل تغییر داده، نمایش شناسه/هش و handoff؛ 390px و 1280px بدون overflow یا خطای JavaScript.
- `tests/browser_research_pipeline.py` با Chromium: مسیر موجود تا Final Report، کیفیت موفق/ردشده، ۳۱۶۸ ترکیب، OOS، Robustness، Holdout و Paper موفق.
- `node tests/test_chart_controls.cjs`، syntax فایل‌های JS تغییرکرده و `git diff --check`: موفق.
- executable پیش‌فرض Chromium محیط ناقص بود؛ آزمون‌ها با Chromium مستقل محلی در `/tmp/chromium` اجرا شدند. این وابستگی در محصول یا requirements پروژه اضافه نشده است.

فرمان مرورگر برای محیط دارای Playwright و Chromium:

```bash
CHROMIUM=/path/to/chromium PYTHONPATH=.:tests .venv/bin/python tests/browser_dataset_versions.py
CHROMIUM=/path/to/chromium PYTHONPATH=.:tests .venv/bin/python tests/browser_research_pipeline.py
```

## استقرار، بازگشت و باقی‌مانده

نصب VPS، دادهٔ واقعی provider و SSO عملیاتی در این تحویل اجرا نشده‌اند؛ فعال‌سازی‌های آزمون فقط در دیتابیس موقت بوده‌اند. ادغام، Tag یا Release جدید انجام نشده است. هنگام استقرار از کل StateDirectory شامل registry، نسخه‌ها، bindings، claims، cache و artifacts پشتیبان سازگار بگیرید؛ حذف جدول‌ها یا نگهداری SQLite بدون فایل‌های Snapshot بازگشت معتبر نیست. سرویس همچنان تک‌process است.

مسیرهای قدیمی Dataset بدون نسخه برای سازگاری موجودند؛ هیچ پژوهش قبلی خودکار به نسخهٔ فعال متصل نمی‌شود. حفاظت از تمام فایل‌های مرجع نسخه لازم است؛ پاک‌سازی آینده نباید فایل‌های source_job یا Jobهای متصل را حذف کند. حجم بالا، pagination کاتالوگ و حذف/retention نسخه‌ها در این مرحله پیاده نشده‌اند.

گام بعد، فقط با پاسخ کاربر: مرحلهٔ ۲ درخواست جدید، خانواده‌ها/پارامترها/قابلیت اجرای واقعی استراتژی‌ها. تعریف پیش‌فرض فیلتر روند باید پیش از پیاده‌سازی مرحلهٔ ۳ جداگانه برای تأیید ارائه شود. تأیید اجرای آزمایش در داشبورد، مجوز ادامهٔ توسعه نیست.
