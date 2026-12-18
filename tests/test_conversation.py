"""Offline multi-turn chat through the CLI and the provider interface."""

import asyncio
from io import StringIO

import pytest

from freefall import cli
from freefall.conversation import Conversation
from freefall.providers import Message, ProviderError
from freefall.providers.fake import FakeProvider


def test_history_keeps_complete_pairs_and_always_sends_the_current_request():
    history = Conversation(max_turns=2, max_chars=10)
    history.append("a", "01")
    history.append("b", "23")
    history.append("c", "45")
    assert history.messages("继续") == [
        Message("user", "b"),
        Message("assistant", "23"),
        Message("user", "c"),
        Message("assistant", "45"),
        Message("user", "继续"),
    ]
    history.append("long", "reply")
    assert history.messages("now") == [Message("user", "long"), Message("assistant", "reply"), Message("user", "now")]
    history.append("too long", "to retain")
    assert history.messages("x" * 100) == [Message("user", "x" * 100)]


def test_undo_and_clear_do_not_mutate_an_earlier_request():
    history = Conversation()
    history.append("one", "first")
    request = history.messages("two")
    history.append("two", "second")
    assert history.undo()
    assert history.messages("two") == request
    history.clear()
    assert not history.undo()
    assert history.messages("three") == [Message("user", "three")]
    assert len(request) == 3


def test_cli_follow_ups_are_role_separated_and_commands_stay_local(monkeypatch, tmp_path, capsys):
    provider = FakeProvider(script=["青松", "青松", "rewrite", "fresh"], chunk=1)
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: provider)
    monkeypatch.setattr("sys.stdin", StringIO("代号？\n再说一次\n/history\n/undo\n重写\n/clear\n你好\n/exit\n"))
    config = tmp_path / "test.toml"
    config.write_text('provider = "fake:demo"\n', encoding="utf-8")
    assert cli.main(["chat", "--config", str(config)]) == 0
    calls = provider.calls
    assert len(calls) == 4
    assert all(call["images"] == 0 for call in calls)
    assert calls[1]["messages"] == [
        Message("user", "代号？"),
        Message("assistant", "青松"),
        Message("user", "再说一次"),
    ]
    assert calls[2]["messages"] == calls[1]["messages"][:2] + [Message("user", "重写")]
    assert calls[3]["messages"] == [Message("user", "你好")]
    assert "代号？" in capsys.readouterr().out


def test_failed_empty_and_interrupted_turns_are_not_sent_back(monkeypatch, tmp_path):
    class Interrupted(FakeProvider):
        async def stream(self, messages, **kwargs):
            self.calls.append(messages)
            if len(self.calls) == 1:
                yield "partial"
                raise ProviderError("stream interrupted")
            if len(self.calls) == 2:
                yield "  "
                return
            if len(self.calls) == 3:
                self.timing.truncated = True
                yield "cut off"
                return
            self.timing.truncated = False
            yield "ok"

    provider = Interrupted()
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: provider)
    monkeypatch.setattr("sys.stdin", StringIO("first\nempty\ntruncated\nlast\n/exit\n"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["chat", "--provider", "fake:demo"]) == 1
    assert provider.calls[-1] == [Message("user", "last")]


def test_repeated_stream_chunks_are_kept_once():
    from freefall.chat import reply

    provider = FakeProvider(script=["a longer response\n"], chunk=2, unreliable_seed=2, restart_after=2)
    history = Conversation()
    parts = []
    asyncio.run(reply(provider, history, "hi", parts.append))
    assert "".join(parts) == "a longer response\n"
    assert history.messages("next")[1] == Message("assistant", "a longer response\n")


@pytest.mark.parametrize("spec", ["codex:", "chatgpt:", "gemini-live:m", "gemini-computer-use:m", "realtime:m"])
def test_chat_rejects_action_and_live_providers_before_input(monkeypatch, spec, capsys):
    def unexpected(*args):
        pytest.fail("opened a provider before checking chat support")

    monkeypatch.setattr("freefall.providers.get_provider", unexpected)
    assert cli.main(["chat", "--provider", spec]) == 2
    assert "text provider" in capsys.readouterr().err


def test_chat_prints_action_like_text_without_starting_a_task(monkeypatch, tmp_path, capsys):
    provider = FakeProvider(script=["click 100 200\n", "第二轮"])
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: provider)
    monkeypatch.setattr("sys.stdin", StringIO("第一问\n/undo\n第二问\n"))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["chat", "--provider", "fake:demo"]) == 0
    assert "click 100 200" in capsys.readouterr().out
    assert provider.calls[1]["messages"] == [Message("user", "第二问")]
    assert not list(tmp_path.iterdir())


def test_session_ends_at_eof_and_another_starts_empty(monkeypatch, tmp_path):
    model = FakeProvider(script=["one", "two"])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: model)
    for question in ["old", "new"]:
        monkeypatch.setattr("sys.stdin", StringIO(question + "\n"))
        assert cli.main(["chat", "--provider", "fake:demo"]) == 0
    assert model.calls[1]["messages"] == [Message("user", "new")]


@pytest.mark.parametrize("limit", [0, -1])
def test_bad_history_limits_are_rejected(limit):
    with pytest.raises(ValueError):
        Conversation(max_turns=limit)
    with pytest.raises(ValueError):
        Conversation(max_chars=limit)
