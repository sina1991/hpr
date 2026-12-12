# تحویل مرحلهٔ ۲ اجرای دسته‌ای HPR

شاخه `feat/versioned-historical-data`، مبنا `753f91ce47bdccac2a2257931b5e919dbf2f237d`. SHA تحویل همان commit حاوی این سند روی شاخه است.

## دامنه و شمارش

مبنای شمارش شناسه‌های قابل فراخوانی داشبورد در STRATEGY_FIELDS و Replay.STRATEGIES است. ۱۵۴ شناسه یکتا و صفر تداخل میان ۲۵ شناسه پایه، ۲۹ عضو PACK و ۱۰۰ عضو CATALOG وجود دارد. کلاس‌های نمونه MovingAverage و Breakout در backtest/strategies.py به این رجیستری وصل نیستند. فایل تنظیمات حساب و هر ترکیب Grid رکورد استراتژی جدید ایجاد نمی‌کنند.

با تعریف «منطق پایه» به‌صورت base_id، سه سفارش P-Gap یک سیگنال مشترک با سه تنظیم ورود/ریسک دارند. صد شناسهٔ research_* از ۲۰ سیگنال و پنج تأیید close، body، follow، retest و trend تشکیل شده‌اند. ۵۱ شناسهٔ دیگر مستقل در نظر گرفته شدند. مجموع ۷۲ منطق پایه است. این گروه‌بندی اثبات استقلال آماری نیست. پروفایل trend از قیمت نسبت به SMA20 و شیب آن استفاده می‌کند. EMA20 پولبک، Stochastic با EMA50 و PSAR با شرط EMA50 نیز منطق داخلی خود را حفظ کرده‌اند.

هر ۱۵۴ مورد به Replay و Backtest مشترک run_spike وصل‌اند. اجرای تاریخی با M1 بسته است. Replay برای موارد Next Open از M1 یا Hybrid و برای P-Gap از samples هم پشتیبانی می‌کند. تنها range_breakout در Optimization نسخه ۲ و Strategy Configuration ثبت شده است. ۱۵۳ شناسه دیگر در کاتالوگ دیده می‌شوند و اجازه ساخت بسته پژوهش ندارند. تست فراخوانی با ۷۵ کندل مصنوعی برای هر شناسه انجام می‌شود و تشکیل معامله برای هر الگو را تضمین نمی‌کند.

## خانواده‌ها و عضویت

خانواده اصلی بر اساس قاعده ورود انتخاب شد. برای مثال Climactic Range Reversal در پیاده‌سازی فعلی شکست کندل جهش را می‌سنجد. خانواده‌های research_* را مطابق کلیدهای خود موتور نگه داشتیم. هر ردیف پنج‌عضوی زیر شامل همان پنج پروفایل است.

