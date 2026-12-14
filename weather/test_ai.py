import json
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx
from openai import AsyncOpenAI

from .ai import stream_briefing


class GatewayStream(httpx.AsyncByteStream):
    def __init__(self, texts, finish_reason="stop"):
        self.texts, self.finish_reason, self.closed = texts, finish_reason, False

    async def __aiter__(self):
        for text in self.texts:
            yield self.chunk({"content": text}, None)
        if self.finish_reason is not None:
            yield self.chunk({}, self.finish_reason)
        yield b"data: [DONE]\n\n"

    def chunk(self, delta, reason):
        return ("data: " + json.dumps({
            "id": "test-completion", "object": "chat.completion.chunk", "created": 0,
            "model": "claude-haiku-4-5", "choices": [{"index":0,"delta":delta,"finish_reason":reason}],
        }) + "\n\n").encode()

    async def aclose(self):
        self.closed = True


class GatewaySDKTests(IsolatedAsyncioTestCase):
    async def run_stream(self, finish_reason="stop", models=None):
        requests = []
        stream = GatewayStream(["A café", " in London."], finish_reason)

        async def handle(request):
            requests.append(request)
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"object":"list", "data":[{
                    "id":model,"object":"model","created":0,"owned_by":"test",
                } for model in (models if models is not None else ["claude-haiku-4-5"])]})
            return httpx.Response(200, headers={"Content-Type":"text/event-stream"}, stream=stream)

        client = AsyncOpenAI(api_key="test-token", base_url="https://gateway.example/v1",
                             http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)), max_retries=0)
        report = SimpleNamespace(location={"name":"London"},summary={"mean_temperature":7})
        events = []
        with patch.dict(os.environ, {"NEON_AI_GATEWAY_TOKEN":"test-token", "NEON_AI_GATEWAY_BASE_URL":"https://gateway.example"}), patch("weather.ai.AsyncOpenAI", return_value=client):
            try:
                async for item in stream_briefing(report):
                    events.append(item)
            finally:
                self.assertTrue(client.is_closed())
        return events, requests, stream

    async def test_real_sdk_discovers_models_and_decodes_streaming_chunks(self):
        events, requests, stream = await self.run_stream()
        self.assertEqual(events[0], ("meta", {"model":"claude-haiku-4-5","cached":False}))
        self.assertEqual([data["text"] for kind,data in events if kind=="delta"], ["A café"," in London."])
        self.assertEqual([r.url.path for r in requests], ["/v1/models","/v1/chat/completions"])
        self.assertEqual(requests[-1].headers["Authorization"], "Bearer test-token")
        body = json.loads(requests[-1].content)
        self.assertTrue(body["stream"])
        self.assertIn("London", body["messages"][-1]["content"])
        self.assertTrue(stream.closed)

    async def test_truncated_completion_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "before completion"):
            await self.run_stream(finish_reason="length")

    async def test_connection_ending_without_finish_reason_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "before completion"):
            await self.run_stream(finish_reason=None)

    async def test_unavailable_model_catalog_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "No supported"):
            await self.run_stream(models=["different-model"])
