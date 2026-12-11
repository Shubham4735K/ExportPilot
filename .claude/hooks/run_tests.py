"""Stop hook: run `pytest -q`; exit 2 (block stop, feed output back to Claude) if tests fail.

Skips (exit 0) when there are no test files yet, pytest isn't installed, or pytest collects nothing.
If Claude is already continuing because of this hook (stop_hook_active) and tests still fail,
it blocks once more but tells Claude to report the failure instead of looping forever.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2]))
TEST_DIRS = [ROOT / "tests", ROOT / "backend" / "tests"]
NO_TESTS_COLLECTED = 5


def has_test_files() -> bool:
    for d in TEST_DIRS:
        if d.is_dir() and (any(d.rglob("test_*.py")) or any(d.rglob("*_test.py"))):
            return True
    return False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        payload = {}

    if not has_test_files():
        return 0

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=280,
        )
    except subprocess.TimeoutExpired:
        print("pytest -q timed out after 280s.", file=sys.stderr)
        return 2

    if "No module named pytest" in proc.stderr:
        return 0
    if proc.returncode in (0, NO_TESTS_COLLECTED):
        return 0

    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-60:])
    msg = f"pytest -q failed (exit {proc.returncode}). Fix the failures before finishing.\n{tail}"
    if payload.get("stop_hook_active"):
        msg += (
            "\n\nTests are still failing after a previous attempt. If you cannot fix them, "
            "stop and report the failing tests and why to the user."
        )
    print(msg, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