- **بازگشت** (14) `asia_range_sweep`, `bollinger_reentry`, `failed_breakout`, `failed_opening_drive`, `failed_outside_breakout`, `gap_fade`, `heikin_ashi_turn`, `initial_balance_extension_fade`, `outside_bar_reversal`, `previous_day_midpoint_rejection`, `prior_day_rejection`, `rsi_failure_swing`, `three_bar_reversal`, `tweezer_reversal`
- **حجم و VWAP** (2) `vwap_first_pullback`, `vwap_reclaim`
- **روند و تقاطع** (4) `adx_dmi_trend_ignition`, `ema_9_21_crossover`, `psar_flip`, `supertrend_flip`
- **ساختار بازار** (7) `double_top_bottom`, `rsi_bullish_divergence`, `structure_retest`, `swing_sweep_reversal`, `symmetrical_triangle_breakout`, `three_push_exhaustion`, `trendline_breakout`
- **سیگنال Aroon Cross** (5) `research_aroon_cross_body`, `research_aroon_cross_close`, `research_aroon_cross_follow`, `research_aroon_cross_retest`, `research_aroon_cross_trend`
- **سیگنال CCI Zero Line** (5) `research_cci_zero_body`, `research_cci_zero_close`, `research_cci_zero_follow`, `research_cci_zero_retest`, `research_cci_zero_trend`
- **سیگنال Close Channel** (5) `research_close_channel_body`, `research_close_channel_close`, `research_close_channel_follow`, `research_close_channel_retest`, `research_close_channel_trend`
- **سیگنال Double EMA 10/24 Cross** (5) `research_dema_cross_body`, `research_dema_cross_close`, `research_dema_cross_follow`, `research_dema_cross_retest`, `research_dema_cross_trend`
- **سیگنال EMA Envelope** (5) `research_ema_envelope_body`, `research_ema_envelope_close`, `research_ema_envelope_follow`, `research_ema_envelope_retest`, `research_ema_envelope_trend`
- **سیگنال Hull 9/26 Cross** (5) `research_hma_cross_body`, `research_hma_cross_close`, `research_hma_cross_follow`, `research_hma_cross_retest`, `research_hma_cross_trend`
- **سیگنال Kaufman MA Cross** (5) `research_kaufman_cross_body`, `research_kaufman_cross_close`, `research_kaufman_cross_follow`, `research_kaufman_cross_retest`, `research_kaufman_cross_trend`
- **سیگنال Keltner Break** (5) `research_keltner_gate_body`, `research_keltner_gate_close`, `research_keltner_gate_follow`, `research_keltner_gate_retest`, `research_keltner_gate_trend`
- **سیگنال Momentum Acceleration** (5) `research_momentum_accel_body`, `research_momentum_accel_close`, `research_momentum_accel_follow`, `research_momentum_accel_retest`, `research_momentum_accel_trend`
- **سیگنال ROC Zero Line** (5) `research_roc_zero_body`, `research_roc_zero_close`, `research_roc_zero_follow`, `research_roc_zero_retest`, `research_roc_zero_trend`
- **سیگنال RSI Centerline** (5) `research_rsi_center_body`, `research_rsi_center_close`, `research_rsi_center_follow`, `research_rsi_center_retest`, `research_rsi_center_trend`
- **سیگنال Regression Band** (5) `research_regression_band_body`, `research_regression_band_close`, `research_regression_band_follow`, `research_regression_band_retest`, `research_regression_band_trend`
- **سیگنال Rolling Midpoint** (5) `research_rolling_midpoint_body`, `research_rolling_midpoint_close`, `research_rolling_midpoint_follow`, `research_rolling_midpoint_retest`, `research_rolling_midpoint_trend`
- **سیگنال TRIX Zero Line** (5) `research_trix_zero_body`, `research_trix_zero_close`, `research_trix_zero_follow`, `research_trix_zero_retest`, `research_trix_zero_trend`
- **سیگنال TSI Zero Line** (5) `research_tsi_zero_body`, `research_tsi_zero_close`, `research_tsi_zero_follow`, `research_tsi_zero_retest`, `research_tsi_zero_trend`
- **سیگنال Ultimate Oscillator Rebound** (5) `research_ultimate_return_body`, `research_ultimate_return_close`, `research_ultimate_return_follow`, `research_ultimate_return_retest`, `research_ultimate_return_trend`
- **سیگنال Vortex Cross** (5) `research_vortex_cross_body`, `research_vortex_cross_close`, `research_vortex_cross_follow`, `research_vortex_cross_retest`, `research_vortex_cross_trend`
- **سیگنال WMA 8/24 Cross** (5) `research_wma_cross_body`, `research_wma_cross_close`, `research_wma_cross_follow`, `research_wma_cross_retest`, `research_wma_cross_trend`
- **سیگنال Williams %R Rebound** (5) `research_williams_return_body`, `research_williams_return_close`, `research_williams_return_follow`, `research_williams_return_retest`, `research_williams_return_trend`
- **سیگنال Z-score Reversion** (5) `research_zscore_return_body`, `research_zscore_return_close`, `research_zscore_return_follow`, `research_zscore_return_retest`, `research_zscore_return_trend`
- **شکاف P-Gap** (3) `immediate`, `immediate_25pip`, `pullback`
- **شکست** (12) `bollinger_keltner_squeeze`, `climactic_range_reversal`, `compression_breakout`, `donchian_atr_breakout`, `ema_channel_breakout`, `flag_breakout`, `gap_and_go`, `inside_bar_breakout`, `nr7_breakout`, `opening_range_breakout`, `prior_day_breakout`, `range_breakout`
- **پولبک و ادامه** (12) `breakout_retest`, `cci_recross`, `macd_histogram_hook`, `macd_zero_line_pullback`, `marubozu_midpoint_hold`, `measured_move_continuation`, `moving_average_pullback`, `opening_drive_pullback`, `opening_range_retest`, `rising_three_methods`, `second_pullback_breakout`, `stochastic_trend_pullback`

## API و داده

زیر پیشوند research-pipeline/api، درخواست GET به `jobs/{job}/strategy/catalog` پس از کنترل دسترسی، strategies و snapshot و axes و grid و summary را می‌دهد. پارامترهای اجرای تکی از schema مدل StrategySettings و فیلدهای مجاز همان شناسه استخراج می‌شوند. مقادیر، پیش‌فرض کد هستند و تنظیمات ذخیره‌شده حساب خوانده نمی‌شوند. SL الگوها یک Tick بیرون مرجع detector است. Range در Replay مرز مقابل را می‌گیرد و در Optimization حاشیه Tick هم دارد. TP دستی برای P-Gap جای ضریب reward را می‌گیرد. SL دستی برای immediate و pullback جای حاشیه خودکار را می‌گیرد. اعتبار نهایی سطوح قیمت هنگام اجرا کنترل می‌شود.

