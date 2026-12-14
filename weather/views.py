import importlib.metadata
import json
import logging
import platform
import time
from datetime import datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from botocore.exceptions import BotoCoreError, ClientError
from django.db import connection, transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from . import storage
from .models import Briefing, Report, SavedReport
from .periods import PeriodError, picker_defaults

LOG = logging.getLogger(__name__)


def api_errors(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except PeriodError as error:
            return JsonResponse({"error": str(error)}, status=400)
        except (ValueError, KeyError, TypeError, ZoneInfoNotFoundError):
            LOG.exception("Invalid weather request or data")
            return JsonResponse({"error": "We couldn't analyse that location. Please select a city and try again."}, status=400)
        except BlockingIOError as error:
            return JsonResponse({"error": str(error)}, status=409)
        except (httpx.HTTPError, BotoCoreError, ClientError, RuntimeError):
            LOG.exception("Weather service unavailable")
            return JsonResponse({"error": "A weather, storage, or AI service is temporarily unavailable. Please try again."}, status=502)
    return wrapped


def session_key(request):
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key


def payload(request):
    return json.loads(request.body or b"{}")


def serialize(report, request, cached=True):
    return {
        "id": str(report.id), "location": report.location, "summary": report.summary,
        "created_at": report.created_at.isoformat(), "cached": cached,
        "saved": SavedReport.objects.filter(session_key=request.session.session_key or "", report=report).exists(),
        "files": {name: f"/api/reports/{report.id}/files/{name}" for name in storage.FILES},
    }


@ensure_csrf_cookie
@require_GET
def index(request):
    return render(request, "index.html", picker_defaults(datetime.now(ZoneInfo("Europe/London")).date()))


@require_GET
@api_errors
def search(request):
    from .services import search_places
    query = request.GET.get("q", "").strip()[:100]
    if len(query) < 2:
        return JsonResponse({"results": []})
    return JsonResponse({"results": search_places(query)})


@require_POST
@api_errors
def report(request):
    from .services import LONDON, create_report
    session_key(request)
    now = time.time()
    requests = [t for t in request.session.get("report_requests", []) if t > now - 3600]
    if len(requests) >= 20 or Report.objects.filter(created_at__gte=timezone.now() - timedelta(hours=1)).count() >= 150:
        return JsonResponse({"error": "The demo's hourly analysis limit has been reached. Please use a saved report or return later."}, status=429)
    data = payload(request)
    location = data.get("location", LONDON)
    location = {
        "name": str(location["name"])[:100], "country": str(location.get("country", ""))[:100],
        "latitude": float(location["latitude"]), "longitude": float(location["longitude"]),
        "timezone": str(location["timezone"])[:100],
    }
    if not (-90 <= location["latitude"] <= 90 and -180 <= location["longitude"] <= 180):
        raise ValueError("Invalid coordinates")
    ZoneInfo(location["timezone"])
    request.session["report_requests"] = requests + [now]
    result, cached = create_report(location, data.get("period"))
    return JsonResponse(serialize(result, request, cached))


@require_GET
def report_detail(request, report_id):
    return JsonResponse(serialize(get_object_or_404(Report, id=report_id), request))


@require_POST
def save_report(request, report_id):
    report = get_object_or_404(Report, id=report_id)
    key = session_key(request)
    if SavedReport.objects.filter(session_key=key).count() >= 50:
        return JsonResponse({"error": "You can save up to 50 reports in this demo."}, status=429)
    SavedReport.objects.get_or_create(session_key=key, report=report)
    return JsonResponse({"saved": True})


@require_GET
def saved(request):
    reports = SavedReport.objects.filter(session_key=request.session.session_key or "").select_related("report").order_by("-saved_at")[:50]
    return JsonResponse({"reports": [{"id": str(item.report_id), "location": item.report.location,
                                       "period_start": item.report.summary["period_start"],
                                       "period_end": item.report.summary["period_end"],
                                       "created_at": item.report.created_at.isoformat()} for item in reports]})


@require_POST
@api_errors
def explain(request, report_id):
    from .ai import generate_briefing
    report = get_object_or_404(Report, id=report_id)
    key = session_key(request)
    now = timezone.now()
    with transaction.atomic():
        briefing, _ = Briefing.objects.get_or_create(report=report, session_key=key)
        briefing = Briefing.objects.select_for_update().get(pk=briefing.pk)
        if briefing.status == "completed":
            return JsonResponse({"text": briefing.text, "model": briefing.model, "cached": True})
        if briefing.status == "running" and briefing.updated_at > now - timedelta(minutes=3):
            raise BlockingIOError("Your briefing is still being written. Please try again in a moment.")
        if Briefing.objects.filter(session_key=key, status="completed").count() >= 10 or Briefing.objects.filter(updated_at__gte=now-timedelta(hours=1), status="completed").count() >= 100:
            return JsonResponse({"error": "The demo's AI briefing limit has been reached. Existing briefings remain available."}, status=429)
        briefing.status = "running"
        briefing.save()
    try:
        text, model = generate_briefing(report)
    except Exception:
        briefing.status = "failed"
        briefing.save()
        raise
    briefing.text, briefing.model, briefing.status = text, model, "completed"
    briefing.save()
    return JsonResponse({"text": text, "model": model, "cached": False})


@require_GET
@api_errors
def report_file(request, report_id, name):
    if name not in storage.FILES:
        return HttpResponse(status=404)
    report = get_object_or_404(Report, id=report_id)
    response = HttpResponse(storage.get(report.object_prefix, name), content_type=storage.FILES[name])
    response["Cache-Control"] = "private, max-age=86400"
    if not name.endswith(".png"):
        response["Content-Disposition"] = f'attachment; filename="weather-{report_id}-{name}"'
    return response


@require_GET
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        database = cursor.fetchone()[0]
    return JsonResponse({"status": "ok", "python": platform.python_version(), "database": database,
                         "packages": {name: importlib.metadata.version(name) for name in
                                      ["Django", "numpy", "scipy", "pandas", "matplotlib", "psycopg", "boto3", "httpx"]}})
