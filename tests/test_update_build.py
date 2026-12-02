# SPDX-License-Identifier: Unlicense
"""What the PICO 4's updates are made of (Headset.update_build): the install's tree and the boot's kernel files."""

import json
import unittest
from pathlib import Path

from devices.phoenix.tooling import HEADSET
from devices.phoenix.tooling.development import devloop

ROOT = Path(__file__).resolve().parents[1]


class UpdateBuildTests(unittest.TestCase):
    """The update takes the files an install sends, and the two kernel files the boot image is made of."""

    def test_the_tree_is_the_install_s(self) -> None:
        build = HEADSET.update_build()
        self.assertEqual([name for name, _ in build.sources], list(devloop.PROFILE.build_tree))
        for name, path in build.sources:
            self.assertTrue(path.exists(), name)
            if name.startswith("devices/phoenix/"):
                self.assertEqual(path, ROOT / name.removeprefix("devices/phoenix/"))

    def test_the_kernel_files_are_the_pinned_release_s(self) -> None:
        pin = json.loads((ROOT / "kernel.json").read_text(encoding="utf-8"))
        build = HEADSET.update_build()
        self.assertEqual(
            build.kernel,
            {
                "Image.gz": pin["files"]["Image.gz"],
                "sm8250-pico4-phoenix.dtb": pin["files"]["sm8250-pico4-phoenix.dtb"],
            },
        )
        self.assertGreater(build.epoch, 0)
        self.assertTrue(build.commit)

    def test_the_recovery_carries_the_public_key_updates_are_checked_with(self) -> None:
        # Where overpressure-install's OP_UPDATE_KEY looks, in the overlay every recovery image takes; an Ed25519
        # public key (its DER prefix), LF only.
        key = (ROOT / "initramfs/etc/overpressure/update.pub").read_bytes()
        lines = key.decode("ascii").splitlines()
        self.assertEqual(
            (lines[0], lines[-1], len(lines)), ("-----BEGIN PUBLIC KEY-----", "-----END PUBLIC KEY-----", 3)
        )
        self.assertTrue(lines[1].startswith("MCowBQYDK2VwAyEA"), "an Ed25519 public key")
        self.assertNotIn(b"\r", key)

    def test_the_installed_system_carries_the_same_key(self) -> None:
        # Its updater checks a download as the recovery does: the build's snapshot takes the key, the image has it.
        build = (ROOT / "userspace/build.sh").read_text(encoding="utf-8")
        snapshot = build[
            build.index("headset_snapshot() {") : build.index("\n}\n", build.index("headset_snapshot() {"))
        ]
        self.assertIn('"$source_dir/initramfs/etc/overpressure/update.pub"', snapshot)
        self.assertIn(
            'overlay "$project/initramfs/etc/overpressure/update.pub" "$T/etc/overpressure/update.pub"', build
        )
        self.assertIn("devices/phoenix/initramfs/etc/overpressure", devloop.BUILD_TREE)

    def test_the_build_host_s_packages_are_locked_for_an_offline_build(self) -> None:
        # An update builds offline: the build host's python comes from the locked files (prefetch lock-host), in the
        # layout build-on-headset.sh reads, one entry per line.
        text = (ROOT / "userspace/build-host.json").read_text(encoding="utf-8")
        lock = json.loads(text)["lock"]
        self.assertTrue(any(name.startswith("python-3") for name in lock))
        for name, digest in lock.items():
            self.assertIn(f'\n  "{name}": "{digest}"', text)

    def test_the_release_passes_its_key_to_overpressure_s_release(self) -> None:
        release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("update-key: ${{ secrets.UPDATE_KEY }}", release)


if __name__ == "__main__":
    unittest.main()
