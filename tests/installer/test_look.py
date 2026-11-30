# SPDX-License-Identifier: Unlicense
"""tooling/installer/look.py: the PICO 4 on USB, looked at without changing it, from fakes.

The fakes are of the bus, adb, SSH and fastboot.

overpressure tests its look's order, the bus, the listing and its own system's answers (its tests/test_look.py);
here: PICO OS, the PICO 4's bootloader, its rescue and its USB modes.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from devices.phoenix.tooling import USB_MODES, localconfig, qualcomm
from devices.phoenix.tooling.installer.look import ALLOW_DEBUGGING, REBOOT_FROM_RECOVERY, Look
from overpressure.api.v2 import headset as headsets

FINGERPRINT = "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/1:user/dev-keys"
EDL = (0x05C6, 0x9008)
ADB = (0x2D40, 0x00B7)
FASTBOOT = (0x18D1, 0xD00D)


class Clock:
    """A clock whose sleeps pass at once."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Fakes:
    """The programs' answers by their first words, the bus's devices and the SSH port; what ran is kept."""

    def __init__(self) -> None:
        self.answers: dict[str, str] = {}
        self.bus: dict[tuple[int, int], int] = {}
        self.port = False
        self.ran: list[list[str]] = []
        self.listings = 0

    def run(self, argv: list, _timeout: float = 0, **_kw: object) -> str:
        words = [str(w) for w in argv]
        self.ran.append(words)
        name = Path(words[0]).stem
        for key, answer in self.answers.items():
            if f"{name} {' '.join(words[1:])}".startswith(key) or (key.startswith("ssh") and name == "ssh"):
                return answer
        return ""

    def count(self, vendor: int, product: int) -> int:
        return self.bus.get((vendor, product), 0)

    def listed(self) -> list[tuple[int, int]]:
        self.listings += 1
        return [ids for ids, n in self.bus.items() for _ in range(n)]

    def pico_os(self, *, model: str = "PICO 4", memory: str = "DDR4", version: str = "5.13.7") -> None:
        """Answer as PICO OS with USB debugging allowed."""
        self.bus[ADB] = 1
        self.answers["adb devices"] = "List of devices attached\nSERIAL1\tdevice\n"
        fingerprint = FINGERPRINT.replace("5.13.7", version)
        self.answers["adb -s SERIAL1 shell"] = f"{fingerprint}\ntrue\n0\n{model}\n{memory}\n  level: 77\n"


class LookTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.fakes = Fakes()
        settings = localconfig.Settings(platform_tools="tools", adb_serial="", fastboot_serial="")
        self.look = Look(
            settings,
            self.work,
            self.work / "install",
            "phoenix",
            runner=self.fakes.run,
            port_open=lambda _host, _port, _seconds: self.fakes.port,
            bus=self.fakes.count,
            listing=self.fakes.listed,
            clock=Clock(),
        )

    def found(self) -> headsets.Found:
        return self.look.found(USB_MODES, qualcomm.EDL_MODE)

    def test_edl_mode_without_this_computers_backup_offers_the_rescue(self):
        self.fakes.bus[EDL] = 1
        self.look.backup_there = lambda: False
        self.assertEqual(self.found().workflows, ("rescue",))

    def test_pico_os_with_usb_debugging_off_says_how_to_turn_it_on(self):
        # After a restore or a rescue PICO OS starts its setup: its own USB functions, no adb.
        self.fakes.bus[(0x2D40, 0x00B6)] = 1
        found = self.found()
        self.assertEqual((found.state, found.workflows), (headsets.MAKER, ("install",)))
        self.assertIn("USB debugging", found.note)

    def test_supported_pico_os_offers_the_install_with_its_facts(self):
        self.fakes.pico_os()
        found = self.found()
        self.assertEqual((found.state, found.system, found.version), (headsets.MAKER, "PICO OS", "5.13.7"))
        self.assertEqual(found.facts, (("Model", "PICO 4"), ("Bootloader", "Unlocked"), ("Battery", "77 %")))
        self.assertEqual(found.workflows, ("install",))

    def test_a_pico_4_pro_or_an_unsupported_build_offers_nothing_and_says_why(self):
        self.fakes.pico_os(model="PICO 4 Pro", memory="DDR5")
        found = self.found()
        self.assertEqual(found.workflows, ())
        self.assertIn("only the original PICO 4", found.note)
        self.fakes.pico_os(version="5.14.0")
        found = self.found()
        self.assertEqual(found.workflows, ())
        self.assertIn("5.14.0 (global) is not supported", found.note)

    def test_pico_os_without_usb_debugging_allowed_asks_for_it(self):
        self.fakes.answers["adb devices"] = "List of devices attached\nSERIAL1\tunauthorized\n"
        found = self.found()
        self.assertEqual((found.state, found.workflows, found.note), (headsets.MAKER, (), ALLOW_DEBUGGING))

    def test_pico_os_recovery_says_how_to_leave_it(self):
        self.fakes.answers["adb devices"] = "List of devices attached\nSERIAL1\trecovery\n"
        found = self.found()
        self.assertEqual((found.state, found.note), (headsets.MAKER_RECOVERY, REBOOT_FROM_RECOVERY))

    def test_the_bootloader_tells_the_engineering_abl_and_its_lock_from_the_stock_one(self):
        self.fakes.bus[FASTBOOT] = 1
        self.fakes.answers["fastboot devices"] = "FB1\tfastboot\n"
        self.fakes.answers["fastboot -s FB1 oem device-info"] = "(bootloader) Device unlocked: yes\nOKAY\n"
        found = self.found()
        self.assertEqual((found.state, found.workflows), (headsets.BOOTLOADER, ("install", "restore")))
        self.assertEqual(found.facts, (("Bootloader", "Engineering, unlocked"),))
        self.fakes.answers["fastboot -s FB1 oem device-info"] = "(bootloader) DeviceUnlocked=true\nOKAY\n"
        self.assertEqual(self.found().facts, (("Bootloader", "Stock"),))
        self.fakes.answers["fastboot -s FB1 oem device-info"] = "(bootloader) Device unlocked: no\nOKAY\n"
        self.assertEqual(self.found().facts, (("Bootloader", "Engineering, locked"),))

    def test_nothing_it_runs_writes_or_restarts(self):
        self.fakes.bus[FASTBOOT] = 1  # fastboot listed, then the headset's own system, then PICO OS
        self.fakes.answers["fastboot devices"] = "FB1\tfastboot\n"
        self.found()
        self.fakes.port = True
        self.fakes.answers["ssh"] = "overpressure-look\nsystemd\nboot\n80\n"
        self.found()
        self.fakes.pico_os()
        self.found()
        words = {w for argv in self.fakes.ran for word in argv for w in word.replace(";", " ").split()}
        self.assertIn("getprop", words)
        for verb in ("reboot", "flash", "erase", "push", "setprop", "unlock", "flashing", "edl", "rm", "dd"):
            self.assertNotIn(verb, words)


if __name__ == "__main__":
    unittest.main()
