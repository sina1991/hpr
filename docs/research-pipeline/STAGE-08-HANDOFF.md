# تحویل مرحله ۸ — Robustness

شاخه `feat/hpr-research-pipeline`؛ صفحه مستقل `/hpr-historical-data/research-pipeline/stages/robustness?job=ID`. تنها نامزدهای دارای advance=true از oos_result v1 passed. **Holdout هنوز اجرا یا خوانده نشده است.** هیچ تغییر در موتور Range Breakout یا تنظیمات frozen نامزد اصلی.

## چهار آزمون و معیارها

تمام آزمون‌ها اجباری‌اند. هر نامزد با همان sizing mode، risk_percent، سرمایه، قرارداد، pip/tick، منطق SL و RR اصلی روی OOS replay می‌شود؛ تطبیق دقیق compact metrics و daily equity با Stage 7 ضروری است. فقط فایل‌های Training/OOS مستقل مرحله ۴ و ancestry/manifest معتبر خوانده می‌شوند، نه Research کامل یا Holdout.

| آزمون | تعریف | پیش‌فرض قابل تنظیم |
|---|---|---|
| Parameter Sensitivity | برای هر محور range_bars, max_range_pips, breakout_pips, body_ratio, rr حداکثر دو مقدار مجاور مرتب در grid اصلی؛ هر بار یک محور، سایر پارامترها و روش حجم ثابت. اجرا روی OOS با هزینه پایه. | حداقل ۱ همسایه، ۶۰٪ موفق، هر همسایه حداقل ۵۰٪ حفظ سود پایه، سود مثبت و حداقل یک معامله، DD حداکثر ۲۵٪ |
| Cost Stress | هزینه‌های افزایشی روی همان OOS و همان نامزد، اجرا با خود موتور (شامل تغییر احتمالی sizing). Spread/Slippage افزوده بر حسب tick، Commission افزوده دلار/side. | یک پروفایل 2,1,1؛ حداکثر ۴ پروفایل یکتا و غیرصفر. تمام پروفایل‌ها سود مثبت، حداقل یک معامله، حفظ سود حداقل ۵۰٪ و DD حداکثر ۲۵٪ |
| Walk Forward | Rolling و/یا Anchored؛ Research مجاز = Training + OOS مجاور. پنجره‌های کامل روز تقویمی UTC، نیمه‌باز. Test غیرهمپوشان در هر حالت؛ Rolling طول Training ثابت، Anchored ابتدای Training ثابت و طول آن افزایشی. هر بخش سرمایه مستقل و هزینه پایه، بدون warmup خارجی، بدون بازتنظیم. | هر دو حالت، Training=۱۰ روز، Test=۵ روز، حداقل ۲ پنجره کامل برای هر حالت و حداقل ۵ معامله در هر بخش؛ حداقل ۶۰٪ پنجره‌های موفق در هر حالت؛ هر دو بخش باید مثبت و DD حداکثر ۲۵٪ باشند |
| Monte Carlo | bootstrap IID با جایگذاری از P&L دلاری واقعی ledger اجرای OOS، تعداد معاملات هر مسیر برابر N نمونه اصلی، سرمایه اولیه پایه. درصد مسیر سودآور، صدک‌های ۵/۵۰/۹۵ بازده، صدک ۹۵ افت و درصد مسیرهایی که equity <= 0 را لمس می‌کنند. | ۵۰۰ مسیر (۱۰ تا ۲۰۰۰)، seed=42، حداقل ۲۰ معامله، حداقل ۹۰٪ مسیر سودآور، P95 DD حداکثر ۲۵٪، صفر مسیر ورشکستگی |

