"""The one and only way tests are executed: a fixed argv template.

No shell. No string from any log, file name, or bundle is ever interpolated
into this command. The subprocess gets a scrubbed environment (no inherited
secrets), a hard timeout, and runs inside a sandbox directory.
"""

from __future__ import annotations

import os
import subprocess
import sys

TEST_TIMEOUT_SECONDS = 30


def run_test_suite(workdir: str) -> tuple[int, str]:
    """Run the sample repo's unittest suite inside ``workdir``.

    Returns (exit_code, combined_output). Exit code 124 on timeout.
    """
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": os.path.abspath(workdir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    argv = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
    try:
        proc = subprocess.run(
            argv,
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = (exc.stderr or b"").decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return 124, out + err + "\n[runner] test run timed out\n"
