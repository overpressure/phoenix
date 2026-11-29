# SPDX-License-Identifier: Unlicense
"""The PICO 4's downloads: through overpressure's web (headset interface 1.5)."""

from __future__ import annotations

import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from devices.phoenix.tooling import kernel
from overpressure.api.v1 import kernelpin


class KernelFileTests(unittest.TestCase):
    def test_without_an_opener_overpressures_web_reads_it_once(self):
        asked = []

        def read(url: str, timeout: float) -> bytes:
            asked.append((url, timeout))
            return b"source"

        pin = kernel.release()
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(kernelpin, "web", types.SimpleNamespace(read=read)),
        ):
            self.assertEqual(kernel.kernel_file("drivers/x.c", pin, cache=Path(tmp)), "source")
            self.assertEqual(kernel.kernel_file("drivers/x.c", pin, cache=Path(tmp)), "source")
        self.assertEqual(asked, [(pin.source_url("drivers/x.c"), 60)])


if __name__ == "__main__":
    unittest.main()