Retention = 100 × سود خالص سناریوی تغییر یافته / سود خالص OOS پایه (پایه مثبت، تأیید مرحله ۷). حساسیت بدون همسایه یا کمتر از حداقل ناموفق است. DD از موتور مشترک، با mark بر اساس Close و قواعد SL-first مبهم M1. هزینه غیرقابل اجرا به سبب قیمت نامعتبر: metrics=null و رد آزمایش. هر پنجره با داده ناکافی/معامله ناکافی یا سود غیرمثبت رد می‌شود و در مخرج نرخ قبولی می‌ماند؛ باقی‌مانده کوتاه انتهای بازه که پنجره کامل نیست وارد آزمون نمی‌شود. محدوده پنجره قبل از اجرا در UI قابل مشاهده.

Monte Carlo seed هر ID = اولین ۸ بایت SHA256 متن seed:id به‌صورت unsigned big-endian؛ random.Random.choices؛ quantile تجربی در اندیس floor((Npaths-1)*p) مرتب‌شده؛ equity path تجمع P&L دلاری، drawdown درصد نسبت به peak از سرمایه اولیه. سقف ۱۰ میلیون برداشت برای هر سناریو؛ بیشتر از آن status=draw_budget_exceeded و Monte Carlo ناموفق، نه نمونه‌گیری ناقص بی‌اطلاع. N کمتر از حداقل status=insufficient_trades. این bootstrap همبستگی سریالی و حجم‌گیری پویا را شبیه‌سازی نمی‌کند؛ بازده و DD فقط بر اساس معاملات بسته‌شده، نه intrabar؛ صدک‌های تجربی پیش‌بینی قطعی آینده نیستند.

Walk Forward این نسخه **تشخیص پایداری زمانی پارامتر ثابت** است، نه Walk Forward Optimization یا آزمون مستقلِ انتخاب: همان نامزد بعد از مشاهده Training/OOS انتخاب شده، پس پنجره‌های Research مستقلِ آماری نیستند. هیچ یک، جایگزین Holdout مرحله ۹ نیست. هزینه‌های واقعی، gap بازار و محدودیت‌های اجرای مرحله ۴ همچنان برقرارند.

## تصمیم و بسته

- همه چهار آزمون باید passed باشند؛ failure_reasons شامل نام آزمون‌های ردشده. عدم قبولی هر آزمون به معنای عدم انتقال نامزد است. وضعیت فنی completed جدا از تصمیم علمی.
- نامزد نهایی خودکار با **قاعده از پیش ثابت** (lexicographic): بیشترین worst cost retention، سپس بیشترین نرخ قبولی همسایه‌ها، سپس بیشترین نرخ قبولی ضعیف‌ترین حالت Walk Forward، سپس بیشترین P05 بازده Monte Carlo، سپس کمترین DD پایه OOS، سپس کمترین ID. همه نامزدهای عبوری در advance_ids ثبت می‌شوند، اما فقط nominated_id و nominated_parameters برای اجرای مرحله ۹ قفل است. این یک تصمیم مهندسی چندمعیاره است، نه اثبات وجود بهترین استراتژی جهان.
- stage=robustness، engine_version=robustness-1؛ robustness_result_version=1، evaluation=research_only_robustness، holdout_status=not_run. payload شامل oos_package_id/sha256/manifest_sha256، execution_package_id/sha256، dataset metadata، training و oos descriptors، oos_config، thresholds، results={run_id,count,manifest_sha256}، summary={total,advance,sensitivity,cost,walk_forward,monte_carlo}، advance_ids، nominated_id، nominated_parameters، nomination_rule.
- SQLite افزایشی `robustness_results(run_id,scenario,payload,sha256)`، PK(run_id,scenario). ردیف {candidate,parameters,baseline,tests:{sensitivity:{neighbors,count,pass_pct,passed},cost:{profiles,worst_retention_pct,passed},walk_forward:{modes:{mode:{folds,count,pass_pct,passed}},passed},monte_carlo:{...}},failure_reasons,advance}. Payload hash canonical و manifest از bytes خام hash هر ردیف به ترتیب ascending ID. قبل از صدور/ارسال/صادرات checksum، ترتیب، count، lineage، خلاصه و نامزد نهایی بازبینی می‌شوند. `Robustness.verify_package(owner,job,p)` payload را برمی‌گرداند.
- decision=passed اگر حداقل یک نامزد همه آزمون‌ها را عبور کند؛ otherwise no_qualified_strategy و انتقال فقط به Final Report. با اولین reserve، معیارها روی همان Job قفل‌اند؛ تکرار دقیق duplicate، تغییر 409. Resume همان run، checkpoint اتمیک هر نامزد، Pause/Stop بین ارزیابی‌های جدا (و هر ۲۰ مسیر MC)، worker مشترک؛ ETA تقریبی. خرابی فایل/manifest یا عدم تطبیق replay => failed فنی، بدون بسته. زمان واقعی سه‌ماهه با هزاران نامزد آزمایش نشده و می‌تواند زیاد باشد.

