"""Historical mode of the shared HPR research dashboard."""
from html import escape


def historical_page(page, history, base):
    symbol = history.symbol
    source = history.source
    root = escape(base.rstrip("/") + "/", quote=True)
    panel = f'''<section class="panel" id="historicalPanel" data-market="{symbol}" data-source="{source}" data-root="{root}">
<h2>HPR Historical Data</h2>

<div class="replay-fields">
<label>بازار<select id="historicalMarket"><option value="XAUUSD">XAUUSD · Gold</option><option value="EURUSD">EURUSD</option></select></label>
<label>منبع<select id="historicalSource"><option value="dukascopy">Dukascopy · BID</option><option value="forexsb">ForexSB · M1</option><option value="csv">CSV Upload</option></select></label>
<label>بازه<select id="historicalMonths"><option value="1">یک ماه</option><option value="3" selected>سه ماه</option><option value="4">چهار ماه (Final Validation)</option></select></label>
<label>تایم‌فریم <strong dir="ltr">M1</strong></label></div>
<div class="actions"><button type="button" id="historicalLoad">دریافت داده</button><button type="button" id="historicalResume" hidden>ادامه دریافت روزهای باقیمانده</button><button type="button" id="historicalSelect">انتخاب بازه از دادهٔ موجود</button></div>
<div id="historicalCsv" hidden><label>فایل M1 مربوط به بازار انتخاب‌شده (UTC)<input id="historicalFile" type="file" accept=".csv,text/csv"></label><label><input id="historicalConfirm" type="checkbox">نماد، M1 و UTC بودن فایل را بررسی کردم.</label><button type="button" id="historicalImport">بارگذاری CSV</button></div>
<p id="historicalInfo" role="status">در حال بررسی داده...</p><progress id="historicalProgress" hidden></progress><p id="historicalRetry" role="status" hidden></p>
<p id="historicalHandoff" class="green" role="status" hidden><span id="historicalHandoffText"></span> <a href="historical/optimization">ورود به Optimization</a></p>
<small>دادهٔ تاریخی M1 مستقل · بدون Tick Data؛ ترتیب قیمت داخل کندل ممکن است نامعلوم بماند. Replay حداکثر هفت روز. قیمت Bid با هزینه‌های تنظیم‌شدهٔ هر استراتژی شبیه‌سازی می‌شود.</small>
<details><summary>مقایسهٔ همهٔ استراتژی‌ها</summary><button id="historicalCompare" type="button">اجرای رتبه‌بندی همه</button><span id="historicalCompareStatus" role="status"></span><div class="scroll"><table id="historicalRank"></table></div><button id="historicalCompareExport" type="button" disabled>خروجی JSON رتبه‌بندی</button></details>
</section>'''
    page = page.replace('<body>', f'<body data-historical="true" data-symbol="{symbol}">', 1)
    page = page.replace('HPR / Gold Research', 'HPR Historical Data').replace('HPR Research</title>', 'HPR Historical Data</title>')
    source_label = {"dukascopy": "Dukascopy BID", "forexsb": "ForexSB", "csv": "CSV"}[source]
    page = page.replace('XAUUSD · M1 · چارت زنده از Collector؛ دادهٔ پژوهش از کپی آزمایشی', f'{symbol} · M1 · {source_label} · UTC')
    page = page.replace('</header>', f'</header><nav class="historical-nav" aria-label="Historical Data navigation"><strong>HPR Historical Data</strong><a href="historical/optimization">Optimization · Range Breakout →</a><a href="{root}research-pipeline/">Research Pipeline · گردش پژوهش</a></nav>' + panel, 1)
    page = page.replace('XAUUSD · <span', f'{symbol} · <span').replace('نمودار کندل‌های طلا', 'نمودار کندل‌های تاریخی')
    page = page.replace('id="chartLive">زنده', 'id="chartLive">آخرین دادهٔ تاریخی')
    page = page.replace('<option value="hybrid">ترکیبی · 10s + M1</option>', '').replace('<option value="samples">نمونه‌های 10s</option>', '')
    page = page.replace('id="replayMode" data-chart-preference', 'id="replayMode"')
    page = page.replace('منبع «نمونه‌های 10s» فقط برای Replay است. Range Breakout و Backtest از M1 یا حالت ترکیبی استفاده می‌کنند.', 'منبع تاریخی M1 · بازپخش بدون نمونه‌های 10s.')
    page = page.replace('id="live" type=', 'id="live" hidden type=').replace('id="stop" type=', 'id="stop" hidden type=')
    page = page.replace('چارت زنده', 'چارت تاریخی').replace('قیمت جاری', 'آخرین قیمت تاریخی')
    page = page.replace('تحقیق آزمایشی؛ بدون اتصال به بروکر. Live از نوع Shadow Replay است و اصلاح داده‌های گذشته می‌تواند نتایج را تغییر دهد.', 'بک‌تست تاریخی · نتایج فرضی · بدون اتصال به بروکر.')
    return page.replace('</body>', '<script src="research/assets/historical.js" defer></script></body>', 1)
