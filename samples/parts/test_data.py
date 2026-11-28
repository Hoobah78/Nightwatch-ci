"""Needs the data/expected.json fixture. In the 'environment' scenario CI
forgets to ship the fixture, so this errors with FileNotFoundError — an
environment problem, not a code regression.
"""

import json
import os
import unittest


class TestData(unittest.TestCase):
    def test_expected_fixture_loads(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "data", "expected.json")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["answer"], 42)


if __name__ == "__main__":
    unittest.main()
