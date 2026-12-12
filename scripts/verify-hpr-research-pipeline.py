#!/usr/bin/env python3
"""Read-only local deployment check for the protected HPR pipeline."""
import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from hpr.research_pipeline.stages import STAGES


def verify(port, prefix):
    root = f"http://127.0.0.1:{port}{prefix}/research-pipeline"

    def get(path, account=False):
        headers = {"X-HPR-User": "hpr-install-check"} if account else {}
        try:
            with urlopen(Request(root + path, headers=headers), timeout=5) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, b""

    for path in ("/", "/api/stages", "/api/jobs", "/assets/page.js"):
        status, _ = get(path)
        if status != 401:
            raise ValueError(f"{path}: expected anonymous HTTP 401, got {status}")
    status, data = get("/api/stages", account=True)
    expected = [(s.id, s.phase, s.output) for s in STAGES]
    if status != 200 or [(x["id"], x["phase"], x["output"]) for x in json.loads(data)] != expected:
        raise ValueError("Protected stage registry differs from the installed checkout")
    for path in ["/", "/api/jobs", "/assets/final_report.js", *("/stages/" + s.id for s in STAGES)]:
        status, _ = get(path, account=True)
        if status != 200:
            raise ValueError(f"{path}: expected trusted-account HTTP 200, got {status}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8769)
    parser.add_argument("--prefix", default="", choices=("", "/hpr-historical-data"))
    args = parser.parse_args()
    try:
        verify(args.port, args.prefix)
    except (ValueError, KeyError, TypeError, URLError, TimeoutError) as error:
        parser.exit(1, f"HPR Research Pipeline check failed: {error}\n")
    print("HPR Research Pipeline: protected registry, jobs, assets and 10 dashboards verified.")


if __name__ == "__main__":
    main()
