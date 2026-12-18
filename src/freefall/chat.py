"""Text-only chat. Responses go to the terminal and never enter the action parser."""

from __future__ import annotations

import sys
from collections.abc import Callable

from .brain.stream_guard import StreamGuard
from .config import Config, ConfigError, split_spec
from .conversation import Conversation, Topics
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
    if guard.missing or provider.timing.truncated or provider.timing.finished is False:
        raise ProviderError("Incomplete reply. This exchange was left out of history.")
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


HELP = (
    "/remember name = value  /pins  /unpin name\n"
    "/new [title]  /topics  /switch N  /rename title  /close\n"
    "/context [1-8]  /once question  /history  /undo  /clear  /exit\n"
    "Start a message with // to send a literal slash.\n"
)


def _display(turns: tuple[tuple[str, str], ...]) -> None:
    if not turns:
        _write("No exchanges.\n")
    for prompt, answer in turns:
        _write(f"You: {prompt}\nAssistant: {answer}\n")


def _display_pins(history: Conversation) -> None:
    if not history.pins.items:
        _write("No pinned facts.\n")
    for name, value in history.pins.items.items():
        _write(f"Pin: {name} = {value}\n")


def _command(topics: Topics, command: str, argument: str) -> None:
    history = topics.current
    if argument and command not in {"/new", "/rename", "/switch", "/context", "/remember", "/unpin"}:
        raise ValueError("Unexpected argument. Use /help for commands.")
    if command == "/topics":
        for number, topic in topics.by_id.items():
            mark = "*" if number == topics.active else " "
            _write(
                f"{mark} {number}  {topic.title or 'Untitled'}  ({len(topic.context)} of {len(topic.turns)} turns in context)\n"
            )
    elif command == "/new":
        topics.new(argument)
    elif command == "/switch":
        if not argument.isdecimal() or len(argument) > 10:
            raise ValueError("Use /switch with a number from /topics.")
        topics.switch(int(argument))
    elif command == "/rename" and argument:
        history.title = argument
    elif command == "/close":
        topics.close()
    elif command == "/remember":
        name, sep, value = argument.partition("=")
        if not sep:
            raise ValueError("Use /remember name = value.")
        history.pins.put(name, value)
        _write(f"Pinned {name.strip()} to this topic until exit.\n")
    elif command == "/unpin":
        history.pins.remove(argument)
        _write("Pin removed. Previous exchanges remain in /history.\n")
    elif command == "/pins":
        _display_pins(history)
    elif command == "/context":
        if argument:
            if not argument.isdecimal() or len(argument) > 2:
                raise ValueError("Use /context with a number from 1 to 8.")
            history.use_last(int(argument))
        _write(f"Next request includes {len(history.context)} previous turns (limit {history.limit}).\n")
        if not argument:
            _display_pins(history)
            _display(history.context)
        return
    elif command == "/history":
        _display(history.turns)
    elif command == "/clear":
        history.clear()
        _write("Conversation cleared.\n")
    elif command == "/undo":
        _write("Last exchange removed.\n" if history.undo() else "No exchanges to remove.\n")
    elif command == "/help":
        _write(HELP)
    else:
        raise ValueError("Unknown or incomplete command. Use /help.")
    if command in {"/new", "/switch", "/rename", "/close"}:
        _write(f"Topic {topics.active}: {topics.current.title or 'Untitled'}\n")


async def chat(cfg: Config) -> int:
    from .providers import VENDORS, get_provider

    vendor, _ = split_spec(cfg.provider)
    if VENDORS.get(vendor) in {"chatgpt", "gemini_live", "gemini_computer_use", "openai_realtime"}:
        raise ConfigError("chat requires a text provider, e.g. --provider ollama:your-model")
    topics = Topics()
    provider = get_provider(cfg.provider, cfg)
    interactive = sys.stdin.isatty()
    if interactive:
        _write(f"Chat with {cfg.provider}. Topics last until exit. /help for commands.\n")
    exit_code = 0
    try:
        while True:
            if interactive:
                title = topics.current.title or "Untitled"
                _write(f"[{topics.active} {title} | {len(topics.current.context)} prior turns] > ")
            line = sys.stdin.readline()
            if not line:
                break
            question = line.strip()
            if not question:
                continue
            if question.lower() == "/exit":
                break
            history = topics.current
            if question.startswith("//"):
                question = question[1:]
            elif question.startswith("/"):
                parts = question.split(maxsplit=1)
                command = parts[0].lower()
                argument = parts[1] if len(parts) == 2 else ""
                if command == "/once" and argument:
                    question = argument
                    history = Conversation()
                else:
                    try:
                        _command(topics, command, argument)
                    except ValueError as exc:
                        print(f"chat: {exc}", file=sys.stderr)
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
