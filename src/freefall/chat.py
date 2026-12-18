"""Text-only chat. Responses go to the terminal and never enter the action parser."""

from __future__ import annotations

import sys
from collections.abc import Callable

from .brain.stream_guard import StreamGuard
from .config import Config, ConfigError, split_spec
from .conversation import Conversation
from .providers import Provider, ProviderError
from .providers._http import aclose_all
from .redact import error_text


async def reply(provider: Provider, history: Conversation, question: str, write: Callable[[str], None]) -> None:
    """Commit a pair only after the provider finishes a complete, nonempty answer."""
    guard = StreamGuard()
    async for chunk in provider.stream(history.messages(question), max_tokens=2048):
        text = guard.feed(chunk)
        if guard.diverged:
            raise ProviderError("The reply changed during streaming.")
        if text:
            write(text)
    if guard.missing or provider.timing.truncated:
        raise ProviderError("Incomplete reply.")
    if not guard.text.strip():
        raise ProviderError("Empty reply.")
    history.append(question, guard.text)


def _write(text: str) -> None:
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding
        sys.stdout.write(text.encode(encoding, errors="backslashreplace").decode(encoding))
    sys.stdout.flush()


async def chat(cfg: Config) -> int:
    from .providers import VENDORS, get_provider

    vendor, _ = split_spec(cfg.provider)
    if VENDORS.get(vendor) in {"chatgpt", "gemini_live", "gemini_computer_use", "openai_realtime"}:
        raise ConfigError("chat requires a text provider, e.g. --provider ollama:your-model")
    history = Conversation()
    provider = get_provider(cfg.provider, cfg)
    interactive = sys.stdin.isatty()
    if interactive:
        _write(f"Chat with {cfg.provider}. Up to 8 turns in memory. /history /undo /clear /exit\n")
    exit_code = 0
    try:
        while True:
            if interactive:
                _write("> ")
            line = sys.stdin.readline()
            if not line:
                break
            question = line.strip()
            if not question:
                continue
            if question == "/exit":
                break
            if question == "/clear":
                history.clear()
                _write("Conversation cleared.\n")
                continue
            if question == "/undo":
                _write("Last exchange removed.\n" if history.undo() else "No exchanges to remove.\n")
                continue
            if question == "/history":
                if not history.turns:
                    _write("Conversation is empty.\n")
                for prompt, answer in history.turns:
                    _write(f"You: {prompt}\nAssistant: {answer}\n")
                continue
            try:
                await reply(provider, history, question, _write)
            except Exception as exc:
                exit_code = 1
                print(f"chat: {error_text(exc)}", file=sys.stderr)
            _write("\n")
    finally:
        await aclose_all()
    return exit_code
