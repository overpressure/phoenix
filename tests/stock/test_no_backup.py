# SPDX-License-Identifier: Unlicense
"""PICO OS's files come from PICO OS's partitions only, never from the headset's own data.

They come from the headset's backup and reach the data partition at the install
(tooling/stock/stockfiles.py); the headset's own factory data is read from its persist partition at boot
(sm8250-persist.service).
"""

import unittest
from pathlib import Path

from devices.phoenix.tooling.stock import assets, stockfiles
from overpressure.api.v2 import REPO

ROOT = Path(__file__).resolve().parents[2]


def read(path: Path) -> str:
    """Return a file's text."""
    return path.read_text(encoding="utf-8")


class ExtractionTests(unittest.TestCase):
    def test_extraction_reads_only_pico_os_s_own_partitions_never_the_headsets(self):
        # PICO OS's partitions in the backup, never persist.
        self.assertNotIn("persist", {partition for partition, _logical in assets.BACKUP_IMAGES.values()})
        self.assertNotRegex(read(ROOT / "tooling/stock/assets.py"), r"persist\.bin|lun\d/")
        for name, kind in assets.KINDS.items():
            self.assertTrue(set(kind.images) <= set(assets.BACKUP_IMAGES), name)

    def test_the_headsets_own_data_stays_in_persist(self):
        # The image and PICO OS's files on the data partition link to persist, never copy from it.
        self.assertTrue(all(t.startswith("/mnt/vendor/persist/") for t in stockfiles.TREE_LINKS.values()))
        build = read(ROOT / "userspace/build.sh") + read(REPO / "overpressure/build/build-userspace.sh")
        self.assertNotIn("wlan_mac.bin", build)
        self.assertIn('mkdir -p "$T/mnt/vendor/persist"', build)


if __name__ == "__main__":
    unittest.main()
