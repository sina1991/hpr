# تحویل مرحله ۹ — Final Validation

شاخه `feat/hpr-research-pipeline`؛ صفحه مستقل `/hpr-historical-data/research-pipeline/stages/final_validation?job=ID`. تنها `robustness_result passed` مرحله ۸ با nomination ثابت. **فقط یک سناریو، یک بازه مستقل و یک درخواست قفل‌شده.** هیچ Optimize، رتبه‌بندی مجدد، نامزد جایگزین، کارگزاری یا معامله واقعی در این مرحله نیست.

## ورودی و کنترل استقلال

- `Robustness.verify_package(owner,job,p)` کل manifest و lineage را کنترل می‌کند. Dataset اصلی با ID/hash، execution_spec، training/oos_config، grid، nominated_id/parameters بررسی می‌شوند. تنها descriptor رزروشده Holdout در Dataset اصلی قابل آزمون است؛ کل Research اصلی (نه فقط Train/OOS انتخاب‌شده) و Holdout باید غیرهمپوشان باشند. بازه قدیمی قبل از Research مجاز و به‌وضوح تاریخی، نه forward. تمام بازه Holdout استفاده می‌شود، از روی نتیجه کوتاه/بلند نمی‌شود. سقف موتور ۹۳ روز. بدون رزرو یا بیشتر از سقف، preview هشدار و لینک Historical Data برای Job جدید با بازه مستقل می‌دهد؛ هیچ دانلود خودکار/تعویض داده بعد از انتخاب و هیچ نتیجه ساختگی.
- preview فقط metadata و registry را نمایش می‌دهد (هیچ کندل Holdout باز یا ارزیابی نمی‌شود). خواندن bytes برای checksum هنگام صدور Dataset اولیه به معنای تحلیلی بودن داده نیست. مراحل قبلی قیمت‌های Holdout را برای Backtest یا انتخاب نمی‌خوانند.
- `holdout_claims(run_id PK,owner,job_id,symbol,start_utc,end_exclusive_utc,snapshot_sha256,created_at)` در SQLite همان سرویس. اولین reserve معیارها و claim اتمیک در یک transaction؛ عدم پذیرش بازه با claim قبلی همین حساب که hash یکسان دارد یا همان نماد و بازه UTC همپوشان **حتی منبع متفاوت**. بازه درخواست‌شده Research در همه اجراهای Historical Data نسخه ۱ همین حساب (حتی اجرای ناقص) و hash پژوهش تمام Datasetهای ثبت‌شده نیز کنترل می‌شود. هیچ اطلاعات Job دیگر افشا نمی‌شود. تراکنش رزرو شکست‌خورده Run یا claim تولید نمی‌کند. مرزهای نیمه‌باز، بازه مجاور بدون همپوشانی مجاز. قبل از خواندن و هنگام صدور بسته مجدداً کنترل می‌شود.
- claim با توقف، شکست فنی، رد علمی یا restart آزاد نمی‌شود؛ Resume همان run/attempt جدید، بدون تغییر پارامتر، داده یا معیار؛ duplicate همان fingerprint، هیچ آزمون مجدد بعد از completion. Pause/Stop در موتور تک‌سناریویی نتیجه نیمه‌کاره منتشر نمی‌کند، تا پایان ارزیابی جاری slot آزاد نمی‌شود؛ Resume ممکن است همان سناریوی کامل را از ابتدا اجرا کند. ثبت immutable artifact قبل از atomic finish ممکن است فایل یتیم باقی بگذارد، نگهداری در فاز ۱۲.
- قفل **مختص حساب و registry همین سرویس** است، نه اثبات جهانی عدم مشاهده. منابع خارج HPR، حساب دیگر، داشبورد تاریخی قدیمی، داده قبلاً دانلودشده/مشاهده‌شده یا حذف DB قابل ردیابی کامل نیست. کاربر باید `confirm_unseen=true` را قبل از شروع تأیید کند. نسخه پشتیبان registry و claimها ضروری است. استفاده مجدد از دوره‌ای که قبلاً Holdout بوده به عنوان Research منع نشده ولی دوباره به عنوان Holdout مستقل برای همان حساب قابل استفاده نیست.

## اجرای علمی

- Snapshot رسمی M1 UTC، format، hash/bytes/count، newline JSONL، Candle OHLC مثبت و معتبر، ترتیب و بازه و first/last دقیق. خرابی فایل => failed فنی بدون بسته؛ Resume فقط همان snapshot تعمیرشده مطابق hash. مستقل از کش یا live DB.
- کیفیت با همان `partition_quality` و آستانه‌های قفل‌شده مرحله ۴ و max range grid؛ کمبود روز/کندل، پنجره پیوسته، coverage/gap، هزینه بیش از قیمت => insufficient_data و **بدون Backtest**. تقویم تقریب دوشنبه–جمعه UTC، پوشش تضمین صحت قیمت نیست.
- `OptimizationConfig` دقیق همان OOS، تنها جایگزینی start/end با Holdout، validation_start=None؛ `engine.candidates/qualify/evaluate(detail=True)` روی همین بازه و nominated_parameters. سرمایه از صفرِ دوره (سرمایه اولیه ثابت)، نه انتقال موجودی Training/OOS؛ همان SL at entry / RR / sizing_mode/risk %, lot, spread, slippage, commission. بدون warmup خارجی، بدون پوزیشن قبلی، forced close در آخرین Close، SL اول در برخورد مبهم M1. Drawdown فقط close mark-to-market، نه intrabar؛ bid/ask واقعی، margin، swap، liquidity مدل نمی‌شوند. هیچ تغییرات هزینه از Stress به baseline تحمیل نمی‌شود.
- معیارهای از پیش تعیین‌شده `FinalInput`: min_trades=20، min_pf=1.2، max_drawdown_pct=20، allow_lossless=true، min_retention_pct=50؛ confirm_unseen=false پیش‌فرض و تأیید صریح الزامی. مثبت بودن net profit همیشه لازم است. PF null فقط سود مثبت بدون زیان و مجوز؛ retention = (Holdout net profit / capital / calendar days) / (OOS net profit / capital / calendar days) ×100. OOS مثبت است، روزها شامل تعطیلات، بازده خطی و نه مرکب. همه معیارها الزامی، min retention قابل تغییر پیش از نخستین reserve.
- passed => Forward / Paper؛ failed علمی (هر شرط نقض شود) یا insufficient_data => Final Report. نتیجه فنی completed جدا از پذیرش علمی؛ حتی passed نه تضمین سود و نه مجوز اجرای واقعی.

