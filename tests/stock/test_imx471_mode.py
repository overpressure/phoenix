# SPDX-License-Identifier: Unlicense
"""The RGB camera's register table from PICO OS's camera module (tooling/stock/imx471_mode.py)."""

from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

from devices.phoenix.tooling.stock import imx471_mode

if TYPE_CHECKING:
    from collections.abc import Sequence


#: The driver's mode, as imx471_mode.py selects it: line length, frame length, frame rate, size.
MODE = (2560, 4520, 50.0, 2328, 1748, 10)
#: A made-up table around the driver's controls, which the tool leaves out.
SETTINGS = [(0x1000, 0x11), (0x0202, 0x22), (0x0203, 0x33), (0x0204, 0x44), (0x0205, 0x55), (0x1001, 0x66)]


def camera_module(
    resolutions: Sequence[tuple[int, int, float, int, int, int]] = (MODE,),
    settings: Sequence[tuple[int, int]] = SETTINGS,
    record: dict[str, int] | None = None,
) -> bytes:
    """Build a camera module parameter file with these resolutions, each with `settings`; `record` overrides fields."""
    names, blob = [], bytearray()

    def node(name: str, payload: bytes) -> int:
        names.append((name, len(blob), len(payload)))
        blob.extend(payload)
        return len(names)  # ids count from 1; a pointer holds the id

    entries = b""
    for line, frame, rate, width, height, bits in resolutions:
        stream = node("streamConfiguration", struct.pack("<8Q", 0, 43, 0, 0, width, height, bits, 1))
        records = b""
        for reg, value in settings:
            data = node("registerData", struct.pack("<Q", value))
            delay = node("delayUs", struct.pack("<Q", 0))
            fields = {
                "slave": 0,
                "reg": reg,
                "count": 1,
                "data": data,
                "address": 2,
                "width": 1,
                "op": 0,
                "delays": 1,
                "delay": delay,
            }
            fields.update(record or {})
            records += struct.pack(
                "<10Q",
                fields["slave"],
                0,
                fields["reg"],
                fields["count"],
                fields["data"],
                fields["address"],
                fields["width"],
                fields["op"],
                fields["delays"],
                fields["delay"],
            )
        regs = node("regSetting", records)
        entry = [0] * 38
        entry[1:5] = [1, stream, line, frame]
        entry[20:22] = [len(settings), regs]
        packed = bytearray(struct.pack("<38Q", *entry))
        struct.pack_into("<d", packed, 80, rate)
        entries += bytes(packed)
    node("resolutionData", entries)

    symbols = b"".join(
        struct.pack("<Q32s4Q", i + 1, name.encode(), 0, 0, offset, size) for i, (name, offset, size) in enumerate(names)
    )
    table = 160
    first = table + 2 * 24
    second = first + len(symbols)
    head = bytearray(table)
    head[: len(imx471_mode.MAGIC)] = imx471_mode.MAGIC
    struct.pack_into("<I", head, 28, second + len(blob))
    struct.pack_into("<II", head, 152, table, 2)
    return bytes(head) + struct.pack("<6Q", 0, first, len(symbols), 1, second, len(blob)) + symbols + bytes(blob)


class Imx471ModeTests(unittest.TestCase):
    def test_the_modes_settings_without_the_drivers_controls(self):
        other = (2560, 3776, 60.0, 2328, 1748, 10)
        pairs = imx471_mode.mode(camera_module([other, MODE, other]))
        self.assertEqual(pairs, [(0x1000, 0x11), (0x1001, 0x66)])

    def test_only_one_resolution_may_be_the_mode(self):
        for resolutions in ([], [MODE, MODE], [(2560, 4520, 50.0, 2328, 1080, 10)]):
            with self.assertRaises(ValueError):
                imx471_mode.mode(camera_module(resolutions))

    def test_what_is_not_a_plain_byte_write_is_refused(self):
        for record in ({"op": 3}, {"width": 2}, {"address": 1}, {"slave": 1}, {"count": 2}, {"reg": 0x10000}):
            with self.assertRaises(ValueError, msg=record):
                imx471_mode.mode(camera_module(record=record))
        with self.assertRaises(ValueError):  # a value over a byte
            imx471_mode.mode(camera_module(settings=[*SETTINGS, (4098, 256)]))
        with self.assertRaises(ValueError):  # a pointer to a node of the wrong name
            imx471_mode.mode(camera_module(record={"data": 1}))

    def test_the_drivers_controls_must_be_there_once(self):
        for settings in (SETTINGS[:1], [*SETTINGS, (514, 119)]):
            with self.assertRaises(ValueError):
                imx471_mode.mode(camera_module(settings=settings))

    def test_a_damaged_file_is_refused(self):
        good = camera_module()
        imx471_mode.mode(good)
        for bad in (good[:-1], b"X" + good[1:], good + b"\0", b"", good[:152] + b"\xff" * 8 + good[160:]):
            with self.assertRaises(ValueError):
                imx471_mode.mode(bad)

    def test_only_known_files_become_the_drivers_file(self):
        data = camera_module()
        with tempfile.TemporaryDirectory() as tmp:
            module, out = Path(tmp) / "module.bin", Path(tmp) / "imx471-mode.bin"
            module.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "unknown camera module"):
                imx471_mode.main([str(module), str(out)])
            self.assertFalse(out.exists())

    def test_the_drivers_file_is_the_magic_the_count_and_the_writes(self):
        table = imx471_mode.table([(0x1000, 0x11), (0x0301, 0x0A)])
        self.assertEqual(table, b"IMX471M1" + b"\x02\0\0\0" + b"\x10\x00\x11" + b"\x03\x01\x0a")
        data = camera_module()
        with tempfile.TemporaryDirectory() as tmp:
            module, out = Path(tmp) / "module.bin", Path(tmp) / "imx471-mode.bin"
            module.write_bytes(data)
            with mock.patch.object(imx471_mode, "MODULES", {hashlib.sha256(data).hexdigest()}):
                self.assertEqual(imx471_mode.main([str(module), str(out)]), 0)
            self.assertEqual(out.read_bytes(), imx471_mode.table([(0x1000, 0x11), (0x1001, 0x66)]))


if __name__ == "__main__":
    unittest.main()
