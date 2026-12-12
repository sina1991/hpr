# تحویل مرحله ۱۰ — Forward / Paper

شاخه `feat/hpr-research-pipeline`؛ مسیر `/hpr-historical-data/research-pipeline/stages/forward_paper?job=ID`. **فقط شبیه‌سازی، بدون بروکر، بدون سفارش واقعی، بدون تغییر نامزد، بدون تغییر SL/RR/ریسک/هزینه.** ورودی فقط validation_result v1 passed و `FinalValidation.verify_package`.

## حالت‌ها و بازه

| حالت | تعریف و شواهد |
|---|---|
| Prospective Paper (پیش‌فرض) | برنامه قبل از شروع روز آینده UTC ثبت می‌شود. از کندل‌های M1 کامل روز پس از پایان روز و حداقل یک ساعت تأخیر، مستقیم از همان provider استفاده می‌کند. زمان واقعی دریافت ثبت می‌شود. هیچ داده cache قبل از شروع به عنوان دریافت prospective جا زده نمی‌شود. این **شبیه‌سازی روزانه با تأخیر** است، نه اجرای تیک یا ارسال سفارش در لحظه. |
| Forward Replay | بازپخش ترتیبی دوره تاریخی پس از همه بازه‌های قبلی، پایان حداکثر ابتدای امروز UTC. استفاده از cache روزانه معتبر یا دریافت provider؛ منبع و زمان دریافت ثبت می‌شود. همواره retrospective و نه اثبات آزمون زنده. |
| CSV | اگر Dataset اصلی CSV است، فقط Replay با فایل جدید همان نماد، UTC و M1 (پذیرش توسط کاربر)، سقف ۱۶ MiB و SHA256 خصوصی Job؛ prospective از فایل کاربر پشتیبانی نمی‌شود. تغییر منبع/نماد ممنوع. |

بازه تمام‌روز UTC نیمه‌باز، ۱ تا ۹۳ روز؛ شروع >= پایان غیرشامل **تمام** Research و Holdout اولیه (حتی بخش‌های انتخاب‌نشده Research). پیش‌فرض prospective فردا UTC یا اولین روز مجاز بعد از داده‌های قبلی (هر کدام دیرتر)، ۳۰ روز. Replay پیش‌فرض اولین ۳۰ روز قابل‌دسترس. هیچ دریافت کندل آینده یا کندل باز. دریافت واقعی provider در تست‌ها mock/fixture بوده است.

## قفل و مالکیت

- dataset/execution/validation ancestry و nominated_id/parameters بررسی می‌شوند؛ config نسخه ۲ موتور تنها start/end را تغییر می‌دهد. سرمایه اولیه مستقل، تنظیمات قیمت مرجع، pip/tick، sizing و lot و هزینه از Holdout ثابت.
- PaperInput: mode، start/end_exclusive، min_trades=20، min_pf=1.2، max_drawdown_pct=20، allow_lossless=true، confirm_paper=false، csv_sha اختیاری؛ net_profit>0 الزامی. تأیید صریح شبیه‌سازی و قفل تنظیمات قبل از آغاز. حداقل معاملات و PF و DD واجد شرایط قابل تنظیم قبل از اولین reserve.
- `paper_claims(run_id PK,owner,symbol,start_utc,end_exclusive_utc,registered_at)`: reserve و claim در یک تراکنش، برای همان حساب/نماد همپوشانی با هر claim Paper پیشین، Holdout مصرف‌شده یا هر بازه Research/Holdout ثبت‌شده در درخواست Historical Data (حتی ناقص یا منبع متفاوت) ممنوع. Final Validation نیز از این پس overlap با Paper ثبت‌شده را رد می‌کند. بررسی مجدد قبل از شروع، commit هر روز و پایان؛ قفل با توقف یا رد آزاد نمی‌شود. این فقط guard محلی registry است، نه اثبات عدم مشاهده در بیرون سامانه.
- یک fingerprint هر Job؛ درخواست دقیق duplicate، تغییر 409؛ PAUSE/Resume همان attempt جدید، آخرین روز committed از نو اجرا نمی‌شود. restart طبق PipelineStore running را paused می‌کند و ادامه دستی لازم است. stop نهایی، attempt جاری را اتمیک نامعتبر می‌کند و بسته failed فقط از روزهای ثبت‌شده می‌سازد؛ روز نیمه‌کاره منتشر نشده، بدون ساخت قیمت یا اجرای خیالی، position/pending آخرین checkpoint گزارش می‌شود. امکان resume پس از بسته completed وجود ندارد. خطای فنی بسته تولید نمی‌کند؛ Resume یا Stop.
- acquire آینده پس از day end + 1h؛ weekday ناقص از نظر coverage/gap تا 48h بعد پایان روز هر 15min دوباره درخواست می‌شود، از cooldown/retry مشترک provider (حداکثر ۵ تلاش برای خطای HTTP قابل retry) استفاده می‌کند. اگر همچنان ناقص، دریافت موجود ثبت و quality نهایی ناکافی؛ تعطیلات آخرهفته ممکن است صفر کندل باشند و گپ واقعی گزارش می‌شود. ForexSB rolling ممکن است داده قدیمی نداشته باشد. خطای فنی منبع باعث failed قابل Resume می‌شود. هیچ نوشتن مستقیم در Collector یا cache عمومی؛ replay cache فقط خواندنی، provider fetch در artifact خصوصی.
- هر session worker daemon؛ منتظر روز آتی یا provider، slot مشترک backtest را نگه نمی‌دارد. فقط هنگام پردازش روز از BACKTEST_SLOT استفاده می‌شود. Pause/Stop commit بعدی را رد می‌کند؛ عملیات شبکه جاری تا timeout/cooldown ممکن است باقی بماند. توقف سرور automatic live execution محسوب نمی‌شود؛ Resume روزهای از دست‌رفته را پس از دریافت کامل بازپخش می‌کند و timestamp دریافت واقعی ثبت می‌شود. مقیاس همزمانی بسیار بالا و uptime بلندمدت VPS هنوز آزمایش نشده.

