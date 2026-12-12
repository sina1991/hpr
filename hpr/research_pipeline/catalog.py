"""Read-only inventory of dashboard strategies and finite research grids."""
import json
from datetime import date
from functools import lru_cache

from pydantic import ValidationError

from ..backtest.optimization import MODE, OptimizationConfig
from ..backtest.replay import STRATEGIES as ORDERS
from ..backtest.research_catalog import CATALOG, WARMUP
from ..backtest.strategy_pack import PACK, SESSION, VOLUME_STRATEGIES
from ..historical import day_stamp
from ..strategy_settings import STRATEGY_FIELDS, StrategySettings
from .historical_data import verified_snapshot
from .strategy_configuration import AXES, STRATEGIES, StrategyInput, defaults

# Minimum closed bars at defaults, before the next fill. Session/pivot readiness
# is conditional even after the numeric lower bound.
BASE = {
    "immediate": ("شکاف P-Gap", 3, "تأیید شکاف سه‌کندلی", "C1 و حاشیه یا قیمت دستی"),
    "pullback": ("شکاف P-Gap", 3, "بازگشت به لبه شکاف در مهلت سفارش", "C1 و حاشیه یا قیمت دستی"),
    "immediate_25pip": ("شکاف P-Gap", 3, "تأیید شکاف با فاصله ریسک ثابت", "stop_pips × pip_size"),
    MODE: ("شکست", 7, "بسته‌شدن بیرون محدوده قبلی", "مرز مقابل محدوده؛ در Grid با حاشیه Tick"),
    "breakout_retest": ("پولبک و ادامه", 8, "بازآزمایی مرز شکسته", "سایه بازآزمایی"),
    "failed_breakout": ("بازگشت", 8, "بازگشت به محدوده پس از شکست", "اکسترمم شکست تا تأیید"),
    "moving_average_pullback": ("پولبک و ادامه", 22, "پولبک در جهت شیب EMA20 و شکست کندل پولبک", "سایه پولبک"),
    "inside_bar_breakout": ("شکست", 3, "شکست کندل مادر پس از Inside Bar", "مرز مقابل مادر"),
    "swing_sweep_reversal": ("ساختار بازار", 6, "جاروی Swing و بازگشت", "سایه سوئیپ"),
    "opening_range_breakout": ("شکست", 16, "شکست محدوده آغاز جلسه", "مرز مقابل آغاز"),
    "compression_breakout": ("شکست", 4, "خروج از سه دامنه کاهشی", "مرز مقابل ترکیب"),
    "double_top_bottom": ("ساختار بازار", 5, "شکست خط گردن دو Pivot نزدیک", "اکسترمم دو Pivot"),
    "donchian_atr_breakout": ("شکست", 21, "شکست Donchian با شرط ATR", "مرز مقابل کانال"),
    "outside_bar_reversal": ("بازگشت", 4, "کندل بیرونی خلاف حرکت قبلی", "سایه بیرونی"),
    "structure_retest": ("ساختار بازار", 7, "شکست Swing و تأیید بازآزمایی", "سایه بازآزمایی"),
    "second_pullback_breakout": ("پولبک و ادامه", 5, "شکست پس از پولبک دوم", "پولبک دوم"),
    "three_bar_reversal": ("بازگشت", 5, "تغییر جهت سه‌کندلی", "کندل میانی"),
    "vwap_reclaim": ("حجم و VWAP", 2, "عبور دوباره از VWAP جلسه", "دو کندل عبور"),
    "prior_day_breakout": ("شکست", 2, "شکست مرز روز قبل", "مرز مقابل روز قبل"),
    "prior_day_rejection": ("بازگشت", 2, "نفوذ و برگشت از مرز روز قبل", "سایه تأیید"),
    "ema_channel_breakout": ("شکست", 21, "عبور از کانال EMA20", "مرز مقابل کانال"),
    "bollinger_reentry": ("بازگشت", 21, "بازگشت داخل باند Bollinger", "دو کندل بازگشت"),
    "trendline_breakout": ("ساختار بازار", 5, "عبور از خط دو Pivot", "از Pivot دوم تا تأیید"),
    "flag_breakout": ("شکست", 5, "شکست پرچم پس از سه کندل اصلاحی", "آخرین اصلاح"),
    "failed_outside_breakout": ("بازگشت", 4, "شکست ناموفق Outside Bar", "شکست و بازگشت"),
}
# PACK numbers are the identifiers used by PackWindow.rule and SessionPattern.
PACK_RULES = {
    22: ("ساختار بازار", 18, "واگرایی RSI و شکست بین دو Pivot", "Pivot دوم"),
    23: ("شکست", 8, "شکست کم‌دامنه‌ترین کندل هفت‌تایی", "NR7"),
    24: ("پولبک و ادامه", 5, "سه اصلاح داخل کندل و شکست آن", "سه اصلاح"),
    25: ("بازگشت", 2, "حرکت برای پرکردن گپ جلسه", "کندل آغاز"),
    26: ("پولبک و ادامه", 6, "اصلاح حرکت آغاز و تأیید کندل ششم", "دو اصلاح"),
    27: ("بازگشت", 3, "رد میانه جلسه قبل", "دو کندل پیشین"),
    28: ("شکست", 55, "خروج از فشردگی Bollinger در Keltner", "سه کندل آخر"),
    29: ("پولبک و ادامه", 6, "شکست قله پس از اصلاح موج", "کف یا سقف اصلاح"),
    30: ("پولبک و ادامه", 55, "برگشت MACD از نزدیکی صفر", "دو کندل آخر"),
    31: ("شکست", 17, "شکست کندل با دامنه بیش از دو ATR", "کندل جهش"),
    32: ("شکست", 2, "حفظ گپ و شکست کندل آغاز", "کل جلسه تا تأیید"),
    33: ("پولبک و ادامه", 17, "بازآزمایی شکست ۱۵ دقیقه آغاز", "سایه تأیید"),
    34: ("حجم و VWAP", 4, "اولین پولبک تأییدشده به VWAP", "کندل تماس"),
    35: ("بازگشت", 61, "بازگشت از امتداد دامنه ساعت اول", "سایه تأیید"),
    36: ("بازگشت", 481, "جاروی دامنه ۸ ساعت لندن", "سایه تأیید"),
    37: ("بازگشت", 55, "شکست نوسان ناموفق RSI", "دو کندل آخر"),
    38: ("پولبک و ادامه", 55, "بازگشت Stochastic هم‌جهت EMA50 و شیب آن", "دو کندل آخر"),
    39: ("روند و تقاطع", 55, "تقاطع DI با قدرت افزایشی بالای ۲۵", "سه کندل آخر"),
    40: ("روند و تقاطع", 55, "چرخش Supertrend", "باند و دو کندل آخر"),
    41: ("روند و تقاطع", 55, "چرخش PSAR با شرط قیمت نسبت به EMA50", "SAR و کندل تأیید"),
    42: ("روند و تقاطع", 55, "تقاطع EMA9 و EMA21", "سه کندل آخر"),
    43: ("پولبک و ادامه", 55, "عبور مجدد CCI از آستانه و شکست", "دو کندل آخر"),
    44: ("پولبک و ادامه", 55, "چرخش هیستوگرام در جهت MACD", "سه کندل آخر"),
    45: ("بازگشت", 5, "تغییر رنگ و تثبیت Heikin Ashi", "دو کندل آخر"),
    46: ("ساختار بازار", 7, "تضعیف سه موج و شکست سطح میانی", "Pivot سوم"),
    47: ("ساختار بازار", 5, "شکست مثلث همگرا", "آخرین Pivot مقابل"),
    48: ("بازگشت", 5, "برگشت از دو سایه هم‌سطح و شکست", "دو سایه"),
    49: ("پولبک و ادامه", 5, "حفظ میانه Marubozu و شکست", "کندل تماس"),
    50: ("بازگشت", 4, "شکست حرکت آغاز و عبور از Open", "سه کندل آغاز"),
}

