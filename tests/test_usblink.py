# SPDX-License-Identifier: Unlicense
"""The PICO 4's USB network gadget for overpressure's usblink: what its systems set up.

overpressure tests the link's check itself (its tests/test_usblink.py); here: the gadget is the one overpressure's
runtime makes with the PICO 4's values (initramfs/etc/overpressure/headset).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from devices.phoenix import tooling
from overpressure.api.v2 import recovery_ramdisk

ROOT = Path(__file__).resolve().parent.parent
VALUES = ROOT / "initramfs" / "etc" / "overpressure" / "headset"


class GadgetTests(unittest.TestCase):
    def test_the_gadget_is_the_one_recovery_makes(self):
        script = (recovery_ramdisk.RUNTIME / "usr/libexec/overpressure/usb-gadget").read_text(encoding="utf-8")
        self.assertIn(f'write 0x{tooling.GADGET.vendor} "$G/idVendor"', script)
        self.assertIn(f'write 0x{tooling.GADGET.product} "$G/idProduct"', script)
        self.assertIn('write "$OP_USB_PRODUCT" "$G/strings/0x409/product"', script)
        values = VALUES.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'^OP_USB_PRODUCT="(.+)"$', values, re.MULTILINE), [tooling.GADGET.label])
        self.assertEqual(re.findall(r"^OP_HOST_IP=(\S+)$", values, re.MULTILINE), [tooling.GADGET.host_ip])
        (headset,) = re.findall(r"^OP_IP=(\S+)$", values, re.MULTILINE)
        self.assertTrue(tooling.GADGET.in_network(f"{headset}/32"))


if __name__ == "__main__":
    unittest.main()
