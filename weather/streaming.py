"""ASGI-native SSE responses; persist only successfully completed briefings."""
import asyncio
import json
import logging
from contextlib import aclosing

from django.http import StreamingHttpResponse
from django.utils import timezone
from neon_functions import wait_until

from .ai import stream_briefing
from .models import Briefing

LOG = logging.getLogger(__name__)


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


async def briefing_events(report, briefing, cached=False):
    if cached:
        yield event("meta", {"model": briefing.model, "cached": True})
        yield event("delta", {"text": briefing.text})
        yield event("done", {"model": briefing.model, "cached": True})
        return
    completed = False
    pieces, model = [], ""
    # Match the reservation timestamp so a late/failed attempt cannot overwrite a retry.
    lease = {"pk": briefing.pk, "status": "running", "updated_at": briefing.updated_at}
    try:
        yield event("status", {"message": "Connecting to AI Gateway…"})
        async with aclosing(stream_briefing(report)) as provider:
            async for name, data in provider:
                if name == "meta":
                    model = data["model"]
                elif name == "delta":
                    pieces.append(data["text"])
                yield event(name, data)
        text = "".join(pieces).strip()
        if not text or not model:
            raise RuntimeError("The gateway returned an empty briefing.")
        updated = await Briefing.objects.filter(**lease).aupdate(
            text=text, model=model, status="completed", updated_at=timezone.now(),
        )
        if updated != 1:
            raise RuntimeError("This briefing was replaced by a newer request.")
        completed = True
        yield event("done", {"model": model, "cached": False})
    except asyncio.CancelledError:
        raise
    except Exception:
        LOG.exception("Weather briefing stream failed")
        yield event("error", {"message": "The briefing was interrupted. Please try again."})
    finally:
        if not completed:
            cleanup = asyncio.create_task(Briefing.objects.filter(**lease).aupdate(
                status="failed", updated_at=timezone.now(),
            ))
            # Keep the update alive if the client disconnects during cleanup.
            try:
                wait_until(cleanup)
            except RuntimeError:
                # ASGI may finalize the generator after the request has ended.
                LOG.warning("Briefing cleanup started outside the Neon request")
            await asyncio.shield(cleanup)


def briefing_response(report, briefing, cached=False):
    response = StreamingHttpResponse(
        briefing_events(report, briefing, cached), content_type="text/event-stream; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache, no-transform"
    response["X-Accel-Buffering"] = "no"
    return response
