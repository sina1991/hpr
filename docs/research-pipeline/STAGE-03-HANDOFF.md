# تحویل مرحله ۳ — Strategy Configuration

شاخه: feat/hpr-research-pipeline. مبنای منتشرشده مرحله ۲: 71d2e5b732f9628fa9db5c8c260d5e73a1af0c97.
مسیر داشبورد: /hpr-historical-data/research-pipeline/stages/strategy_configuration?job=<JOB_ID>

## جریان و رفتار
- ورودی فقط Dataset همان Job است که صریحاً از Historical Data به Strategy Configuration ارسال شده، نوع dataset، engine=historical-data-1، decision=passed. مالک Job و hash بسته در PipelineStore کنترل می‌شود؛ checksum/اندازه/تعداد ردیف Snapshot پژوهش بررسی می‌شود. هیچ کندل Holdout خوانده نمی‌شود. اطلاعات رزرو Holdout فقط boolean در مشخصات خروجی است.
- فرم مستقل، پیش‌فرض قابل بازیابی، شمارش آنی، پیش‌نمایش معتبر سمت سرور و نمونه پنج ترکیب اول. تغییر پارامتر بعد از Preview نیازمند پیش‌نمایش دوباره در UI است. کاربر سپس تولید بسته را به‌صراحت انجام می‌دهد؛ Preview هیچ Run یا Package ایجاد نمی‌کند.
- تنها Range Breakout در این Pipeline عملیاتی است؛ استراتژی‌های موجود داشبورد قدیمی تغییر نکرده‌اند. افزودن استراتژی بعدی نیاز به قرارداد نسخه‌دار و تست تطبیق با موتور دارد.
- فهرست مقادیر هر محور: ۱ تا ۳۰ عضو، مقادیر تکراری نامعتبر؛ sort برای ترتیب canonical، جابه‌جایی ترتیب لیست درخواست تازه محسوب نمی‌شود. تعداد = حاصل‌ضرب طول ۵ محور، حد ۲۰۰۰۰ مطابق MAX_SCENARIOS موتور فعلی. اطلاعات اجرای حساب در مرحله ۴ لحاظ خواهد شد؛ تعداد فعلی تعداد ترکیب‌های استراتژی است.
- محورهای نامعتبر (حداقل بزرگ‌تر از یکی از حداکثرها، RR<=0، درصد خارج بازه، مقدار خارج کران موتور، حالت پشتیبانی‌نشده، پارامتر ناشناخته) رد می‌شوند؛ هیچ مقدار نامعتبر با حذف پنهانی وارد grid نمی‌شود.
- درخواست یکسان همان Run قبلی، نه بسته دوم؛ پارامتر متفاوت قبل از ارسال مجاز؛ پس از ارسال lineage قفل می‌شود. Run ناتمام after restart به paused، Resume همان Run با attempt جدید. داده تغییر یافته یا خراب مانع Preview/ساخت/ارسال می‌شود. در صورت داده کم برای طول پنجره فقط هشدار مرحله ۳؛ تصمیم علمی در مرحله ۴.
- بسته خروجی از نوع strategy_spec با decision=not_evaluated: تعریف پارامترها تأیید فنی شده، هیچ Backtest/Optimization اجرا نشده است. ارسال به Backtest Quality & Execution؛ بسته و research snapshot دوباره اعتبارسنجی می‌شوند.

## پیش‌فرض تأییدشده

| دسته | فیلد | مقدار | قابل تغییر |
|---|---|---|---|
| Signal | range_bars | 5,6,10,20 | لیست صحیح ۲..۱۲۰ |
| Signal | min_range_pips | 0 | تک‌مقدار غیرمنفی |
| Signal | max_range_pips | 200,300,500 | لیست مثبت |
| Signal | breakout_pips | 0,5,10,20 | لیست غیرمنفی |
| Signal | body_ratio | .5,.6,.8 | لیست نسبت ۰..۱ (UI درصد ۵۰،۶۰،۸۰) |
| Entry | confirmation_bars | 1 | ثابت موتور |
| Entry | direction | both | ثابت موتور |
| Entry | trend_filter | false | ثابت موتور |
| SL | sl_mode | sl_based | ثابت موتور |
| SL | sl_buffer_ticks | 1 | عدد صحیح ۰..۱۰۰ |
| TP | rr | .5,1,1.5,2,2.5,3,4,.25,.75,1.25,5 | لیست مثبت |
| Management | break_even | false | ثابت موتور |
| Management | max_duration | unlimited | ثابت موتور |

۴ × ۳ × ۴ × ۳ × ۱۱ = ۱۵۸۴ ترکیب. تعیین حجم/ریسک/هزینه در این تعداد نیست. با دو sizing mode ثابت اولیه و equity و یک درصد ریسک، ۳۱۶۸ اجرای پایه در فازهای بعد (قبل از تقسیم‌های زمانی و سناریوهای هزینه).

## قرارداد موتور
- N کندل بستهٔ متوالی M1 قبل از کندل شکست؛ سایه‌ها سقف/کف را تعیین می‌کنند. کندل شکست عضو محدوده نیست. Close باید دقیقاً بیرون محدوده باشد؛ min/max ارتفاع، فاصله شکست و نسبت بدنه با همان qualify موتور موجود.
- تأیید در زمان بسته‌شدن کندل، سفارش Market تنها در Open دقیقه بلافاصله بعد. وقفه داده پنجره را reset می‌کند؛ Open دیرتر سفارش را منقضی می‌کند.
- SL خرید = Range Low − Buffer Tick × Tick Size؛ SL فروش = Range High + Buffer Tick × Tick Size. سطح از محدوده تأییدشده می‌آید و در ورود اعمال می‌شود. ریسک فاصله قیمت اجرای واقعی تا SL معتبر است؛ TP = Entry + RR × (Entry − SL) برای هر دو جهت. SL نامعتبر در قیمت ورود باعث رد سفارش می‌شود. هزینه‌ها در مرحله ۴.
- یک پوزیشن در هر ترکیب، BE خاموش و Max Duration نامحدود. قواعد ambiguity OHLC، خروج اجباری انتهای داده و هزینه در موتور موجود و مرحله ۴ تعریف/کنترل خواهند شد. نه SL پیپ ثابت، نه TP مستقل.

