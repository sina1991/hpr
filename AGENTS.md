# راهنمای توسعهٔ HPR

- شاخهٔ `hprtest` مرجع توسعهٔ داشبورد و استراتژی‌هاست. انشعاب کاری را از آخرین `origin/hprtest` بساز و قبل از تحویل، شاخه و SHA را گزارش کن.
- تغییرات را ابتدا در HPR Test با دادهٔ آزمایشی بررسی کن. انتقال به HPR Gold و EUR/USD، ادغام نهایی و ساخت Tag یا Release طبق درخواست کاربر و وضعیت PR انجام می‌شود.
- ابتدا [راهنمای توسعهٔ استراتژی](docs/strategy-development-fa.md) و [نصب و عیب‌یابی محیط آزمایشی](docs/hprtest-fa.md) را بخوان.
- از موتور مشترک `hpr/backtest/replay.py` استفاده کن. تأیید سیگنال، ایجاد سفارش، قیمت اجرا و دلیل خروج را در خروجی‌های استراتژی قابل ردگیری نگه دار.
- مرز زمانی UTC و ترتیب دسترسی به داده را مشخص کن. پیش از بسته‌شدن کندل تأیید از نتیجهٔ آن استفاده نکن و اجرای سفارش را روی زمان و قیمت قابل مشاهده ثبت کن.
- تنظیمات ذخیره‌شده را با حساب تأییدشدهٔ درگاه بخوان و بنویس. فایل JSON یک استراتژی باید پس از پیش‌نمایش، با ذخیرهٔ صریح کاربر اعمال شود. تغییر مدل تنظیمات باید فایل‌های معتبر نسخهٔ قبلی را پوشش دهد.
- دادهٔ Collector را فقط بخوان. تست و Replay را با SQLite آزمایشی اجرا کن. مسیر اجرای واقعی سفارش به بروکر خارج از دامنهٔ این پروژه است.
- پیش از تحویل، تست‌های پروژه و آزمون چارت را اجرا کن. اگر تغییری در صفحه یا API داده‌ای، مسیر مربوط را در مرورگر نیز بررسی کن و نتیجه، SHA و موارد بررسی‌نشده را گزارش بده.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node tests/test_chart_controls.cjs
git diff --check
```

## HPR Research Pipeline — توسعه مرحله‌ای

- شاخهٔ مستقل `feat/hpr-research-pipeline` بر مبنای نسخهٔ دارای گردش تاریخی `feat/hpr-workflow-stages` ساخته شده؛ برای این مسیر از همین شاخه ادامه بده، نه از hprtest (تا قابلیت‌های تاریخی از دست نروند).
- قبل از تغییر، [معماری](docs/research-pipeline/ARCHITECTURE.md)، [نقشه مراحل](docs/research-pipeline/ROADMAP.md) و [تحویل مرحله ۱](docs/research-pipeline/STAGE-01-HANDOFF.md) و [تحویل مرحله ۲](docs/research-pipeline/STAGE-02-HANDOFF.md) و [تحویل مرحله ۳](docs/research-pipeline/STAGE-03-HANDOFF.md) و [تحویل مرحله ۴](docs/research-pipeline/STAGE-04-HANDOFF.md) و [تحویل مرحله ۵](docs/research-pipeline/STAGE-05-HANDOFF.md) و [تحویل مرحله ۶](docs/research-pipeline/STAGE-06-HANDOFF.md) و [تحویل مرحله ۷](docs/research-pipeline/STAGE-07-HANDOFF.md) و [تحویل مرحله ۸](docs/research-pipeline/STAGE-08-HANDOFF.md) و [تحویل مرحله ۹](docs/research-pipeline/STAGE-09-HANDOFF.md) و [تحویل مرحله ۱۰](docs/research-pipeline/STAGE-10-HANDOFF.md) را بخوان.
- هر مرحله یک تحویل مستقل است. در پایان، تست و مستندات و همین فایل را به‌روز کن، SHA را گزارش بده و برای ادامه یا واگذاری به ایجنت جدید از کاربر سؤال کن. بدون تأیید وارد مرحله بعد نشو.
- بسته‌ها و اجراها را با `PipelineStore` ثبت کن؛ از جعل خروجی، دسترسی مستقیم کاربر به عملیات داخلی worker، تغییر بسته پس از صدور و اجرای دوباره درخواست یکسان پرهیز کن. پیش از ارسال نتیجه، کیفیت علمی و وضعیت فنی را جدا ثبت کن.
- وضعیت توسعه: مرحله ۱۲ (Integration / Projects) پیاده‌سازی شده است. راهنمای نصب، پذیرش و بازگشت در [تحویل مرحله ۱۲](docs/research-pipeline/STAGE-12-HANDOFF.md) آمده است. سیستم فعلی تاریخی و مسیرهای موجود باید بدون تغییر عملکرد باقی بمانند.

- Dataset و Snapshot مرحله ۲ را تغییر نده؛ مصرف مراحل ۳ تا ۸ فقط داده Research و نه Holdout. کنترل علمی کامل و دسترسی مستقل Holdout در فازهای بعد. فایل CSV و Snapshot را در Git ثبت نکن.

- بسته strategy_spec مرحله ۳ صرفاً مشخصات فنی است (not_evaluated)؛ نه Backtest. ۱۵۸۴ ترکیب پایه Range Breakout از schema و تابع scenarios؛ در فاز ۴ مشخصات اجرا و کنترل داده را جدا ثبت کن.

- فاز ۵ فقط execution_spec passed و training_config/training Snapshot را مصرف کند؛ OOS/Holdout را باز نکند و از ExecutionConfiguration.verify_package (کنترل کامل Research مختص مرحله ۴) استفاده نکند. هیچ Optimize در مرحله ۴ انجام نشده است.

- فاز ۶ صرفاً optimization_result کامل و manifest کنترل‌شده و شاخص‌های آموزش/Training را مصرف کند؛ OOS تا فاز ۷ و Holdout تا فاز ۹ دست‌نخورده. رتبه‌بندی و انتخاب مستقل از Optimization است؛ قرارداد و تعاریف شاخص‌ها در STAGE-05-HANDOFF.md.

- فاز ۷ فقط candidate_set passed ارسال‌شده را با ScenarioSelection.verify_package و lineage بررسی کند؛ OOS مجدداً روی Snapshot مستقل همان مشخصات مرحله ۴ و شناسه‌های نامزد اجرا شود؛ Holdout هرگز باز نشود. دامنه exploratory و qualified flag حفظ شود. قرارداد در STAGE-06-HANDOFF.md.

- فاز ۸ فقط oos_result passed، verify_package و advance_ids؛ آزمون هزینه/حساسیت/Walk Forward/Monte Carlo روی داده Research مجاز و بدون Holdout؛ قرارداد STAGE-07-HANDOFF.md. معیارهای OOS پس از اولین درخواست همان Job قفل‌اند؛ انتخاب OOS اعتبار نهایی نیست.

- فاز ۹ فقط robustness_result passed و Robustness.verify_package؛ تنها nominated_id و nominated_parameters قفل‌شده. Holdout مستقل، معیارهای قبل از اجرا، بدون بازتنظیم یا جایگزینی نامزد پس از مشاهده Holdout. قرارداد STAGE-08-HANDOFF.md.

- فاز ۱۰ فقط validation_result passed و FinalValidation.verify_package؛ nominated_id و nominated_parameters و محیط اجرا قفل. بازه پیش‌رونده پس از تمام داده‌های تاریخی، فقط Paper بدون اتصال بروکر/سفارش واقعی؛ قرارداد STAGE-09-HANDOFF.md. holdout_claims را حفظ کن و هیچ ادعای استقلال جهانی نکن.

- فاز ۱۱ بسته ارسال‌شده هر مسیر موفق یا ردشده را با verifier مربوط، lineage/owner/hash کنترل کند؛ paper_result با ForwardPaper.verify_package و شواهد prospective/replay، stop و quality. گزارش واقعی و صریح از مراحل انجام‌نشده؛ قرارداد STAGE-10-HANDOFF.md.

- پیش از مرحله ۱۲ [تحویل مرحله ۱۱](docs/research-pipeline/STAGE-11-HANDOFF.md) را بخوان. بسته research_report ثابت، مسیرهای prefixed و SQLite و artifacts پژوهش را در نصب و مهاجرت حفظ کن.

- پیش از تغییر Historical Data یا مالکیت Job، [قرارداد ماه‌های کامل و پژوهش مشترک](docs/research-pipeline/SHARED-HISTORICAL-DATA.md) را بخوان. حالت مشترک به SSO نیاز دارد و همهٔ حساب‌های HPR می‌توانند همان Job و CSV و گزارش را ادامه دهند. مرز کیفیت قفل‌شده و سوابق اقدام‌کننده را در تغییرات بعدی حفظ کن.

- در فرم‌های Research Pipeline، ورودی‌های اصلی و شرط‌های اجرای مرحله را باز نگه دار. تنظیمات تخصصی را با بخش‌های بازشدنی کهربایی، اقدام اصلی و ارسال بسته را با دکمه سبز و نتیجه را با رنگ و برچسب متنی نمایش بده. پیش‌فرض‌ها باید با بخش بسته هم اعمال شوند. مسیرهای موفق و ردشده را در `tests/browser_research_pipeline.py` بررسی کن.

- توسعهٔ اجرای دسته‌ای را از نسخهٔ انتشار Research Pipeline آغاز کن. نقطهٔ تحویل، معیارها و گام بعد در [راهنمای انتشار و اجرای دسته‌ای](docs/research-pipeline/RELEASE-V3.1.0.md) آمده‌اند.

## اجرای دسته‌ای جدید — تحویل دادهٔ نسخه‌دار

- مبنای این مسیر به درخواست کاربر `v3.1.0` / `50b060404b756ffa9150dd7f0c0280cab7870be1` و شاخهٔ مستقل `feat/versioned-historical-data` است؛ دستورهای قدیمی شروع از hprtest یا feat/hpr-research-pipeline برای این مسیر مبنا نیستند.
- فقط مرحلهٔ ۱ درخواست جدید انجام شده است؛ [تحویل مرحلهٔ دادهٔ نسخه‌دار](docs/research-pipeline/BATCH-STAGE-01-HANDOFF.md) را پیش از ادامه بخوان. مرحلهٔ بعد خانواده‌ها/پارامترها/قابلیت اجراست و به پاسخ کاربر نیاز دارد. قبل از پیاده‌سازی فیلتر روند نیز تعریف پیش‌فرض باید تأیید شود.
- پیشنهاد و فعال‌سازی Dataset جدا هستند؛ فعال‌سازی خودکار ممنوع. اتصال `DatasetVersions.bind` و reserve اتمیک‌اند. هر Job/دسته فقط یک نسخهٔ صریحاً تأییدشده با ID/hash ثابت دارد؛ worker و Resume هرگز از active pointer داده انتخاب نکنند. هماهنگ‌کنندهٔ آینده همهٔ استراتژی‌های دسته را از همین binding تغذیه کند.
- قرارداد JSONL و Datasetهای قبلی را حفظ کن؛ `data_version` متادیتای افزوده است و باید در referenceهای مراحل و گزارش بماند. source/ranges در parameters اجراهای نسخه‌دار برای guardهای Holdout/Paper لازم‌اند. نسخهٔ جدید، claim قبلی Holdout یا قفل معیارها را پاک نمی‌کند.
- تست نسخه‌بندی `tests/test_dataset_versions.py` و مرورگر `tests/browser_dataset_versions.py` به بررسی‌های قبلی اضافه‌اند. تحویل این مرحله: 436 passed, 1 skipped؛ هر دو مسیر مرورگر و آزمون چارت موفق. نصب عملیاتی انجام نشده است.
- پایان هر مرحله شاخه/SHA، آزمون‌ها، تصمیم‌ها و باقی‌مانده را گزارش کن و بپرس «مرحله بعد را خودم انجام بدهم یا پرامپت واگذاری آماده کنم؟»؛ بدون پاسخ وارد مرحلهٔ بعد نشو.

## اجرای دسته‌ای — مرحلهٔ ۲

- [تحویل کاتالوگ و Grid](docs/research-pipeline/BATCH-STAGE-02-HANDOFF.md) جایگزین وضعیت «فقط مرحلهٔ ۱» است. شاخه feat/versioned-historical-data از تحویل 753f91c ادامه دارد.
- catalog.py رجیستری قابلیت‌هاست. ۱۵۴ شناسه Replay و Backtest با ۷۲ منطق پایه، فقط range_breakout در Optimization و گردش پژوهش. برای تغییر پشتیبانی، اتصال واقعی موتور و tests/test_strategy_catalog.py را بررسی کن. مرز کیفیت، Snapshot و دسترسی مستقل Holdout حفظ شوند.
- ۴۳۹ آزمون موفق و یک skipped، آزمون چارت و هر دو مسیر Chromium موفق. مرحلهٔ ۳ تنها پس از پاسخ کاربر و تأیید تعریف روند آغاز شود. قوانین داخلی مانند SMA20 پروفایل trend را در مقایسه حفظ کن.

## تحویل مرحلهٔ ۳
- [تحویل فنی](docs/research-pipeline/BATCH-STAGE-03-HANDOFF.md) و [گزارش مدیریتی](docs/research-pipeline/BATCH-STAGE-03-REPORT.md) در شاخه feat/versioned-historical-data از f43b4a8. مرحلهٔ ۳ با تأیید کاربر انجام شد. شروع مرحلهٔ ۴ منتظر پاسخ کاربر است.
- hpr/backtest/trend.py مرجع قواعد A تا E است. فیلتر پیش‌فرض خاموش است. فقط کندل بسته، بدون تغییر خروج و بدون حذف قواعد بومی. parameters.trend و Snapshot نامزد را در مسیرهای بعدی ثابت نگه دار.
- pytest با ۴۵۲ موفق و یک skipped، سپس ۱۴ آزمون اختصاصی شامل آزمون افزودهٔ Paper و دو مسیر Chromium موفق. محدودیت اتصال Optimization مرحلهٔ ۲ پابرجاست.

## Batch Research ۴ و ۵

[پیش‌نمایش و تأیید](docs/research-pipeline/BATCH-STAGE-04-HANDOFF.md) و [اجرا و بازیابی](docs/research-pipeline/BATCH-STAGE-05-HANDOFF.md) برای Grid روی Training با ۱۵۴ شناسه در Strategy Configuration. گردش کامل تکی فقط Range Breakout است. مقایسه گروه‌ها در مرحله ۶ باقی است.

## Batch Research ۶ و ۷

[گزارش جفتی OOS](docs/research-pipeline/BATCH-STAGE-06-HANDOFF.md) و [پذیرش و وظایف](docs/research-pipeline/BATCH-STAGE-07-HANDOFF.md). انتخاب جفت‌ها قبل از خواندن OOS ثبت می‌شود.

## ایجنت پژوهش دسته‌ای
مسیر اجرای خودکار، ارزیابی پایداری، Paper روزانه و بازیابی در [راهنما](docs/research-pipeline/STRATEGY-TEST-AGENT.md) ثبت شده است. آزمون‌های tests/test_batches.py و tests/browser_dataset_versions.py را با دادهٔ آزمایشی اجرا کنید.
