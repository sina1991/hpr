"""Optional Chromium smoke test. Requires playwright and Chromium executable."""
import os
from hashlib import sha256
from pathlib import Path
import socket
import tempfile
import threading
import time

from fastapi import FastAPI
import uvicorn
from playwright.sync_api import sync_playwright

from hpr.historical import create_historical_app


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
                owner = sha256(b"alice").hexdigest()
                store = historical.state.research_pipeline
                run = store.reserve(owner,job,"historical_data",{"symbol":"XAUUSD"},"browser-test")["run"]
                package = store.finish(owner,job,run["id"],1,{"count":123},"passed")
                page.reload()
                page.get_by_role("button",name="ارسال به Strategy Configuration").click()
                page.wait_for_url("**/stages/strategy_configuration?job=*")
                page.locator("#incoming .package").wait_for()
                assert package["id"] in page.locator("#incoming").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not errors, errors
                page.set_viewport_size({"width":1280,"height":900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                browser.close()
            print("Research pipeline browser: prefixed routes, job creation, 10 stages, package send, incoming package, mobile and desktop passed.")
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    main()