## موتور و checkpoint

- `Portfolio` با Replay مشترک و RangeBreakoutDetector؛ هر کندل: Open برای اجرای سفارش تأیید قبلی (فقط next exact M1 open)، close/range برای SL/TP (SL-first ambiguous)، mark equity بعد از هزینه، تشخیص سیگنال روی close و ثبت سفارش برای کندل بعدی فقط وقتی flat. detector با gap پاک می‌شود، سفارش gap expires و پوزیشن با قیمت Open بعدی مدیریت می‌شود؛ بدون warmup خارجی. SL بر اساس مرز range + buffer و TP از RR در ورود، sizing مشترک. position و pending بین روزها/attemptها حفظ می‌شوند.
- checkpoint ذخیره‌شده شامل last candle، window detector، position/pending، sequence، realized, equity, peak, DD, count/gaps و qualified signals؛ ledger delta هر روز شامل trades، orders و signals (accepted/blocked). هیچ پردازش روز بعد قبل از ثبت روز جاری. checkpoint و progress یک transaction؛ فایل روز immutable محتواآدرس `paper-candles/<job>/<sha>.jsonl` با SHA/bytes/count/first/last، و receipt {day,received_at,origin}. `paper_days(run_id,day,payload,sha256)` زنجیره previous_sha256 از نخستین روز، hash canonical. فایل‌های orphan ممکن در قطع قبل از commit؛ پاکسازی فاز ۱۲.
- در پایان تمام روزها، بستن اجباری پوزیشن با آخرین close مشاهده‌شده و لغو pending (end_of_data)، equity مستقل؛ در پایان ناشی از Stop، هیچ liquidation فرضی اضافه نمی‌شود، equity آخرین mark و پوزیشن/سفارش باز گزارش می‌شود.
- quality همان مرحله ۴ روی بازه مشاهده‌شده، min candles/weekdays/coverage/gap/contiguous windows و max range grid؛ کمبود کیفیت => insufficient_data (ممکن است ledger شبیه‌سازی شده ولی غیرقابل تأیید باشد). stop => failed با stopped_by_user حتی اگر سود مثبت. otherwise معیارهای مثبت بودن سود، trades، PF (null فقط با سود مثبت بدون ضرر و allow_lossless)، DD. همه مسیرها به Final Report می‌روند، بدون اجرای واقعی.
- تفاوت balance تحقق‌یافته و equity mark به هزینه خروج فرضی/پوزیشن باز. DD close mark، نه intrabar؛ هیچ Ask واقعی، margin، swap، leverage یا liquidity تضمین نمی‌شود. زمان روزهای خالی فقط marker equity بدون حرکت قیمت، نه معامله/کندل ساختگی. مقایسه Holdout توصیفی، معیار رتبه‌بندی مجدد نیست.

## خروجی و API

