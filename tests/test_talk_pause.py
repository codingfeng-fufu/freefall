"""An internal pause must not send the first part of a held request on its own."""

import asyncio
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock

from freefall import audio, cli
from freefall.config import Config


def test_held_request_keeps_speech_after_a_long_pause(monkeypatch):
    held = True
    closed = False
    calls = []
    sound = b"\x00\x20" * 480
    silence = bytes(len(sound))
    chunks = [sound] * 10 + [silence] * 24 + [sound] * 10

    async def samples(rate=16000):
        nonlocal held, closed
        try:
            for i, chunk in enumerate(chunks):
                held = i < len(chunks) - 1
                yield chunk, rate
        finally:
            closed = True

    async def transcribe(pcm, rate):
        calls.append((len(pcm) // 2, closed))
        return "read this window"

    async def request():
        args = SimpleNamespace(voice_file=None, push_to_talk=True)
        brain = SimpleNamespace(killswitch=SimpleNamespace(stopped=False), add_utterance=Mock())
        text = await cli._voice_start(args, Config(stt="fake:test"), None, brain, lambda _: None)
        await brain._voice_task
        return text

    stt = SimpleNamespace(name="fake", transcribe=transcribe)
    monkeypatch.setattr(audio, "make_stt", lambda *args: stt)
    monkeypatch.setattr(audio, "mic_chunks", samples)
    if find_spec("freefall.audio.push_to_talk"):
        from freefall.audio import push_to_talk

        monkeypatch.setattr(push_to_talk, "mic_chunks", samples)
        monkeypatch.setattr(push_to_talk, "key_down", lambda key: key == 0x77 and held)
    assert asyncio.run(request()) == "read this window"
    assert calls == [(len(chunks) * 480, True)]