## داشبورد و API

پنل بالای صفحه بسته ورودی و خروجی، مشخصات بازه و سرمایه/هزینه، چهار گروه تنظیمات، Reset، Pause/Resume/Stop، گزارش فنی و تصمیم علمی، شمار نامزدهای موفق هر آزمون، نامزد قفل‌شده و دلیل انتخاب، جدول ۵۰ ردیف فیلترشونده، جزئیات جدول همسایه‌ها، هزینه‌ها، پنجره‌ها، Monte Carlo و JSON کامل، چاپ/PDF صفحه؛ JSON/CSV همه ردیف‌ها و جزئیات پس از تکمیل. ارسال به Final Validation یا Final Report مطابق تصمیم.
- GET /research-pipeline/api/jobs/{job}/robustness/preview
- POST …/robustness/start با RobustnessInput
- POST …/robustness/{run}/action با pause/resume/stop
- GET …/robustness/{run}/results?view=all|passed|failed&offset=0&limit=50
- GET …/robustness/{run}/details/{scenario}
- GET …/robustness/{run}/export?format=json|csv

## مرحله ۹ — Final Validation (پس از تأیید کاربر)

فقط robustness_result passed و verify_package؛ nominated_id و nominated_parameters دقیق و قفل‌شده. Holdout مستقل Dataset اولیه را با checksum و کیفیت و بازه غیرهمپوشان اعتبارسنجی کن، بدون retuning، re-ranking یا امتحان نامزد دوم حتی در صورت رد. معیارهای علمی را پیش از نخستین اجرا قفل کن؛ در صورت شکست نامزد، Final Report و عدم پیشنهاد برای اجرای واقعی. Guard برای جلوگیری از ادعای استقلال در Jobهای تکراری استفاده‌کننده از Holdout مصرف‌شده را طراحی کن. دسترسی Holdout برای اولین بار فقط در مرحله ۹ و طبق قرارداد قبلی. گزارش کامل provenance/هزینه/نتیجه، تست، README/AGENTS و handoff بعدی؛ انتشار همان شاخه و سؤال برای ادامه یا واگذاری.

## اعتبارسنجی
تست‌های جدید: مسیر واقعی همه چهار آزمون، baseline ثابت، همسایه تک‌محوری، پنجره غیرهمپوشان، seed، مسیر ورشکستگی، رد بدون نامزد، عدم دسترسی Research/Holdout (فایل‌های عمداً خراب)، checksum، مالکیت، duplicate، قفل و Pause/Resume با checkpoint. داده مصنوعی، نه نتیجه بازار واقعی.

- کل pytest: 402 passed, 1 skipped؛ هشدار deprecation موجود Starlette TestClient.
- Chromium/Playwright مسیر مراحل ۲ تا ۸ و انتقال به Final Validation: داده مصنوعی، ۳۱۶۸ ترکیب در fixture اول، ۴ ترکیب دارای معاملات در fixture دوم، جزئیات چهار آزمون و انتخاب locked، duplicate، موبایل/دسکتاپ بدون overflow و خطای JS. آزمون chart controls و node --check و git diff --check موفق.
- نصب VPS، SSO production، زمان و مصرف منابع واقعی با داده سه‌ماهه و هزاران نامزد هنوز اعتبارسنجی نشده‌اند.
