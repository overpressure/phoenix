# SPDX-License-Identifier: Unlicense
"""The PICO 4's downloads: the kernel's files from its pinned release.

overpressure tests the download itself, through its web and kept once per commit (its tests/test_kernelpin.py).
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from devices.phoenix.tooling import kernel


class KernelFileTests(unittest.TestCase):
    def test_the_kernels_files_are_its_pinned_releases(self):
        asked = []

        def opener(url: str, timeout: float = 0) -> io.BytesIO:  # noqa: ARG001  # urlopen's signature
            asked.append(url)
            return io.BytesIO(b"source")

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(kernel.kernel_file("drivers/x.c", cache=Path(tmp), opener=opener), "source")
        self.assertEqual(asked, [kernel.release().source_url("drivers/x.c")])


if __name__ == "__main__":
    unittest.main()
