# SPDX-License-Identifier: Unlicense
"""The PICO 4's host workflow: settings, the flash-and-run cycle and the development loop, against fake tools."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import IO, TYPE_CHECKING
from unittest.mock import patch

from devices.phoenix.tooling import HEADSET, localconfig
from devices.phoenix.tooling.development import cycle, device, devloop
from devices.phoenix.tooling.installer import install
from overpressure.api.v2 import REPO, look, recovery, roles
from overpressure.api.v2 import headset as headsets
from overpressure.api.v2.headset import Found
from overpressure.api.v2.process import CommandFailed

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


def drain(stdin: int | IO[bytes] | None) -> bytes:
    """Read a fake child's stdin to its end, as the real one would: a file, or a pipe's read end."""
    if stdin is None:
        return b""
    if isinstance(stdin, int):
        return b"".join(iter(lambda: os.read(stdin, 1 << 20), b""))
    return stdin.read()


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class SettingsTests(unittest.TestCase):
    def test_its_settings_are_the_pico4_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            env = Path(temp) / ".env"
            env.write_text("PICO4_ADB_SERIAL=FILE\nPICO4_BACKUP=backup/stock-1\nOTHER_EDL_SERIAL=X\n", encoding="utf-8")
            settings = localconfig.load(env, {"PICO4_ADB_SERIAL": "ENV"})
        self.assertEqual(settings.adb_serial, "ENV")
        self.assertEqual(settings.path("backup"), REPO / "backup/stock-1")
        self.assertEqual(settings.edl_serial, "")
        with self.assertRaisesRegex(ValueError, "PICO4_EDL_SERIAL"):
            settings.require("adb_serial", "edl_serial")


class HeadsetFixture(unittest.TestCase):
    """A fake headset behind the commands the cycle and the dev loop run."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "evidence"
        self.folder.mkdir()
        backup = self.root / "backup"
        (backup / "lun4").mkdir(parents=True)
        self.boot = b"stock boot partition"
        (backup / "lun4/boot.bin").write_bytes(self.boot)
        (backup / "manifest.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "files": {
                        "lun4/boot.bin": {"size": len(self.boot), "sha256": hashlib.sha256(self.boot).hexdigest()}
                    },
                }
            )
        )
        (self.root / "device.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "serial": "ADB1",
                    "oem_state": "true",
                    "chip_id": 1234567,
                    "fingerprint": "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/test:user/dev-keys",
                }
            )
        )
        self.settings = localconfig.Settings(
            adb_serial="ADB1",
            fastboot_serial="FB1",
            edl_serial="EDL1",
            identity=str(self.root / "device.json"),
            backup=str(backup),
            loader=str(self.root / "firehose.elf"),
            engineering_abl_sha256="ab" * 32,
            edl=str(self.root / "edl-ng"),
            firmware="test",
        )
        self.calls = []
        self.streamed: list[tuple[list[str], Callable[[str], None] | None]] = []  # each call and its on_line
        self.edl = 0
        self.readback = self.boot
        self.edl_output = "Serial Number: EDL1"
        self.run_result = {"status": "passed", "boot_restore_required": False}
        self.fastboot_listed = True
        self.unlocked = "true"
        self.stock_abl = False  # fastboot runs PICO's stock ABL, not the engineering one
        self.booted = True  # PICO OS answers sys.boot_completed with 1
        self.adb_listed: dict[str, int] = {}  # adb devices: serial -> SoC ID (the identity's is 1234567)
        self.partitions = [("boot", len(self.boot)), ("abl", 1 << 20)]
        self.clock = FakeClock()
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def edl_count(self) -> int:
        return self.edl

    def texts(self):
        return [" ".join(c) for c in self.calls]

    def fake(  # noqa: C901, PLR0912  # one answer per command the steps run
        self,
        argv: Sequence[object],
        _timeout: float = 60,
        *,
        stdin: int | IO[bytes] | None = None,
        check: bool = True,  # noqa: ARG002  # process.run's keyword
        log: Path | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> str:
        drain(stdin)  # a writer feeding the child waits for it to read
        words = [str(a) for a in argv]
        self.calls.append(words)
        self.streamed.append((words, on_line))
        text = " ".join(words)
        output = ""
        if "reboot edl" in text:
            self.edl = 1
        elif "reset --mode Reset" in text:
            self.edl = 0  # it leaves EDL mode and starts PICO OS
        elif "soc0/serial_number" in text:  # one device's boot state, SoC ID and fingerprint
            chip = self.adb_listed.get(words[words.index("-s") + 1])
            fingerprint = "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/test:user/dev-keys"
            output = f"{1 if self.booted else 0}\n{chip}\n{fingerprint}" if chip is not None else ""
        elif words[0].endswith("adb") and words[-1] == "devices":
            output = "List of devices attached\n" + "".join(f"{s}\tdevice\n" for s in self.adb_listed)
        elif "getprop sys.boot_completed" in text:
            output = "1\nPico/Phoenix_ovs/PICOA8110:10/5.13.7/test:user/dev-keys" if self.booted else ""
        elif f"echo {recovery.REACHED}" in text:
            output = recovery.REACHED  # its own system answers over SSH
        elif "getprop sys.pxr.init.status" in text:
            output = "1\n"  # PICO OS is through with the MCU
        elif "hwtest flash-run" in text:
            run = Path(words[words.index("--out") + 1])
            run.mkdir()
            (run / "result.json").write_text(json.dumps(self.run_result))
        elif "read-part boot" in text:
            Path(words[words.index("boot") + 1]).write_bytes(self.readback)
            output = self.edl_output
        elif "printgpt" in text:
            output = self.edl_output
        elif "oem device-info" in text:
            output = (
                f"(bootloader) DeviceUnlocked={self.unlocked}"
                if self.stock_abl
                else f"(bootloader) Device unlocked: {self.unlocked}"
            )
        elif "getvar all" in text:
            output = "\n".join(f"(bootloader) partition-size:{name}: {hex(size)}" for name, size in self.partitions)
        elif words[0].endswith("fastboot") and words[-1] == "devices":
            output = "FB1\tfastboot" if self.fastboot_listed else ""
        if log is not None:
            Path(log).write_text(output)
        return output

    def steps(self):
        names = []
        for words in self.calls:
            text = " ".join(words)
            for marker, name in (
                ("getprop sys.pxr.init.status", "mcu"),
                ("reboot edl", "adb-edl"),
                ("printgpt", "identify"),
                ("device stage", "stage"),
                ("reset", "edl-reset"),
                ("hwtest flash-run", "flash-run"),
                ("read-part boot", "readback"),
                ("device restore-abl", "restore-abl"),
                ("device restore-all", "restore-all"),
                ("getprop sys.boot_completed", "pico-os"),
                (" flash boot ", "flash-boot"),
            ):
                if marker in text:
                    names.append(name)
        return names


class CycleTests(HeadsetFixture):
    def setUp(self):
        super().setUp()
        self.adb_listed = {"ADB1": 1234567}  # PICO OS on the headset answers adb

    def make(self):
        c = cycle.Cycle(self.settings, self.folder, self.fake, self.clock, self.edl_count)
        c.stale_reader = lambda: 0  # a session to free never reads the real USB pipe
        return c

    def run_cycle(self, c: cycle.Cycle) -> int:
        with patch.object(cycle, "ROOT", self.root):
            (self.root / "out").mkdir(exist_ok=True)
            (self.root / "out/pico4-recovery-test.img").write_bytes(b"image")
            c.stage_abl()
            self.edl = 0
            code = c.flash_run()
            c.restore_abl()
        return code

    def test_the_restore_needs_no_fastboot_serial(self):
        # #64: an install that stopped before its unlock never learnt the fastboot serial; the restore uses none.
        self.settings.fastboot_serial = ""
        restored = []
        with (
            patch.object(cycle, "ROOT", self.root),
            patch.object(cycle.localconfig, "load", return_value=self.settings),
            patch.object(cycle.Cycle, "restore_abl", lambda _c: restored.append(True)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cycle.main(["--restore-only"]), 0)
        self.assertEqual(restored, [True])

    def test_the_whole_backup_goes_back_in_the_first_session_after_edl_by_hand(self):
        # Only the first session's handshake names the serial, which the device command checks before writing.
        self.edl = 1  # in EDL by hand: no bootloader starts any more
        with contextlib.redirect_stdout(io.StringIO()):
            self.make().restore_all()
        self.assertEqual(self.steps(), ["restore-all", "edl-reset"])
        modes = [w[w.index("--mode") + 1] for w in self.calls if "reset" in w]
        self.assertEqual(modes, ["Reset"])  # then PICO OS's first setup
        command = next(w for w in self.calls if "restore-all" in w)
        self.assertEqual(command[command.index("--edl-serial") + 1], self.settings.edl_serial)
        self.assertEqual(command[command.index("--confirm-device") + 1], "ADB1")
        self.assertIn("--execute", command)
        self.assertNotIn("--partition", command)
        # Its progress reaches the installer as each partition goes back, not only the evidence log.
        self.assertIs(next(f for w, f in self.streamed if "restore-all" in w), cycle.pass_progress)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cycle.pass_progress("progress 42.0%: writing super (LUN 0)")
            cycle.pass_progress("edl-ng: 12345 sectors written")
        self.assertEqual(out.getvalue().splitlines(), ["progress 42.0%: writing super (LUN 0)"])

    def test_why_the_device_command_stopped_is_the_cycle_s_own_message(self):
        # phoenix#144: "python3 failed (1); see restore-all.log" named a log in the evidence the owner never sees.
        self.edl = 1
        said = "error: the EDL device ran an earlier session's loader, which names no serial: nothing was written"
        failed = CommandFailed("python3 failed (1); see restore-all.log", f"progress 0%\n{said}\n")
        c = self.make()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(c, "write_backup", side_effect=failed),
            self.assertRaises(RuntimeError) as stopped,
        ):
            c.restore_all()
        self.assertEqual(str(stopped.exception), "device restore-all: " + said.removeprefix("error: "))
        # One that said nothing keeps its own message.
        failed = CommandFailed("python3 failed (1); see restore-all.log", "Traceback ...")
        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(c, "write_backup", side_effect=failed),
            self.assertRaisesRegex(RuntimeError, "python3 failed"),
        ):
            c.restore_all()

    def engineering_abl(self, expected: bytes = b"engineering abl") -> Path:
        """Put an engineering ABL in place; .env's hash is @p expected's (another file's: a mismatch)."""
        abl = self.root / "engineering-abl.elf"
        abl.write_bytes(b"engineering abl")
        self.settings.engineering_abl = str(abl)
        self.settings.engineering_abl_sha256 = hashlib.sha256(expected).hexdigest()
        return abl

    def test_the_whole_backup_can_start_pico_os_with_its_debug_start(self):
        # #172: under the stock ABL PICO OS's SELinux refuses adb's shell the vendor's USB property; the first start
        # runs under the engineering ABL, as after the restore through overpressure's recovery.
        self.edl = 1
        abl = self.engineering_abl()
        first = self.folder / "first-start-boot.img"
        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch.object(cycle.backups, "verified_partition", return_value=(self.folder / "boot.bin", b"boot")),
            patch.object(cycle.debugstart, "build", return_value=first) as build,
        ):
            self.make().restore_all(debug_start=True)
        build.assert_called_once()
        command = next(w for w in self.calls if "restore-all" in w)
        images = [command[i + 1] for i, word in enumerate(command) if word == "--image"]
        self.assertEqual(images, [f"boot={first}", f"abl={abl}"])
        self.calls.clear()
        self.edl = 1  # the reset took it out of EDL mode
        with contextlib.redirect_stdout(io.StringIO()):
            self.make().restore_all()
        self.assertNotIn("--image", next(w for w in self.calls if "restore-all" in w))  # the backup's own boot

    def test_the_debug_start_writes_nothing_without_the_engineering_abl(self):
        self.edl = 1
        for abl in (None, self.engineering_abl(b"another file")):
            if abl is None:
                self.settings.engineering_abl = str(self.root / "missing.elf")
            with (
                contextlib.redirect_stdout(io.StringIO()),
                patch.object(cycle.debugstart, "build") as build,
                self.assertRaisesRegex(RuntimeError, "nothing was written"),
            ):
                self.make().restore_all(debug_start=True)
            build.assert_not_called()
            self.assertEqual(self.calls, [])

    def test_the_whole_backup_waits_for_the_headset_in_edl_and_writes_nothing_without_it(self):
        self.edl = 0
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "nothing was written"):
            self.make().restore_all()
        self.assertEqual(self.calls, [])
        restored = []
        with (
            patch.object(cycle, "ROOT", self.root),
            patch.object(cycle.localconfig, "load", return_value=self.settings),
            patch.object(cycle.Cycle, "restore_all", lambda _c, **_kw: restored.append(True)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cycle.main(["--restore-all"]), 0)
        self.assertEqual(restored, [True])

    def test_full_cycle_order_ends_on_stock(self):
        self.assertEqual(self.run_cycle(self.make()), 0)
        self.assertEqual(
            self.steps(),
            [
                "mcu",
                "adb-edl",
                "identify",
                "stage",
                "edl-reset",
                "pico-os",
                "flash-run",
                "pico-os",
                "mcu",
                "adb-edl",
                "identify",
                "readback",
                "restore-abl",
                "edl-reset",
                "pico-os",
            ],
        )
        stage = next(w for w in self.calls if "stage" in w)
        self.assertEqual(stage[stage.index("--confirm-device") + 1], "ADB1")
        run = next(w for w in self.calls if "flash-run" in w)
        self.assertEqual(run[run.index("--fastboot-serial") + 1], "FB1")

    def test_a_boot_that_differs_from_the_backup_goes_back_before_the_stock_abl(self):
        # The restore's debug start leaves its own boot image: the backup's goes back over EDL, then the ABL.
        self.readback = b"the debug start's boot image"
        c = self.make()
        drained: list[int] = []

        def reader() -> int:
            drained.append(len([w for w in self.calls if "device restore-abl" in " ".join(w)]))
            return 0

        c.stale_reader = reader
        self.run_cycle(c)
        writes = [" ".join(w) for w in self.calls if "device restore-abl" in " ".join(w)]
        self.assertEqual([w.split("--partition ")[1].split()[0] for w in writes], ["boot", "abl"])
        # Between the two: what the loader still sent after the boot's readback is read (it broke the ABL's session).
        self.assertTrue(drained)
        self.assertEqual(set(drained), {1})
        self.assertTrue(all("--readback" in w and "--execute" in w for w in writes))

    def test_the_restore_ends_on_pico_os_with_or_without_usb_debugging(self):
        c = self.make()
        self.booted = True
        self.assertIn("5.13.7", c.wait_pico_os())
        # USB debugging off: PICO OS's own USB functions, counted once they stayed without adb.
        self.booted = False
        self.adb_listed = {}
        seen = []
        c.usb_devices = lambda mode: seen.append(mode) or 1
        start = self.clock.monotonic()
        self.assertEqual(c.wait_pico_os(settle=60), cycle.NO_DEBUGGING.name)
        self.assertGreaterEqual(self.clock.monotonic() - start, 60)
        self.assertEqual(seen[0], cycle.NO_DEBUGGING)
        # Neither: the wait runs out.
        c.usb_devices = lambda _mode: 0
        with self.assertRaises(RuntimeError):
            c.wait_pico_os(seconds=10, settle=5)

    def test_the_pipe_is_read_after_the_stages_reset(self):
        # Linux: the loader carries out a reset only once its last message is read.
        c = self.make()
        self.edl = 1
        reads: list[str] = []
        c.usb_reader = lambda: reads.append(self.steps()[-1]) is None  # read once; the device then left
        c.stage_abl()
        self.assertEqual(reads, ["edl-reset"])
        self.assertEqual(self.steps(), ["identify", "stage", "edl-reset", "pico-os"])

    def test_a_locked_headset_waits_in_fastboot_after_the_stage(self):
        # On a locked headset the engineering ABL refuses PICO OS's signing key and falls back to fastboot.
        c = self.make()
        self.booted = False
        self.fastboot_listed = False  # PICO OS, before the stage
        self.edl = 1
        self.unlocked = "false"
        reset = c.edl

        def edl(*words: object, log: str, timeout: float = 600) -> str:
            if words[:1] == ("reset",) and log == "reset-stage":
                self.edl, self.fastboot_listed = 0, True  # the engineering ABL's fastboot
            return reset(*words, log=log, timeout=timeout)

        c.edl = edl
        self.assertFalse(c.stage_abl())
        self.assertIn("stage", self.steps())
        self.assertEqual(self.steps()[-3:-1], ["stage", "edl-reset"])  # then a look for PICO OS, then fastboot
        self.assertIn(["-s", "FB1", "oem", "device-info"], [w[-4:] for w in self.calls])

    def test_a_locked_headset_without_a_fastboot_serial_is_the_one_device_in_fastboot(self):
        # A new install: .env has no fastboot serial before the unlock, which learns it.
        self.settings.fastboot_serial = ""
        self.booted = False
        self.unlocked = "no"
        self.assertFalse(self.make().reset_after_stage("reset-stage"))
        self.assertIn(["-s", "FB1", "oem", "device-info"], [w[-4:] for w in self.calls])

    def test_a_headset_unlocked_before_starts_pico_os_on_the_engineering_abl(self):
        self.fastboot_listed = False
        self.assertTrue(self.make().stage_abl())
        self.assertEqual(self.steps()[-1], "pico-os")

    def test_an_unlocked_headset_left_in_fastboot_stops_at_once(self):
        self.booted = False
        with self.assertRaisesRegex(RuntimeError, "unlocked, but PICO OS did not start"):
            self.make().reset_after_stage("reset-stage")
        self.assertEqual(sum("device-info" in " ".join(w) for w in self.calls), 1)

    def test_neither_pico_os_nor_fastboot_ends_in_the_way_out(self):
        self.booted = False
        self.fastboot_listed = False
        with self.assertRaisesRegex(RuntimeError, "neither PICO OS nor fastboot came up .*hold the power button"):
            self.make().reset_after_stage("reset-stage")

    def test_fastboot_without_a_driver_names_the_driver_instead_of_a_hard_reset(self):
        # Windows lists the engineering ABL's fastboot device with CM_PROB_FAILED_INSTALL: fastboot sees nothing.
        self.booted = False
        self.fastboot_listed = False
        c = self.make()
        c.fastboot_without_driver = lambda: 1
        with self.assertRaises(RuntimeError) as caught:
            c.reset_after_stage("reset-stage")
        text = str(caught.exception)
        self.assertIn("in fastboot mode, but Windows has no driver for it", text)
        self.assertIn("android_winusb.inf", text)
        self.assertNotIn("hard reset", text)
        self.assertNotIn("power button", text)
        self.assertLess(self.clock.now, 60)  # said at once, not after the wait's five minutes

    def test_the_stock_abl_in_fastboot_is_not_taken_for_the_engineering_one(self):
        self.booted = False
        self.stock_abl = True
        self.unlocked = "false"
        with self.assertRaisesRegex(RuntimeError, "neither PICO OS nor fastboot came up"):
            self.make().reset_after_stage("reset-stage")

    def test_the_engineering_abl_left_in_fastboot_by_an_earlier_run_goes_straight_to_the_unlock(self):
        # The reporters' headsets: an earlier stage on a locked headset ended in this fastboot loop.
        self.booted = False
        self.unlocked = "false"
        self.assertFalse(self.make().stage_abl())
        self.assertEqual(self.steps(), [])  # no EDL, no write, no reset
        self.assertIn(["-s", "FB1", "oem", "device-info"], [w[-4:] for w in self.calls])

    def test_the_stock_abl_in_fastboot_asks_for_edl_by_hand(self):
        # adb needs PICO OS, and the stock ABL's EDL command needs the unlock token's authority.
        self.booted = False
        self.stock_abl = True
        self.unlocked = "false"
        with self.assertRaisesRegex(RuntimeError, "stock bootloader: put it into EDL mode by hand"):
            self.make().stage_abl()
        self.assertEqual(self.steps(), [])  # nothing sent but fastboot's questions

    def test_a_stock_abl_that_refuses_device_info_is_another_abl_too(self):
        self.booted = False
        self.stock_abl = True
        c = self.make()
        real = self.fake

        def refusing(argv: Sequence[object], *args: object, **kwargs: object) -> str:
            if "device-info" in " ".join(map(str, argv)):
                self.calls.append([str(a) for a in argv])
                return "FAILED (remote: 'oem command is not allowed without unlocktoken authority')"
            return real(argv, *args, **kwargs)  # ty: ignore[invalid-argument-type]  # passed on as received

        c.run = refusing
        self.assertTrue(c.other_abl_in_fastboot())

    def test_the_headset_already_in_edl_is_staged_from_there(self):
        # The owner put it into EDL by hand: the stock ABL in fastboot is no question any more.
        self.edl = 1
        self.stock_abl = True
        self.assertTrue(self.make().stage_abl())
        self.assertIn("stage", self.steps())
        self.assertNotIn("adb-edl", self.steps())

    def test_another_edl_device_is_never_written(self):
        self.edl_output = "Serial Number: OTHER"
        with self.assertRaisesRegex(RuntimeError, "not the configured headset"):
            self.run_cycle(self.make())
        self.assertEqual(self.steps(), ["mcu", "adb-edl", "identify"])

    def test_pending_boot_restore_flashes_the_pinned_stock_image(self):
        stock = self.root / "stock-boot.img"
        stock.write_bytes(self.boot)
        self.run_result = {
            "status": "failed",
            "boot_restore_required": True,
            "stock_boot": {"path": str(stock), "size": len(self.boot), "sha256": hashlib.sha256(self.boot).hexdigest()},
            "manual_restore_commands": [
                ["fastboot", "-s", "FB1", "flash", "boot", str(stock)],
                ["fastboot", "-s", "FB1", "reboot"],
            ],
        }
        self.run_cycle(self.make())
        self.assertIn(["fastboot", "-s", "FB1", "flash", "boot", str(stock)], self.calls)
        self.assertEqual(self.steps()[-1], "pico-os")

    def test_changed_restore_image_is_never_flashed(self):
        stock = self.root / "stock-boot.img"
        stock.write_bytes(b"tampered")
        self.run_result = {
            "status": "failed",
            "boot_restore_required": True,
            "stock_boot": {"path": str(stock), "size": len(self.boot), "sha256": hashlib.sha256(self.boot).hexdigest()},
            "manual_restore_commands": [["fastboot", "-s", "FB1", "flash", "boot", str(stock)]],
        }
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.run_cycle(self.make())
        self.assertNotIn(["fastboot", "-s", "FB1", "flash", "boot", str(stock)], self.calls)


class DevTests(HeadsetFixture):
    def make(self, responses: dict[str, str | Callable[[], str]] | None = None) -> devloop.Dev:
        responses = responses or {}

        def fake(
            argv: Sequence[object],
            timeout: float = 60,
            *,
            stdin: IO[bytes] | None = None,
            check: bool = True,
            log: Path | None = None,
        ) -> str:
            text = " ".join(str(a) for a in argv)
            for marker, reply in responses.items():
                if marker in text:
                    drain(stdin)
                    self.calls.append([str(a) for a in argv])
                    return reply if isinstance(reply, str) else reply()
            return self.fake(argv, timeout, stdin=stdin, check=check, log=log)

        return devloop.Dev(self.settings, self.root / "dev", fake, self.clock, out=self.root / "out")

    def test_check_knows_the_boot_image_whose_kernel_runs(self):
        valve = {"kernel": "Linux version 7.2.0-pico4 (overpressure@pico4) # SMP PREEMPT", "boot": "direct"}
        recovery_ramdisk = {"kernel": "Linux version 7.2.0-pico4 (overpressure@pico4) # SMP PREEMPT", "stock": "5.13.7"}
        (self.root / "kernel").mkdir()
        (self.root / "kernel" / "a-test-recovery.img.json").write_text(json.dumps({"build_info": recovery_ramdisk}))
        (self.root / "kernel" / "valve-boot.img.json").write_text(json.dumps({"build_info": valve}))
        running = {"release": "7.2.0-pico4"}
        dev = self.make({"uname -r": lambda: running["release"] + "\n"})
        # A recovery test image's record is not the installed system's boot.
        self.assertEqual(dev.boot_build_info(), valve)
        # An unknown kernel has only its release, which the check compares.
        running["release"] = "9.0"
        self.assertEqual(dev.boot_build_info(), {"kernel": "Linux version 9.0 "})

    def test_login_requires_the_dev_image_on_this_headset(self):
        self.make({"cat /etc/overpressure/test-run": "dev-loop\n1234567"}).authenticate()
        with self.assertRaisesRegex(RuntimeError, "not this headset"):
            self.make({"cat /etc/overpressure/test-run": "other-run\n1234567"}).authenticate()
        with self.assertRaisesRegex(RuntimeError, "not this headset"):
            self.make({"cat /etc/overpressure/test-run": "dev-loop\n7654321"}).authenticate()

    def test_the_recovery_image_is_written_after_the_unlock_tokens_authorization(self):
        # The engineering ABL takes a write only after the session's unlock, by the token the identity gives.
        backup = Path(self.settings.backup)
        (backup / "lun0").mkdir()
        recovery = b"stock recovery partition"
        (backup / "lun0/recovery.bin").write_bytes(recovery)
        manifest = json.loads((backup / "manifest.json").read_text())
        manifest["files"]["lun0/recovery.bin"] = {"size": len(recovery), "sha256": hashlib.sha256(recovery).hexdigest()}
        (backup / "manifest.json").write_text(json.dumps(manifest))
        self.partitions = [("boot", len(self.boot)), ("recovery", len(recovery))]
        image = self.root / "dev/dev-recovery.img"
        image.parent.mkdir(exist_ok=True)
        image.write_bytes(b"dev image")
        self.make().flash()
        flash = self.calls.index(["fastboot", "-s", "FB1", "flash", "recovery", str(image)])
        self.assertEqual(
            self.calls[flash - 1], ["fastboot", "-s", "FB1", "oem", device.unlock_token(1234567), "unlock"]
        )

    def install_setup(self) -> devloop.Dev:
        """Return the dev loop on a headset whose backup has partition maps and PICO OS's files."""
        backup = Path(self.settings.backup)
        (backup / "lun0").mkdir(exist_ok=True)
        rows = "".join(
            f'<program label="{n}" num_partition_sectors="{s}" SECTOR_SIZE_IN_BYTES="4096" '
            f'physical_partition_number="0" filename="{n}.bin"/>'
            for n, s in (("boot", 24576), ("super", 2097152), ("userdata", 27804115))
        )
        (backup / "lun0/rawprogram0.xml").write_text(f"<data>{rows}</data>")
        dev_dir = self.root / "dev"
        dev_dir.mkdir(exist_ok=True)
        (dev_dir / "id_ed25519.pub").write_bytes(b"ssh-ed25519 PC\n")
        kernel_dir = self.root / "kernel"
        kernel_dir.mkdir(exist_ok=True)
        # The pinned kernel's boot image, made after its kernel and the dev image; fetch only records.
        (kernel_dir / "Image.gz").write_bytes(b"kernel")
        (dev_dir / "dev-recovery.img").write_bytes(b"dev image")
        (kernel_dir / "valve-boot.img").write_bytes(b"install boot")
        self.pin = devloop.pinned_kernel.release()
        self.write_boot_record(self.pin.commit)
        self.fetched: list[tuple[Path, str]] = []
        fetch = patch.object(devloop.pinned_kernel, "fetch", lambda folder, pin: self.fetched.append((folder, pin.tag)))
        fetch.start()
        self.addCleanup(fetch.stop)
        # PICO OS's files from the backup (stockfiles.from_backup reads a real backup's partitions).
        self.stock = {"schema": 1, "firmware": "5.13.7", "files": {}}

        def from_backup(_backup: Path, archive: Path, *, log: Callable[[str], None] = print) -> dict:  # noqa: ARG001  # its signature
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(b"stock archive")
            return self.stock

        patcher = patch.object(devloop.stockfiles, "from_backup", from_backup)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fastboot_listed = False  # the recovery runs: the headset is not in fastboot
        return self.make()

    def write_boot_record(self, commit: str) -> None:
        """Write valve-boot.img's record naming the kernel at @p commit, as boot_images.py does."""
        banner = f"Linux version 7.2.0-pico4 (overpressure@pico4) #{commit[:12]} SMP PREEMPT"
        record = self.root / "kernel" / "valve-boot.img.json"
        record.write_text(json.dumps({"boot_sha256": "", "build_info": {"kernel": banner, "boot": "direct"}}))

    def test_install_takes_the_pinned_kernels_boot_image(self):
        dev = self.install_setup()
        image = self.root / "kernel" / "valve-boot.img"
        made: list[Path] = []
        dev.boot_image = lambda: made.append(image) or image
        # The pinned kernel's image, newer than its kernel and the dev image: taken as it is.
        self.assertEqual(dev.pinned_boot_image(), image)
        self.assertEqual(made, [])
        # The image of the kernel out/kernel held before the pin moved: made again.
        self.write_boot_record("c299c8148f92")
        dev.pinned_boot_image()
        self.assertEqual(made, [image])
        # The pinned kernel's record, but the image older than a kernel fetched since: made again.
        self.write_boot_record(self.pin.commit)
        os.utime(image, (0, 0))
        dev.pinned_boot_image()
        self.assertEqual(made, [image, image])
        # Each time the pinned release's files, into out/kernel.
        self.assertEqual(self.fetched, [(self.root / "kernel", self.pin.tag)] * 3)

    def test_the_install_takes_its_sizes_and_pico_oss_files_from_the_backup(self):
        dev = self.install_setup()
        # Sizes from the backup's partition maps, not from the headset.
        self.assertEqual(dev.partition_size("boot"), 24576 * 4096)
        self.assertEqual(dev.partition_size("super"), 2097152 * 4096)
        self.assertEqual(dev.partition_size(devloop.PROFILE.data_part), 27804115 * 4096)
        # PICO OS's files from the headset's own backup, the archive the install sends.
        self.assertEqual(dev.prepare_stock(), devloop.stockfiles.manifest_sha256(self.stock))
        self.assertEqual((dev.work / "stock-files.tar.gz").read_bytes(), b"stock archive")

    def test_a_wait_over_the_usb_link_that_runs_out_names_a_link_without_the_headsets_address(self):
        dev = self.make()

        def no_route() -> None:
            msg = "ssh failed (255): No route to host"
            raise RuntimeError(msg)

        with patch.object(devloop.usblink, "problem", return_value="The headset's USB link is up ... nmcli"):
            with self.assertRaisesRegex(RuntimeError, r"(?s)No route to host.*\nThe headset's USB link is up"):
                dev.until("recovery SSH", 0, no_route)
            # fastboot is no network link: its wait says nothing of one.
            with self.assertRaises(RuntimeError) as raised:
                dev.until("fastboot", 0, no_route)
        self.assertNotIn("USB link", str(raised.exception))

    def test_install_refuses_another_panel_before_any_write(self):
        dev = self.install_setup()
        verified = "console=x overpressure.part=recovery msm_drm.dsi_display0=qcom,mdss_dsi_sharp_ls026b3sa_90_video:"
        dev.ssh = lambda command, *_, **__: verified if command == "cat /proc/cmdline" else ""
        dev.check_before_install()  # the panel the path has run on
        reads = {
            "cat /proc/cmdline": "console=x msm_drm.dsi_display0=qcom,mdss_dsi_innolux_nt57900_90_video:",
            "cat /proc/1/comm": "overpressure-init",  # which system runs: the recovery
        }
        dev.ssh = lambda command, *_, **__: (
            reads[command] if command in reads else self.fail("wrote before reading the panel: " + command)
        )
        _real_connect, dev.connect = dev.connect, lambda *, flashed=True: "recovery"  # noqa: ARG005  # the signature
        with self.assertRaisesRegex(ValueError, "nt57900.*not verified"):
            dev.install()

    def test_release_check_records_every_result_and_fails_on_one(self):
        dev = self.install_setup()
        dev.check = lambda *, installer=False, part="": 0  # noqa: ARG005  # dev check's signature
        answers = {
            "pico4-listeners": "sshd tcp/22",
            "pico4-still-gate 60": "3000 poses, 0 lost",
            "cat /usr/share/pico4/version": "version=1.0b1",
            "systemd-analyze time": "Startup finished in 1.942s (kernel) + 9.027s (userspace) = 10.970s\n"
            "graphical.target reached after 9.026s in userspace.\n",
        }

        def ssh(command: str, *_: object, **__: object) -> str:
            if command not in answers:
                raise RuntimeError("failed: " + command)
            return answers[command]

        dev.ssh = ssh
        self.assertEqual(dev.release_check(), 0)
        results = sorted((dev.work.parent / "release").glob("*/result.json"))
        record = json.loads(results[-1].read_text(encoding="utf-8"))
        self.assertEqual(record["acceptance"], "passed")
        self.assertEqual(record["still gate"]["output"], "3000 poses, 0 lost")
        self.assertEqual(record["version"], "version=1.0b1")
        self.assertEqual(record["boot time"]["status"], "passed")
        self.assertIn("graphical target 11.0 s", record["boot time"]["output"])
        del answers["pico4-listeners"]
        with patch("time.sleep"):
            self.assertEqual(dev.release_check(), 1)

    def test_the_suspend_check_runs_detached_through_the_link_loss(self):
        dev = self.install_setup()
        dev.check = lambda *, installer=False, part="": 0  # noqa: ARG005  # dev check's signature
        sent: list[str] = []
        reads = [RuntimeError("ssh.exe failed (255)"), "", '{"status": "passed", "suspended": true}']

        def ssh(command: str, *_: object, **__: object) -> str:
            sent.append(command)
            if command.startswith("cat /run/pico4-suspend-check.json"):
                answer = reads.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return {
                "pico4-listeners": "sshd tcp/22",
                "pico4-still-gate 60": "3000 poses, 0 lost",
                "cat /usr/share/pico4/version": "version=1.0b1",
                "systemd-analyze time": "graphical.target reached after 9s in userspace.\n"
                "Startup finished in 1.9s (kernel) + 9s (userspace) = 10.9s\n",
            }.get(command, "")

        dev.ssh = ssh
        self.assertEqual(dev.release_check(attended=True), 0)
        start = next(c for c in sent if "pico4-suspend-check" in c and "systemd-run" in c)
        self.assertIn("rm -f /run/pico4-suspend-check.json;", start)
        self.assertIn("--no-block pico4-suspend-check", start)
        record = json.loads(max((dev.work.parent / "release").glob("*/result.json")).read_text(encoding="utf-8"))
        self.assertEqual(record["suspend with sound"]["status"], "passed")
        # A failed check, and none within the deadline, fail the release check.
        reads[:] = ['{"status": "failed", "failures": ["no tone after"]}']
        self.assertEqual(dev.release_check(attended=True), 1)
        reads[:] = [""] * 100
        self.assertEqual(dev.release_check(attended=True), 1)
        record = json.loads(max((dev.work.parent / "release").glob("*/result.json")).read_text(encoding="utf-8"))
        self.assertIn("within 240 s", record["suspend with sound"]["output"])

    def test_release_check_fails_a_still_gate_that_lost_the_headset(self):
        dev = self.install_setup()
        dev.check = lambda *, installer=False, part="": 0  # noqa: ARG005  # dev check's signature
        answers = {
            "pico4-listeners": "sshd tcp/22",
            "pico4-still-gate 60": "54577 poses, 54577 lost, furthest 0.00 mm, 1.149 deg, longest gap 1.0 ms",
            devloop.SESSION_AGE: "600",
            "cat /usr/share/pico4/version": "version=1.0b1",
            "systemd-analyze time": "Startup finished in 1.9s (kernel) + 9s (userspace) = 10.9s\n"
            "graphical.target reached after 9s in userspace.\n",
        }
        dev.ssh = lambda command, *_, **__: answers[command]
        self.assertEqual(dev.release_check(), 1)
        record = json.loads(max((dev.work.parent / "release").glob("*/result.json")).read_text(encoding="utf-8"))
        self.assertEqual(record["still gate"]["status"], "failed")
        self.assertIn("lost the headset", record["still gate"]["output"])
        self.assertFalse(devloop.still_gate_lost("3000 poses, 0 lost, furthest 0.40 mm"))
        self.assertTrue(devloop.still_gate_lost("no pose"))

    def test_the_still_gate_waits_for_a_settled_session(self):
        dev = self.install_setup()
        dev.check = lambda *, installer=False, part="": 0  # noqa: ARG005  # dev check's signature
        order: list[str] = []
        start = dev.clock.monotonic()

        def ssh(command: str, *_: object, **__: object) -> str:
            order.append(command)
            return "45" if command == devloop.SESSION_AGE else ""

        dev.ssh = ssh
        dev.release_check()
        self.assertGreaterEqual(dev.clock.monotonic() - start, 75)  # the fake clock's waits add up
        self.assertLess(order.index(devloop.SESSION_AGE), order.index("pico4-still-gate 60"))
        start = dev.clock.monotonic()
        dev.ssh = lambda command, *_, **__: "600" if command == devloop.SESSION_AGE else ""
        dev.release_check()
        self.assertLess(dev.clock.monotonic() - start, 75)

    def test_release_check_fails_a_slow_boot(self):
        dev = self.install_setup()
        dev.check = lambda *, installer=False, part="": 0  # noqa: ARG005  # dev check's signature
        slow = "Startup finished in 2.1s (kernel) + 1min 2.5s (userspace) = 1min 4.6s\n"
        dev.ssh = lambda command, *_, **__: (
            slow + "graphical.target reached after 1min 2.4s in userspace.\n"
            if command == "systemd-analyze time"
            else ""
        )
        with patch("time.sleep"):
            self.assertEqual(dev.release_check(), 1)
        record = json.loads(max((dev.work.parent / "release").glob("*/result.json")).read_text(encoding="utf-8"))
        self.assertEqual(record["boot time"]["status"], "failed")
        self.assertIn("64.5 s", record["boot time"]["output"])
        self.assertAlmostEqual(
            devloop.graphical_seconds("in 823ms (kernel) + x\ngraphical.target reached after 9.5s in userspace."),
            10.323,
        )
        # Still starting: no graphical target yet.
        with self.assertRaisesRegex(RuntimeError, "no graphical target"):
            devloop.graphical_seconds("Startup finished in 1.9s (kernel) + 3s (userspace)")

    def test_the_headsets_build_tree_is_its_folder_and_overpressures(self):
        dev = self.make()
        self.assertEqual(devloop.PROFILE.build_tree, devloop.BUILD_TREE)
        self.assertEqual(devloop.PROFILE.build_dir, devloop.HEADSET_BUILD)
        # Its own paths from this headset's folder, wherever it lies (the app keeps it apart from overpressure's).
        self.assertEqual(dev.build_source("devices/phoenix/userspace"), devloop.HERE / "userspace")
        self.assertEqual(dev.build_source("overpressure"), devloop.recovery.CODE / "overpressure")
        for name in devloop.BUILD_TREE:
            self.assertTrue(dev.build_source(name).exists(), name)
        # Its part of the build on the headset: the fan beside it (overpressure's build-on-headset.sh sources it).
        self.assertTrue((devloop.HERE / "userspace/build-on-headset-hook.sh").is_file())

    def test_the_installed_system_s_build_is_looked_for_in_the_dev_s_out_folder_only(self):
        (self.root / "dev").mkdir(exist_ok=True)
        (self.root / "dev/installed.json").write_text("{}")
        build = self.root / "out" / "userspace"
        build.mkdir(parents=True)
        manifest = json.dumps({"schema": 2, "installed_bytes": 7, "packages": {}}).encode()
        (build / "pico4-userspace.manifest.json").write_bytes(manifest)
        digest = hashlib.sha256(manifest).hexdigest()
        dev = self.make(
            {
                "cat /proc/1/comm /proc/cmdline": "systemd\nconsole=x",
                "cat /proc/1/comm /etc/overpressure/install-id": "systemd\ndev-loop\n1234567",
                "userspace-build.sha256": digest,
            }
        )
        looked = []
        real = devloop.acceptance.build_id
        with patch.object(devloop.acceptance, "build_id", lambda p: looked.append(p) or real(p)):
            dev.reboot()
        self.assertTrue(looked)
        self.assertTrue(all(self.root in p.parents for p in looked), looked)  # never the checkout's own out/
        state = json.loads((self.root / "dev/state.json").read_text())
        self.assertEqual((state["installed"], state["build"]), (True, digest))

    def test_restore_flashes_the_verified_backup_boot_image(self):
        # The backup's boot goes back on the engineering ABL, after the unlock token's authorization.
        self.make().restore()
        flash = next(c for c in self.calls if " flash boot " in " ".join(c))
        self.assertEqual(flash[-1], str(Path(self.settings.backup) / "lun4/boot.bin"))
        self.assertEqual(self.calls[self.calls.index(flash) - 1][-3:], ["oem", device.unlock_token(1234567), "unlock"])


class SupportFilesTests(unittest.TestCase):
    """The PICO 4's part of the logs for a bug report: the dev loop's step logs, never its key or images."""

    def test_only_the_newest_steps_text_files_and_the_state_go_in(self):
        with tempfile.TemporaryDirectory() as folder:
            work, out = Path(folder, "dev"), Path(folder, "bundle")
            out.mkdir()
            for run in ("stage-abl-20260101-000000", "stage-abl-20260102-000000", "check-20260103-000000"):
                (work / run).mkdir(parents=True)
                (work / run / "stage-abl.log").write_text("log\n", encoding="utf-8")
                (work / run / "readback.bin").write_bytes(b"\0" * 16)
            for name in ("state.json", "id_ed25519", "id_ed25519.pub", "rootfs.tar", "dev-boot.img"):
                (work / name).write_text("x", encoding="utf-8")
            with (
                patch.object(devloop, "WORK", work),
                patch.object(devloop.Dev, "installed_running", return_value=False),
                patch("devices.phoenix.tooling.SUPPORT_NEWEST", 1),
            ):
                HEADSET.support_files(out)
            found = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
        self.assertEqual(
            found,
            [
                "dev/check-20260103-000000/stage-abl.log",
                "dev/stage-abl-20260102-000000/stage-abl.log",
                "headset-bundle.txt",
                "state.json",
            ],
        )

    def masks(self, identity: str | None) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "device.json")
            if identity is not None:
                path.write_text(identity, encoding="utf-8")
            settings = SimpleNamespace(path=lambda _name: path)
            with patch("devices.phoenix.tooling.localconfig.load", return_value=settings):
                return HEADSET.support_masks()

    def test_the_unlock_token_and_the_soc_id_are_masked(self):
        # #77: the unlock's log shows its fastboot command lines, the token in them.
        masks = self.masks('{"serial": "ADB1", "chip_id": 1234567}')
        self.assertEqual(masks[device.unlock_token(1234567)], "<unlock token>")
        self.assertEqual(masks["1234567"], "<chip id>")
        self.assertEqual(masks["0x12d687"], "<chip id>")
        self.assertEqual(len(masks), 3)

    def test_without_an_identity_record_nothing_is_named(self):
        self.assertEqual(self.masks(None), {})
        self.assertEqual(self.masks('{"serial": "ADB1"}'), {})


