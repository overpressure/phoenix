# SPDX-License-Identifier: Unlicense
"""Boot images with Valve's kernel (tooling/development/boot_images.py)."""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from devices.phoenix.tooling.development import boot_images, devloop
from overpressure.api.v2 import avb, bootimg, cpio, kernelimage

ROOT = Path(__file__).resolve().parents[2]


def stock_partition(total: int = 64 * 4096) -> bytes:
    """Build a partition with an AVB footer pointing at its vbmeta, as a stock image has one."""
    data = bytearray(total)
    vbmeta = b"AVB0" + b"\x11" * 252
    data[1000 : 1000 + len(vbmeta)] = vbmeta
    data[-64:] = avb.FOOTER.pack(avb.FOOTER_MAGIC, 1, 0, 1000, 1000, len(vbmeta))
    return bytes(data)


class RecoveryImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "out").mkdir()
        (self.tmp / "out" / "Image.gz").write_bytes(b"new kernel")
        (self.tmp / "out" / boot_images.DTB).write_bytes(b"new dtb")
        (self.tmp / "stock.img").write_bytes(stock_partition())

    def dev_recovery(self, cmdline: str, ramdisk: bytes = b"the recovery") -> Path:
        boot = bootimg.BootImage(
            header_version=2,
            page_size=4096,
            kernel=b"stock kernel",
            ramdisk=ramdisk,
            recovery_dtbo=b"overlays",
            dtb=b"stock dtb",
        ).with_cmdline(cmdline)
        path = self.tmp / "dev-recovery.img"
        path.write_bytes(avb.with_stock_vbmeta(stock_partition(), boot.pack()))
        return path

    def test_appended_archives_are_the_same_on_every_host(self):
        # gzip.compress writes the host's OS byte (Windows 0x0a, or 0xff); the images pin Unix.
        tree = cpio.Tree()
        tree.add_file("etc/overpressure/x", b"x\n")
        data = boot_images.appended(b"base", tree)
        self.assertEqual(data[:4], b"base")
        self.assertEqual(data[4 + 4 : 4 + 8], bytes(4))  # mtime 0
        self.assertEqual(data[4 + 9], 3)
        self.assertEqual(dict(cpio.read_cpio(gzip.decompress(data[4:])))["etc/overpressure/x"].data, b"x\n")

    def test_kernel_and_tree_replaced_recovery_ramdisk_kept(self):
        dev = self.dev_recovery(
            "androidboot.hardware=qcom panic=0 overpressure.test_run=dev-loop overpressure.part=recovery"
        )
        data = boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev)
        self.assertEqual(len(data), len(stock_partition()))
        self.assertEqual(avb.footer(data)[2], 256)
        image = bootimg.parse(data)
        self.assertEqual((image.kernel, image.dtb), (b"new kernel", b"new dtb"))
        self.assertEqual((image.ramdisk, image.recovery_dtbo), (b"the recovery", b"overlays"))
        words = image.full_cmdline.split()
        self.assertIn("overpressure.part=recovery", words)
        self.assertIn("overpressure.modules=0", words)
        # The test image's own panic setting replaces the image's; Android's words go.
        self.assertEqual([w for w in words if w.startswith("panic=")], ["panic=5"])
        self.assertNotIn("androidboot.hardware=qcom", words)

    def test_a_command_line_beyond_the_abls_field_is_refused(self):
        dev = self.dev_recovery("overpressure.part=recovery " + "x" * 500)
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev)

    def test_debug_adds_probe_logging_and_a_panic_for_fastboot(self):
        tree = cpio.Tree()
        for directory in ("usr", "usr/sbin", "etc", "etc/overpressure"):
            tree.mkdir(directory)
        tree.add_file("usr/sbin/pico4-reboot", b"ELF reboot", 0o755)
        tree.add_file("etc/overpressure/test-connect-timeout", b"600\n")
        recovery_ramdisk = gzip.compress(tree.to_cpio(), mtime=0)
        dev = self.dev_recovery("androidboot.hardware=qcom overpressure.part=recovery", recovery_ramdisk)
        image = bootimg.parse(boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, debug=True))
        self.assertIn("initcall_debug", image.full_cmdline.split())
        # The recovery stays first; the appended archive moves the real binary aside and replaces it.
        self.assertTrue(image.ramdisk.startswith(recovery_ramdisk))
        added = dict(cpio.read_cpio(gzip.decompress(image.ramdisk[len(recovery_ramdisk) :])))
        self.assertEqual(added["usr/libexec/overpressure/pico4-reboot-real"].data, b"ELF reboot")
        self.assertIn(b"/proc/sysrq-trigger", added["usr/sbin/pico4-reboot"].data)
        self.assertEqual(added["etc/overpressure/test-connect-timeout"].data, b"330\n")
        plain = bootimg.parse(boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev))
        self.assertNotIn("initcall_debug", plain.full_cmdline.split())
        self.assertEqual(plain.ramdisk, recovery_ramdisk)

    def test_direct_has_no_recovery_ramdisk_and_starts_the_system_image(self):
        dev = self.dev_recovery(
            "androidboot.hardware=qcom loop.max_part=7 overpressure.test_run=dev-loop overpressure.part=recovery"
        )
        data = boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, direct=True)
        # In recovery: the whole partition with the stock vbmeta, its own overlays, no ramdisk.
        self.assertEqual(len(data), len(stock_partition()))
        image = bootimg.parse(data)
        self.assertEqual((image.kernel, image.dtb, image.ramdisk), (b"new kernel", b"new dtb", b""))
        self.assertEqual(image.recovery_dtbo, b"overlays")
        words = image.full_cmdline.split()
        for word in boot_images.DIRECT + boot_images.DIRECT_ONESHOT:
            self.assertIn(word, words)
        # The display pipes stay with the planes, so that DisplayPort has one beside the panels.
        self.assertIn("msm.dpu_use_planar_cac=0", words)
        # The kernel's own words of the base stay; the recovery's and Android's go.
        self.assertIn("loop.max_part=7", words)
        self.assertFalse(
            [w for w in words if w.startswith(("overpressure.test_run", "overpressure.part", "overpressure.modules"))]
        )
        self.assertNotIn("androidboot.hardware=qcom", words)
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, direct=True, overlay=self.tmp)

    def test_boot_is_the_installed_systems_own_image(self):
        dev = self.dev_recovery("overpressure.test_run=dev-loop overpressure.part=recovery")
        data = boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, direct=True, boot=True)
        image = bootimg.parse(data)
        # A plain boot image (no AVB footer, no recovery overlays), no recovery.
        self.assertEqual(data, image.pack())
        self.assertEqual(
            (image.kernel, image.dtb, image.recovery_dtbo, image.ramdisk), (b"new kernel", b"new dtb", b"", b"")
        )
        words = image.full_cmdline.split()
        self.assertIn("overpressure.root=installed", words)
        # preinit's reboot into recovery after a failed start stays: recovery holds the dev image.
        self.assertNotIn("overpressure.failover=reboot", words)
        # The same bytes the headset makes itself for an update, from its recovery partition and boot.json.
        kernel = (self.tmp / "out/Image.gz").read_bytes(), (self.tmp / "out" / boot_images.DTB).read_bytes()
        self.assertEqual(data, kernelimage.installed_boot(dev.read_bytes(), *kernel, boot_images.RECIPE))
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, boot=True)

    def test_the_recipe_is_boot_json_in_the_build_tree(self):
        recipe = kernelimage.boot_recipe(ROOT / kernelimage.BOOT_RECIPE)
        self.assertEqual(
            (boot_images.DIRECT, boot_images.STOCK_ONLY, boot_images.MAX_CMDLINE),
            (recipe.words, recipe.stock_only, recipe.limit),
        )
        self.assertIn("devices/phoenix/boot.json", devloop.PROFILE.build_tree)

    def test_direct_records_the_kernel_as_its_build(self):
        dev = self.dev_recovery("overpressure.part=recovery")
        with mock.patch.object(boot_images.kernelinfo, "analyse") as analyse:
            analyse.return_value.version = "Linux version 7.2.0-pico4 (x) # SMP"
            info = boot_images.image_build_info(dev, b"new kernel", direct=True)
        self.assertEqual(info, {"kernel": "Linux version 7.2.0-pico4 (x) # SMP", "boot": "direct"})

    def test_recovery_ramdisk_overlay_replaces_the_bases_files(self):
        overlay = self.tmp / "initramfs"
        (overlay / "usr" / "bin").mkdir(parents=True)
        (overlay / "etc" / "overpressure").mkdir(parents=True)
        (overlay / "etc" / "overpressure" / "headset").write_bytes(b"OP_NAME=test\n")
        (overlay / "init").write_bytes(b"#!/bin/sh\r\necho new\r\n")
        (overlay / "usr" / "bin" / "pico4-install").write_bytes(b"#!/bin/sh\n")
        dev = self.dev_recovery("overpressure.part=recovery")
        image = bootimg.parse(boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, overlay=overlay))
        self.assertTrue(image.ramdisk.startswith(b"the recovery"))
        added = dict(cpio.read_cpio(gzip.decompress(image.ramdisk[len(b"the recovery") :])))
        self.assertEqual(added["init"].data, b"#!/bin/sh\necho new\n")
        self.assertTrue(added["usr/bin/pico4-install"].mode & 0o111)
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, overlay=overlay / "usr")

    def test_gpu_firmware_goes_where_msm_and_the_tree_look(self):
        firmware = self.tmp / "graphics-firmware"
        firmware.mkdir()
        for name in ("a650_sqe.fw", "a650_gmu.bin", "a650_zap.mdt", "a650_zap.b00", "venus.mdt"):
            (firmware / name).write_bytes(name.encode())
        dev = self.dev_recovery("overpressure.part=recovery")
        image = bootimg.parse(boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, gpu_firmware=firmware))
        self.assertTrue(image.ramdisk.startswith(b"the recovery"))
        added = dict(cpio.read_cpio(gzip.decompress(image.ramdisk[len(b"the recovery") :])))
        files = {path: node.data for path, node in added.items() if node.is_file}
        self.assertEqual(
            files,
            {
                "lib/firmware/qcom/a650_sqe.fw": b"a650_sqe.fw",
                "lib/firmware/qcom/a650_gmu.bin": b"a650_gmu.bin",
                "lib/firmware/qcom/sm8250/pico/phoenix/a650_zap.mdt": b"a650_zap.mdt",
                "lib/firmware/qcom/sm8250/pico/phoenix/a650_zap.b00": b"a650_zap.b00",
            },
        )
        (firmware / "a650_gmu.bin").unlink()
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, gpu_firmware=firmware)

    def test_wlan_firmware_goes_where_ath11k_looks(self):
        firmware = self.tmp / "wlan" / "firmware" / "qca6390"
        firmware.mkdir(parents=True)
        for name in ("amss20.bin", "m3.bin", "bdwlanq.elf", "bdwlan.elf", "bdwlan.e01"):
            (firmware / name).write_bytes(name.encode())
        dev = self.dev_recovery("overpressure.part=recovery")
        image = bootimg.parse(
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, wlan_firmware=self.tmp / "wlan")
        )
        added = dict(cpio.read_cpio(gzip.decompress(image.ramdisk[len(b"the recovery") :])))
        files = {path: node.data for path, node in added.items() if node.is_file}
        self.assertEqual(
            files,
            {
                "lib/firmware/ath11k/QCA6390/hw2.0/amss.bin": b"amss20.bin",
                "lib/firmware/ath11k/QCA6390/hw2.0/m3.bin": b"m3.bin",
                "lib/firmware/ath11k/QCA6390/hw2.0/board.bin": b"bdwlanq.elf",
            },
        )
        (firmware / "bdwlanq.elf").unlink()
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, wlan_firmware=self.tmp / "wlan")

    def test_extra_words_replace_their_keys(self):
        dev = self.dev_recovery("overpressure.part=recovery panic=0")
        words = bootimg.parse(
            boot_images.build(
                self.tmp / "out",
                self.tmp / "stock.img",
                dev,
                cmdline_words=["panel_pico4_ls026b3sa.wake_test_sleep_in=1", "panic=30"],
            )
        ).full_cmdline.split()
        self.assertIn("panel_pico4_ls026b3sa.wake_test_sleep_in=1", words)
        self.assertEqual([w for w in words if w.startswith("panic=")], ["panic=30"])

    def test_trace_records_one_function_graph(self):
        dev = self.dev_recovery("overpressure.part=recovery")
        data = boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, trace="qcom_smem_probe")
        words = bootimg.parse(data).full_cmdline.split()
        self.assertIn("ftrace_graph_filter=qcom_smem_probe", words)
        self.assertIn("ftrace_dump_on_oops", words)
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev, trace="a b")

    def test_recovery_ramdisk_build_info_names_the_new_kernel(self):
        tree = cpio.Tree()
        tree.mkdir("etc")
        tree.mkdir("etc/overpressure")
        tree.add_file(
            "etc/overpressure/build-info",
            json.dumps({"kernel": "Linux version 4.19.81-perf+ (stock)", "stock": "5.13.7"}).encode(),
        )
        kernel = gzip.compress(b"\0" * 64 + b"Linux version 7.2.0-pico4 (valve) #1 SMP\n\0", mtime=0)
        (self.tmp / "out" / "Image.gz").write_bytes(kernel)
        dev = self.dev_recovery("overpressure.part=recovery", gzip.compress(tree.to_cpio(), mtime=0))
        image = bootimg.parse(boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev))
        expected = {"kernel": "Linux version 7.2.0-pico4 (valve) #1 SMP", "stock": "5.13.7"}
        added = dict(cpio.read_cpio(gzip.decompress(image.ramdisk[len(gzip.compress(tree.to_cpio(), mtime=0)) :])))
        self.assertEqual(json.loads(added["etc/overpressure/build-info"].data), expected)
        out = self.tmp / "test.img"
        boot_images.main([str(self.tmp / "out"), str(self.tmp / "stock.img"), str(dev), str(out)])
        record = json.loads(Path(f"{out}.json").read_text(encoding="utf-8"))
        self.assertEqual(record["build_info"], expected)
        self.assertEqual(record["recovery_sha256"], hashlib.sha256(out.read_bytes()).hexdigest())

    def test_only_the_dev_loops_recovery_image_is_a_base(self):
        dev = self.dev_recovery("androidboot.hardware=qcom overpressure.test_run=dev-loop")
        with self.assertRaises(ValueError):
            boot_images.build(self.tmp / "out", self.tmp / "stock.img", dev)


if __name__ == "__main__":
    unittest.main()
