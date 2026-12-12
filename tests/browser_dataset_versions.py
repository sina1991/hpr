"""Local Chromium acceptance for proposal, approval and immutable data selection.

PYTHONPATH=.:tests .venv/bin/python tests/browser_dataset_versions.py
"""
import os
import socket
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI
from playwright.sync_api import sync_playwright
import uvicorn

from hpr.historical import create_historical_app, day_stamp


def main():
    os.environ["HPR_REQUIRE_ACCOUNT"] = "1"
    with tempfile.TemporaryDirectory() as directory:
        app = create_historical_app(Path(directory), "/hpr-historical-data")
        history = app.state.historical_pipeline.histories["XAUUSD", "dukascopy"]
        for i in range(19):
            day = date(2024,2,5)+timedelta(days=i)
            rows = [(day_stamp(day)+60*j,2000.,2001.,1999.,2000.5,None,0) for j in range(1440)] if day.weekday()<5 else []
            history.save(rows,[(day.isoformat(),len(rows))])
        outer = FastAPI()
        outer.mount("/hpr-historical-data", app)
        sock = socket.socket()
        sock.bind(("127.0.0.1",0))
        server = uvicorn.Server(uvicorn.Config(outer,log_level="warning"))
        thread = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            url = f"http://127.0.0.1:{sock.getsockname()[1]}/hpr-historical-data/research-pipeline/"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM","/usr/bin/chromium"),args=["--no-sandbox"])
                page = browser.new_page(extra_http_headers={"x-hpr-user":"alice"},viewport={"width":1280,"height":900})
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(url)
                page.locator("#name").fill("Dataset version proposal")
                page.locator("#create button").click()
                page.wait_for_function("document.getElementById('hist-end').value !== ''")
                page.locator("#hist-period").select_option("custom")
                page.locator("#hist-start").fill("2024-02-12")
                page.locator("#hist-end").fill("2024-02-24")
                page.locator("#hist-advanced summary").click()
                page.locator("#hist-version-quality").check()
                page.locator("#hist-oos").fill("2024-02-19")
                page.locator("#hist-holdout-start").fill("2024-02-05")
                page.locator("#hist-holdout-end").fill("2024-02-10")
                page.locator("#hist-preview").click()
                page.get_by_text("تمام روزها قبلاً دریافت شده‌اند؛ دانلود مجدد انجام نمی‌شود.").first.wait_for()
                page.locator("#hist-start-button").click()
                page.get_by_role("button",name="ثبت به‌عنوان نسخهٔ پیشنهادی",exact=True).click()
                page.locator("#versions-list > details").wait_for()
                page.locator("#versions-list summary").first.click()
                activation=page.get_by_role("button",name="تأیید و فعال‌سازی نسخه",exact=True)
                page.once("dialog",lambda dialog:dialog.dismiss())
                activation.click()
                assert activation.is_enabled()
                page.once("dialog",lambda dialog:dialog.accept())
                activation.click()
                page.wait_for_function("document.querySelector('#versions-list summary').textContent.endsWith(' · فعال')")
                page.locator("#name").fill("Pinned dataset research")
                with page.expect_response(lambda response:response.request.method=="POST" and response.url.endswith("/api/jobs")) as created:
                    page.locator("#create button").click()
                new_job=created.value.json()["id"]
                page.wait_for_function("id => document.getElementById('job-id').textContent === 'Job: '+id",arg=new_job)
                page.wait_for_function("[...document.querySelectorAll('#versions-list button')].some(b=>b.textContent==='شروع با همین نسخهٔ ثابت'&&!b.disabled)")
                page.wait_for_function("document.querySelector('#versions-list summary')?.textContent.endsWith(' · فعال')")
                page.locator("#versions-list summary").first.click()
                page.once("dialog",lambda dialog:dialog.accept())
                page.get_by_role("button",name="شروع با همین نسخهٔ ثابت",exact=True).click()
                page.locator("#outgoing").get_by_text("نسخهٔ ثابت داده ·",exact=False).wait_for()
                page.reload()
                page.locator("#outgoing").get_by_text("نسخهٔ ثابت داده ·",exact=False).wait_for()
                assert page.locator("#hist-start-button").is_disabled()
                for width in (390,1280):
                    page.set_viewport_size({"width":width,"height":900})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.get_by_role("button",name="ارسال به Strategy Configuration",exact=True).click()
                page.wait_for_url("**/stages/strategy_configuration?job=*")
                page.locator("#incoming").get_by_text("نسخهٔ ثابت داده ·",exact=False).wait_for()
                from hpr.strategy_settings import STRATEGY_FIELDS
                page.locator("#catalog-list article").first.wait_for()
                assert page.locator("#catalog-list article").count()==len(STRATEGY_FIELDS)
                for width in (390,1280):
                    page.set_viewport_size({"width":width,"height":900})
                    page.locator("#catalog-mode").select_option("volume")
                    assert page.locator("#catalog-list article").count()==2
                    assert "بدون tick_volume مثبت" in page.locator("#catalog-list").inner_text()
                    page.locator("#catalog-mode").select_option("single")
                    assert page.locator("#catalog-list article").count()==len(STRATEGY_FIELDS)-1
                    page.locator("#catalog-family").select_option("شکست")
                    page.locator("#catalog-mode").select_option("selectable")
                    assert page.locator("#catalog-list article").count()==1
                    page.locator("#catalog-list summary").click()
                    assert "range_bars" in page.locator("#catalog-list").inner_text()
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.locator("#catalog-list button").click()
                    page.locator("#grid-inspect").click()
                    page.locator("#grid-result").get_by_text("۱٬۵۸۴",exact=False).wait_for()
                    page.locator("#catalog-family").select_option("")
                page.locator("#batch > summary").click()
                page.locator("#bsuite").click()
                page.locator("#bout").get_by_text("154 شناسه", exact=False).wait_for()
                page.get_by_role("button", name="گزارش پوشش استراتژی‌ها").click()
                page.locator("#bout > pre").get_by_text("skipped", exact=False).wait_for()
                page.locator("#bitems input").first.check()
                page.locator("#bpreview").click()
                page.locator("#bout button").first.click(timeout=8000)
                page.get_by_text("اجرا / ادامه",exact=True).click()
                page.locator("#bout strong").filter(has_text="completed").wait_for(timeout=15000)
                page.get_by_role("button",name="ایجنت پژوهش و گزارش جامع").click()
                page.get_by_text("پایداری و رتبه‌بندی",exact=True).wait_for()
                page.get_by_role("button",name="گزارش مقایسه OOS").click()
                page.get_by_role("button",name="انتخاب و قفل جفت‌ها از Training").click()
                page.locator("#bout section").get_by_text("Select group A",exact=False).wait_for()
                for width in (390,1280):
                    page.set_viewport_size({"width":width,"height":900})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.locator("#batch").screenshot(path=f"/tmp/batch-{width}.png")
                page.locator("#batch > summary").click()
                page.locator("#strat-min_range_pips").fill("250")
                page.locator("#grid-inspect").click()
                page.locator("#grid-result").get_by_text("528",exact=False).wait_for()
                page.locator("#strategy-reset").click()
                page.locator("#trend-on").check()
                page.locator("#trend-pair").click()
                assert "3168" in page.locator("#strategy-formula").inner_text()
                page.locator("#strategy-reset").click()
                page.locator("#trend-on").check()
                assert page.locator("#trend-M1").is_checked()
                for method in "BCE":
                    page.locator("#trend-"+method).check()
                assert "131472" in page.locator("#strategy-formula").inner_text()
                for key,value in dict(range_bars="5",max_range_pips="200",breakout_pips="0",body_ratio="50",rr="2").items():
                    page.locator("#strat-"+key).fill(value)
                page.locator("#trend-M15").check()
                page.locator("#trend-neutral").select_option("allow")
                assert "165" in page.locator("#strategy-formula").inner_text()
                for width in (390,1280):
                    page.set_viewport_size({"width":width,"height":900})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#strategy-preview").click()
                page.locator("#strategy-preview-result .strategy-table").wait_for()
                page.locator("#strategy-save").click()
                page.get_by_role("button",name="ارسال به Backtest Quality & Execution").wait_for()
                page.reload()
                page.locator("#trend-panel").wait_for()
                assert page.locator("#trend-M15").is_checked()
                assert page.locator("#trend-neutral").input_value()=="allow"
                assert "165" in page.locator("#strategy-formula").inner_text()
                assert not errors,errors
                browser.close()
                print("Dataset versions browser acceptance passed: proposal, cancel/confirm activation, pin, reload, handoff, 390/1280px, no JS errors")
        finally:
            server.should_exit=True
            thread.join(timeout=10)
            sock.close()


if __name__ == "__main__":
    main()
