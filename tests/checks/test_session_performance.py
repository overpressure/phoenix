# SPDX-License-Identifier: Unlicense
"""The runner's line for session-performance's verdict, on golden verdicts."""

import unittest

from devices.phoenix.tooling.checks import userspace

LIMITS = {
    "commit_hz_min": 85.5,
    "late_percent_max": 1.0,
    "stalls_max": 0,
    "hottest_c_max": 90.0,
    "job_margin_p99_ms_min": 1.0,
}

# session-performance's verdict on 30 s of Valve's session at 90 commits per second, 61.5 °C.
PASSED = {
    "status": "passed",
    "failures": [],
    "window_seconds": 30.0,
    "commit_hz": 90.0,
    "late_percent": 0.07,
    "stalls": 0,
    "gpu_ms": {"mean": 3.1, "p90": 4.0, "max": 9.8},
    "job_margin_ms": None,
    "web_helper_gpu_percent": None,
    "hottest_c": 61.5,
    "max_interval_ms": 20.4,
    "limits": LIMITS,
}

# The same window at 90.5 °C.
HOT = {**PASSED, "status": "failed", "failures": ["hottest zone 90.5 °C, above 90.0 °C"], "hottest_c": 90.5}

# A window with the job margins measured, after Steam's panels went quiet.
QUIET = {
    **PASSED,
    "job_margin_ms": {"p50": 7.1, "p99": 6.3, "frames": 900, "without_a_job": 0},
    "web_helper_gpu_percent": 0.0,
    "hottest_c": 60.0,
}


class RunnerLineTests(unittest.TestCase):
    def test_the_line_names_the_verdict_its_numbers_and_the_failures(self):
        self.assertIn("passed", userspace.format_valve_performance(PASSED))
        self.assertIn("90.0 commits/s", userspace.format_valve_performance(PASSED))
        self.assertIn("hottest zone 90.5 °C, above 90.0 °C", userspace.format_valve_performance(HOT))
        self.assertIn("6.3", userspace.format_valve_performance(QUIET))  # the job margin's p99
        self.assertIn("no verdict", userspace.format_valve_performance(None))


if __name__ == "__main__":
    unittest.main()