نسخهٔ متصل قبل از handoff قابل بررسی است. انتخاب پژوهشی فقط پس از ارسال Dataset انجام می‌شود. در بسته قدیمی بدون data_version، شناسه نسخه ساخته نمی‌شود. فقط JSONL پژوهش با checksum کنترل می‌شود. در صورت وجود مرز قفل‌شده، آمار توالی و حجم از قبل از OOS محاسبه می‌شوند. برای نسخه‌های قدیمی فاقد مرز از کل Research استفاده می‌شود. Holdout، کش و active pointer خوانده نمی‌شوند. warmup حد پایین با تنظیمات پیش‌فرض اجرای تکی و قبل از کندل اجراست. شرط جلسه، Pivot، اعتبار حجم در تمام جلسه و پنجره‌های واقعی Grid در بررسی اولیه قطعی نیستند. در صورت فقدان حجم مثبت دو عضو VWAP مانع داده دارند. اجرای Grid همچنان از Quality Gate و تقسیم زمانی قبلی عبور می‌کند.

## شمارش

POST به `strategy/grid` بدنه StrategyInput را بدون ایجاد Run می‌پذیرد. برای محورهای range_bars، max_range_pips، breakout_pips، body_ratio و rr از فهرست صریح ۱ تا ۳۰ مقدار یکتا استفاده کنید. بازه پیوسته ضمنی پذیرفته نمی‌شود. body_ratio در API نسبت و در فرم درصد است. min_range_pips و sl_buffer_ticks تک‌مقداری‌اند. سایر قواعد ثابت داخل grid.config هستند. پیش‌فرض ۴ × ۳ × ۴ × ۳ × ۱۱ برابر ۱۵۸۴ قبل از sizing است. سقف ۲۰۰۰۰ است. همه فیلدهای اجرای تکی خارج از این محورها Grid مستقل ندارند.

اعتبار با StrategyInput و شمارش با OptimizationConfig تک‌حجمی انجام می‌شود. برای min_range_pips برابر ۲۵۰، ارتفاع ۲۰۰ باعث رد ۵۲۸ ترکیب است و ۱۰۵۶ ترکیب سازگار می‌ماند. blocked نشان می‌دهد ارسال اصلی تا اصلاح ورودی مجاز نیست. خطاهای ساختاری، مقادیر تکراری، حدود نامعتبر یا عبور از سقف کل درخواست را رد می‌کنند. این endpoint به داده و کیفیت کاری ندارد. تعداد قابل اجرای نهایی پس از تنظیم حجم و بررسی داده در مرحله مربوط تعیین می‌شود.

## باقی‌مانده

فیلترهای کاتالوگ صرفاً برای یافتن و انتخاب مسیر فعلی هستند. انتخاب هم‌زمان چند عضو، اجرای گروه‌های A/B، افزودن adapter برای ۱۵۳ مورد و فیلتر جدید در این مرحله پیاده نشده‌اند. نسخه داده، بسته‌های قبلی، معیارها و موتور تغییری نکرده‌اند. نصب VPS، SSO عملیاتی، داده زنده، ادغام و Release انجام نشده‌اند. قبل از شروع مرحله ۳ تعریف روند باید جداگانه تأیید شود.

## آزمون تحویل

- pytest کامل با ۴۳۹ موفق، یک skipped و یک هشدار قبلی Starlette/httpx.
- tests/test_strategy_catalog.py شامل تطبیق رجیستری و اجرای موتور، Grid و خطاها، جداسازی حساب و کنترل Snapshot بدون Holdout.
- Chromium در tests/browser_dataset_versions.py با عرض ۳۹۰ و ۱۲۸۰ برای فیلترها، جزئیات پارامتر، انتخاب و شمارش معتبر/ناسازگار روی نسخه ثابت. tests/browser_research_pipeline.py مسیر قبلی تا گزارش نهایی را گذراند. آزمون چارت، node --check و git diff --check موفق بودند.

پیشنهاد برای بررسی مرحله ۳، بدون پیاده‌سازی، EMA50 روی M15 بسته با شیب سه کندلی و شرط قیمت در همان سمت است. حالت خنثی و داده ناکافی به‌صورت پیش‌فرض ورود را مسدود کنند. شیب و زمان‌بندی و سیاست وقفه پیش از اجرا تأیید شوند.
