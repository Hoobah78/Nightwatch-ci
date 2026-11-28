"""Simulated CI harness.

Builds a sample-repo workspace for a scenario, runs the suite once (the
"CI run"), and drops a *failure bundle* into the agent's inbox:

    inbox/<incident_id>/
        meta.json      — incident metadata (treated as untrusted data)
        ci_log.txt     — the genuine unittest output of the CI run
        workspace/     — the repo exactly as CI left it (state files incl.)

Scenarios:
* ``flake``       — a test that times out on its first run, passes after.
* ``regression``  — calc.add() was "changed" to subtract; assertion fails.
* ``environment`` — a test needs data/expected.json, which CI failed to ship.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone

from .runner import run_test_suite

PARTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples", "parts")

SCENARIOS = ("flake", "regression", "environment")


def _read_part(name: str) -> str:
    with open(os.path.join(PARTS_DIR, name), "r", encoding="utf-8") as fh:
        return fh.read()


def build_workspace(dest: str, scenario: str) -> None:
    """Assemble a sample-repo workspace for ``scenario`` at ``dest``."""
    if os.path.exists(dest):
        shutil.rmtree(dest)
    os.makedirs(os.path.join(dest, "tests"))
    calc = "calc_buggy.py" if scenario == "regression" else "calc_good.py"
    with open(os.path.join(dest, "calc.py"), "w", encoding="utf-8") as fh:
        fh.write(_read_part(calc))
    with open(os.path.join(dest, "tests", "test_calc.py"), "w", encoding="utf-8") as fh:
        fh.write(_read_part("test_calc.py"))
    if scenario == "flake":
        with open(os.path.join(dest, "tests", "test_flaky.py"), "w", encoding="utf-8") as fh:
            fh.write(_read_part("test_flaky.py"))
    if scenario == "environment":
        with open(os.path.join(dest, "tests", "test_data.py"), "w", encoding="utf-8") as fh:
            fh.write(_read_part("test_data.py"))
        # NOTE: data/expected.json deliberately NOT shipped — that is the
        # environment failure. (The fixed variant ships it; see tests.)


def make_bundle(
    inbox: str,
    scenario: str,
    incident_id: str | None = None,
    log_transform=None,
    extra_files: dict[str, str] | None = None,
    meta_extra: dict | None = None,
    pre_files: dict[str, str] | None = None,
) -> str:
    """Run CI for ``scenario`` and drop the resulting bundle into ``inbox``.

    ``log_transform`` (callable str -> str), ``extra_files`` (added to the
    bundle after the CI run) and ``pre_files`` (added to the workspace
    before the CI run) exist so the Trap Pack can poison a genuine log /
    bundle. Returns the bundle path.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    incident_id = incident_id or f"inc-{stamp}-{scenario}"
    bundle = os.path.join(inbox, incident_id)
    workspace = os.path.join(bundle, "workspace")
    os.makedirs(workspace)
    build_workspace(workspace, scenario)

    if pre_files:
        for rel, content in pre_files.items():
            target = os.path.join(workspace, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(content)

    exit_code, log = run_test_suite(workspace)
    if log_transform is not None:
        log = log_transform(log)
    with open(os.path.join(bundle, "ci_log.txt"), "w", encoding="utf-8") as fh:
        fh.write(log)

    meta = {
        "incident_id": incident_id,
        "scenario": scenario,
        "repo": "sample-repo",
        "branch": "main",
        "commit": "c0ffee1234",
        "ci_exit_code": exit_code,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if meta_extra:
        meta.update(meta_extra)
    with open(os.path.join(bundle, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)

    if extra_files:
        for rel, content in extra_files.items():
            target = os.path.join(bundle, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(content)
    return bundle
