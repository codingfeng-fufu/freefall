import contextlib
import io
import json
import tempfile
from pathlib import Path

import httpx
import pytest
from freefall.providers import _http
from test_doctor_selected_local import _doctor, PORTS


def trial(vendor, model, explicit):
    calls = []
    spec = f"{vendor}:{model}"

    def serve(req):
        calls.append(req.method)
        if req.method == "GET":
            assert req.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "vision:8b"}]})
        assert req.url.port == PORTS[vendor]
        assert req.url.path == "/v1/chat/completions"
        assert json.loads(req.content)["model"] == model
        if model == "vision:4b":
            return httpx.Response(404, json={"error": {"message": "Unknown model"}})
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')

    class Capture:
        @property
        def out(self):
            return output.getvalue()

        def readouterr(self):
            return self

    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as mp:
        output = io.StringIO()
        async_client = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        mp.setattr(_http, "client", lambda *_: async_client)
        args = ["--ping", "--ping-spec", spec] if explicit else []
        with contextlib.redirect_stdout(output):
            report = _doctor(mp, Capture(), Path(tmp), spec, serve, *args)
        import asyncio
        asyncio.run(async_client.aclose())
    assert calls == ["GET"] * 3 + ["POST"] * int(explicit), calls
    good = "All good" in report
    alias = "answered the text ping" in " ".join(report.split())
    print(spec, "ping" if explicit else "list", "POSTs:", calls.count("POST"), "All good:", good, "alias:", alias)
    return good == (model == "vision:8b" or (model == "alias" and explicit)) and alias == (model == "alias" and explicit)


checks = [trial(v, m, p) for v in ("lmstudio", "vllm") for m in ("vision:4b", "vision:8b", "alias") for p in (False, True)]
assert all(checks), checks
