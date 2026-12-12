# تحویل مرحله ۴ — Backtest Quality & Execution

شاخه feat/hpr-research-pipeline؛ مرحله ۳ منتشرشده: b2028293c8e9ba3f606dcd3063bb73e8fe004fda.
مسیر داشبورد /hpr-historical-data/research-pipeline/stages/backtest_quality?job=<JOB_ID>

## جریان و ورودی
- ورودی همان strategy_spec ارسال‌شده، engine=strategy-config-1، decision=not_evaluated؛ مالک، hash و ancestry تا dataset passed و hash Snapshot پژوهش بررسی می‌شود. فقط Research M1 UTC خوانده و parse می‌شود؛ هرگز کندل Holdout باز نمی‌شود.
- Preview بدون ایجاد Run/Package/artifact، شمارش آنی، reset، کنترل سمت سرور، ثبت صریح خروجی، duplicate و Resume. پارامتر تازه قبل از ارسال مجاز؛ با ارسال lineage قفل می‌شود. نتیجه علمی ناکافی فقط قابل ارسال به Final Report. نتیجه passed اجازه ارسال به Optimization می‌دهد اما نه سودآوری یا اعتبار نهایی.
- بازه انتخابی داخل Research، تاریخ شروع و پایان غیرشامل UTC. سقف ۹۳ روز مطابق موتور فعلی؛ برای Research طولانی‌تر پیش‌فرض ۹۳ روز پایانی با هشدار مشخص. مرز OOS تا دقیقه UTC و کاملاً داخل بازه؛ پیش‌فرض حدود دو سوم Training، یک سوم OOS، ترجیح مرز روز UTC. Training=[start,split)، OOS=[split,end)، هیچ همپوشانی. دو پرتفوی مستقل، تسویه انتها، بدون carry، بدون warmup از بخش دیگر. Stage 05 فقط Training؛ Stage 07 فقط OOS نامزدهای مرحله ۶.
- دو Snapshot محتواآدرس مستقل از Research؛ هیچ داده ساختگی/forward fill. هر سطر همان JSONL مرحله ۲. فایل data-dir/research-pipeline/snapshots/<job-id>/<sha256>.jsonl؛ write اتمیک و immutable. Descriptor: partition, format, start_utc, end_exclusive_utc (Unix seconds), first,last,count,bytes,sha256. Snapshot صفر برای گزارش ناکافی معتبر است، نه برای Optimization. پیش از ارسال خروجی مرحله ۴ hash و شمارش هر بخش بررسی می‌شود؛ Holdout همچنان فقط مرجع متادیتا است.

## تنظیمات محیط و واحدها

| فیلد | پیش‌فرض | تفسیر |
|---|---|---|
| capital | 10000 | USD، سرمایه هر سناریو و هر partition مستقل |
| sizing_modes | initial_risk, equity_risk | Fixed Initial Risk + Dynamic Equity Risk؛ Fixed Volume اختیاری |
| risk_percent | 1 | لیست درصد مثبت تا 100؛ برای حالت‌های درصدی |
| fixed_lots | 1 (فقط اگر fixed_volume فعال باشد) | لات ثابت؛ quantity=lots × contract_size به واحد دارایی موتور |
| contract_size XAUUSD / EURUSD | 100 / 100000 | واحد دارایی در هر لات، فرض قابل ویرایش بروکر |
| lot_step / min_lot / max_lot | .01 / .01 / 100 | لات؛ حدود سازگار با step |
| pip_size XAUUSD / EURUSD | .01 / .0001 | واحد قیمت |
| tick_size XAUUSD / EURUSD | .001 / .00001 | واحد قیمت؛ Pip مضرب صحیح Tick |
| spread / slippage / commission | 0 / 0 / 0 | قیمت کامل spread، slippage هر سمت در واحد قیمت، commission ثابت USD هر سمت نه بر لات |

