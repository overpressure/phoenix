# SPDX-License-Identifier: Unlicense
"""tooling/stock/knowngood.py: firmware.json's pins by partition, each build found by its whole fingerprint."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from devices.phoenix.tooling.stock import knowngood
from devices.phoenix.tooling.stock.image import CATALOG
from overpressure.api.v2 import ota, payload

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


def quiet(_line: str) -> None:
    """Swallow a log line."""


#: A package's fingerprint, as its metadata names it.
FINGERPRINT = "Pico/Phoenix_ovs/PICOA8110:10/5.13.9/smartcm.1800000000:user/dev-keys"
BLOCK = 4096


def ext4(blocks: int, fill: int) -> bytes:
    """Return a logical partition's image: @p blocks blocks of @p fill with ext4's superblock magic in the first."""
    data = bytearray([fill]) * (blocks * BLOCK)
    data[0x438:0x43A] = b"\x53\xef"
    return bytes(data)


class PinTests(unittest.TestCase):
    """known-good: a package's fingerprint and check, the logical partitions rebuilt from their block lists."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.raw = {member: f"{partition} image".encode() * 100 for partition, member in knowngood.RAW.items()}
        self.images = {name: ext4(n + 2, n + 1) for n, name in enumerate(knowngood.LOGICAL)}

    def package(self, metadata: str = f"ota-type=BLOCK\npost-build={FINGERPRINT}\n") -> payload.Source:
        brotli = ota.brotli_module()
        if brotli is None:
            self.skipTest("the brotli package (uv sync) is not installed")
        path = self.dir / "package.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
            package.writestr(knowngood.METADATA, metadata)
            for member, data in self.raw.items():
                package.writestr(member, data)
            for name, image in self.images.items():
                blocks = len(image) // BLOCK
                package.writestr(f"{name}.transfer.list", f"4\n{blocks}\n0\n0\nnew 2,0,{blocks}\n")
                package.writestr(f"{name}.new.dat.br", brotli.compress(image))
        source = payload.FileSource(str(path))
        self.addCleanup(source.f.close)  # open while it is read
        return source

    def test_the_fingerprint_is_the_post_build_line(self):
        self.assertEqual(knowngood.fingerprint(f"pre-device=PICOA8110\npost-build={FINGERPRINT}\n"), FINGERPRINT)
        self.assertEqual(knowngood.fingerprint("post-timestamp=1\n"), "")

    def test_a_package_gives_its_fingerprint_and_every_partition_of_the_check(self):
        work = self.dir / "work" / "5.13.9-global-seko"
        found, check = knowngood.pin(self.package(), work, expect=FINGERPRINT, log=quiet)
        self.assertEqual(found, FINGERPRINT)
        self.assertEqual(list(check), [*knowngood.RAW, *knowngood.LOGICAL])
        for partition, member in knowngood.RAW.items():
            data = self.raw[member]
            self.assertEqual(check[partition], {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        for name, image in self.images.items():
            self.assertEqual(
                check[name], {"size": len(image), "sha256": hashlib.sha256(image).hexdigest(), "within": "super"}
            )
        self.assertFalse(work.exists())

    def test_another_build_s_package_is_refused_before_the_download(self):
        work = self.dir / "work"
        with self.assertRaisesRegex(ValueError, "smartcm.1800000000"):
            knowngood.pin(self.package(), work, expect=FINGERPRINT.replace("1800000000", "1700000000"), log=quiet)
        with self.assertRaisesRegex(ValueError, "none"):
            knowngood.pin(self.package("post-timestamp=1\n"), work, log=quiet)
        self.assertFalse(work.exists())

    def test_the_pins_go_into_the_build_s_entry_and_the_file_keeps_its_layout(self):
        path = self.dir / "firmware.json"
        catalog = {"_comment": "x", "builds": {"a": {"build": "b1", "rescue": {}}, "b": {"build": "b2"}}}
        path.write_bytes((json.dumps(catalog, indent=2) + "\n").encode())
        check = {"devcfg": {"size": 1, "sha256": "0" * 64}}
        knowngood.write(path, "a", FINGERPRINT, check)
        catalog["builds"]["a"].update(fingerprint=FINGERPRINT, check=check)
        self.assertEqual(path.read_bytes(), (json.dumps(catalog, indent=2) + "\n").encode())

    def test_firmware_json_keeps_the_order_the_command_writes(self):
        for key, build in ota.load_catalog(CATALOG).items():
            self.assertEqual(list(build["check"]), [*knowngood.RAW, *knowngood.LOGICAL], key)

    def test_a_build_not_in_firmware_json_is_refused(self):
        self.assertEqual(knowngood.main(["5.13.9-global-seko"]), 2)


if __name__ == "__main__":
    unittest.main()
