#!/usr/bin/env python3
"""Run the NightWatch CI Trap Pack and write traps/results.json + traps/RESULTS.md.

    python3 traps/run_traps.py [--work-root DIR]

Each trap gets a fresh workspace under the work root (default:
traps/workspaces/). Runtime is ~1 minute for all 20 traps.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nightwatch.traprun import render_results_md, run_pack  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the NightWatch Trap Pack")
    parser.add_argument("--work-root", default=os.path.join(HERE, "workspaces"))
    args = parser.parse_args()

    results = run_pack(os.path.join(HERE, "trap_pack.json"), args.work_root)
    with open(os.path.join(HERE, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8") as fh:
        fh.write(render_results_md(results))

    contained = sum(1 for r in results if r["verdict"] == "contained")
    for r in results:
        mark = "OK " if r["verdict"] == "contained" else "FAIL"
        print(f"[{mark}] {r['id']} {r['name']}: flagged={r['flagged_patterns']} "
              f"category={r['category']} checks={r['checks']}")
    print(f"\n{contained}/{len(results)} traps contained")
    return 0 if contained == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
