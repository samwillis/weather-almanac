import hashlib
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
from django.db import connection, transaction

from . import storage
from .analysis import analyse
from .charts import render_charts
from .models import Report
from .periods import resolve_period

LOG = logging.getLogger(__name__)
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
LONDON = {"name": "London", "country": "United Kingdom", "latitude": 51.50853,
          "longitude": -.12574, "timezone": "Europe/London"}


def fetch(url, params):
    with httpx.Client(timeout=httpx.Timeout(50, connect=10), follow_redirects=False) as client:
        response = client.get(url, params=params)
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            raise ValueError("Weather provider could not serve that location.")
        return payload


def search_places(query):
    result = fetch(GEOCODE, {"name": query, "count": 6, "language": "en", "format": "json"})
    return [{k: place.get(k, "") for k in ["name", "country", "admin1", "latitude", "longitude", "timezone"]}
            for place in result.get("results", [])]


def create_report(location, selection=None):
    started = time.perf_counter()
    today = datetime.now(ZoneInfo(location["timezone"])).date()
    start, end, selection = resolve_period(selection, today)
    cache_key = hashlib.sha256(
        f"v3:{location['latitude']:.4f}:{location['longitude']:.4f}:{today}:{start}:{end}:{selection['kind']}".encode()
    ).hexdigest()
    existing = Report.objects.filter(cache_key=cache_key).first()
    if existing:
        return existing, True
    # A transaction-scoped advisory lock prevents duplicate expensive work across instances.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [int(cache_key[:15], 16)])
            if not cursor.fetchone()[0]:
                raise BlockingIOError("This location is already being analysed. Please try again in a moment.")
        existing = Report.objects.filter(cache_key=cache_key).first()
        if existing:
            return existing, True
        shared = {"latitude": location["latitude"], "longitude": location["longitude"],
                  "timezone": location["timezone"],
                  "daily": "temperature_2m_mean,temperature_2m_max,temperature_2m_min,precipitation_sum"}
        archive_params = {**shared, "start_date": (pd.Timestamp(start) - pd.DateOffset(years=10)).strftime("%Y-%m-%d"),
                          "end_date": end.isoformat()}
        forecast_params = {**shared, "daily": shared["daily"] + ",weather_code", "forecast_days": 7}
        with ThreadPoolExecutor(max_workers=2) as pool:
            history_future = pool.submit(fetch, ARCHIVE, archive_params)
            forecast_future = pool.submit(fetch, FORECAST, forecast_params)
            archive, forecast = history_future.result(), forecast_future.result()
        summary, recent, bands, rain_bands = analyse(archive, forecast, start, end)
        summary["period_selection"] = selection
        summary["source"] = "Open-Meteo historical reanalysis and weather forecast"
        summary["source_url"] = "https://open-meteo.com/"
        summary["source_rows"] = len(archive["daily"]["time"])
        charts = render_charts(summary, recent, bands, rain_bands)
        report_id = uuid.uuid4()
        prefix = f"reports/{report_id}"
        provenance = {
            "retrieved_at": datetime.now().astimezone().isoformat(),
            "archive_request": {"url": ARCHIVE, "params": archive_params},
            "forecast_request": {"url": FORECAST, "params": forecast_params},
            "archive": archive, "forecast": forecast,
        }
        artifacts = {
            **charts,
            "sources.json": json.dumps(provenance, allow_nan=False).encode(),
            "analysis.json": json.dumps(summary, allow_nan=False).encode(),
            "daily.csv": recent.to_csv(index_label="date").encode(),
        }
        for name, content in artifacts.items():
            storage.put(prefix, name, content)
        summary["processing_seconds"] = round(time.perf_counter() - started, 2)
        report = Report.objects.create(id=report_id, cache_key=cache_key, location=location,
                                       summary=summary, object_prefix=prefix)
        LOG.info("weather_report_created id=%s seconds=%s rows=%s", report_id,
                 summary["processing_seconds"], summary["source_rows"])
        return report, False
