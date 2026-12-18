"""Run real HTTP checks against a deployment (including AI with --ai)."""
import argparse
import hashlib
import json
import time
from pathlib import Path

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--url", required=True, help="Your deployed function's HTTPS URL")
parser.add_argument("--ai", action="store_true")
args = parser.parse_args()
args.url = args.url.rstrip("/")
results = {"url": args.url, "checks": {}}
started = time.perf_counter()


def read_briefing(client, path):
    started = time.perf_counter()
    text, timings, model, cached, completed = [], [], "", False, False
    with client.stream("POST", path, json={}, headers={"Accept":"text/event-stream"}) as response:
        response.raise_for_status()
        assert "text/event-stream" in response.headers.get("content-type", "")
        event, lines = "message", []
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                lines.append(line[5:].lstrip())
            elif not line and lines:
                data = json.loads("\n".join(lines))
                if event == "meta":
                    model, cached = data["model"], data["cached"]
                elif event == "delta":
                    text.append(data["text"])
                    timings.append(time.perf_counter() - started)
                elif event == "error":
                    raise RuntimeError(data["message"])
                elif event == "done":
                    completed = True
                    break
                event, lines = "message", []
    assert completed, "Briefing stream ended without a completion event"
    return {"text":"".join(text), "model":model, "cached":cached,
            "chunks":len(text), "first_text_seconds":round(timings[0],3) if timings else None,
            "last_text_seconds":round(timings[-1],3) if timings else None}


with httpx.Client(base_url=args.url, timeout=180, follow_redirects=True) as client:
    def check(name, condition):
        assert condition, name
        results["checks"][name] = True
        print("PASS", name, flush=True)

    home = client.get("/")
    check("Django page and CSRF cookie", home.status_code == 200 and "csrftoken" in client.cookies and "Is this weather" in home.text)
    check("Latest deployed page is serving", "The seven-day outlook" in home.text)
    check("CSRF rejects unauthorised mutations", client.post("/api/report", json={}).status_code == 403)
    client.headers["X-CSRFToken"] = client.cookies["csrftoken"]
    client.headers["Origin"] = args.url.rstrip("/")
    client.headers["Referer"] = args.url.rstrip("/") + "/"
    health = client.get("/api/health")
    health.raise_for_status()
    results["runtime"] = health.json()
    check("Python 3.14, Django, and Postgres", health.json()["python"].startswith("3.14.") and bool(health.json()["database"]))
    check("Neon Functions Python package installed", bool(health.json()["packages"].get("neon-functions")))
    search = client.get("/api/search", params={"q": "London"})
    search.raise_for_status()
    check("Live location search", any(p["country"] == "United Kingdom" for p in search.json()["results"]))
    response = client.post("/api/report", json={})
    response.raise_for_status()
    report = response.json()
    results["report_id"] = report["id"]
    summary = report["summary"]
    check("Pandas/NumPy/SciPy real-data analysis", summary["days"] == 30 and summary["baseline_years"] == 10 and summary["source_rows"] > 3650)
    check("Seven-day forecast", len(summary["forecast"]) == 7 and summary["best_day"] in summary["forecast"])
    hashes = {}
    for name, url in report["files"].items():
        artifact = client.get(url)
        artifact.raise_for_status()
        hashes[name] = hashlib.sha256(artifact.content).hexdigest()
        if name.endswith(".png"):
            check(f"Matplotlib + S3 readback: {name}", artifact.content.startswith(b"\x89PNG\r\n\x1a\n") and len(artifact.content) > 10000)
        elif name == "daily.csv":
            check("Stored CSV download", len(artifact.text.strip().splitlines()) == 31)
        elif name == "sources.json":
            check("Original historical/forecast datasets in S3", len(artifact.json()["archive"]["daily"]["time"]) > 3650)
        elif name == "analysis.json":
            check("Stored analysis matches database", artifact.json()["temperature_anomaly"] == summary["temperature_anomaly"])
    results["artifact_sha256"] = hashes
    repeat = client.post("/api/report", json={})
    repeat.raise_for_status()
    check("Report cache persists in Postgres", repeat.json()["id"] == report["id"] and repeat.json()["cached"])
    save = client.post(f"/api/reports/{report['id']}/save", json={})
    save.raise_for_status()
    saved = client.get("/api/saved").json()["reports"]
    check("Django sessions and saved reports", any(item["id"] == report["id"] for item in saved))
    isolated = httpx.get(args.url + "/api/saved", timeout=30).json()
    check("Saved list is isolated by browser session", isolated["reports"] == [])
    invalid = client.post("/api/report", json={"location": {"name":"Invalid", "latitude":99, "longitude":0, "timezone":"UTC"}})
    check("Invalid coordinates rejected", invalid.status_code == 400)
    if args.ai:
        ai = read_briefing(client, f"/api/reports/{report['id']}/explain")
        check("Live Neon AI Gateway briefing", len(ai["text"]) > 100 and bool(ai["model"]))
        check("OpenAI SDK installed in the Python runtime", bool(health.json()["packages"].get("openai")))
        check("Briefing arrives in multiple text deltas", ai["chunks"] > 1)
        check("Text arrives before generation finishes", ai["last_text_seconds"] - ai["first_text_seconds"] > 0.05)
        results["ai_model"] = ai["model"]
        results["streaming"] = {key:value for key,value in ai.items() if key != "text"}
        repeat_ai = read_briefing(client, f"/api/reports/{report['id']}/explain")
        check("Briefing cache avoids a second model call", repeat_ai["cached"] and repeat_ai["text"].strip() == ai["text"].strip())

results["seconds"] = round(time.perf_counter() - started, 2)
Path("artifacts").mkdir(exist_ok=True)
Path("artifacts/validation.json").write_text(json.dumps(results, indent=2))
print(json.dumps(results, indent=2), flush=True)
