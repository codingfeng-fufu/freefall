"""Offline Windows integration tests for opt-in encrypted chat profiles."""

import sys
from io import StringIO

import pytest

from freefall import cli
from freefall.chat_profile import Profile
from freefall.chat_store import Changed, Damaged
from freefall.config import Config
from freefall.providers.fake import FakeProvider

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="uses Windows DPAPI")


def test_cli_resume_isolated_profile_and_purge(monkeypatch, tmp_path):
    model = FakeProvider(script=["first", "second", "third", "fourth", "fifth", "sixth"])
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: model)
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    def chat(commands, name):
        monkeypatch.setattr("sys.stdin", StringIO(commands + "\n"))
        return cli.main(["chat", "--provider", "fake:offline", "--memory", name])

    assert chat("/remember project=CEDAR\nCEDAR planning\n/once outside", "work") == 0
    assert [m.content for m in model.calls[1]["messages"]] == ["outside"]
    assert chat("unrelated", "other") == 0
    assert [m.content for m in model.calls[2]["messages"]] == ["unrelated"]
    assert chat("follow up\n/purge cedar", "work") == 0
    assert [m.content for m in model.calls[3]["messages"]][:2] == ["CEDAR planning", "first"]
    assert "CEDAR" in model.calls[3]["messages"][-1].content
    assert chat("continue", "work") == 0
    assert [m.content for m in model.calls[4]["messages"]] == ["follow up", "fourth", "continue"]
    files = list((tmp_path / "chat").glob("*.dpapi"))
    assert len(files) == 2
    assert all(b"follow up" not in path.read_bytes() for path in files)


def test_concurrent_delete_and_corruption_fail_closed(tmp_path):
    cfg = Config(provider="fake:demo", data_dir=str(tmp_path))
    first = Profile(cfg, "test")
    topics = first.load()
    topics.current.append("secret", "answer")
    first.save(topics)
    second = Profile(cfg, "test")
    stale = second.load()
    topics.current.clear()
    first.save(topics)
    with pytest.raises(Changed):
        second.store.check()
    with pytest.raises(Changed):
        second.save(stale)
    assert not second.load().current.turns
    first.store.path.write_bytes(b"unreadable")
    with pytest.raises(Damaged):
        first.load()
    with pytest.raises(Damaged):
        first.save(topics)
    assert first.store.path.read_bytes() == b"unreadable"


def test_failed_reload_does_not_authorize_a_stale_request_or_write(tmp_path):
    cfg = Config(provider="fake:demo", data_dir=str(tmp_path))
    profile = Profile(cfg, "work")
    previous = profile.load()
    previous.current.pins.put("project", "old")
    profile.save(previous)

    writer = Profile(cfg, "work")
    writer.load()
    writer.store.save({"version": 99, "topics": []})
    original = writer.store.path.read_bytes()
    with pytest.raises(Damaged):
        profile.load()
    with pytest.raises(Changed):
        profile.store.check()
    with pytest.raises(Damaged):
        profile.save(previous)
    assert writer.store.path.read_bytes() == original


def test_replace_failure_preserves_previous_profile_and_removes_temp(tmp_path, monkeypatch):
    import win32file

    profile = Profile(Config(provider="fake:demo", data_dir=str(tmp_path)), "work")
    topics = profile.load()
    topics.current.append("before", "complete")
    profile.save(topics)
    original = profile.store.path.read_bytes()

    def fail(*args):
        raise OSError("simulated failed replacement")

    monkeypatch.setattr(win32file, "MoveFileEx", fail)
    topics.current.append("after", "failed")
    with pytest.raises(OSError):
        profile.save(topics)
    assert profile.store.path.read_bytes() == original
    assert not list(profile.store.path.parent.glob("*.tmp"))
    assert profile.load().current.turns == (("before", "complete"),)


def test_reload_does_not_reuse_a_closed_topic_number(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", StringIO("/new Red\n/close\n/reload\n/new Blue\n/switch 1\n/switch 2\n/topics\n"))
    assert cli.main(["chat", "--provider", "fake:offline", "--memory", "topics"]) == 0
    output = capsys.readouterr()
    assert "Topic 3: Blue" in output.out
    assert "Unknown topic" in output.err
    assert "* 1  Untitled" in output.out
