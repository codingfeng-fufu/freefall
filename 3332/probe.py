import contextlib
import io
import os
import tempfile
from pathlib import Path
from freefall.cli import main

def trial(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            code = main(["replay", *args])
        except SystemExit as exc:
            code = exc.code
    output = stdout.getvalue() + stderr.getvalue()
    print("replay", *args, "exit", code, "private text shown", "private" in output, "empty warning", "no events" in output)
    if "--list" in args and code == 0:
        print(stdout.getvalue().strip())
    return code, output

with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
    root = Path("runs")
    root.mkdir()
    old = root / "earlier.jsonl"
    old.write_text('{"type":"run_done","t":3,"status":"timeout","summary":"private"}\n', encoding="utf-8")
    os.utime(old, (1700000000, 1700000000))
    (root / "latest.jsonl").touch()
    empty, message = trial("runs")
    listing, index = trial("--list", "runs")
    replay, text = trial("runs/earlier.jsonl")
    assert empty == 1 and "no events" in message and "private" not in message
    assert listing == 0 and "private" not in index and "timeout=1" in index
    assert replay == 0 and "timeout: private" in text
