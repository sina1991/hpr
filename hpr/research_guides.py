"""Dashboard and offline guide for the executable research catalog."""

from base64 import b64encode
from functools import lru_cache
from html import escape, unescape
import json
import re
from pathlib import Path

from .backtest.research_catalog import CATALOG, FAMILIES, PROFILES


@lru_cache(maxsize=1)
def examples():
    path = Path(__file__).with_name("dashboard_assets") / "research-examples.json"
    return json.loads(path.read_text(encoding="utf-8"))


def example_prices(kind):
    data = examples()
    sample = data["examples"][kind]
    entry_index = sample["confirm"] + 1
    entry = data["candles"][entry_index][0]
    side = 1 if sample["direction"] == "bull" else -1
    stop = sample["stop_reference"] - .01 * side
    return entry, stop, entry + 2 * (entry-stop)


def chart(kind):
    sample = examples()["examples"][kind]
    entry,stop,target = example_prices(kind)
    confirm,trigger = sample["confirm"],sample["trigger"]
    first = trigger - 5
    candles = examples()["candles"][first:confirm+2]
    prices = [entry,stop,target] + [p for _,h,l,_ in candles for p in (h,l)]
    low,high = min(prices),max(prices)
    margin = (high-low)*.12
    low -= margin
    high += margin
    def y(price):
        return 64+202*(high-price)/(high-low)
    def x(index):
        return 44+(index-first+.5)*560/len(candles)

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="800" height="321" viewBox="0 0 800 321"'
             f' role="img" aria-labelledby="guide-title-{kind}">',
             f'<title id="guide-title-{kind}">{escape(CATALOG[kind].title)} — synthetic XAU/USD M1</title>',
             '<rect width="800" height="321" fill="#101827" rx="12"/>',
             f'<text x="25" y="34" fill="#fff" font-family="sans-serif" font-size="21">{escape(CATALOG[kind].title)}</text>',
             '<text x="25" y="54" fill="#b9c9de" font-family="sans-serif" font-size="12">XAU/USD · M1 · Synthetic data · Default settings</text>',
             '<g font-family="sans-serif" font-size="12">']
    for i in range(5):
        price = low+(high-low)*i/4
        yy = y(price)
        parts.append(f'<path d="M37 {yy:.2f}H606" stroke="#304058"/>'
                     f'<text x="17" y="{yy-3:.2f}" fill="#b9c9de">{price:.2f}</text>')
    width = min(24, 250/len(candles))
    for index,(op,h,l,close) in enumerate(candles,first):
        xx = x(index)
        color = "#35d6aa" if close>=op else "#ff8293"
        parts.append(f'<path d="M{xx:.2f} {y(h):.2f}V{y(l):.2f}" stroke="{color}" stroke-width="2"/>'
                     f'<rect x="{xx-width/2:.2f}" y="{y(max(op,close)):.2f}" width="{width:.2f}"'
                     f' height="{max(1,abs(y(op)-y(close))):.2f}" fill="{color}"/>')
    for index in {trigger,confirm}:
        xx,yy = x(index),y(candles[index-first][3])
        parts.append(f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="5" fill="#fbbf24"/>')
    label = "Trigger &amp; confirm" if trigger==confirm else "Trigger"
    parts.append(f'<text x="{x(trigger):.2f}" y="290" text-anchor="middle" fill="#fbbf24">{label}</text>')
    if trigger!=confirm:
        parts.append(f'<text x="{x(confirm):.2f}" y="308" text-anchor="middle" fill="#fbbf24">Confirm</text>')
    levels = sorted([(entry,"Entry","#e6eefb"),(stop,"SL","#ff8293"),(target,"TP · 2R","#69adff")],
                    key=lambda level: y(level[0]))
    previous = 62
    for price,label,color in levels:
        yy = y(price)
        text_y = max(previous+15,yy+4)
        previous = text_y
        parts.append(f'<path d="M{x(confirm+1):.2f} {yy:.2f}H609L630 {text_y-4:.2f}"'
                     f' stroke="{color}" fill="none" stroke-dasharray="4 3"/>'
                     f'<text x="637" y="{text_y:.2f}" fill="{color}">{label} {price:.2f}</text>')
    parts.append(f'<text x="650" y="291" fill="#fff">{sample["direction"].upper()} · next open</text></g></svg>')
    return "".join(parts)


@lru_cache(maxsize=1)
def existing_guides():
    """Read names and illustrations from the same template used by strategy tabs."""
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    titles = dict(re.findall(r'data-strategy="([^"]+)">([^<]+)</button>', template))
    guides = []
    for kind, body in re.findall(r'data-strategy-guide="([^"]+)"[^>]*>(.*?)</details>', template, re.S):
        picture = re.search(r'<img src="research/assets/([a-z0-9-]+[.]png)"', body)
        caption = re.search(r'<figcaption>(.*?)</figcaption>', body, re.S)
        if picture is None or caption is None or kind not in titles:
            raise ValueError(f"Incomplete visual guide for {kind}")
        guides.append((kind, unescape(titles[kind]), picture[1], unescape(caption[1])))
    return guides


def existing_catalog_groups(offline):
    groups = []
    guides = existing_guides()
    for start in range(0, len(guides), 12):
        batch = guides[start:start+12]
        entries = []
        for kind,title,filename,caption in batch:
            src = f"research/assets/{filename}"
            if offline:
                content = (Path(__file__).with_name("dashboard_assets") / filename).read_bytes()
                src = "data:image/png;base64," + b64encode(content).decode("ascii")
            image = f'<img src="{src}" loading="lazy" alt="{escape(title, quote=True)}">'
            if not offline:
                image = f'<a href="{src}" target="_blank" rel="noopener">{image}</a>'
            entries.append(f'<article id="{kind}"><h3 dir="auto">{escape(title)}</h3>'
                           f'{image}<p dir="auto">{escape(caption)}</p></article>')
        group_id = f"existing-{start//12+1}"
        label = f"استراتژی‌های قبلی · بخش {start//12+1}"
        groups.append((group_id, label, f'<div class="examples">{"".join(entries)}</div>'))
    return groups


def render_catalog(offline=False, base_path="/"):
    groups = existing_catalog_groups(offline)
    for family in FAMILIES:
        entries = []
        for kind,spec in CATALOG.items():
            if spec.family != family:
                continue
            title,rule = PROFILES[spec.profile]
            image = chart(kind) if offline else (
                f'<img loading="lazy" src="research/strategy-guides/{kind}.svg" alt="{escape(spec.title)}">')
            entries.append(f'<article id="{kind}"><h3 dir="ltr">{spec.number}. {escape(title)}</h3>'
                           f'{image}<p dir="ltr">{escape(rule)}</p></article>')
        groups.append((family.key, family.title,
                       f'<p dir="ltr">{escape(family.rule)}</p><div class="examples">{"".join(entries)}</div>'))
    options = "".join(f'<option value="{key}">{escape(label)}</option>' for key,label,_ in groups)
    sections = "".join(f'<details id="{key}"><summary dir="auto">{escape(label)}</summary>{body}</details>'
                       for key,label,body in groups)
    count = len(CATALOG) + len(existing_guides())
    back = '' if offline else '<p><a href=".">بازگشت به داشبورد</a></p>'
    return f'''<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<base href="{escape(base_path, quote=True)}">
<title>راهنمای کندلی HPR</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#0b1220;color:#e5edf9;font:16px/1.6 system-ui}}
main{{margin:auto;max-width:1380px;padding:20px}}h1{{line-height:1.3}}a{{color:#80bdff}}
select,button,input{{font:inherit;background:#18263f;color:#fff;padding:6px;border:1px solid #536682;border-radius:6px}}
details{{padding:14px;background:#131f32;margin:10px 0;border-radius:9px}}summary{{cursor:pointer;font-weight:bold}}
.examples{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:15px}}
[hidden]{{display:none!important}}article{{min-width:0}}img,svg{{width:100%;height:auto;display:block}}
article p,details p{{color:#b9c9de}}article h3{{margin-bottom:5px}}
</style><main data-guide-count="{count}"><h1>راهنمای کندلی کامل HPR</h1>{back}
<p>{count} راهنمای تصویری استراتژی و پیکربندی، با نمودارهای فرضی و توضیح قواعد هر مورد.</p>
<label>خانوادهٔ استراتژی <select id="family"><option value="">انتخاب خانواده</option>{options}</select></label>
<label> جست‌وجو <input id="query" type="search" placeholder="نام یا شمارهٔ استراتژی"></label>
<p id="no-results" role="status" hidden>راهنمایی پیدا نشد.</p>
{sections}</main>
<script>
const field=document.getElementById('query');
const groups=[...document.querySelectorAll('main>details')];
function filter() {{
  const term=field.value.trim().toLowerCase().replace(/[۰-۹٠-٩]/g,d=>String(d.charCodeAt(0)&15));
  let found=false;
  for(const group of groups){{
    const articles=[...group.querySelectorAll('article')];
    for(const entry of articles)entry.hidden=!!term&&!entry.textContent.toLowerCase().includes(term);
    group.hidden=articles.every(entry=>entry.hidden);
    if(!group.hidden){{found=true;if(term)group.open=true;}}
  }}
  document.getElementById('no-results').hidden=found;
}}
field.addEventListener('input',filter);
document.getElementById('family').addEventListener('change',e=>{{
  field.value='';filter();
  const item=document.getElementById(e.target.value);
  if(item){{item.open=true;item.scrollIntoView();}}
}});
</script></html>'''


@lru_cache(maxsize=1)
def dashboard_fragments():
    options, panels, tabs, guides, metadata = [], [], [], [], {}
    controls = {"exec": [], "display": []}
    for family in FAMILIES:
        family_options = []
        checks = {"exec": [], "display": []}
        for kind,spec in CATALOG.items():
            if spec.family != family:
                continue
            title = escape(spec.title)
            family_options.append(f'<option value="{kind}">{title}</option>')
            tabs.append(f'<button hidden type="button" role="tab" id="tab-{kind}" aria-controls="panel-{kind}"'
                        f' aria-selected="false" tabindex="-1" data-strategy="{kind}" data-research-tab>{title}</button>')
            panels.append(f'<div id="panel-{kind}" class="strategy-panel" role="tabpanel" aria-labelledby="tab-{kind}" hidden></div>')
            for prefix in checks:
                checked = " checked" if prefix=="display" else ""
                checks[prefix].append(f'<label><input id="{prefix}{kind}" type="checkbox" data-chart-preference{checked}>{title}</label>')
            guides.append(f'<details class="strategy-guide" data-strategy-guide="{kind}" hidden>'
                          '<summary>راهنمای تصویری این استراتژی</summary>'
                          f'<figure><a href="research/strategy-guides/{kind}.svg" target="_blank" rel="noopener">'
                          f'<img src="research/strategy-guides/{kind}.svg" loading="lazy" alt="{title}"></a>'
                          f'<figcaption dir="ltr">{escape(family.rule)} {escape(PROFILES[spec.profile][1])}'
                          '</figcaption></figure></details>')
            metadata[kind] = {"title": spec.title}
        options.append(f'<optgroup label="{escape(family.title, quote=True)}">{"".join(family_options)}</optgroup>')
        for prefix in checks:
            controls[prefix].append(f'<details><summary>{escape(family.title)}</summary>'
                                    f'<div class="settings-toggles">{"".join(checks[prefix])}</div></details>')
    selector = ('<div class="research-catalog-picker"><label>استراتژی‌های ۵۱ تا ۱۵۰ '
                '<select id="researchCatalogPicker"><option value="">انتخاب استراتژی</option>'
                f'{"".join(options)}</select></label>'
                '<a href="research/strategy-guides">راهنمای تصویری همهٔ استراتژی‌ها</a></div>')
    return {
        "picker": selector, "options": "".join(options), "tabs": "".join(tabs),
        "panels": "".join(panels), "guides": "".join(guides),
        "exec": "".join(controls["exec"]), "display": "".join(controls["display"]),
        "metadata": json.dumps(metadata, ensure_ascii=True),
    }


def dashboard_catalog(page):
    for name,value in dashboard_fragments().items():
        page = page.replace(f"<!-- research:{name} -->",value)
    return page
