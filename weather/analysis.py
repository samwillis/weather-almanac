"""Numerical analysis, kept separate from Django and external services."""
import numpy as np
import pandas as pd
from scipy import stats

VARIABLES = ["temperature_2m_mean", "temperature_2m_max", "temperature_2m_min", "precipitation_sum"]


def dataframe(payload):
    frame = pd.DataFrame(payload["daily"]).rename(columns={"time": "date"})
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.set_index("date").sort_index()[VARIABLES].apply(pd.to_numeric, errors="coerce")


def analyse(archive, forecast, start, end):
    history = dataframe(archive)
    dates = pd.date_range(start, end)
    recent = history.reindex(dates)
    if recent[VARIABLES].isna().any().any():
        raise ValueError("The selected historical period has missing readings. Please try another location.")
    temperatures, rainfall, periods = [], [], []
    for years_ago in range(10, 0, -1):
        # Align by calendar date, rather than day-of-year (which shifts in leap years).
        prior_dates = dates - pd.DateOffset(years=years_ago)
        prior = history.reindex(prior_dates)
        if prior[VARIABLES].isna().any().any():
            continue
        temperatures.append(prior["temperature_2m_mean"].to_numpy())
        rainfall.append(prior["precipitation_sum"].to_numpy())
        periods.append({
            "year": int(prior_dates[-1].year),
            "temperature": float(prior["temperature_2m_mean"].mean()),
            "rainfall": float(prior["precipitation_sum"].sum()),
        })
    if len(periods) < 8:
        raise ValueError("Not enough complete historical periods for a reliable comparison.")
    temp = np.asarray(temperatures)
    rain = np.asarray(rainfall)
    period_means = np.mean(temp, axis=1)
    mean = float(recent["temperature_2m_mean"].mean())
    baseline = float(np.mean(period_means))
    rain_total = float(recent["precipitation_sum"].sum())
    baseline_rain = float(np.mean(np.sum(rain, axis=1)))
    # Resample years, not daily readings: daily weather is serially correlated.
    interval = stats.bootstrap(
        (period_means,), np.mean, n_resamples=2000, method="percentile",
        confidence_level=0.95, rng=np.random.default_rng(42),
    ).confidence_interval
    trend = stats.linregress([p["year"] for p in periods], period_means)
    upcoming = dataframe(forecast).dropna()
    weather_codes = dict(zip(forecast["daily"]["time"], forecast["daily"].get("weather_code", [])))
    days = [{
        "date": date.strftime("%Y-%m-%d"),
        "mean": round(float(row.temperature_2m_mean), 1),
        "high": round(float(row.temperature_2m_max), 1),
        "low": round(float(row.temperature_2m_min), 1),
        "rain": round(float(row.precipitation_sum), 1),
        "weather_code": weather_codes.get(date.strftime("%Y-%m-%d")),
    } for date, row in upcoming.iterrows()]
    # A transparent outdoor-day suggestion: lowest rain, then highest temperature.
    best = min(days, key=lambda d: (d["rain"], -d["high"])) if days else None
    summary = {
        "period_start": dates[0].strftime("%Y-%m-%d"),
        "period_end": dates[-1].strftime("%Y-%m-%d"),
        "days": len(dates), "baseline_years": len(periods),
        "baseline_start_year": periods[0]["year"], "baseline_end_year": periods[-1]["year"],
        "mean_temperature": round(mean, 2), "baseline_temperature": round(baseline, 2),
        "temperature_anomaly": round(mean - baseline, 2),
        "temperature_percentile": round(float(stats.percentileofscore(period_means, mean, kind="mean")), 1),
        "baseline_mean_ci95": [round(float(interval.low), 2), round(float(interval.high), 2)],
        "rainfall": round(rain_total, 1), "baseline_rainfall": round(baseline_rain, 1),
        "rainfall_percent": round(100 * rain_total / baseline_rain, 1) if baseline_rain > 0 else None,
        "period_trend_per_decade": round(float(trend.slope) * 10, 2),
        "trend_p_value": round(float(trend.pvalue), 4) if np.isfinite(trend.pvalue) else None,
        "forecast": days, "best_day": best, "historical_periods": periods,
        "method": f"Calendar-matched {len(dates)}-day windows in the preceding ten years; no missing days. "
                  "95% percentile bootstrap interval for the historical mean, resampling whole years "
                  "(2,000 resamples, seed 42). Rank is empirical, not an event probability. "
                  "Trend is descriptive for this short sample, not a climate attribution.",
    }
    bands = np.percentile(temp, [10, 50, 90], axis=0)
    rain_bands = np.percentile(np.cumsum(rain, axis=1), [10, 50, 90], axis=0)
    return summary, recent, bands, rain_bands
