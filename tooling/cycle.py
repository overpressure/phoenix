# SPDX-License-Identifier: Unlicense
"""Unattended acceptance cycle that ends on stock boot and stock ABL (docs/hardware-testing.md).

  overpressure cycle [--skip-stage] [--keep-abl | --restore-only | --restore-all]

1. Engineering ABL: ADB to EDL, write and read back (overpressure device stage), EDL
   reset, PICO OS. --skip-stage when it is already staged (after the dev loop). The cycle needs a
   headset unlocked before: on a locked one the engineering ABL does not start PICO OS.
2. overpressure hwtest flash-run with the stage-1 image for PICO4_FIRMWARE. The
   runner restores stock boot itself; if it could not, the device deadline returns the headset
   to fastboot and the runner's recorded commands flash the pinned stock image.
3. ADB to EDL: read boot back and compare it with the backup, then restore stock ABL
   (overpressure device restore-abl, read back). --keep-abl stops before this.
4. EDL reset; PICO OS must finish booting.

--restore-only does steps 3 and 4 (after "overpressure dev restore"). --restore-all writes the whole
backup back over EDL instead (device restore-all) for a headset in EDL mode that no bootloader starts, then
resets it into PICO OS's first setup. The cycle stops
at the first failure and says where the headset is. Evidence goes to out/cycle-<time>/.
Settings come from .env (devices/phoenix/tooling/localconfig.py).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import TypeVar

from overpressure.api.v1 import REPO, android, edl, qualcomm, usbaccess
from overpressure.api.v1 import backup as backups
from overpressure.api.v1.fastboot import NOT_IN_FASTBOOT
from overpressure.api.v1.process import Final

from . import ADB_MODE, EDL_RESTART, FASTBOOT_MODE, USB_MODES, device, localconfig

ROOT = REPO
T = TypeVar("T")
#: Why a headset in fastboot with PICO's stock ABL is not staged: EDL needs the owner's hands.
EDL_FROM_FASTBOOT = (
    "the headset waits in fastboot with its stock bootloader: put it into EDL mode by hand (power it off, then hold "
    "both volume buttons while plugging in the cable), then start this again"
)
#: How long a just-started adb server may list no device before none counts (Headset.adb_devices).
ADB_LIST_SECONDS = 5
#: The engineering ABL's unlock state in oem device-info; the stock ABL writes DeviceUnlocked= instead.
ENGINEERING_LOCK = re.compile(
    r"^\s*(?:\(bootloader\)\s*)?Device unlocked\s*:\s*(?:yes|no|true|false)\s*$", re.IGNORECASE | re.MULTILINE
)


class StoppedError(RuntimeError, Final):
    """A wait that cannot end well any more: it stops at once, with the reason (process.until)."""


class Headset(edl.QualcommHeadset[localconfig.Settings]):
    """The PICO 4's adb and EDL steps, shared by the cycle and the dev loop: overpressure's, and its bootloader's."""

    usb_modes = USB_MODES
    adb_mode = ADB_MODE
    fastboot_mode = FASTBOOT_MODE
    STOCK = "PICO OS"
    EDL_RESTART = EDL_RESTART
    #: The names the PICO 4's tooling knows them by.
    wait_pico_os = edl.QualcommHeadset.wait_stock
    reset_to_pico_os = edl.QualcommHeadset.reset_to_stock
    pico_os_booted = edl.QualcommHeadset.stock_booted

    def before_leaving_stock(self) -> None:
        """Wait until PICO OS is through with the lens and fan MCU (device.wait_mcu)."""
        device.wait_mcu(self.s.tool("adb"), self.s.adb_serial, self.run, self.clock)

    def device_args(self) -> list[str | Path]:
        """Return the device command's arguments for the ABL with this headset's backup and loader."""
        return [*self.backup_args(), "--partition", "abl"]

    def backup_args(self) -> list[str | Path]:
        """Return the device command's arguments for this headset's backup, loader and edl-ng."""
        return [
            "--identity",
            self.s.path("identity"),
            "--backup",
            self.s.path("backup"),
            "--loader",
            self.s.path("loader"),
            "--edl-backend",
            "edl-ng",
            "--edl",
            self.s.edl_program(),
        ]

    def fastboot_abl(self) -> tuple[bool, bool] | None:
        """Return (whether the engineering ABL runs, whether it is unlocked) for a headset in fastboot; else None.

        The engineering ABL's oem device-info says "Device unlocked: no|yes". Any other answer is another ABL:
        PICO's stock one writes "DeviceUnlocked=..." or refuses oem commands without the unlock token's
        authority. A headset not in fastboot, or one that does not answer yet, is None. Without a fastboot
        serial (.env has none before the install's unlock), the one device in fastboot is the headset; the
        unlock step learns its serial.
        """
        self.release_adb()  # Linux: adb's server would keep hold of a headset in fastboot
        fastboot = self.s.tool("fastboot")
        output = self.run([fastboot, "devices"], 30, check=False)
        rows = list(android.device_rows(output, ("fastboot",)))
        serial = self.s.fastboot_serial or (rows[0] if len(rows) == 1 else "")
        if not serial or serial not in rows:
            return None
        state = self.run([fastboot, "-s", serial, "oem", "device-info"], 30, check=False)
        if ENGINEERING_LOCK.search(state):
            return True, android.unlocked(state)
        return (False, False) if state.strip() else None

    def fastboot_lock(self) -> bool | None:
        """Return whether the engineering ABL waits in fastboot with the bootloader locked; None when it does not."""
        found = self.fastboot_abl()
        return None if found is None or not found[0] else not found[1]

    def other_abl_in_fastboot(self) -> bool:
        """Tell whether the headset waits in fastboot with another ABL than the engineering one (PICO's stock ABL).

        Writing the engineering ABL then needs EDL mode, which the owner enters by hand: adb needs PICO OS, and
        the stock ABL's EDL command needs the unlock token's authority.
        """
        found = self.fastboot_abl()
        return found is not None and not found[0]

    def reset_after_stage(self, log: str) -> bool:
        """Reset from EDL after the engineering ABL was written; return whether PICO OS started.

        A headset unlocked before starts PICO OS on it. A locked one cannot: the engineering ABL refuses
        PICO OS's signing key (vbmeta, boot state red) and falls back to fastboot, where the unlock goes
        on. Anything else within the deadline (nothing on USB, or fastboot on an unlocked headset) stops
        as reset_to_pico_os does.
        """
        self.edl("reset", "--mode", "Reset", log=log)
        self.drain()  # Linux: the loader resets only once its last message is read

        def started() -> bool:
            try:
                print(f"   PICO OS with engineering ABL: {self.pico_os_booted()}", flush=True)
            except (RuntimeError, subprocess.TimeoutExpired):
                pass  # not (yet) in PICO OS: fastboot?
            else:
                return True
            lock = self.fastboot_lock()
            if lock:
                print(
                    "   fastboot, the bootloader locked: the engineering ABL does not start PICO OS on a locked "
                    "headset; the unlock goes on from here",
                    flush=True,
                )
                return False
            if lock is False:
                msg = "the headset is in fastboot with its bootloader unlocked, but PICO OS did not start"
                raise StoppedError(msg)
            msg = "neither PICO OS nor the engineering ABL's fastboot answers yet"
            raise RuntimeError(msg)

        try:
            return self.until("PICO OS or fastboot", 300, started)
        except RuntimeError as exc:
            if isinstance(exc, StoppedError):
                raise
            where = "still in EDL" if self.edl_count() else "no ADB, fastboot or EDL device"
            msg = (
                f"neither PICO OS nor fastboot came up after the EDL reset ({where}): hard reset needed; "
                "hold the power button until the headset restarts, nothing is retried"
            )
            raise RuntimeError(msg) from exc

    def staged_and_locked(self) -> bool:
        """Tell whether the engineering ABL waits in fastboot already, the bootloader locked.

        An earlier stage left it there on a locked headset (its fastboot menu loops): the ABL was written and
        read back then, and the unlock goes on from here, without EDL. A headset in PICO OS or in EDL is not.
        """
        return self.edl_count() != 1 and bool(self.fastboot_lock())

    def stage_abl(self) -> bool:
        """Engineering ABL through EDL (hash and readback checked), then PICO OS or, on a locked headset, fastboot.

        Return whether PICO OS started (reset_after_stage). A headset whose engineering ABL waits in fastboot,
        locked, from an earlier run is staged already (staged_and_locked).
        """
        self.s.require("adb_serial", "edl_serial", "engineering_abl_sha256")
        print(">> engineering ABL", flush=True)
        if self.staged_and_locked():
            print(
                "   the engineering ABL runs already, in fastboot with the bootloader locked: the unlock goes on "
                "from here",
                flush=True,
            )
            return False
        if self.edl_count() != 1 and self.other_abl_in_fastboot():
            raise StoppedError(EDL_FROM_FASTBOOT)
        self.enter_edl()
        # A read-only first session identifies the device before anything is written.
        self.identify()
        self.run(
            [
                sys.executable,
                "-m",
                "overpressure",
                "--device",
                "phoenix",
                "device",
                "stage",
                *self.device_args(),
                "--image",
                self.s.path("engineering_abl"),
                "--sha256",
                self.s.engineering_abl_sha256,
                "--readback",
                self.folder / "engineering-abl-readback.bin",
                "--execute",
                "--confirm-device",
                self.s.adb_serial,
            ],
            900,
            log=self.folder / "stage-abl.log",
        )
        return self.reset_after_stage("reset-stage")