- Position sizing همان موتور موجود position_size: Initial Risk بودجه از سرمایه اولیه، Equity Risk از موجودی واقعی در لحظه ورود (در این موتور یک پوزیشن، ورود در حالت flat؛ بنابراین realized balance)، Fixed Volume از لات مشخص‌شده. هزینه رفت‌وبرگشت در بودجه ریسک، گردکردن رو به پایین، رد حجم زیر min. شکاف می‌تواند زیان واقعی را بالاتر از بودجه ببرد. هیچ تضمین ریسک یا اجرا واقعی.
- تعداد = 1584 × (یک حالت به ازای Fixed Volume + تعداد درصدها به ازای هر حالت risk). پیش‌فرض 3168؛ افزودن fixed_volume با همان درصد 4752؛ سقف 20000 مطابق MAX_SCENARIOS. ترتیب لیست mode/risk canonical؛ مقادیر تکراری نامعتبر؛ fixed_lots در حالت غیرفعال canonical null و درصد ریسک غیرمرتبط در fixed-only canonical [1].
- قیمت مرجع OHLC منبع (Dukascopy BID و سایرها side نامشخص)، مدل متقارن half-spread + slippage، نه Ask واقعی؛ هزینه صفر صریحاً هشدار. Swap، Margin، Leverage، نقدشوندگی و Drawdown intrabar مدل نمی‌شوند. Pip/Tick/Contract فرض کاربرند، نه داده تأییدشده بروکر.

## Quality Gate v1 و محدودیت
- ساختار snapshot: hash از bytes، count و first/last با محتوا، ردیف دقیق شش فیلد، OHLC مثبت و معتبر/finite، timestamp صحیح هم‌تراز M1، UTC strict order، بدون خارج‌شدن از بازه. دستکاری/خرابی خطای فنی، بسته صادر نمی‌شود.
- هر بخش مستقل: حداقل کندل پیش‌فرض 1000 و همواره حداقل max_range_bars+2؛ حداقل روز کاری UTC 3؛ حداقل پوشش **هر روز کاری** 80%؛ بیشترین شکاف در هر روز کاری 240 دقیقه؛ حداقل 100 پنجره پیوسته N+2 (بزرگ‌ترین range window + breakout candle + next open). تعداد پنجره‌ها تنها ظرفیت داده است نه تعداد سیگنال.
- پارامترهای کیفیت قابل تنظیم در محدوده schema (پوشش 50..100%، شکاف 0..720 دقیقه، روز کاری حداقل 1، کندل/پنجره مثبت). معیار روزانه شامل leading/trailing و مرز OOS ناقص به نسبت زمان انتخاب‌شده است؛ min weekdays روزهای UTC لمس‌شده. شکاف بین کندل‌ها و دقایق مفقود از جمله تعطیلات جداگانه گزارش می‌شوند. آستانه gap روزانه در مرز روز UTC reset می‌شود.
- **تقویم تقریبی دوشنبه تا جمعه UTC**؛ شنبه/یکشنبه در پوشش الزامی نیستند ولی کندل واقعی آنها حذف نمی‌شود. تقویم واقعی بروکر، تعطیلی رسمی و توقف بازار تأیید نشده؛ تعطیلی روز کاری/نیمه‌تعطیلی ممکن است محافظه‌کارانه باعث رد شود. پوشش نمی‌تواند اصالت quotes یا صحت کل بازار را ثابت کند.
- قوانین موتور فعلی ثبت شده: سیگنال از Close، range متوالی منتهی به کندل قبل، ورود فقط Open دقیق بعدی، gap reset/expire، ambiguous OHLC -> SL اول، خروج شکاف در Open، یک پوزیشن، خروج اجباری انتهای partition، Drawdown بر مبنای Close. Stage 4 **هیچ سیگنال یا Backtest یا نتیجه سودآوری تولید نمی‌کند**؛ عدم look-ahead در قرارداد و آزمون موتور موجود ثبت شده و در فاز ۵ باید در اجرای مستقل اثبات شود. OOS تنها برای کنترل کیفیت بررسی می‌شود، نه انتخاب پارامتر.

