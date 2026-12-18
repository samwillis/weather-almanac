import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from django.utils import timezone
from neon_functions import wait_until

from .streaming import briefing_events, briefing_response


def decode(data):
    lines = data.decode().strip().splitlines()
    return lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))


class BriefingStreamTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.briefing = SimpleNamespace(pk=1, updated_at=timezone.now(), model="saved-model", text="Saved text")
        self.report = SimpleNamespace()
        self.query = SimpleNamespace(aupdate=AsyncMock(return_value=1))

    async def provider(self, report):
        yield "meta", {"model":"test-model","cached":False}
        yield "delta", {"text":"First "}
        yield "delta", {"text":"second."}

    async def test_async_response_emits_deltas_before_persisting_complete_text(self):
        with patch("weather.streaming.stream_briefing", self.provider), patch("weather.streaming.Briefing.objects.filter", return_value=self.query) as lookup:
            response = briefing_response(self.report, self.briefing)
            self.assertTrue(response.is_async)
            self.assertEqual(response["X-Accel-Buffering"], "no")
            iterator = response.streaming_content
            self.assertEqual(decode(await anext(iterator))[0], "status")
            self.assertEqual(decode(await anext(iterator))[0], "meta")
            self.assertEqual(decode(await anext(iterator)), ("delta",{"text":"First "}))
            self.assertEqual(decode(await anext(iterator)), ("delta",{"text":"second."}))
            self.query.aupdate.assert_not_awaited()
            self.assertEqual(decode(await anext(iterator))[0], "done")
            self.query.aupdate.assert_awaited_once()
            self.assertEqual(self.query.aupdate.call_args.kwargs["text"], "First second.")
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "completed")
            self.assertEqual(lookup.call_args.kwargs["updated_at"], self.briefing.updated_at)
            await iterator.aclose()

    async def test_cached_briefing_uses_same_event_protocol_without_calling_model(self):
        with patch("weather.streaming.stream_briefing") as provider, patch("weather.streaming.Briefing.objects.filter") as query:
            events = [decode(item) async for item in briefing_events(self.report,self.briefing,cached=True)]
            self.assertEqual([kind for kind,_ in events], ["meta","delta","done"])
            self.assertTrue(events[0][1]["cached"])
            self.assertEqual(events[1][1]["text"], "Saved text")
            provider.assert_not_called()
            query.assert_not_called()

    async def test_upstream_failure_leaves_partial_text_uncached_and_emits_error(self):
        async def broken(report):
            yield "meta", {"model":"test-model","cached":False}
            yield "delta", {"text":"Partial"}
            raise RuntimeError("upstream disconnected")
        with patch("weather.streaming.stream_briefing",broken), patch("weather.streaming.Briefing.objects.filter",return_value=self.query), self.assertLogs("weather.streaming",level="ERROR"):
            events = [decode(item) async for item in briefing_events(self.report,self.briefing)]
            self.assertEqual(events[-1][0], "error")
            self.assertNotIn("done", [kind for kind,_ in events])
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "failed")
            self.assertNotIn("text", self.query.aupdate.call_args.kwargs)

    async def test_disconnect_closes_provider_and_releases_running_reservation(self):
        closed = Mock()
        async def provider(report):
            try:
                yield "meta", {"model":"test-model","cached":False}
                yield "delta", {"text":"Partial"}
            finally:
                closed()
        with patch("weather.streaming.stream_briefing",provider), patch("weather.streaming.Briefing.objects.filter",return_value=self.query):
            iterator = briefing_events(self.report,self.briefing)
            for _ in range(3):
                await anext(iterator)
            await iterator.aclose()
            closed.assert_called_once()
            self.query.aupdate.assert_awaited_once()
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "failed")

    async def test_cancel_during_cleanup_keeps_the_registered_update_running(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def update(**kwargs):
            started.set()
            await release.wait()
            return 1

        self.query.aupdate.side_effect = update
        with (
            patch("weather.streaming.Briefing.objects.filter", return_value=self.query),
            patch("weather.streaming.wait_until", wraps=wait_until) as register,
        ):
            iterator = briefing_events(self.report, self.briefing)
            await anext(iterator)
            closing = asyncio.create_task(iterator.aclose())
            await asyncio.wait_for(started.wait(), timeout=2)
            closing.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await closing
            register.assert_called_once()
            cleanup = register.call_args.args[0]
            self.assertFalse(cleanup.done())
            release.set()
            self.assertEqual(await cleanup, 1)
            self.query.aupdate.assert_awaited_once()
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "failed")

    async def test_empty_text_is_not_saved_as_completed(self):
        async def empty(report):
            yield "meta", {"model":"test-model","cached":False}
        with patch("weather.streaming.stream_briefing",empty), patch("weather.streaming.Briefing.objects.filter",return_value=self.query), self.assertLogs("weather.streaming",level="ERROR"):
            events = [decode(item) async for item in briefing_events(self.report,self.briefing)]
            self.assertEqual(events[-1][0], "error")
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "failed")

    async def test_task_cancellation_closes_provider_and_releases_reservation(self):
        closed = Mock()
        async def waiting(report):
            try:
                yield "meta", {"model":"test-model","cached":False}
                await asyncio.Event().wait()
            finally:
                closed()
        with patch("weather.streaming.stream_briefing",waiting), patch("weather.streaming.Briefing.objects.filter",return_value=self.query):
            iterator = briefing_events(self.report,self.briefing)
            await anext(iterator)  # status
            await anext(iterator)  # meta
            pending = asyncio.create_task(anext(iterator))
            await asyncio.sleep(0)
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            closed.assert_called_once()
            self.query.aupdate.assert_awaited_once()
            self.assertEqual(self.query.aupdate.call_args.kwargs["status"], "failed")