SIGNALS = {
    "close_channel": "شکست ۲۰ قیمت پایانی قبلی",
    "regression_band": "عبور از پیش‌بینی رگرسیون ۲۰ کندلی با دو انحراف باقیمانده",
    "ema_envelope": "عبور از فاصله ۰٫۰۶٪ نسبت به EMA20 قبلی",
    "keltner_gate": "شکست EMA20 با حاشیه ۱٫۵ برابر ATR14 قبلی",
    "rolling_midpoint": "عبور از میانه دامنه ۲۰ کندل قبلی",
    "zscore_return": "بازگشت Z از آستانه منفی یا مثبت ۱٫۵",
    "cci_zero": "عبور CCI20 از صفر",
    "roc_zero": "عبور نرخ تغییر ده‌کندلی از صفر",
    "williams_return": "بازگشت Williams %R14 از منفی ۸۰ یا منفی ۲۰",
    "rsi_center": "عبور RSI14 از ۵۰",
    "trix_zero": "تغییر علامت نرخ تغییر EMA سه‌گانه ۱۲",
    "tsi_zero": "عبور TSI با دوره‌های ۲۵ و ۱۳ از صفر",
    "momentum_accel": "عبور شتاب مومنتوم پنج‌کندلی از صفر",
    "wma_cross": "تقاطع WMA8 و WMA24",
    "hma_cross": "تقاطع Hull9 و Hull26",
    "dema_cross": "تقاطع DEMA10 و DEMA24",
    "kaufman_cross": "عبور قیمت از KAMA با دوره ۱۰ و هموارسازی ۲ و ۳۰",
    "aroon_cross": "تقاطع خطوط Aroon در ۲۵ کندل",
    "vortex_cross": "تقاطع خطوط Vortex در ۱۴ کندل",
    "ultimate_return": "بازگشت Ultimate با دوره‌های ۷، ۱۴ و ۲۸ از ۴۰ یا ۶۰",
}

