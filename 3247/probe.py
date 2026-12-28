import io
import contextlib
import tempfile
import os
from pathlib import Path
from freefall import cli
from freefall.config import load_config
from unittest.mock import patch

with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
    f = Path(folder) / "config.toml"
    for value in ("first", "second"):
        f.write_text('provider = "ollama:' + value + '"\n', encoding="utf-8")
        os.environ["FREEFALL_PROVIDER"] = "ollama:first"
        config = load_config(f)
        assert config.provider == "ollama:first"
        hints = [n for n in cli.doctor_notes(config) if "FREEFALL_PROVIDER" in n]
        print("File and environment", "equal" if value == "first" else "different", "override hints:", len(hints))
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = cli.main(["doctor", "--provider-source", "--config", str(f)])
        except SystemExit as exc:
            code = exc.code
    print("Exit:", code, "source:", output.getvalue().strip())
    assert code == 0 and hints
    assert output.getvalue().strip() == "Planner source: FREEFALL_PROVIDER (overrides --config)"
