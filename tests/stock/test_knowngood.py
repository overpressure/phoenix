# SPDX-License-Identifier: Unlicense
"""tooling/stock/knowngood.py: firmware.json's pins by partition, each build found by its whole fingerprint."""

from __future__ import annotations

import unittest

from devices.phoenix.tooling.stock import knowngood
from devices.phoenix.tooling.stock.image import CATALOG
from overpressure.api.v2 import ota

#: The partitions each build's check pins besides the rescue's: raw, then the logical ones in super.
CHECKED = ("devcfg", "cmnlib", "cmnlib64", "imagefv", "qupfw", "dsp", "modem", "bluetooth")
LOGICAL = ("odm", "product", "vendor", "system")


class KnownGoodTests(unittest.TestCase):
    def setUp(self):
        self.builds = ota.load_catalog(CATALOG)

    def test_every_build_names_its_own_fingerprint(self):
        fingerprints = [build["fingerprint"] for build in self.builds.values()]
        self.assertEqual(len(set(fingerprints)), len(self.builds))
        for key, build in self.builds.items():
            version, region, _track = key.split("-")
            product = "Phoenix_ovs" if region == "global" else "Phoenix"
            self.assertTrue(build["fingerprint"].startswith(f"Pico/{product}/PICOA8110:10/{version}/smartcm."), key)

    def test_each_build_pins_every_partition_it_checks(self):
        for key, build in self.builds.items():
            found = knowngood.pins(build["fingerprint"])
            assert found is not None
            self.assertEqual(found[0], key)
            names = [p.partition for p in found[1]]
            self.assertEqual(names[: len(knowngood.PARTITIONS)], list(knowngood.PARTITIONS.values()), key)
            self.assertEqual(sorted(names[len(knowngood.PARTITIONS) :]), sorted(CHECKED + LOGICAL), key)
            self.assertEqual({p.partition for p in found[1] if p.within == "super"}, set(LOGICAL), key)
            for pin in found[1]:
                self.assertRegex(pin.sha256, "^[0-9a-f]{64}$")
                self.assertGreater(pin.size, 0)

    def test_the_china_build_of_the_same_version_has_other_pins(self):
        cn = knowngood.pins(self.builds["5.13.7-cn-seko"]["fingerprint"])
        global_ = knowngood.pins(self.builds["5.13.7-global-seko"]["fingerprint"])
        assert cn is not None
        assert global_ is not None
        self.assertNotEqual(cn[1], global_[1])

    def test_a_build_it_lacks_has_no_pins(self):
        self.assertIsNone(knowngood.pins("Pico/Phoenix_ovs/PICOA8110:10/5.13.9/smartcm.1800000000:user/dev-keys"))
        self.assertIsNone(knowngood.pins(""))
        self.assertIsNone(knowngood.pins("x", {"a": {"rescue": {}}}))


if __name__ == "__main__":
    unittest.main()
