"""Transcribe a local WAV through Freefall's configured speech recognizer."""
import asyncio
import sys
import textwrap

from freefall.audio.sources import read_wav
from freefall.audio.stt import make_stt
from freefall.config import Config


async def main():
    cfg = Config(stt="whisper:small", stt_language="en")
    recognizer = make_stt(cfg.stt, cfg)
    pcm, rate = read_wav(sys.argv[1])
    print(f"{recognizer.name} | {rate} Hz | {len(pcm) / (rate * 2):.1f} seconds")
    result = await recognizer.transcribe(pcm, rate)
    print(textwrap.fill(result, 90))


if __name__ == "__main__":
    asyncio.run(main())