## API و قرارداد Strategy Specification v1
Engine strategy-config-1. Backend: hpr/research_pipeline/strategy_configuration.py. UI: page.html + strategy.js.
- GET research-pipeline/api/strategy/defaults (schema، config، rules، max_combinations)
- POST research-pipeline/api/jobs/{job}/strategy/preview (StrategyInput JSON)؛ پاسخ specification/sample/warnings
- POST …/strategy/start (همان JSON)؛ پاسخ duplicate/run. POST …/strategy/{run}/resume
- GET …/jobs/{job}، send/handoff مطابق قرارداد قبلی. API صدور یا تغییر مستقیم بسته ندارد.
- Payload: strategy_spec_version, strategy, strategy_version, dataset (package_id/package_sha256 + research_sha256/count/range + symbol/source/period/timezone/price_side/holdout_reserved), config (canonical normalized StrategyInput), rules, grid (axes counts, combination_count, limit, order, sha256 از config)، evaluation=not_run، sizing=deferred_to_execution.
- فیلد inputs در Package شامل ID و hash بسته Dataset؛ lineage این داده را به مرحله‌های بعد منتقل می‌کند. مسیر خام فایل داده در package نیست. مصرف‌کننده باید ancestry و Snapshot پژوهش را کنترل کند.
- تابع scenarios(config) ترتیب قطعی AXES و product را تولید می‌کند. در فاز ۴ از config بدون کلید strategy برای ساخت OptimizationConfig موجود استفاده کن؛ فاز ۵ می‌تواند scenario order را با همان تابع بازسازی کند. هیچ سناریوی اجرایی یا قیمت Holdout در UI/API این مرحله تولید نمی‌شود.

## اعتبارسنجی
- pytest: 347 passed, 1 skipped؛ 1 هشدار deprecation موجود Starlette TestClient.
- آزمون اختصاصی tests/test_pipeline_strategy.py: ۲۷ تست شامل تعداد و یک‌به‌یکی تطبیق ۱۵۸۴ ترکیب با OptimizationConfig موجود، مالکیت، فیلد و کران نامعتبر، تکرار، preview بدون اثر، ارسال و قفل، resume، فقط Research و رد خرابی Snapshot.
- Chromium/Playwright tests/browser_research_pipeline.py روی سرویس موقت: Cache → Dataset → Strategy Configuration، ۱۵۸۴، تغییر RR به یک مقدار و ۱۴۴، reset، Preview، save، duplicate، reload، ارسال و همان Package ID در Backtest Quality & Execution؛ موبایل/دسکتاپ بدون overflow و خطای JS.
- node tests/test_chart_controls.cjs، node --check فایل‌های JS و git diff --check موفق.
- اجرای Optimize، نصب VPS، SSO production، استراتژی‌های دیگر و اعتبارسنجی علمی ممنوع/خارج از دامنه این تحویل.

## مرحله ۴ (فقط پس از تأیید کاربر) — Backtest Quality & Execution
1. از همین شاخه، قرارداد Strategy Specification و Dataset ancestry استفاده کن. هر دو hash/ID را بررسی کن و فقط Snapshot پژوهش را parse کن؛ Holdout نباید در آموزش/OOS/کیفیت Research خوانده شود.
2. فرم مستقل Backtest Quality & Execution: Capital، Fixed Volume یا درصد ریسک ثابت از Initial Capital و درصد ریسک پویا از Equity در لحظه ورود؛ بتوان هر دو روش را هم‌زمان انتخاب کرد (پیش‌فرض تصمیم قبلی Risk 1%، Capital 10000)، contract/lot step/min/max، pip/tick مطابق نماد و broker specs، spread/slippage/commission. هزینه صفر را هشدار بده؛ واحدهای ورودی دقیق و سازگار با OptimizationConfig/position_size.
3. پارامترهای تقسیم زمانی Training/OOS داخل Research، حداقل داده و کندل پیوسته مناسب طول پنجره، پوشش و تقویم معاملاتی/گپ‌ها، مرزها، ترتیب زمانی، OHLC، عدم look-ahead، data provenance. اگر تقویم یا قیمت Ask واقعی نداریم آن را شفاف ثبت کن. کنترل علمی را محافظه‌کارانه انجام بده؛ بدون داده کافی اجازه Optimization نده.
4. مشخصات اجرای نسخه‌دار شامل سیاست SL/TP مبهم M1 (SL first)، هزینه و gap، one position، خروج اجباری هر partition و منبع/نسخه، عدم Swap/Margin شبیه‌سازی‌نشده؛ شمارش تعداد ترکیب بعد از sizing modes و risk percentages، کنترل MAX_SCENARIOS، Preview, reset, duplicate, Resume.
5. خروجی execution_spec فقط بعد از کنترل علمی passed به Optimization؛ نتیجه ناکافی به Final Report. در فاز ۴ هنوز Optimization اجرا نکن. تست و مستندات و AGENTS.md؛ انتشار روی همان شاخه و سؤال ادامه یا واگذاری پس از پایان.