class OwnFolderTests(unittest.TestCase):
    """The PICO 4's backups and private files in backup/phoenix/ and assets/phoenix/, moved there once."""

    def test_an_earlier_layout_moves_into_its_own_folders(self):
        from overpressure.api.v2 import localconfig as base  # noqa: PLC0415  # only here

        with tempfile.TemporaryDirectory() as folder, patch.object(base, "ROOT", Path(folder)):
            root = Path(folder)
            for name in ("backup/stock/manifest.json", "backup/stock-20261016/manifest.json", "backup/device.json"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("{}", encoding="utf-8")
            (root / "assets").mkdir()
            (root / "assets/firehose.elf").write_bytes(b"loader")
            HEADSET.settle_files()
            for name in ("stock/manifest.json", "stock-20261016/manifest.json", "device.json"):
                self.assertTrue((root / "backup/phoenix" / name).is_file(), name)
            self.assertTrue((root / "assets/phoenix/firehose.elf").is_file())
            settings = localconfig.load(environ={})
            self.assertEqual(settings.path("backup"), root / "backup/phoenix/stock")
            self.assertEqual(HEADSET.backup_set().folder, root / "backup/phoenix/stock")


class QuestionTests(unittest.TestCase):
    """What the PICO 4 asks before a workflow starts, and what its look shows done already."""

    @staticmethod
    def ids(workflow: str, found: Found | None = None) -> list[str]:
        return [ask.id for ask in HEADSET.questions(workflow, found)]

    def test_without_a_look_everything_is_asked(self):
        self.assertEqual(self.ids("install"), ["plug-in", "flavour", "consent", "downloads", "wifi", "ssh-key"])
        self.assertEqual(self.ids("upgrade"), ["downloads", "plug-in"])
        self.assertEqual(self.ids("restore"), ["consent", "usb-debugging", "plug-in"])

    def test_a_restore_of_a_system_this_computer_has_no_key_for_asks_how_it_reaches_it(self):
        keyless = Found(headsets.OVERPRESSURE, "overpressure", workflows=("restore",), note=look.NO_KEY)
        self.assertEqual(self.ids("restore", keyless), [roles.REACH, "consent", "usb-debugging"])
        ours = Found(headsets.OVERPRESSURE, "overpressure", facts=(("Running", "Installed system"),))
        self.assertEqual(self.ids("restore", ours), ["consent", "usb-debugging"])

    def test_without_a_key_the_restore_offers_the_recovery_menu_by_hand(self):
        keyless = Found(headsets.OVERPRESSURE, "overpressure", workflows=("restore",), note=look.NO_KEY)
        reach = HEADSET.questions("restore", keyless)[0]
        hand = next(option for option in reach.fields[0].options if option.value == roles.REACH_HAND)
        self.assertIn("overpressure's recovery", hand.text)
        self.assertNotIn("EDL", hand.text)
        self.assertIn("volume up", getattr(install.Plan.RECOVERY_BY_HAND, "text", ""))

    def test_pico_os_answering_adb_needs_no_connecting(self):
        answering = Found(headsets.MAKER, "PICO OS", "5.13.8", (("Model", "PICO 4"),), ("install",))
        self.assertEqual(self.ids("install", answering), ["flavour", "consent", "downloads", "wifi", "ssh-key"])
        # Listed but its prompt not allowed yet: the connection step says how.
        unallowed = Found(headsets.MAKER, "PICO OS", note="Allow USB debugging")
        self.assertEqual(self.ids("install", unallowed)[0], "plug-in")
        self.assertEqual(self.ids("install", Found(headsets.ABSENT))[0], "plug-in")

    def test_an_install_that_goes_on_in_the_recovery_system_needs_no_connecting(self):
        recovery = Found(
            headsets.OVERPRESSURE, "overpressure", "", (("Running", "overpressure's recovery"),), ("install",)
        )
        self.assertEqual(self.ids("install", recovery), ["flavour", "consent", "downloads", "wifi", "ssh-key"])
        # Its system answers, but not to this computer's key: nothing read, the connection step stays.
        self.assertEqual(self.ids("install", Found(headsets.OVERPRESSURE, "overpressure"))[0], "plug-in")

    def test_a_connected_headset_needs_no_connecting_for_the_upgrade_or_the_restore(self):
        installed = Found(headsets.OVERPRESSURE, "overpressure", "2026.11.0", workflows=("upgrade",))
        self.assertEqual(self.ids("upgrade", installed), ["downloads"])
        self.assertEqual(self.ids("restore", Found(headsets.BOOTLOADER, "Bootloader")), ["consent", "usb-debugging"])
        self.assertEqual(self.ids("restore", Found(headsets.UNKNOWN)), ["consent", "usb-debugging", "plug-in"])
        self.assertEqual(self.ids("check", installed), ["put-down"])  # where it lies is no connection


if __name__ == "__main__":
    unittest.main()
