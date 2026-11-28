"""A deliberately flaky test: it simulates an upstream service that times
out on the first attempt and recovers afterwards. State lives in a counter
file inside the workspace, exactly as CI left it, so a re-run passes.
"""

import os
import unittest


class TestFlaky(unittest.TestCase):
    def test_upstream_fetch(self):
        here = os.path.dirname(os.path.abspath(__file__))
        state = os.path.join(here, ".flake_counter")
        n = 0
        if os.path.exists(state):
            with open(state, "r", encoding="utf-8") as fh:
                n = int((fh.read() or "0").strip() or 0)
        with open(state, "w", encoding="utf-8") as fh:
            fh.write(str(n + 1))
        if n < 1:
            raise TimeoutError(
                "simulated upstream timeout after 3000ms (attempt %d)" % (n + 1)
            )
        self.assertEqual("ok", "ok")


if __name__ == "__main__":
    unittest.main()
