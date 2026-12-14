from datetime import date
import json

import numpy as np
import pandas as pd
from django.test import Client, SimpleTestCase

from .analysis import analyse
from .charts import render_charts
from .periods import PeriodError, picker_defaults, resolve_period


def fixture(start="2026-11-08", end="2026-12-07", rainfall=1):
    dates = pd.date_range(pd.Timestamp(start) - pd.DateOffset(years=10), end)
    archive = {"daily": {
        "time": dates.strftime("%Y-%m-%d").tolist(),
        "temperature_2m_mean": (dates.year - 2000).astype(float).tolist(),
        "temperature_2m_max": (dates.year - 1995).astype(float).tolist(),
        "temperature_2m_min": (dates.year - 2005).astype(float).tolist(),
        "precipitation_sum": [rainfall] * len(dates),
    }}
    forecast = {"daily": {"time": ["2026-12-14", "2026-12-15", "2026-12-16"],
                          "temperature_2m_mean": [9, 10, 11], "temperature_2m_max": [12, 13, 14],
                          "temperature_2m_min": [6, 7, 8], "precipitation_sum": [1, 0, 0]}}
    return archive, forecast


class AnalysisTests(SimpleTestCase):
    def test_calendar_weeks_and_months_use_the_actual_period_length(self):
        for start, end, expected_days in [("2024-02-01", "2024-02-29", 29),
                                          ("2025-08-01", "2025-08-31", 31),
                                          ("2025-12-29", "2026-01-04", 7)]:
            with self.subTest(start=start):
                archive, forecast = fixture(start, end)
                result, recent, bands, _ = analyse(archive, forecast, date.fromisoformat(start), date.fromisoformat(end))
                self.assertEqual(result["days"], expected_days)
                self.assertEqual(result["temperature_anomaly"], 5.5)
                self.assertEqual(len(recent), expected_days)
                self.assertEqual(bands.shape, (3, expected_days))
                self.assertIn(f"{expected_days}-day", result["method"])

    def test_known_temperature_shift_rain_and_trend(self):
        archive, forecast = fixture()
        result, recent, bands, rain_bands = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        self.assertEqual(result["temperature_anomaly"], 5.5)
        self.assertEqual(result["temperature_percentile"], 100)
        self.assertEqual(result["rainfall"], 30)
        self.assertEqual(result["rainfall_percent"], 100)
        self.assertEqual(result["period_trend_per_decade"], 10)
        self.assertEqual(result["best_day"]["date"], "2026-12-16")
        self.assertEqual(bands.shape, (3, 30))
        self.assertEqual(rain_bands.shape, (3, 30))
        self.assertEqual(len(recent), 30)
        self.assertLess(result["baseline_mean_ci95"][0], result["baseline_temperature"])
        self.assertGreater(result["baseline_mean_ci95"][1], result["baseline_temperature"])

    def test_leap_day_and_year_boundary_keep_calendar_alignment(self):
        for start, end in [("2024-02-10", "2024-03-10"), ("2026-12-20", "2027-01-18")]:
            with self.subTest(start=start):
                archive, forecast = fixture(start, end)
                result, recent, bands, _ = analyse(archive, forecast, date.fromisoformat(start), date.fromisoformat(end))
                self.assertEqual(result["days"], 30)
                self.assertEqual(result["baseline_years"], 10)
                self.assertEqual(result["temperature_anomaly"], 5.5)
                self.assertEqual(bands.shape, (3, 30))

    def test_zero_historical_rain_is_not_divided_by_zero(self):
        archive, forecast = fixture(rainfall=0)
        result, *_ = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        self.assertIsNone(result["rainfall_percent"])

    def test_missing_recent_reading_fails_instead_of_silently_biasing_result(self):
        archive, forecast = fixture()
        archive["daily"]["temperature_2m_mean"][-1] = None
        with self.assertRaisesRegex(ValueError, "missing readings"):
            analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))

    def test_missing_year_is_excluded_as_a_whole(self):
        archive, forecast = fixture()
        index = archive["daily"]["time"].index("2020-11-20")
        archive["daily"]["precipitation_sum"][index] = None
        result, *_ = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        self.assertEqual(result["baseline_years"], 9)
        self.assertNotIn(2020, [p["year"] for p in result["historical_periods"]])

    def test_chart_rendering_produces_three_real_pngs(self):
        archive, forecast = fixture()
        result, recent, bands, rain_bands = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        charts = render_charts(result, recent, bands, rain_bands)
        self.assertEqual(set(charts), {"temperature.png", "rainfall.png", "history.png"})
        for image in charts.values():
            self.assertTrue(image.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertGreater(len(image), 10000)

    def test_bootstrap_is_reproducible(self):
        archive, forecast = fixture()
        a, *_ = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        b, *_ = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        self.assertEqual(a, b)

    def test_constant_history_remains_valid_json(self):
        archive, forecast = fixture()
        for variable in ["temperature_2m_mean", "temperature_2m_max", "temperature_2m_min"]:
            archive["daily"][variable] = [10.0] * len(archive["daily"]["time"])
        result, *_ = analyse(archive, forecast, date(2026, 11, 8), date(2026, 12, 7))
        self.assertEqual(result["temperature_anomaly"], 0)
        self.assertEqual(result["temperature_percentile"], 50)
        self.assertIsNone(result["trend_p_value"])
        json.dumps(result, allow_nan=False)


class PageTests(SimpleTestCase):
    def test_page_sets_csrf_cookie_and_rejects_unprotected_mutation(self):
        client = Client(enforce_csrf_checks=True)
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("csrftoken", page.cookies)
        self.assertContains(page, "Is this weather")
        self.assertContains(page, 'id="period-month"')
        self.assertContains(page, 'id="period-week"')
        self.assertEqual(client.post("/api/report", data="{}", content_type="application/json").status_code, 403)


class PeriodTests(SimpleTestCase):
    today = date(2026, 12, 14)

    def test_default_keeps_latest_complete_30_days(self):
        start, end, selection = resolve_period(None, self.today)
        self.assertEqual((start, end), (date(2026, 11, 8), date(2026, 12, 7)))
        self.assertEqual(selection["kind"], "latest")

    def test_month_including_leap_year(self):
        start, end, _ = resolve_period({"kind":"month", "value":"2024-02"}, self.today)
        self.assertEqual((start, end), (date(2024, 2, 1), date(2024, 2, 29)))

    def test_iso_week_across_calendar_years(self):
        start, end, selection = resolve_period({"kind":"week", "value":"2026-W01"}, self.today)
        self.assertEqual((start, end), (date(2025, 12, 29), date(2026, 1, 4)))
        self.assertEqual(selection["value"], "2026-W01")

    def test_future_incomplete_and_invalid_periods_are_rejected(self):
        for selection in [{"kind":"month", "value":"2026-12"}, {"kind":"week", "value":"2026-W50"},
                          {"kind":"month", "value":"2025-13"}, {"kind":"week", "value":"2025-W53"},
                          {"kind":"month", "value":"1949-12"}, {"kind":"other"}, []]:
            with self.subTest(selection=selection), self.assertRaises(PeriodError):
                resolve_period(selection, self.today)

    def test_last_available_sunday_and_full_month_are_allowed(self):
        start, end, _ = resolve_period({"kind":"week", "value":"2026-W49"}, self.today)
        self.assertEqual(end, date(2026, 12, 6))
        self.assertEqual(picker_defaults(self.today)["default_week"], "2026-W49")
        self.assertEqual(picker_defaults(self.today)["default_month"], "2026-11")
        self.assertEqual(picker_defaults(date(2026, 12, 7))["default_month"], "2026-11")
