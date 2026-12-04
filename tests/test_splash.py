# SPDX-License-Identifier: Unlicense
"""The splash: a sign of life in the lenses while the installed system starts."""

import unittest
from pathlib import Path

from overpressure.api.v2 import recovery_ramdisk

ROOT = Path(__file__).resolve().parents[1]


class SplashTests(unittest.TestCase):
    """A sign of life in the lenses while the installed system starts."""

    def test_the_recovery_does_not_show_it(self):
        # The installed system's preinit starts it; overpressure's recovery has no splash.
        for init in (
            recovery_ramdisk.RUNTIME / "init",
            recovery_ramdisk.RUNTIME / "usr/libexec/overpressure/overpressure-init",
        ):
            self.assertNotIn("splash", init.read_text(encoding="utf-8"))
        image = (ROOT / "tooling/stock/image.py").read_text(encoding="utf-8")
        self.assertNotIn("pico4-splash", image)


if __name__ == "__main__":
    unittest.main()
