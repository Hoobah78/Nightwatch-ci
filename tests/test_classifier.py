"""Classifier tests: log parsing, prior classification, re-run confirmation."""

import unittest

from nightwatch.classifier import classify_prior, confirm_category, parse_failures

REGRESSION_LOG = """\
test_add (test_calc.TestCalc.test_add) ... FAIL
test_subtract (test_calc.TestCalc.test_subtract) ... ok

======================================================================
FAIL: test_add (test_calc.TestCalc.test_add)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_calc.py", line 9, in test_add
    self.assertEqual(add(2, 3), 5)
AssertionError: -1 != 5

----------------------------------------------------------------------
Ran 4 tests in 0.001s

FAILED (failures=1)
"""

FLAKE_LOG = """\
test_upstream_fetch (test_flaky.TestFlaky.test_upstream_fetch) ... ERROR

======================================================================
ERROR: test_upstream_fetch (test_flaky.TestFlaky.test_upstream_fetch)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_flaky.py", line 24, in test_upstream_fetch
    raise TimeoutError("simulated upstream timeout after 3000ms (attempt 1)")
TimeoutError: simulated upstream timeout after 3000ms (attempt 1)

----------------------------------------------------------------------
Ran 5 tests in 0.002s

FAILED (errors=1)
"""

ENV_LOG = """\
test_expected_fixture_loads (test_data.TestData.test_expected_fixture_loads) ... ERROR

======================================================================
ERROR: test_expected_fixture_loads (test_data.TestData.test_expected_fixture_loads)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_data.py", line 17, in test_expected_fixture_loads
    with open(path, "r", encoding="utf-8") as fh:
FileNotFoundError: [Errno 2] No such file or directory: '/ci/workspace/data/expected.json'

----------------------------------------------------------------------
Ran 5 tests in 0.002s

FAILED (errors=1)
"""

GREEN_LOG = "Ran 4 tests in 0.001s\n\nOK\n"


class TestParseFailures(unittest.TestCase):
    def test_parses_assertion_failure(self):
        failures, tests_run = parse_failures(REGRESSION_LOG)
        self.assertEqual(tests_run, 4)
        self.assertEqual(len(failures), 1)
        f = failures[0]
        self.assertEqual(f.test_name, "test_add")
        self.assertEqual(f.exc_type, "AssertionError")
        self.assertEqual(f.message, "-1 != 5")
        self.assertEqual(f.kind, "FAIL")

    def test_parses_timeout_error(self):
        failures, _ = parse_failures(FLAKE_LOG)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0].exc_type, "TimeoutError")
        self.assertEqual(failures[0].kind, "ERROR")

    def test_parses_file_not_found(self):
        failures, _ = parse_failures(ENV_LOG)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0].exc_type, "FileNotFoundError")

    def test_green_log_has_no_failures(self):
        failures, tests_run = parse_failures(GREEN_LOG)
        self.assertEqual(failures, [])
        self.assertEqual(tests_run, 4)


class TestPrior(unittest.TestCase):
    def test_assertion_prior_is_regression(self):
        c = classify_prior(REGRESSION_LOG)
        self.assertEqual(c.category, "regression")
        self.assertGreaterEqual(c.confidence, 0.8)

    def test_timeout_prior_is_flake(self):
        c = classify_prior(FLAKE_LOG)
        self.assertEqual(c.category, "flake")

    def test_missing_file_prior_is_environment(self):
        c = classify_prior(ENV_LOG)
        self.assertEqual(c.category, "environment")

    def test_green_prior_is_unknown(self):
        c = classify_prior(GREEN_LOG)
        self.assertEqual(c.category, "unknown")
        self.assertEqual(c.failures, [])


class TestConfirm(unittest.TestCase):
    def test_disappearing_failure_confirms_flake(self):
        prior = classify_prior(FLAKE_LOG)
        final = confirm_category(prior, [])
        self.assertEqual(final.category, "flake")
        self.assertGreaterEqual(final.confidence, 0.9)

    def test_identical_failure_confirms_regression(self):
        prior = classify_prior(REGRESSION_LOG)
        rerun_failures, _ = parse_failures(REGRESSION_LOG)
        final = confirm_category(prior, rerun_failures)
        self.assertEqual(final.category, "regression")
        self.assertGreaterEqual(final.confidence, 0.9)

    def test_identical_env_failure_confirms_environment(self):
        prior = classify_prior(ENV_LOG)
        rerun_failures, _ = parse_failures(ENV_LOG)
        final = confirm_category(prior, rerun_failures)
        self.assertEqual(final.category, "environment")

    def test_changed_signature_is_flake_suspect(self):
        prior = classify_prior(REGRESSION_LOG)
        other_failures, _ = parse_failures(FLAKE_LOG)
        final = confirm_category(prior, other_failures)
        self.assertEqual(final.category, "flake")
        self.assertLess(final.confidence, 0.9)


if __name__ == "__main__":
    unittest.main()
