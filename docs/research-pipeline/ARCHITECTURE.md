# HPR Research Pipeline · 1

شاخه مستقل در مخزن HPR، بدون تغییر Collector، Live Trading، سرویس فعلی یا سازوکار SSO. مسیر جدید روی سرویس تاریخی: `/hpr-historical-data/research-pipeline/`، رجیستری یکپارچه برای همه بازارها و منابع. فاز ۱۲ اتصال مستقل به صفحه پروژه‌ها را انجام می‌دهد. هر داشبورد مسیر مستقل `research-pipeline/stages/<stage>` دارد. فاز ۱ پوسته و رجیستری را ارائه می‌دهد؛ فاز ۲ Historical Data را عملیاتی کرده است. قرارداد Dataset و محدودیت‌ها در [تحویل فاز ۲](STAGE-02-HANDOFF.md)؛ فاز ۳ [Strategy Configuration](STAGE-03-HANDOFF.md) را فعال کرده است؛ فاز ۳ فقط مشخصات فنی grid، نه Backtest. فاز ۴ [Backtest Quality & Execution](STAGE-04-HANDOFF.md) کیفیت، محیط اجرا و دو Snapshot مستقل Training/OOS را ثبت می‌کند. فاز ۵ [Optimization](STAGE-05-HANDOFF.md) همه ترکیب‌ها را فقط روی Training اجرا و checkpoint می‌کند و بسته manifest نتایج را می‌سازد. فاز ۶ [Advanced Scenario Selection](STAGE-06-HANDOFF.md) رتبه‌بندی ۲۰ روش و candidate_set مستقل فقط Training را ثبت می‌کند. مراحل ۷ به بعد هنوز وصل نیستند.

## قرارداد پایدار

`research-pipeline.sqlite3` در ریشه data-dir تاریخی؛ حساب از header مورد اعتماد درگاه (همان HPR_REQUIRE_ACCOUNT قبلی) به SHA256 تبدیل می‌شود. بدون تنظیم احراز هویت، حالت توسعه محلی owner=local است. سرویس را پشت reverse proxy موجود نگه دارید؛ دسترسی مستقیم عمومی یا اعتماد به header دلخواه ممنوع. SQLite با کلید خارجی و BEGIN IMMEDIATE عملیات را اتمیک می‌کند. فقط یک process مسئول worker؛ هنگام ساخت app، اجرای running پس از restart به paused تبدیل می‌شود. اجرای چند process هم‌زمان در فاز ۱ پشتیبانی نشده.

- Job: id, name, created_at, owner (محرمانه).
- Run: id, job_id, stage, fingerprint, parameters، ورودی مستقیم (ID و SHA256)، schema_version، engine_version، status، attempt، progress، error، زمان.
- Package: id, job_id, run_id, stage, type, schema_version, engine_version, decision, payload, sha256, created_at. خروجی غیرقابل تغییر؛ digest بر نوع، نسخه‌ها، تصمیم، payload و fingerprint. هر payload در آینده شامل شناسه snapshot، بازه UTC، hash فایل، تعداد رکورد و مشخصات لازم همان مرحله است؛ نه چند صد هزار کندل داخل JSON. اعتبار فایل‌های ارجاع‌شده مسئول producer/consumer است.
- Handoff: مقصد یکتا برای Job و package_id. ورودی مستقیم از بسته ارسال‌شده، ancestry از inputs و run_id قابل پیگیری است.
- Fingerprint: SHA256 JSON canonical مرتب بر اساس کلید، بدون NaN/Infinity، با ترتیب معنادار آرایه‌ها؛ شامل مرحله، پارامتر دقیق، نسخه schema/engine و ID/hash ورودی. مقادیر عددی 1 و 1.0 فعلاً نمایش JSON متفاوت دارند؛ producer باید پارامترها را با schema خودش نرمال کند. این کلید مختص Job است؛ کش سراسری داده در مرحله ۲.
- درخواست یکسان: duplicate=true و همان run و وضعیت؛ running پیشرفت فعلی، completed نتیجه ثبت‌شده، paused/failed/stopped فقط با resume. worker با attempt قدیمی نمی‌تواند checkpoint یا finish کند.
- پارامتر متفاوت: run جدید قبل از ارسال؛ پس از ارسال، lineage قفل می‌شود و تغییر نیازمند Job جدید است. ارسال مجدد همان بسته idempotent است. مرورگر فقط درخواست کار مجاز را ارسال می‌کند؛ API صدور مستقیم خروجی ندارد.
- Final Validation: یک fingerprint در هر Job، resume همان اجرا مجاز؛ نه تکرار آزمون با پارامتر تازه. این فقط قفل رجیستری است؛ فاز ۹ باید جداسازی داده مستقل و کنترل leakage بین Jobها را تکمیل کند.
- status فنی: running, paused, failed, stopped, completed. decision علمی: not_evaluated, passed, failed, insufficient_data, no_qualified_strategy. Historical Data، Backtest Quality، Scenario Selection، OOS، Robustness و Final Validation فقط با passed به مرحله عادی می‌روند. تصمیم منفی به Final Report می‌رود (بدون ساخت نامزد جعلی)، Final Report پایان مسیر است. موفقیت فنی لزوماً به معنای استراتژی معتبر نیست.
- API: GET stages, GET/POST jobs, GET jobs/{id}, GET jobs/{id}/packages/{id}, POST jobs/{id}/handoff. پیشوند research-pipeline/api. کنترل حساب در همه endpointهای جدید. عملیات reserve/checkpoint/interrupt/resume/finish فقط Python worker.
- UI: نشان Job، وضعیت مرحله، بسته ورودی آماده استفاده و خروجی آماده ارسال با ID، نوع، SHA و نسخه؛ کلیک ارسال، مقصد واقعی را باز می‌کند. پنل خالی واقعاً خالی است؛ نتیجه ساختگی ندارد.

## کاربری و محدودیت
داشبورد قدیمی از طریق لینک موجود در کنار Optimization باقی است. برای نصب این مرحله به تنهایی سرویس جدید، پورت تازه یا تغییر nginx نیاز نیست؛ سرویس تاریخی فعلی بعد از نصب شاخه و restart مسیر جدید را می‌بیند. استقرار روی VPS در این تحویل انجام نشده. ثبت داده زنده، بروکر و معامله واقعی خارج از دامنه.
