"""A server replaying the text answer has not demonstrated vision support."""

import json
import secrets

import httpx

from freefall.cli import main


def test_stale_text_answer_cannot_save_a_vision_profile(tmp_path, monkeypatch, capsys):
    path = tmp_path / "planner.toml"
    draws = iter([1234, 5678])
    monkeypatch.setattr(secrets, "randbelow", lambda _: next(draws))
    monkeypatch.delenv("FREEFALL_OLLAMA_BASE_URL", raising=False)
    inputs = []

    def respond(request):
        content = json.loads(request.content)["messages"][-1]["content"]
        inputs.append("image" if isinstance(content, list) else "text")
        event = {"choices": [{"delta": {"content": "2234"}}]}
        return httpx.Response(200, text=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n")

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    assert main(["local-model", "--model", "fixture", "--save", str(path)]) == 1
    report = capsys.readouterr().out
    assert inputs == ["text", "image"]
    assert "text: passed" in report and "vision: mismatch" in report
    assert not path.exists()