class Cycle(Headset):
    """The acceptance cycle's steps: stage the ABL, the runner's flash-run, verify and restore."""

    def stage_unlocked(self) -> None:
        """Stage the engineering ABL; the cycle goes on in PICO OS, so a locked headset stops it."""
        if not self.stage_abl():
            msg = "the cycle needs a headset unlocked before (overpressure device unlock first)"
            raise RuntimeError(msg)

    def flash_run(self) -> int:
        """Run the acceptance runner's flash-run; restore stock boot if it could not; wait for PICO OS."""
        print(">> hardware acceptance (flash-run)", flush=True)
        image = ROOT / "out" / f"pico4-stage1-{self.s.firmware}.img"
        if not image.exists():
            msg = f"missing {image}: run overpressure build --firmware {self.s.firmware}"
            raise ValueError(msg)
        argv = [
            sys.executable,
            "-m",
            "overpressure",
            "--device",
            "phoenix",
            "hwtest",
            "flash-run",
            "--serial",
            self.s.adb_serial,
            "--confirm-device",
            self.s.adb_serial,
            "--fastboot-serial",
            self.s.fastboot_serial,
            "--backup",
            self.s.path("backup"),
            "--image",
            image,
            "--adb",
            self.s.tool("adb"),
            "--fastboot",
            self.s.tool("fastboot"),
            "--ssh",
            self.s.ssh,
            "--ssh-keygen",
            self.s.ssh_keygen,
            "--out",
            self.folder / "run",
        ]
        ncm = self.s.ncm()
        if ncm:
            argv += ["--windows-ncm-python", ncm]
        try:
            self.run(argv, 4 * 3600, log=self.folder / "run.log")
            code = 0
        except RuntimeError:
            code = 1
        result = json.loads((self.folder / "run" / "result.json").read_text(encoding="utf-8"))
        print(f"   runner: {result.get('status')} {result.get('error', '')}".rstrip(), flush=True)
        if result.get("boot_restore_required"):
            self.restore_boot(result)
        print(f"   PICO OS after the run: {self.wait_pico_os()}", flush=True)
        return code

    def restore_boot(self, result: dict) -> None:
        """Flash stock boot with the runner's recorded commands once its deadline brings fastboot."""
        print("   boot restore pending: waiting for fastboot", flush=True)

        def in_fastboot() -> None:
            self.release_adb()
            if self.s.fastboot_serial not in self.run([self.s.tool("fastboot"), "devices"], 30, check=False):
                raise RuntimeError(NOT_IN_FASTBOOT)

        self.until("fastboot", 45 * 60, in_fastboot)
        saved = result["stock_boot"]
        if backups.digest(Path(saved["path"])) != {"size": saved["size"], "sha256": saved["sha256"]}:
            msg = "the pinned stock boot image changed; headset left in fastboot"
            raise RuntimeError(msg)
        with (self.folder / "manual-restore.log").open("w", encoding="utf-8") as log:
            log.writelines(self.run(command, 300) + "\n" for command in result["manual_restore_commands"])
        print("   stock boot flashed by the cycle", flush=True)

    def restore_abl(self) -> None:
        """Stock boot verified by a full EDL readback, then stock ABL, then PICO OS."""
        self.s.require("adb_serial", "edl_serial")
        print(">> verify stock boot, restore stock ABL", flush=True)
        stock, expected = self.stock_boot()
        self.enter_edl()
        self.identify()
        self.edl("read-part", "boot", self.folder / "boot-readback.bin", log="boot-readback")
        if backups.digest(self.folder / "boot-readback.bin")["sha256"] != expected["sha256"]:
            msg = f"boot differs from {stock.name} in the backup (headset in EDL)"
            raise RuntimeError(msg)
        self.run(
            [
                sys.executable,
                "-m",
                "overpressure",
                "--device",
                "phoenix",
                "device",
                "restore-abl",
                *self.device_args(),
                "--readback",
                self.folder / "stock-abl-readback.bin",
                "--execute",
                "--confirm-device",
                self.s.adb_serial,
            ],
            900,
            log=self.folder / "restore-abl.log",
        )
        print(f"   final PICO OS: {self.reset_to_pico_os('reset-final')}", flush=True)

    def restore_all(self) -> None:
        """Write the whole backup back over EDL (device restore-all), then reset the headset into PICO OS's first setup.

        For a headset no bootloader starts any more, in EDL mode entered by hand. The device command opens the
        first session after that, whose handshake names the serial, and checks it before anything is written:
        once a loader runs, later sessions name none, and the PICO 4's loader leaves a restart into a fresh
        EDL session undone after a session that read its partition tables. PICO OS starts with fresh data, so
        its setup comes before adb answers again, and the cycle does not wait for it.
        """
        self.s.require("adb_serial", "edl_serial")
        print(">> the whole backup written back over EDL", flush=True)
        if self.edl_count() != 1:
            msg = (
                "the headset is not the one device in EDL mode: hold both volume buttons while plugging USB into "
                "the powered-off headset; nothing was written"
            )
            raise RuntimeError(msg)
        usbaccess.require(qualcomm.EDL_MODE, USB_MODES, self.clock)
        self.run(
            [
                sys.executable,
                "-m",
                "overpressure",
                "--device",
                "phoenix",
                "device",
                "restore-all",
                *self.backup_args(),
                "--edl-serial",
                self.s.edl_serial,
                "--work",
                self.folder / "restore-all",
                "--execute",
                "--confirm-device",
                self.s.adb_serial,
            ],
            4 * 3600,
            log=self.folder / "restore-all.log",
        )
        self.edl("reset", "--mode", "Reset", log="reset-final")
        self.drain()  # Linux: the loader resets only once its last message is read
        print("   written back and read back; PICO OS starts its first setup", flush=True)


