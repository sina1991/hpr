# تحویل مرحله ۵ — Optimization

شاخه `feat/hpr-research-pipeline`؛ فقط Training، موتور Range Breakout SL Based نسخه ۲؛ اجرای OOS، انتخاب نامزد، Robustness و معامله واقعی خارج از این مرحله‌اند.

## مسیر و رفتار
- مسیر مستقل `/hpr-historical-data/research-pipeline/stages/optimization?job=ID` ؛ بدون پورت/سرویس جدید. بسته execution_spec تأییدشده باید از مرحله ۴ ارسال شده باشد.
- تمام ترکیب‌های deterministic حاصل از `training_config.scenarios()` اجرا می‌شوند، از جمله حجم ثابت و حالت‌های درصد اولیه/لحظه ورود موجود در بسته؛ تنظیمات از مرحله قبل قفل شده‌اند. مثال ۱۵۸۴ × دو روش ریسک = ۳۱۶۸؛ سقف ۲۰۰۰۰. هر پورتفوی مستقل با سرمایه اولیه و بدون انتقال معاملات.
- Worker فقط Snapshot آموزش hash-verified را می‌خواند، مالک/نوع/نسخه و hash بسته و lineage تا Dataset را از metadata کنترل می‌کند. هیچ خواندن فایل Research، OOS، Holdout یا قیمت زنده و هیچ فراخوانی ExecutionConfiguration.verify_package در فاز ۵. فایل OOS حتی اگر خراب شود مانع آموزش نیست؛ در فاز ۷ باید دوباره اعتبارسنجی شود.
- از موتور مشترک `candidates/qualify/evaluate` استفاده شده؛ سیگنال‌ها برای N و فیلترهای یکسان به‌اشتراک گذاشته می‌شوند، معامله یکسان بین سناریوها منتقل نمی‌شود. شروط SL first، Next exact Open، spread/slippage/commission، lot rounding، close drawdown و forced close مطابق مرحله ۴.
- semaphore مشترک با optimizer قدیمی؛ یک worker در پروسس. اگر مشغول باشد درخواست جدید paused ثبت می‌شود. Pause/Stop checkpoint کامل را حفظ می‌کند، ترکیب در حال محاسبه اگر checkpoint نشده باشد دور انداخته می‌شود؛ Resume همان ID و attempt جدید، پس از آزادشدن worker. قطع سرویس به paused با Resume دستی منجر می‌شود؛ ثبت اتمیک هر ردیف + progress در SQLite. ETA تقریبی است. تکرار fingerprint همان Run را برمی‌گرداند، بدون تغییر داده.
- جدول کامل صفحه‌بندی ۵۰تایی، مرتب‌سازی نمایشی (نه selection)، مقایسه ۵ Equity Curve روزانه، گزارش محیط و کیفیت، JSON کامل شامل curve و CSV کامل همه پارامترها و شاخص‌ها؛ چاپ/PDF مرورگر خلاصه و صفحه جاری و انتخاب‌ها (ستون‌های اصلی)، نه همه صفحات. نتایج ناقص در حین اجرا قابل دیدن‌اند ولی export و ارسال فقط پس از تکمیل. داده قیمت واقعی VPS در تست اجرا نشده است.

## قرارداد داده برای فاز ۶
- `optimization_result`، engine_version=`training-optimization-1`، `optimization_result_version=1`، `metrics_version=1`، optimizer_version=2، decision=not_evaluated (موفقیت فنی نه اعتبار علمی).
- payload: execution_package_id/sha256، dataset metadata، strategy، training descriptor، training_config، quality و warnings، results={run_id,count,manifest_sha256,curve_resolution}، summary={profitable,losing,flat,no_trades} (no_trades زیرمجموعه flat)، evaluation=training_only، oos_status=not_run.
- جدول SQLite `optimization_results`: (run_id,scenario,payload,sha256) با کلید (run_id,scenario)، scenario شناسه ۱-based مطابق ترتیب config.scenarios(). payload={parameters,metrics,equity_curve}. SHA256 JSON canonical هر ردیف، manifest از الحاق bytes خام ۳۲بایتی SHA ردیف‌ها به ترتیب ID. کنترل کامل count/sequence/parameter/hash قبل از finish و ارسال/خروجی. `TrainingOptimization.verify_package(owner,job,package)` و `rows(owner,job,run)` (generator دسته‌ای) برای مصرف‌کننده server-side؛ rows به تنهایی manifest را کنترل نمی‌کند، ابتدا verify_package. هر API مالک را بررسی می‌کند.
- شاخص‌های اصلی موتور: net_profit، final_equity، trades، wins/losses، win_rate، profit_factor (null بدون زیان)، max_drawdown دلار و درصد (Close M1)، signals/orders، sizing_rejections، ambiguous_exits، end_of_data_exits، average_duration_seconds، equity_stability (R² مثبت مسیر realized equity نسبت به شماره معامله، ۰..۱۰۰).
- اضافه: gross_profit/gross_loss جمع P&L خالص مثبت/قدر مطلق منفی معاملات؛ expectancy = net/trades؛ recovery_factor = net / max_drawdown؛ losing_streak تعداد زیان متوالی (صفر یا سود streak را می‌شکند). weekly/monthly_consistency درصد هفته ISO/ماه UTC مشاهده‌شده با سود خالص تحقق‌یافته مثبت، شامل دوره بدون معامله. خروج M1/forced close به روز کندل نسبت داده می‌شود، خروج Open به timestamp واقعی.
- equity_curve شامل سرمایه اولیه و آخرین mark هر روز مشاهده‌شده UTC، شامل روز بدون معامله با carry-forward؛ نه ledger کامل و نه M1 intrabar curve. Sharpe = mean daily return / sample SD × sqrt(252)، Sortino = mean / RMS(min(return,0)) × sqrt(252)، Ulcer index = RMS درصد drawdown روی نمونه روزانه، Calmar = CAGR سالانه بر مبنای مدت تقویمی واقعی مشاهده‌شده تقسیم بر M1 max_drawdown_pct/100. Risk-free=0، سالانه‌سازی قراردادی ۲۵۲ مشاهده؛ فاصله تعطیلات و روز ناقص، کوتاهی بازه و تعداد نمونه ممکن است شاخص را ناپایدار کنند. صفر مخرج/داده ناکافی/بازده نسبی نامعتبر (equity غیرمثبت) => null؛ نه Infinity یا مقدار ساختگی. Cost/parameter robustness و consensus/Pareto رتبه‌بندی در فازهای بعد، نه خروجی این مرحله.

