"""Verify calendar period selection against a deployed Weather Almanac app."""
import argparse
import json
import time
from pathlib import Path

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--url", required=True, help="Your deployed function's HTTPS URL")
BASE = parser.parse_args().url.rstrip("/")
results = {}
with httpx.Client(base_url=BASE, timeout=120) as client:
    deadline = time.monotonic() + 300
    while True:
        response = client.get("/", headers={"Cache-Control":"no-cache"})
        response.raise_for_status()
        if 'id="period-month"' in response.text:
            break
        if time.monotonic() > deadline:
            raise RuntimeError("The calendar-period release has not reached the serving runtime.")
        print("Waiting for the calendar-period release to serve…", flush=True)
        time.sleep(8)
    client.headers.update({"Origin":BASE, "Referer":BASE+"/", "X-CSRFToken":client.cookies["csrftoken"]})
    ids = []
    for kind, value, start, end, days in [
        ("month", "2024-02", "2024-02-01", "2024-02-29", 29),
        ("week", "2026-W01", "2025-12-29", "2026-01-04", 7),
    ]:
        response = client.post("/api/report", json={"period":{"kind":kind,"value":value}})
        response.raise_for_status()
        report = response.json()
        summary = report["summary"]
        assert (summary["period_start"], summary["period_end"], summary["days"]) == (start,end,days)
        assert summary["period_selection"] == {"kind":kind,"value":value}
        assert summary["baseline_years"] == 10
        assert f"{days}-day" in summary["method"]
        csv = client.get(report["files"]["daily.csv"])
        csv.raise_for_status()
        assert len(csv.text.strip().splitlines()) == days+1
        png = client.get(report["files"]["temperature.png"])
        png.raise_for_status()
        assert png.content.startswith(b"\x89PNG\r\n\x1a\n")
        saved = client.post(f"/api/reports/{report['id']}/save",json={})
        saved.raise_for_status()
        reopened = client.get(f"/api/reports/{report['id']}")
        reopened.raise_for_status()
        assert reopened.json()["summary"]["period_selection"] == summary["period_selection"]
        ids.append(report["id"])
        results[kind] = {"id":report["id"], "start":start,"end":end,"days":days}
        print(f"PASS {kind}: {start} – {end}, {days} days; analysis, stored chart/CSV, save and reopen",flush=True)
    assert len(set(ids)) == 2
    listing = client.get("/api/saved").json()["reports"]
    assert all(item["period_start"] and item["period_end"] for item in listing)
    repeated = client.post("/api/report",json={"period":{"kind":"week","value":"2026-W01"}})
    repeated.raise_for_status()
    assert repeated.json()["id"] == ids[-1] and repeated.json()["cached"]
    for period in [{"kind":"month","value":"2099-01"},{"kind":"week","value":"2025-W53"}]:
        invalid = client.post("/api/report", json={"period":period})
        assert invalid.status_code == 400 and "Choose" in invalid.json()["error"]
    print("PASS separate period caches, saved date ranges, and invalid/future period validation",flush=True)
    latest = client.post("/api/report",json={})
    latest.raise_for_status()
    assert latest.json()["summary"]["days"] == 30
    assert latest.json()["summary"]["period_selection"]["kind"] == "latest"
    print("PASS latest 30-day default retained",flush=True)
Path("artifacts").mkdir(exist_ok=True)
Path("artifacts/calendar-periods.json").write_text(json.dumps(results,indent=2))
