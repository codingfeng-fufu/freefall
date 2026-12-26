"""Check the outbound messages after a correction, a one-off query and a topic switch."""

from io import StringIO

from freefall import cli
from freefall.providers.fake import FakeProvider


def test_corrected_fact_only_reaches_the_original_topic(tmp_path, monkeypatch):
    provider = FakeProvider(script=["ok"] * 16)
    monkeypatch.setattr("freefall.providers.get_provider", lambda *args: provider)
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    question = "When is our meeting?"
    lines = [
        "/recall on",
        "Our meeting is Monday. Actually, we moved the meeting to Friday.",
        *(["next"] * 8),
        "/once " + question,
        "/new other",
        question,
        "/switch 1",
        question,
        "/exit",
    ]
    monkeypatch.setattr("sys.stdin", StringIO("\n".join(lines) + "\n"))
    assert cli.main(["chat", "--provider", "fake:demo"]) == 0
    once, other, original = [call["messages"] for call in provider.calls[-3:]]
    assert [m.content for m in once] == [question]
    assert [m.content for m in other] == [question]
    assert "Friday" in original[-1].content
    assert all("Monday" not in m.content for m in original)