def main(argv: list[str] | None = None) -> int:
    """Run the acceptance cycle; it stops at the first failure and says where the headset is."""
    ap = argparse.ArgumentParser(
        prog="overpressure cycle", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--skip-stage", action="store_true", help="the engineering ABL is already staged")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--keep-abl", action="store_true", help="stop before restoring the stock ABL")
    mode.add_argument("--restore-only", action="store_true", help="only verify stock boot and restore stock ABL")
    mode.add_argument(
        "--restore-all", action="store_true", help="the whole backup written back over EDL, the headset in EDL mode"
    )
    args = ap.parse_args(argv)
    settings = localconfig.load()
    folder = ROOT / "out" / ("cycle-" + dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S"))
    folder.mkdir(parents=True)
    cycle = Cycle(settings, folder)
    code = 0
    try:
        if args.restore_all:
            cycle.restore_all()
            print(f"PASSED: evidence in {folder}", flush=True)
            return 0
        if not args.restore_only:
            # Only the flash-run uses fastboot: the restore goes through PICO OS and EDL (restore_abl), and an
            # install that stopped before its unlock never learnt the fastboot serial.
            settings.require("adb_serial", "fastboot_serial")
            if not args.skip_stage:
                cycle.stage_unlocked()
            code = cycle.flash_run()
        if not args.keep_abl:
            cycle.restore_abl()
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"STOPPED: {exc}\nevidence: {folder}", file=sys.stderr)
        return 1
    print(f"{'PASSED' if code == 0 else 'FAILED'}: evidence in {folder}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
