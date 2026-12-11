"""Optional Chromium smoke test. Requires playwright and Chromium executable."""
import os
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import socket
import tempfile
import threading
import time

from fastapi import FastAPI
import uvicorn
from playwright.sync_api import sync_playwright

from hpr.historical import create_historical_app, day_stamp


def main():
    os.environ["HPR_REQUIRE_ACCOUNT"] = "1"
    with tempfile.TemporaryDirectory() as root:
        historical = create_historical_app(Path(root), "/hpr-historical-data")
        outer = FastAPI()
        outer.mount("/hpr-historical-data", historical)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(outer, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            url = f"http://127.0.0.1:{port}/hpr-historical-data/research-pipeline/"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"])
                page = browser.new_page(extra_http_headers={"x-hpr-user":"alice"}, viewport={"width":390,"height":844})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.locator("#stages a").first.wait_for()
                assert page.locator("#stages a").count() == 10
                page.locator("#name").fill("Browser smoke")
                page.locator("#create button").click()
                page.locator("#stage").wait_for()
                assert "هنوز بسته‌ای وجود ندارد" in page.locator("#incoming").inner_text()
                job = page.locator("#jobs").input_value()
                history=historical.state.historical_pipeline.histories["XAUUSD","dukascopy"]
                start=date(2024,1,15)
                for i in range(10):
                    day=start+timedelta(days=i)
                    rows=[(day_stamp(day)+60*j,2000.,2001.,1999.,2000.5,None,0) for j in range(1440)] if day.weekday()<5 else []
                    history.save(rows,[(day.isoformat(),len(rows))])
                # Wait until preset dates have loaded, then choose exact cached range.
                page.wait_for_function("document.getElementById('hist-end').value !== ''")
                page.locator("#hist-holdout").uncheck()
                page.locator("#hist-period").select_option("custom")
                page.locator("#hist-start").fill("2024-01-15")
                page.locator("#hist-end").fill("2024-01-25")
                page.locator("#hist-preview").click()
                page.get_by_text("تمام روزها قبلاً دریافت شده‌اند؛ دانلود مجدد انجام نمی‌شود.").wait_for()
                page.locator("#hist-start-button").click()
                page.get_by_role("button",name="ارسال به Strategy Configuration").wait_for()
                page.locator("#hist-start-button").click()
                page.get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                package=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][0]["outgoing"][0]
                assert package["payload"]["partitions"]["research"]["count"]==11520
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Strategy Configuration").click()
                page.wait_for_url("**/stages/strategy_configuration?job=*")
                page.locator("#incoming .package").wait_for()
                assert package["id"] in page.locator("#incoming").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                # Stage 3 receives the actual Dataset; no backtest engine is run.
                page.wait_for_function("document.getElementById('strategy-formula').textContent.includes('1584')")
                assert page.locator("#strategy-save").is_disabled()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#strategy-preview").click()
                page.locator("#strategy-preview-result .strategy-table").wait_for()
                assert page.locator("#strategy-preview-result tbody tr, #strategy-preview-result table > tr").count() >= 5
                page.locator("#strat-rr").fill("2")
                assert page.locator("#strategy-save").is_disabled()
                assert "144" in page.locator("#strategy-formula").inner_text()
                page.locator("#strategy-reset").click()
                assert "1584" in page.locator("#strategy-formula").inner_text()
                page.locator("#strategy-preview").click()
                page.locator("#strategy-save").click()
                page.get_by_role("button",name="ارسال به Backtest Quality & Execution").wait_for()
                page.locator("#strategy-save").click()
                page.locator("#strategy-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                strategy=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][1]["outgoing"][0]
                assert strategy["payload"]["grid"]["combination_count"]==1584
                assert strategy["decision"]=="not_evaluated"
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Backtest Quality & Execution").click()
                page.wait_for_url("**/stages/backtest_quality?job=*")
                page.locator("#incoming .package").wait_for()
                assert strategy["id"] in page.locator("#incoming").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                # Stage 4: independent configuration and quality, no backtest.
                page.wait_for_function("document.getElementById('execution-formula').textContent.includes('3168')")
                assert page.locator("#execution-save").is_disabled()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#exec-mode-fixed_volume").check()
                assert "4752" in page.locator("#execution-formula").inner_text()
                page.locator("#execution-reset").click()
                assert "3168" in page.locator("#execution-formula").inner_text()
                page.locator("#exec-min_candles").fill("20000")
                page.locator("#execution-preview").click()
                page.get_by_text("داده ناکافی؛ مجاز به Optimization نیست",exact=True).wait_for()
                page.locator("#execution-reset").click()
                page.locator("#execution-preview").click()
                page.get_by_text("کنترل کیفیت محیط اجرا موفق",exact=True).wait_for()
                page.locator("#execution-save").click()
                page.get_by_role("button",name="ارسال به Optimization",exact=True).wait_for()
                page.locator("#execution-save").click()
                page.locator("#execution-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                execution=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][2]["outgoing"][0]
                assert execution["payload"]["grid"]["execution_combinations"]==3168 and execution["decision"]=="passed"
                assert execution["payload"]["evaluation"]=="not_run"
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Optimization",exact=True).click()
                page.wait_for_url("**/stages/optimization?job=*")
                page.locator("#incoming .package").wait_for()
                assert execution["id"] in page.locator("#incoming").inner_text()
                page.locator("#opt-start").click()
                page.get_by_role("button",name="ارسال به Advanced Scenario Selection",exact=True).wait_for(timeout=180000)
                page.locator("#opt-table tr").nth(1).wait_for()
                page.locator("#opt-table input").first.check()
                page.locator("#opt-curves svg").wait_for()
                page.locator("#opt-start").click()
                page.locator("#opt-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                page.locator("#opt-json").wait_for()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                opt=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][3]["outgoing"][0]
                assert opt["payload"]["results"]["count"]==3168
                page.reload()
                page.get_by_role("button",name="ارسال به Advanced Scenario Selection",exact=True).click()
                page.wait_for_url("**/stages/scenario_selection?job=*")
                page.locator("#incoming .package").wait_for()
                assert opt["id"] in page.locator("#incoming").inner_text()
                assert not errors, errors
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                browser.close()
            print("Research pipeline browser: prefixed routes, job creation, 10 stages, cached data preview, duplicate request, real snapshot, 1584 strategy combinations, preview/edit/reset/save/duplicate, stage 4 quality pass/fail, 3168 execution combinations, duplicate, stage 5 exhaustive 3168, curves, duplicate and stage 6 handoff, mobile and desktop passed.")
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    main()