## خروجی، گزارش و API

Engine `final-validation-1`، validation_result_version=1، evaluation=single_frozen_candidate_holdout. **نوع بسته `validation_result`** (موجود در رجیستری). Payload: optimizer_version، robustness_package_id/sha256/manifest_sha256، execution_package_id/sha256، dataset metadata، training/oos/holdout descriptors، holdout_config کامل، nominated_id/parameters/nomination_rule، thresholds، quality، independence={policy,run_id,created_at,scope,snapshot_sha256}، training_metrics/oos_metrics/holdout_metrics (null اگر کیفیت ناکافی)، comparison (OOS vs Holdout، null اگر کیفیت ناکافی)، failure_reasons، artifact={sha256,bytes,trades,orders}، holdout_status=evaluated|insufficient_data.
- artifact محتواآدرس immutable JSON در `data-dir/research-pipeline/final-validation/<job>/<sha>.json`: scenario_id, parameters, metrics, equity_curve (daily observed close + initial), trades کامل، orders کامل، comparison. JSON/CSV همه معاملات و summary؛ CSV یک سطر summary حتی صفر معامله، detail_json برای provenance؛ orders کامل در JSON. API owner-scoped؛ از قبل داده قیمت خام عمومی نشده؛ artifact checksum قبل از خواندن.
- `FinalValidation.verify_package(owner,job,p)` کنترل lineage/claim/bytes Holdout/ledger hash/counters/metrics/criteria/decision، بدون اجرای مجدد. نتیجه/معاملات فقط بعد از completed؛ صادرات کامل/ارسال پس از verification. قفل snapshot یا package خراب => عدم ارسال.
- داشبورد: بسته‌های ورودی/خروجی مشترک، نامزد و پارامترهای فقط خواندنی، بازه و کیفیت، هشدار استقلال و تأیید، معیارهای قابل تنظیم/Reset، Pause/Resume/Stop و پیشرفت ۰/۱، جدول مقایسه سه دوره، نمودار مستقل سرمایه Holdout، جدول هر معیار و کیفیت روزانه، صفحه‌بندی ۵۰ معامله و جزئیات کامل، JSON/CSV/چاپ PDF صفحه. تصمیم و مقصد روشن. هیچ نتیجه جزئی قبل از پایان منتشر نمی‌شود.
- GET /research-pipeline/api/jobs/{job}/final-validation/preview
- POST …/final-validation/start با FinalInput
- POST …/final-validation/{run}/action با pause/resume/stop
- GET …/final-validation/{run}/result
- GET …/final-validation/{run}/trades?offset=0&limit=50
- GET …/final-validation/{run}/export?format=json|csv

## مرحله ۱۰ — Forward / Paper (فقط پس از تأیید)

فقط validation_result passed و FinalValidation.verify_package؛ nominated_id/parameters و محیط اجرا ثابت، شروع forward بعد از اتمام Research و Holdout و بعد از آخرین داده تاریخی مورد استفاده؛ شواهد زمان واقعی یا replay forward را جدا و روشن نمایش بده. Paper فقط شبیه‌سازی، بدون بروکر/سفارش واقعی، بدون retuning. برنامه شروع/توقف، state و checkpoint بادوام، سیگنال و ledger، ثبت market gaps، گزارش هزینه و عدم قطعیت؛ قفل معیارها قبل از ارزیابی، توقف و نتیجه منفی Final Report. قرارداد `paper_result` نسخه‌دار؛ ثبت مستندات و AGENTS.md، تست و انتشار همین شاخه؛ هیچ مرحله بعدی خودکار اجرا نشود.

## اعتبارسنجی

تست اختصاصی: یک نامزد و یک replay فقط Holdout، metadata-only preview، قفل criteria و تأیید، مقایسه و trade ledger، رد علمی بدون جایگزینی، کیفیت ناکافی بدون موتور، تکرار بین Jobها و منبع متفاوت، مالکیت، فساد artifact/snapshot، Resume همان claim، Pause/Resume. داده مصنوعی. نصب و SSO production، زمان و مصرف منابع با داده واقعی بازار آزمایش نشده.

- کل pytest: 410 passed, 1 skipped؛ هشدار deprecation موجود Starlette TestClient.
- Chromium/Playwright مسیر فازهای ۲ تا ۹ و ارسال بسته واقعی validation_result به Forward / Paper؛ ۳۱۶۸ ترکیب در fixture اول، ۴ نامزد دارای معاملات در fixture دوم، Holdout یک روز کاری با quality override صریح مرحله ۴؛ نمودار سرمایه و جزئیات معامله، قفل معیارها، duplicate، بدون overflow موبایل/دسکتاپ و بدون خطای JS.
- node test_chart_controls.cjs، node --check فایل‌های JS و git diff --check موفق.
