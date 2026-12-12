"""Optional Chromium smoke test. Requires playwright and Chromium executable."""
import os
import re
import subprocess
import sys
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
            subprocess.run([sys.executable, "scripts/verify-hpr-research-pipeline.py",
                            "--port", str(port), "--prefix", "/hpr-historical-data"], check=True)
            gateway_file = os.environ.get("HPR_TEST_GATEWAY")
            if gateway_file:
                gateway_path = Path(gateway_file).resolve()
                registry = str(gateway_path.with_name("registry.py"))
                catalog = str(Path(root) / "projects.sqlite3")
                generated = Path(root) / "gateway"
                subprocess.run([sys.executable, registry, "--db", catalog, "init"], check=True)
                subprocess.run([sys.executable, registry, "--db", catalog, "register", "hpr-historical-data",
                                "HPR Historical Data", "https://example.test/hpr-historical-data/"], check=True)
                subprocess.run([sys.executable, str(gateway_path), "--db", catalog, "--domain",
                                "example.test", "--output", str(generated)], check=True)
                portal = (generated / "projects.html").read_text()
                links = re.findall(r'href="https://example.test(/hpr-historical-data/research-pipeline/stages/[^"]+)"', portal)
                from hpr.research_pipeline.stages import STAGES
                assert links == ["/hpr-historical-data/research-pipeline/stages/" + stage.id for stage in STAGES]
            url = f"http://127.0.0.1:{port}/hpr-historical-data/research-pipeline/"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"])
                page = browser.new_page(extra_http_headers={"x-hpr-user":"alice"}, viewport={"width":390,"height":844})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.locator("#stages a").first.wait_for()
                assert page.locator("#stages a").count() == 10
                assert page.locator("#stages a").first.inner_text().startswith("02 ·")
                assert page.get_by_role("link", name="Projects", exact=True).get_attribute("href") == "/projects/"
                page.locator("#name").fill("Browser smoke")
                page.locator("#create button").click()
                page.locator("#stage").wait_for()
                assert "هنوز بسته‌ای وجود ندارد" in page.locator("#incoming").inner_text()
                job = page.locator("#jobs").input_value()
                history=historical.state.historical_pipeline.histories["XAUUSD","dukascopy"]
                start=date(2024,2,12)
                for i in range(10):
                    day=start+timedelta(days=i)
                    rows=[(day_stamp(day)+60*j,2000.,2001.,1999.,2000.5,None,0) for j in range(1440)] if day.weekday()<5 else []
                    history.save(rows,[(day.isoformat(),len(rows))])
                # Wait until preset dates have loaded, then choose exact cached range.
                page.wait_for_function("document.getElementById('hist-end').value !== ''")
                assert page.locator("#hist-advanced").get_attribute("open") is None
                assert not page.locator("#hist-start").is_visible()
                assert page.locator("#hist-date-summary").inner_text() != "—"
                page.locator("#hist-advanced summary").click()
                page.locator("#hist-holdout").uncheck()
                assert page.locator("#hist-holdout-summary").inner_text() == "رزرو غیرفعال"
                page.locator("#hist-advanced summary").click()
                page.locator("#hist-period").select_option("custom")
                page.locator("#hist-start").fill("2024-02-12")
                page.locator("#hist-end").fill("2024-02-22")
                assert page.locator("#hist-date-summary").inner_text() == "2024-02-12 → 2024-02-21"
                page.locator("#hist-preview").click()
                page.get_by_text("تمام روزها قبلاً دریافت شده‌اند؛ دانلود مجدد انجام نمی‌شود.").wait_for()
                page.locator("#hist-start-button").click()
                page.get_by_role("button",name="ارسال به Strategy Configuration").wait_for()
                page.locator("#hist-start-button").click()
                page.get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                package=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][0]["outgoing"][0]
                assert package["payload"]["partitions"]["research"]["count"]==11520
                assert page.locator("#hist-preview-result").inner_text() == ""
                assert page.locator("#run-history").get_attribute("open") is None
                page.locator("#outgoing").get_by_role("button", name="بایگانی", exact=True).click()
                archive=page.locator('#outgoing details[data-group="archive"]')
                archive.wait_for()
                assert page.get_by_role("button",name="ارسال به Strategy Configuration").count() == 0
                archive.locator("summary").click()
                archive.get_by_role("button",name="بازگردانی").click()
                page.get_by_role("button",name="ارسال به Strategy Configuration").wait_for()

                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Strategy Configuration").click()
                page.wait_for_url("**/stages/strategy_configuration?job=*")
                page.locator("#incoming .package").wait_for()
                page.locator("#incoming").get_by_text("مشخصات فنی بسته",exact=True).click()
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
                page.locator("#incoming").get_by_text("مشخصات فنی بسته",exact=True).click()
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
                quality=page.locator("#exec-min_candles").locator("xpath=ancestor::details")
                assert not page.locator("#exec-min_candles").is_visible()
                quality.locator("summary").click()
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
                page.locator("#incoming").get_by_text("مشخصات فنی بسته",exact=True).click()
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
                page.locator("#incoming").get_by_text("مشخصات فنی بسته",exact=True).click()
                assert opt["id"] in page.locator("#incoming").inner_text()
                page.locator("#sel-methods input").last.wait_for(state="attached")
                assert not page.locator("#sel-methods input").last.is_visible()
                page.locator("#sel-form").get_by_text("روش‌های رتبه‌بندی",exact=True).click()
                assert page.locator("#sel-methods input:checked").count()==20
                page.locator("#sel-none").click()
                assert page.locator("#sel-methods input:checked").count()==0
                page.locator("#sel-all").click()
                assert page.locator("#sel-methods input:checked").count()==20
                page.locator("#sel-start").click()
                page.get_by_role("button",name="ارسال به Final Report",exact=True).wait_for(timeout=60000)
                page.locator("#sel-table tr").first.wait_for()
                assert "0 / 0" in page.locator("#sel-page").inner_text()
                page.locator("#sel-view").select_option("pareto")
                page.locator("#sel-start").click()
                page.locator("#sel-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                selection=historical.state.research_pipeline.overview(sha256(b"alice").hexdigest(),job)["stages"][4]["outgoing"][0]
                assert selection["decision"]=="no_qualified_strategy"
                assert selection["payload"]["total"]==3168
                page.reload()
                page.get_by_role("button",name="ارسال به Final Report",exact=True).click()
                page.wait_for_url("**/stages/final_report?job=*")
                page.locator("#incoming .package").wait_for()
                page.locator("#incoming").get_by_text("مشخصات فنی بسته",exact=True).click()
                assert selection["id"] in page.locator("#incoming").inner_text()
                # A second, small real-backtest fixture exercises non-empty candidate and cost views.
                from fastapi.testclient import TestClient
                from test_pipeline_optimization import setup as opt_setup, start as opt_start, wait as opt_wait
                from test_pipeline_execution import ALICE, PREFIX, handoff
                client=TestClient(historical)
                job2=client.post(PREFIX+"/jobs",json={"name":"Selection positive fixture"},headers=ALICE).json()["id"]
                opt_setup((Path(root),historical,client,job2),"winning",config_overrides={"min_weekdays":1})
                opt_start(client,job2)
                result=opt_wait(client,job2)["outgoing"][0]
                assert handoff(client,job2,result["id"],"scenario_selection").status_code==200
                page.goto(url+"stages/scenario_selection?job="+job2)
                page.locator("#sel-methods input").last.wait_for(state="attached")
                page.locator("#sel-min_trades").fill("1")
                page.locator("#sel-min_pf").fill("0")
                page.locator("#sel-max_drawdown_pct").fill("100000")
                page.locator("#sel-profitable_only").uncheck()
                page.locator("#sel-start").click()
                page.get_by_role("button",name="ارسال به Out-of-Sample",exact=True).wait_for(timeout=60000)
                page.locator("#sel-table tr").nth(1).wait_for()
                page.locator("#sel-view").select_option("cost")
                page.locator("#sel-view-mode").select_option("initial_risk")
                page.locator("#sel-table button").first.click()
                page.locator("#sel-detail pre").wait_for()
                assert '"profiles"' in page.locator("#sel-detail pre").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.get_by_role("button",name="ارسال به Out-of-Sample",exact=True).click()
                page.wait_for_url("**/stages/oos?job=*")
                page.locator("#incoming .package").wait_for()
                page.locator("#oos-form").wait_for()
                page.locator("#oos-min_trades").fill("1")
                page.locator("#oos-min_pf").fill("0")
                page.locator("#oos-max_drawdown_pct").fill("100000")
                page.locator("#oos-start").click()
                page.get_by_role("button",name="ارسال به Robustness",exact=True).wait_for(timeout=60000)
                assert page.locator("#oos-min_trades").is_disabled()
                page.locator("#oos-table tr").nth(1).wait_for()
                page.locator("#oos-table button").first.click()
                page.locator("#oos-detail svg").nth(1).wait_for()
                page.locator("#oos-view").select_option("passed")
                page.locator("#oos-method").select_option("profit")
                page.locator("#oos-start").click()
                page.locator("#oos-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Robustness",exact=True).click()
                page.wait_for_url("**/stages/robustness?job=*")
                page.locator("#incoming .package").wait_for()
                page.locator("#rob-form").wait_for()
                settings={"min_cost_retention_pct":0,"max_stress_dd_pct":100000,"min_neighbor_pass_pct":0,"min_neighbor_retention_pct":0,"train_days":2,"test_days":2,"min_folds":1,"min_fold_trades":1,"min_fold_pass_pct":0,"mc_paths":20,"mc_min_trades":1,"mc_min_positive_pct":0,"mc_max_p95_dd_pct":100000}
                panels=page.locator("#rob-form details.stage-advanced > summary")
                assert panels.count()==4
                assert not page.locator("#rob-stress").is_visible()
                for panel in panels.all():panel.click()
                page.locator("#rob-stress").fill("1,0,0")
                for k,v in settings.items():page.locator("#rob-"+k).fill(str(v))
                for panel in panels.all():panel.click()
                page.locator("#rob-start").click()
                page.get_by_role("button",name="ارسال به Final Validation",exact=True).wait_for(timeout=60000)
                assert page.locator("#rob-mc_seed").is_disabled()
                page.locator("#rob-table button").first.click()
                page.locator("#rob-detail h3").nth(4).wait_for()
                assert "Monte Carlo" in page.locator("#rob-detail").inner_text()
                page.locator("#rob-view").select_option("passed")
                page.locator("#rob-start").click()
                page.locator("#rob-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Final Validation",exact=True).click()
                page.wait_for_url("**/stages/final_validation?job=*")
                page.locator("#incoming .package").wait_for()
                assert "نامزد قفل‌شده" in page.locator("#incoming").inner_text()
                page.locator("#fv-form").wait_for()
                for k,v in {"min_trades":1,"min_pf":0,"max_drawdown_pct":100000,"min_retention_pct":0}.items():page.locator("#fv-"+k).fill(str(v))
                page.locator("#fv-confirm_unseen").check()
                page.locator("#fv-start").click()
                page.get_by_role("button",name="ارسال به Forward / Paper",exact=True).wait_for(timeout=60000)
                page.locator("#fv-curve svg").wait_for()
                page.locator("#fv-trades button").first.click()
                page.locator("#fv-trade-detail pre").wait_for()
                assert page.locator("#fv-min_trades").is_disabled()
                page.locator("#fv-start").click()
                page.locator("#fv-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Forward / Paper",exact=True).click()
                page.wait_for_url("**/stages/forward_paper?job=*")
                page.locator("#incoming .package").wait_for()
                assert "Artifact SHA256" in page.locator("#incoming").inner_text()
                from test_pipeline_forward_paper import seed as paper_seed
                paper_seed(historical)
                page.locator("#pap-form").wait_for()
                page.locator("#pap-mode").select_option("replay")
                page.locator("#pap-start").fill("2024-01-25")
                page.locator("#pap-end_exclusive").fill("2024-01-29")
                for k,v in {"min_trades":1,"min_pf":0,"max_drawdown_pct":100000}.items():page.locator("#pap-"+k).fill(str(v))
                page.locator("#pap-confirm_paper").check()
                page.locator("#pap-start-button").click()
                page.get_by_role("button",name="ارسال به Final Report",exact=True).wait_for(timeout=60000)
                page.locator("#pap-curve svg").wait_for()
                page.locator("#pap-table button").first.click()
                page.locator("#pap-detail pre").wait_for()
                page.locator("#pap-ledger-kind").select_option("signals")
                assert page.locator("#pap-mode").is_disabled()
                page.locator("#pap-start-button").click()
                page.locator("#pap-message").get_by_text("این درخواست قبلاً ثبت شده است",exact=False).wait_for()
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.get_by_role("button",name="ارسال به Final Report",exact=True).click()
                page.wait_for_url("**/stages/final_report?job=*")
                page.locator("#incoming .package").wait_for()
                assert "Forward Replay" in page.locator("#incoming").inner_text()
                page.locator("#report-start").click()
                page.locator("#report-result svg").first.wait_for(timeout=60000)
                page.locator("#report-trades table tr").first.wait_for(timeout=15000)
                page.locator("#report-json").wait_for()
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.reload()
                page.locator("#report-result svg").first.wait_for()
                page.locator("#outgoing").get_by_role("button",name="بایگانی",exact=True).click()
                archive=page.locator('#outgoing details[data-group="archive"]')
                archive.wait_for()
                assert page.locator("#report-result svg").count() == 0
                archive.locator("summary").click()
                archive.get_by_role("button",name="بازگردانی").click()
                page.locator("#report-result svg").first.wait_for()
                screenshot = os.environ.get("HPR_REPORT_SCREENSHOT")
                if screenshot:
                    page.locator("#report-controls").screenshot(path=screenshot)
                assert not errors, errors
                browser.close()
            print("Research pipeline browser: prefixed routes, job creation, 10 stages, cached data preview, duplicate request, real snapshot, 1584 strategy combinations, preview/edit/reset/save/duplicate, stage 4 quality pass/fail, 3168 execution combinations, duplicate, stage 5 exhaustive 3168, curves, duplicate and stage 6 selection 20 methods, positive/negative handoffs and cost details, OOS comparison/curves/locked threshold/Robustness handoff, four robustness diagnostics and locked nomination, Final Validation handoff, single frozen Holdout run and forward handoff, replay paper ledger and Final Report handoff, mobile and desktop passed.")
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    main()
