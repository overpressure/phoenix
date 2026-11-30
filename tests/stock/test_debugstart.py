# SPDX-License-Identifier: Unlicense
"""PICO OS's debug start after a restore: the backup's boot image with Android's debug ramdisk files."""

from __future__ import annotations

import gzip
import re
import unittest

from devices.phoenix.tooling.development import device
from devices.phoenix.tooling.stock import debugstart
from overpressure.api.v2 import bootimg, cpio


def stock_boot(*, debug_ramdisk: bool = True) -> bytes:
    """Return a boot image laid out as PICO OS's: a first-stage init, and its debug_ramdisk mount point."""
    tree = cpio.Tree()
    tree.add_file("init", b"\x7fELF first stage", 0o750)
    tree.add_file("fstab.qcom", b"/dev/block/bootdevice/by-name/userdata /data f2fs\n", 0o640)
    if debug_ramdisk:
        tree.mkdir("debug_ramdisk")
    return bootimg.BootImage(
        2, 4096, b"kernel", gzip.compress(tree.to_cpio()), dtb=b"dtb", cmdline=b"androidboot.hardware=qcom"
    ).pack()


class ImageTests(unittest.TestCase):
    def test_the_stock_image_gets_the_three_files_and_keeps_its_kernel_device_tree_and_command_line(self):
        stock = stock_boot()
        made = bootimg.parse(debugstart.image(stock, b"(platform policy)"))
        old = bootimg.parse(stock)
        self.assertEqual((made.kernel, made.dtb, made.full_cmdline), (old.kernel, old.dtb, old.full_cmdline))
        nodes = bootimg.ramdisk_tree(made).nodes
        self.assertEqual(nodes[debugstart.MARK].data, b"")
        self.assertEqual(nodes[debugstart.POLICY].data, b"(platform policy)")  # PICO OS's own policy, unchanged
        props = nodes[debugstart.PROPS].data.decode()
        for line in ("ro.adb.secure=0", "persist.sys.usb.config=mtp,adb", "persist.vendor.usb.config=mtp,adb"):
            self.assertIn(line, props.splitlines())
        self.assertNotIn("ro.debuggable=1", props)  # the start keeps the stock rules
        self.assertEqual(nodes["init"].data, b"\x7fELF first stage")

    def test_an_init_without_a_debug_start_or_an_empty_policy_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no debug_ramdisk"):
            debugstart.image(stock_boot(debug_ramdisk=False), b"policy")
        # The restore asks first: a build without it starts the stock way (tooling/installer/install.py).
        self.assertTrue(debugstart.supported(stock_boot()))
        self.assertFalse(debugstart.supported(stock_boot(debug_ramdisk=False)))
        with self.assertRaisesRegex(ValueError, "empty"):
            debugstart.image(stock_boot(), b" \n")

    def test_the_bootloader_step_may_write_boot_back_over_edl(self):
        for name in ("abl", "boot", "boot_a"):
            self.assertTrue(re.fullmatch(device.Commands.RESTORE_PARTITIONS, name), name)
        for name in ("recovery", "super", "devinfo"):
            self.assertFalse(re.fullmatch(device.Commands.RESTORE_PARTITIONS, name), name)


if __name__ == "__main__":
    unittest.main()