## API و قرارداد execution_spec v1
Engine execution-spec-1، backend hpr/research_pipeline/execution.py.
- GET research-pipeline/api/jobs/{job}/execution/defaults
- POST …/execution/preview (ExecutionInput JSON)؛ پاسخ spec بدون ذخیره
- POST …/execution/start (همان JSON)؛ duplicate/run. POST …/execution/{run}/resume
- Package: execution_spec_version, strategy_package_id/sha256, dataset (مرجع stage3)، strategy، config canonical، policy، optimizer_version، training_config و oos_config (هر یک OptimizationConfig سازگار با موتور موجود؛ end شامل آخرین دقیقه، validation_start=None)، grid, partitions, quality per partition, quality_decision, warnings, evaluation=not_run.
- inputs همان strategy_spec با ID/hash. quality_decision در registry نیز ثبت می‌شود. Handoff برای passed به optimization و insufficient_data به final_report. هر خروجی immutable و owner-scoped.
- UI فرم‌های مستقل و سربرگ بسته، پیش‌نمایش، جزئیات جدول روزانه، هشدارها، نمایش count، reset، duplicate، Resume، انتقال.

## مرحله ۵ — Optimization (فقط پس از تأیید کاربر)
1. این شاخه و قرارداد execution_spec passed را دریافت کن؛ کنترل مالک، package hash، lineage و optimizer_version. برای phase5 از training_config و training descriptor به تنهایی استفاده کن (validation_start=None، هیچ اجرای OOS یا خواندن قیمت OOS/Holdout). **ExecutionConfiguration.verify_package کل Research را برای بررسی مرحله ۴ می‌خواند؛ در فاز ۵ آن را فراخوانی نکن.** metadata, hash و ancestry را با PipelineStore کنترل و فقط training artifact را باز و parse کن. از cache/live DB به جای snapshot استفاده نکن.
2. از engine مشترک optimization.candidates/qualify/evaluate استفاده کن؛ precompute بر اساس range window و فیلترها. همه ترکیب‌های deterministic training_config.scenarios، هر portfolio مستقل. Params/engine/data immutable، نتایج کامل نه فقط Top N؛ هیچ داده OOS یا رتبه‌بندی با OOS.
3. Worker محدود منابع VPS، progress 0..total، pause/resume/stop پایدار و checkpoint بدون تکرار ترکیب تکمیل‌شده، retry duplicate درخواست، خرابی artifact، failure/zero-trades. گزارش قابل خواندن با شناسه، SHA، محیط، کیفیت، metrics (Net Profit, PF, DD %, RR, trades, win rate, equity curve)، export JSON/CSV، توضیح هزینه/ambiguity. منطق انتخاب بهترین روش در مرحله ۶.
4. خروجی optimization_result نسخه‌دار، قابل پیگیری و ارسال به Advanced Scenario Selection فقط در صورت تکمیل؛ هیچ مرحله بعدی خودکار اجرا نشود. تست رفتار causality/gaps/ambiguous SL-first، pricing/sizing و isolation واقعی dataset partitions و owner، restart، مرورگر و regression. مستندات و AGENTS.md، commit، انتشار و سؤال ادامه یا واگذاری.

## اعتبارسنجی تحویل
- کل pytest: 374 passed, 1 skipped؛ یک هشدار deprecation موجود Starlette TestClient.
- 27 تست اختصاصی tests/test_pipeline_execution.py: dataset→strategy→execution، کیفیت خوب/ناقص، split و artifact واقعی، شمارش و سازگاری 3168، fixed/initial/equity و هزینه/lot/step، parameter bounds، owner، resume، duplicate، corruption، فقط Research، منع Optimize، ارسال به Optimization یا Final Report.
- Chromium/Playwright tests/browser_research_pipeline.py روی سرویس موقت: همه مراحل ۲ تا ۴، count 3168/4752، reset، quality fail/pass، ثبت و duplicate، reload، همان Package ID در مرحله ۵؛ موبایل 390px/دسکتاپ 1280px بدون overflow و خطای JS.
- node tests/test_chart_controls.cjs، node --check فایل‌های JS و git diff --check موفق.
- داده آزمایشی، بدون اتصال زنده به provider، نصب VPS، اجرای واقعی Optimization یا SSO production.