Engine forward-paper-1، نوع paper_result، paper_result_version=1. payload: validation_package_id/sha256، execution_package_id/sha256، dataset metadata، nominated_id/parameters، optimizer_version، config، settings، claim، mode، evidence=prospective_delayed_daily_m1|retrospective_forward_replay، simulation_only=true، stopped، processed_days/planned_days، manifest_sha256 آخرین روز یا null، quality، metrics، holdout_metrics، position/pending، failure_reasons، artifact={sha256,bytes,trades,orders,signals}.
- artifact `data-dir/research-pipeline/paper-results/<job>/<sha>.json`: scenario_id, parameters, mode, stopped, quality, decision, failure_reasons, state, metrics, equity_curve, receipts, trades, orders, signals. `ForwardPaper.verify_package(owner,job,p)` کنترل ورودی، claim، تاریخ receipt، hash snapshots و زنجیره، بازسازی ledger از checkpoint بدون تکرار معاملات، معیار و بسته. فقط settlement قطعی از آخرین state بازسازی می‌شود.
- داشبورد با بسته‌های آماده، برنامه و source ثابت، قفل، PAUSE/Resume/Stop، روزهای پردازش‌شده، زمان دریافت بعدی، Equity و balance، وضعیت سفارش/position، جدول رسید روزانه و gaps، فیلتر ledger معاملات/سفارش/سیگنال با جزئیات، کیفیت و معیار، JSON/CSV کامل و چاپ صفحه. گزارش پیش از اتمام **موقت**، صادرات کامل و ارسال فقط بعد از completed.
- GET /research-pipeline/api/jobs/{job}/paper/preview
- POST …/paper/upload (raw CSV، فقط source CSV و قبل از reserve)
- POST …/paper/start (PaperInput)
- POST …/paper/{run}/action (pause|resume|stop)
- GET …/paper/{run}/result
- GET …/paper/{run}/ledger/{kind}?offset=0&limit=50 (trades|orders|signals)
- GET …/paper/{run}/export?format=json|csv. CSV summary + trades/orders/signals/receipts؛ JSON کامل. owner-scoped.

## مرحله ۱۱ — Final Report (فقط پس از تأیید)

هر Job می‌تواند به دلیل رد/داده ناکافی در هر مرحله به Final Report منتقل شود. فقط بسته ارسال‌شده واقعی، ancestry/owner/hash و verifier producer مربوط را مصرف کن؛ برای Paper از ForwardPaper.verify_package و evidence mode، توقف، receipts و quality استفاده کن. همه مراحل اجرا نشده را مشخص کن؛ تفاوت تصمیم علمی و موفقیت فنی، provenance و معیارهای ثابت، مقایسه قابل فهم Training/OOS/Holdout/Forward در صورت وجود، ریسک و هزینه و عدم قطعیت؛ هیچ رتبه‌بندی یا retuning روی Holdout، هیچ داده ساختگی یا صدور مجوز واقعی. بسته research_report نسخه‌دار، خروجی JSON/CSV/چاپ مناسب PDF و گزارش خوانا، duplicate و owner؛ مستندات و AGENTS.md، تست/مرورگر و انتشار همان شاخه؛ مرحله ۱۲ پس از تأیید.

## اعتبارسنجی

تست اختصاصی داده مصنوعی: تطبیق معاملات و شاخص‌های Replay با موتور Optimization، detector/pending در مرز روز و expiry gap، برنامه prospective با ساعت و provider mock، عدم دریافت قبل از موعد، حفظ state/Resume و stop، quality ناکافی، محدوده تاریخی و همپوشانی، owner، duplicate، corruption و handoff. نصب VPS / SSO production، اتصال و انتشار واقعی provider، اجرای ۳۰ روزه و latency بازار واقعی هنوز آزمون نشده‌اند.

- کل pytest نسخه نهایی: 417 passed, 1 skipped؛ هشدار deprecation موجود Starlette TestClient.
- Chromium/Playwright مسیر فازهای ۲ تا ۱۰، شامل ۳۱۶۸ ترکیب در fixture اول، ۴ نامزد دارای معاملات در fixture دوم، Forward Replay چهار روز تقویمی و ۲۸۸۰ کندل، equity، دفتر معاملات/سیگنال، duplicate، قفل و ارسال paper_result به Final Report؛ موبایل/دسکتاپ بدون overflow و خطای JS.
- node test_chart_controls.cjs، node --check فایل‌های JS و git diff --check موفق.
