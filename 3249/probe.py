import asyncio
import dataclasses
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
from freefall.audio import local_speech
from freefall.config import Config
from freefall.server.session import Session

first, second = "parakeet:v3", "whisper:small"
pcm = b"\x00\x10\x00\xf0" * 8000

async def trial(fail):
    loaded, heard = [], []

    class ExampleModel:
        def __init__(self, spec):
            loaded.append(spec)
            if spec in fail:
                raise RuntimeError("test loader diagnostic")
            self.spec = spec

        def transcribe(self, data, rate, language_hint):
            heard.append((self.spec, data == pcm, rate, language_hint))
            return "open calendar"

    models = {key: dataclasses.replace(local_speech.MODELS[key], files={"sample": ("sample", 2, "")})
              for key in (first, second)}
    with (
        tempfile.TemporaryDirectory() as folder,
        patch.object(local_speech, "models_root", return_value=Path(folder)),
        patch.object(local_speech, "MODELS", models),
        patch.object(local_speech, "python_supported", return_value=True),
        patch.object(local_speech, "runtime_available", return_value=True),
        patch.object(local_speech, "_model", None),
        patch.object(local_speech, "Model", ExampleModel),
        patch.object(Config, "api_key", return_value=None),
    ):
        for key in models:
            local_speech.model_dir(key).mkdir()
            (local_speech.model_dir(key) / "sample").write_bytes(b"ok")
        session = Session(Config(provider="fake:demo", decider="local", stt_language="fr-CA"))
        session.start, session.emit = AsyncMock(), AsyncMock()
        try:
            await session.listen(pcm)
            fallback = any(call.kwargs.get("speech_fallback") for call in session.emit.await_args_list)
            print("Loaded:", loaded, "audio:", heard, "task starts:", session.start.await_count, "client fallback:", fallback)
            return heard, session.start.await_count, fallback
        finally:
            await session.close()

async def main():
    healthy = await trial(set())
    broken = await trial({first})
    both = await trial({first, second})
    assert healthy == ([(first, True, 24000, "fr")], 1, False)
    assert broken == ([(second, True, 24000, "fr")], 1, False)
    assert both == ([], 0, True)

asyncio.run(main())
