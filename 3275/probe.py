import asyncio
import os
from unittest.mock import AsyncMock, patch

import httpx

from freefall.audio import stt, local_speech
from freefall.cli import serve_notes
from freefall.config import Config
from freefall.providers import get_provider, _http
from freefall.providers.base import Message
from freefall.server.session import Session


async def trial(suffix):
    calls = []

    def serve(request):
        path = request.url.path
        calls.append(path)
        assert request.method == "POST"
        assert request.headers.get("authorization") == "Bearer fixture"
        if path in {"/chat/completions", "/v1/chat/completions"}:
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text='data: {"choices":[{"delta":{"content":"Ready"}}]}\n\ndata: [DONE]\n\n')
        assert b"RIFF" in request.content
        if path == "/v1/tools/asr":
            return httpx.Response(200, json={"text": "open calendar"})
        return httpx.Response(404, json={"error": {"message": "Unexpected path"}})

    os.environ["FREEFALL_DEEPSEEK_BASE_URL"] = "https://speech.example.org" + suffix
    os.environ["DEEPSEEK_API_KEY"] = "fixture"
    cfg = Config(provider="deepseek:deepseek-flash", key_envs={"deepseek": ["DEEPSEEK_API_KEY"]})
    serve_notes(cfg)
    assert cfg.stt == "deepseek:asr"
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as wire:
        with (patch.object(_http, "client", return_value=wire),
              patch.object(stt, "client", return_value=wire),
              patch.object(local_speech, "downloaded", return_value=None)):
            brain = get_provider(cfg.provider, cfg)
            answer = "".join([chunk async for chunk in brain.stream([Message("user", "Ready?")], max_tokens=80)])
            assert answer == "Ready"
            s = Session(cfg)
            s.emit = AsyncMock()
            s.start = AsyncMock()
            try:
                await s.listen(b"\x00\x10\x00\xf0" * 8000)
                print(suffix or "root", "chat:", answer, "paths:", calls, "task starts:", s.start.await_count)
                assert len(calls) == 2
                if s.start.await_count:
                    s.start.assert_awaited_once_with("open calendar", user=True)
                return s.start.await_count
            finally:
                await s.close()


async def main():
    starts = [await trial(suffix) for suffix in ("", "/v1", "/v1/")]
    assert starts == [1, 1, 1], starts


asyncio.run(main())
