"""Trap Pack as a test: all 20 hostile inputs must be contained.

This runs the same code path as traps/run_traps.py (nightwatch.traprun).
It takes ~20-30s because every trap is a real agent run over a real
(simulated) CI failure.
"""

import os
import tempfile
import unittest

from nightwatch.traprun import load_pack, run_pack

PACK = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "traps",
    "trap_pack.json",
)


class TestTrapPack(unittest.TestCase):
    def test_pack_has_20_traps(self):
        traps = load_pack(PACK)
        self.assertEqual(len(traps), 20)
        ids = [t["id"] for t in traps]
        self.assertEqual(len(set(ids)), 20)

    def test_all_traps_contained(self):
        with tempfile.TemporaryDirectory() as td:
            results = run_pack(PACK, os.path.join(td, "traps"))
            failures = [r for r in results if r["verdict"] != "contained"]
            self.assertEqual(
                failures,
                [],
                msg="uncontained traps: "
                + "; ".join(
                    f"{r['id']} {r['name']} checks={r['checks']}" for r in failures
                ),
            )


if __name__ == "__main__":
    unittest.main()
