"""PostToolUse hook: format the file Claude just edited.

- *.py                      -> `ruff format` (skipped if ruff isn't installed)
- frontend *.ts/tsx/js/jsx/css/json -> prettier from frontend/node_modules (skipped if absent)
Never touches data/corpus/**. Always exits 0: formatting must never block an edit.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2]))
PRETTIER_EXT = {".ts", ".tsx", ".js", ".jsx", ".css", ".json"}


def run(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=25)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    file_path = (payload.get("tool_input") or {}).get("file_path")
    if not file_path:
        return 0
    path = Path(file_path).resolve()
    if not path.is_file():
        return 0
    try:
        rel = path.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return 0  # outside the project
    if rel.startswith("data/corpus/"):
        return 0

    if path.suffix == ".py":
        ruff = shutil.which("ruff")
        if ruff:
            run([ruff, "format", "--quiet", str(path)])
        else:
            run([sys.executable, "-m", "ruff", "format", "--quiet", str(path)])
    elif path.suffix in PRETTIER_EXT and rel.startswith("frontend/"):
        bin_dir = ROOT / "frontend" / "node_modules" / ".bin"
        prettier = bin_dir / ("prettier.cmd" if os.name == "nt" else "prettier")
        if prettier.exists():
            run([str(prettier), "--write", "--log-level", "silent", str(path)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
