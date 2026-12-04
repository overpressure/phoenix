# SPDX-License-Identifier: Unlicense
"""devices.phoenix.tooling.kernel: the PICO 4's pin of overpressure/linux.

overpressure tests the pin's download, its checks, the contracts' machinery and the build step
(tests/test_kernelpin.py).
"""

from __future__ import annotations

import io
import re
import tempfile
import unittest
from unittest import mock

from devices.phoenix.tooling import kernel


class CommandTests(unittest.TestCase):
    def test_check_reports_a_folder_against_the_pin(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(kernel.main(["check", tmp]), 1)
        self.assertEqual(len(re.findall(r"^error: .*: missing$", err.getvalue(), re.MULTILINE)), 4)


if __name__ == "__main__":
    unittest.main()