PROFILE = {
    "close": "تأیید مستقیم در Close",
    "body": "بدنه هم‌جهت حداقل ۶۰٪ دامنه",
    "follow": "بسته‌شدن کندل بعد بیرون سایه محرک",
    "retest": "تماس و تثبیت مجدد در سمت سیگنال طی پنج کندل",
    "trend": "قیمت و شیب SMA20 هم‌جهت با سیگنال",
}
UNITS = {
    "capital": "USD", "commission": "USD/side", "quantity": "واحد دارایی",
    "reward": "R", "rr": "R", "location": "نسبت", "body": "نسبت", "body_ratio": "نسبت",
    "session_start_minute": "دقیقه UTC", "opening_minutes": "دقیقه", "wait": "دقیقه",
    "swing_max_age": "کندل", "atr_factor": "×ATR", "bollinger_deviation": "σ",
    "pip_size": "قیمت/Pip", "tick_size": "قیمت/Tick",
}


@lru_cache
def fields(model, names, axes=()):
    schema = model.model_json_schema()["properties"]
    values = model().model_dump()
    result = {}
    for key in sorted(names):
        spec = schema[key]
        item = spec.get("items", spec.get("anyOf", [spec])[0])
        unit = UNITS.get(key, "کندل" if key.endswith("_bars") else
                         "Pip" if key.endswith("_pips") else "Tick" if key.endswith("_ticks") else "قیمت")
        result[key] = dict(default=values[key], unit=unit, grid=key in axes,
                           nullable="anyOf" in spec, **{k: v for k, v in item.items() if k not in ("title", "default")})
    return result


def grid_summary(config):
    """Report partial incompatibility without changing the submitted package."""
    model = StrategyInput.model_validate(config)
    normalized = model.normalized()
    engine = OptimizationConfig(start=0, end=60, **{k: v for k, v in normalized.items() if k != "strategy"})
    return dict(valid=engine.total, rejected=[], config=normalized)


def inspect_grid(config):
    try:
        return grid_summary(config)
    except ValidationError as error:
        # Validate all axes and the cap before isolating the only cross-axis constraint.
        errors = error.errors(include_input=False, include_context=False, include_url=False)
        if not any("maximum range height" in e["msg"] for e in errors):
            return dict(valid=0, rejected=errors, blocked=True)
        try:
            checked = StrategyInput.model_validate(dict(config, min_range_pips=0))
        except ValidationError as invalid:
            return dict(valid=0, rejected=invalid.errors(include_input=False, include_context=False), blocked=True)
        heights = checked.max_range_pips
        good = [h for h in heights if h >= config["min_range_pips"]]
        rejected = [dict(value=h, axis="max_range_pips", count=checked.total // len(heights),
                         reason="ارتفاع حداکثر از حداقل کمتر است") for h in heights if h not in good]
        count = grid_summary(dict(config, max_range_pips=good))["valid"] if good else 0
        return dict(valid=count, rejected=rejected, blocked=True)