## API (همه زیر research-pipeline/api/jobs/{job}/optimization)
- POST /start با {} → duplicate/run؛ POST /{run}/action با action=pause|resume|stop.
- GET /{run}/results?offset=0&limit=50&sort=id|net_profit|max_drawdown_pct|trades|win_rate|profit_factor؛ null آخر، tie ID. limit سقف ۲۰۰.
- GET /{run}/details/{scenario} → پارامتر، تمام شاخص‌ها، curve روزانه.
- GET /{run}/report → run و package یا null؛ GET /{run}/export?format=json|csv → تمام ترکیب‌ها پس از verification، stream دسته‌ای؛ handoff عادی registry به scenario_selection.
- SQLite بدون تغییر schema عمومی موجود، جدول جدید idempotent ساخته می‌شود. فایل SQLite و snapshot در data dir و نه Git. نسخه نصب production و تهیه نسخه پشتیبان در فاز ۱۲.

## فاز ۶ — فقط بعد از تأیید کاربر
1. از همین شاخه ادامه بده، ورودی optimization_result ارسال‌شده را با hash/manifest و ancestry کنترل کن؛ فقط شاخص‌های آموزش و در صورت نیاز Training snapshot؛ خواندن OOS/Holdout ممنوع.
2. همه روش‌های انتخاب (Net Profit, Min DD, PF, Win Rate, Recovery, Expectancy, Sharpe, Sortino, Calmar, Equity Stability, Ulcer, Trade Count, Losing Streak, Monthly/Weekly Consistency, Balanced, Pareto, Parameter Robustness, Cost Robustness, Consensus) با تعاریف شفاف، null handling و tie-break پایدار. روش نیازمند هزینه یا بازتست فقط روی آموزش، نه OOS. وزن و معیار حداقل trades/PF/DD، حجم، فیلتر و دامنه قابل تنظیم، شرح نحوه انتخاب و عدم صلاحیت.
3. candidate_set با تمام مراجع و ID سناریوها/روش‌های انتخاب. OOS مستقل مرحله ۷؛ هیچ دسترسی به آن در مرحله ۶. در صورت عدم وجود نامزد، تصمیم no_qualified_strategy و مسیر Final Report، بدون جعل.
4. dashboard مستقل: ورودی/خروجی، fingerprint duplicate، وضعیت، export، ارسال به OOS؛ AGENTS و مستندات، تست‌ها، انتشار و سؤال ادامه/واگذاری.

## اعتبارسنجی تحویل
- کل pytest: 377 passed, 1 skipped؛ هشدار deprecation موجود Starlette TestClient.
- tests/test_pipeline_optimization.py: ۳ آزمون یکپارچه؛ سناریوهای دارای معامله و مقایسه مستقیم metrics موتور، daily curve و export، مالکیت، خرابی عمدی Research/OOS/Holdout و training، manifest، pause/stop/resume بدون تکرار checkpoint، slot مشغول، بازیابی.
- Chromium/Playwright: مسیر کامل مراحل ۲ تا ۵، اجرای ۳۱۶۸ ترکیب با داده آزمایشی بدون سیگنال، equity comparison و duplicate، انتقال package به مرحله ۶، موبایل/دسکتاپ بدون overflow و خطای JS.
- node tests/test_chart_controls.cjs و node --check فایل‌های JS و git diff --check موفق. بدون استقرار VPS یا داده واقعی ۳ماهه.
