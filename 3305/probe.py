import asyncio
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from freefall.audio import local_speech
from freefall.config import Config
from freefall.server.session import Session
from test_local_speech import SPEC, files, recognizer, web


async def run():
    with tempfile.TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as mp:
        payload = files.__wrapped__(mp, Path(temp))
        payload["vocab.txt"] = b"read title"
        model = local_speech.MODELS[SPEC]
        model.files["vocab.txt"] = ("vocab.txt", 10, hashlib.sha256(payload["vocab.txt"]).hexdigest())
        vocabulary, loaded = recognizer.__wrapped__(payload, mp)
        vocabulary.write_bytes(b"edit title")
        mp.setattr(local_speech, "downloaded", lambda **kw: None)
        session = Session(Config(stt=SPEC, provider="fake:scripted", decider="local"))
        session.start = AsyncMock()
        session.emit = AsyncMock()
        results = []
        try:
            for phase in ["initial", "unchanged", "repair", "remove", "reinstall"]:
                if phase in {"repair", "reinstall"}:
                    with web(payload) as client:
                        local_speech.install(SPEC, http=client)
                if phase == "remove":
                    local_speech.remove(SPEC)
                session.start.reset_mock()
                await session.listen(b"\x00\x10\x00\xf0" * 8000)
                task = session.start.await_args.args[0] if session.start.await_count else None
                print(phase, "task:", task, "loads:", len(loaded))
                results.append(task)
        finally:
            await session.close()
        assert results == ["edit title", "edit title", "read title", None, "read title"]
        assert len(loaded) == 3


asyncio.run(run())
