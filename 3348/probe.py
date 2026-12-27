import contextlib
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from freefall.audio import local_speech
from freefall.cli import main
from test_local_speech import files, SPEC, web


def trial(free):
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as mp:
        payload = files.__wrapped__(mp, Path(tmp))
        seen = []
        client = web(payload, seen)
        mp.setattr(local_speech, "python_supported", lambda: True)
        mp.setattr(local_speech, "runtime_available", lambda: True)
        mp.setattr(httpx, "Client", lambda **kwargs: client)
        mp.setattr("shutil.disk_usage", lambda d: SimpleNamespace(free=free))
        mp.setattr("signal.signal", lambda *_: None)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = main(["speech-model", "install", SPEC])
        files_count = len(list(local_speech.model_dir(SPEC).iterdir()))
        print("Free:", free, "exit:", rc, "GETs:", len(seen), "files:", files_count)
        if output.getvalue().startswith("error "):
            print(output.getvalue().strip())
        client.close()
        return rc, len(seen), files_count


short = trial(3000)
fit = trial(5010)
assert fit == (0, 2, 2), fit
assert short == (1, 0, 0), short