def inventory():
    settings = StrategySettings()
    for key, names in STRATEGY_FIELDS.items():
        spec = CATALOG.get(key)
        number, title = PACK.get(key, (None, key.replace("_", " ").title()))
        condition = ""
        if spec:
            family = "سیگنال " + spec.family.title
            title = spec.title
            logic = SIGNALS[spec.family.key] + " · " + PROFILE[spec.profile]
            warmup = WARMUP + 1 + int(spec.profile in ("follow", "retest"))
            stop = "اکسترمم محرک و تأیید"
        else:
            family, warmup, logic, stop = PACK_RULES[number] if number else BASE[key]
        if number in SESSION or "session_start_minute" in names:
            condition = "از آغاز جلسه " + ("Europe/London" if number == 36 else "UTC")
            if number in (25, 27, 32):
                condition += " و جلسه قبلی"
        if key.startswith("prior_day"):
            condition = "روز معاملاتی قبلی UTC"
        if family == "ساختار بازار":
            condition = "تشکیل و تأیید Pivotهای لازم"
        spike = family == "شکاف P-Gap"
        supported = key == MODE and key in STRATEGIES
        yield dict(id=key, title=title, family=family, logic=logic,
                   base_id=spec.family.key if spec else "p_gap" if spike else key,
                   profile=spec.profile if spec else key if spike else None,
                   detector=type(settings.signal_detector(key)).__name__,
                   parameters=fields(StrategySettings, frozenset(names)),
                   entry=ORDERS[key] + (" روی لبه شکاف" if key == "pullback" else
                                       " اولین قیمت پس از تأیید" if spike else " در Open دقیقه بعد"),
                   sl=stop + ("" if spike or key == MODE else " + یک Tick بیرون مرجع"),
                   tp="ضریب reward از ریسک" + (" یا tp_price دستی" if spike else ""),
                   period="M1", volume=key in VOLUME_STRATEGIES, warmup=warmup, condition=condition,
                   replay=key in ORDERS, backtest=key in ORDERS, optimization=key == MODE,
                   research=supported,
                   reason="" if supported else "Optimization فقط Range Breakout را ارزیابی می‌کند و برای این شناسه StrategyInput تعریف نشده است.")


def coverage(root, job, data):
    raw = verified_snapshot(root, job, data["partitions"]["research"])
    split = data.get("quality_plan", {}).get("oos_start")
    end = day_stamp(date.fromisoformat(split)) if split else None
    longest = streak = volumes = count = 0
    previous = None
    for line in raw.splitlines():
        stamp, _, _, _, _, volume = json.loads(line)
        if end and stamp >= end:
            break
        count += 1
        streak = streak + 1 if previous == stamp-60 else 1
        longest = max(longest, streak)
        previous = stamp
        volumes += int(volume is not None and volume > 0)
    return dict(scope="Training" if end else "Research", count=count, consecutive=longest,
                positive_volume=volumes, version=data.get("data_version"),
                research_sha256=data["partitions"]["research"]["sha256"])


def catalog(root, store, owner, job):
    incoming = store.incoming(owner, job, "strategy_configuration")
    data = incoming[0]["payload"] if incoming else None
    if not incoming:
        # A pinned Dataset can be inspected before handoff, but cannot be selected.
        stage = store.overview(owner, job)["stages"][0]
        data = next((p["payload"] for p in stage["outgoing"] if p["payload"].get("data_version")), None)
    stats = coverage(root, job, data) if data else None
    rows = list(inventory())
    for row in rows:
        issue = ""
        if not stats:
            issue = "Dataset هنوز ارسال نشده است"
        elif data["period"] != "M1" or data["timezone"] != "UTC":
            issue = "نیازمند M1 بسته UTC"
        elif row["volume"] and not stats["positive_volume"]:
            issue = "بدون tick_volume مثبت"
        elif (stats["count"] if row["id"].startswith("prior_day") else stats["consecutive"]) <= row["warmup"]:
            issue = "سابقه برای پیش‌فرض و ورود بعدی کافی نیست"
        if not incoming and not issue:
            issue = "ارسال Dataset به این مرحله لازم است"
        row["data_issue"] = issue
        row["selectable"] = row["research"] and not issue
    return dict(version=1, strategies=rows, snapshot=stats, grid=defaults(),
                axes=fields(StrategyInput, (*AXES, "min_range_pips", "sl_buffer_ticks"), AXES),
                summary=inspect_grid({}))
