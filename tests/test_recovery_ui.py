# SPDX-License-Identifier: Unlicense
"""The recovery menu's screen program.

overpressure's recovery draws its menu through it; preinit asks it for the way in.
"""

import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "prebuilt/aarch64/pico4-recovery-ui"
SOURCE = ROOT / "src/recovery-ui/pico4-recovery-ui.c"


class RecoveryUiTests(unittest.TestCase):
    """The screen program the recovery menu names (OP_UI)."""

    def test_prebuilt_is_a_static_aarch64_program(self):
        data = BINARY.read_bytes()
        self.assertEqual(data[:4], b"\x7fELF")
        self.assertEqual(struct.unpack_from("<H", data, 18)[0], 183)  # EM_AARCH64
        phoff, phentsize, phnum = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
        types = [struct.unpack_from("<I", data, phoff + i * phentsize)[0] for i in range(phnum)]
        self.assertNotIn(3, types)  # PT_INTERP: the recovery runs it without a C library
        self.assertLess(len(data), 64 * 1024)

    def test_the_recovery_names_it_and_carries_it(self):
        values = (ROOT / "initramfs/etc/overpressure/headset").read_text(encoding="utf-8")
        self.assertIn("\nOP_UI=pico4-recovery-ui\n", values)
        image = (ROOT / "tooling/stock/image.py").read_text(encoding="utf-8")
        self.assertIn('"usr/bin/pico4-recovery-ui": PREBUILT / "pico4-recovery-ui"', image)
        # The system image too: preinit's early hook asks it whether volume up is held.
        build = (ROOT / "userspace/build.sh").read_text(encoding="utf-8")
        self.assertIn("for f in pico4-reboot pico4-splash pico4-recovery-ui; do", build)

    def test_it_speaks_the_menus_protocol(self):
        source = SOURCE.read_text(encoding="utf-8")
        for word in ('report("up")', 'report("down")', 'report("select")', 'in_dir("screen"', 'touch("shown")'):
            self.assertIn(word, source)
        # A short press of power selects; a long press stays the PMIC's (its reset at about 9 s).
        self.assertIn("now_ms() - power_down < SELECT_MS", source)
        self.assertIn('eq(argv[1], "--held")', source)

    def test_the_menus_text_has_every_glyph(self):
        font = (ROOT / "src/recovery-ui/pico4-recovery-ui-font.h").read_text(encoding="utf-8")
        for code in range(0x20, 0x7F):
            char = chr(code)
            literal = "\\" + char if char in "\\'" else char  # C's character literal
            self.assertIn(f"{{'{literal}',", font, repr(char))


if __name__ == "__main__":
    unittest.main()
