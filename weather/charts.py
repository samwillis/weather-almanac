import io
import threading

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

_LOCK = threading.Lock()  # Matplotlib's font/rendering caches aren't thread-safe.
BLUE, ORANGE, MUTED = "#3569b0", "#d57a4b", "#738098"


def render_charts(summary, recent, bands, rain_bands):
    with _LOCK:
        return {
            "temperature.png": _temperature(recent, bands),
            "rainfall.png": _rainfall(recent, rain_bands),
            "history.png": _history(summary),
        }


def _figure():
    figure = Figure(figsize=(9, 3.6), dpi=140, facecolor="#ffffff", layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    axis.spines[["top", "right", "left"]].set_visible(False)
    axis.spines["bottom"].set_color("#e4e8ef")
    axis.tick_params(colors=MUTED, labelsize=9, length=0, pad=9)
    axis.grid(axis="y", color="#edf0f5", linewidth=.8)
    axis.set_axisbelow(True)
    return figure, axis


def _png(figure):
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", metadata={"Software": "Weather Almanac / Matplotlib"})
    return buffer.getvalue()


def _dates(axis):
    axis.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=6))
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    axis.margins(x=.015)


def _temperature(recent, bands):
    figure, axis = _figure()
    axis.fill_between(recent.index, bands[0], bands[2], color=BLUE, alpha=.10, label="Historical 10–90% range")
    axis.plot(recent.index, bands[1], color=BLUE, linewidth=1.5, linestyle="--", label="Historical median")
    axis.plot(recent.index, recent.temperature_2m_mean, color=ORANGE, linewidth=2.5, label="Selected period")
    axis.set_ylabel("Daily mean · °C", color=MUTED, fontsize=9)
    _dates(axis)
    axis.legend(loc="upper center", bbox_to_anchor=(.5, 1.16), ncol=3, frameon=False, fontsize=8)
    return _png(figure)


def _rainfall(recent, bands):
    figure, axis = _figure()
    axis.fill_between(recent.index, bands[0], bands[2], color=BLUE, alpha=.10)
    axis.plot(recent.index, bands[1], color=BLUE, linestyle="--", linewidth=1.5)
    axis.plot(recent.index, np.cumsum(recent.precipitation_sum), color=BLUE, linewidth=2.5)
    axis.set_ylabel("Cumulative rainfall · mm", color=MUTED, fontsize=9)
    axis.set_ylim(bottom=0)
    _dates(axis)
    return _png(figure)


def _history(summary):
    figure, axis = _figure()
    periods = summary["historical_periods"]
    years = [p["year"] for p in periods] + [int(summary["period_end"][:4])]
    values = [p["temperature"] for p in periods] + [summary["mean_temperature"]]
    axis.bar(range(len(years)), values, color=["#c7d7ec"] * len(periods) + [ORANGE], width=.6)
    axis.axhline(summary["baseline_temperature"], color=BLUE, linestyle="--", linewidth=1.3)
    axis.set_xticks(range(len(years)), years)
    axis.set_ylabel("Period mean · °C", color=MUTED, fontsize=9)
    # Zero is not always the useful origin, especially for below-freezing cities.
    lower, upper = min(values), max(values)
    pad = max((upper - lower) * .4, 1)
    axis.set_ylim(min(0, lower - pad) if lower < 0 < upper else lower - pad, upper + pad)
    return _png(figure)
