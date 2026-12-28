# SPDX-License-Identifier: Unlicense
"""Independent host-side implementation of the documented PICO unlock workflow.

No upstream code or binaries are bundled. EDL is a separately installed bkerler/edl
or edl-ng CLI; partition names must come from the device's GPT, never a guessed slot.
The generic parts (adb/fastboot, EDL, verified backups) are overpressure's; this module adds
the PICO 4's identity, its engineering ABL's unlock token and the backup/stage/unlock/restore
workflow.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from devices.phoenix.tooling import localconfig
from overpressure.api.v2 import android, devicecli, process
from overpressure.api.v2.qualcomm import (
    chip_id,
)

from . import unlockfiles

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

#: The SoC ID is a 32-bit number.
CHIP_ID_MAX = 0xFFFFFFFF


def unlock_token(number: int) -> str:
    """Return the engineering ABL's OEM unlock token for a SoC ID."""
    # Protocol facts: mask the SoC ID, then substitute each hexadecimal digit.
    # Only the first sixteen symbols in the documented alphabet are reachable.
    if not 0 <= number <= CHIP_ID_MAX:
        msg = "Chip ID must fit in 32 bits"
        raise ValueError(msg)
    return "pico" + format(number & 0xF7F3F37F, "x").translate(str.maketrans("0123456789abcdef", "0XD9J6FB3ATQIHNM"))


#: The PICO OS builds the install accepts (docs/internals/device-preparation.md#other-pico-os-builds), as (version,
#: region, ro.oem.state, "true" for seko and "" for sek): the one the whole path has run on, and the ones that
#: run the same code before the kernel by `overpressure bootchain` (the boot chain re-signed, the
#: board overlay the same). A sek build is its seko twin built again with another AVB key and ro.oem.state
#: empty, which only picks PICO's update track; the install keeps the headset's own vbmeta and writes its
#: recovery with the headset's own stock recovery's vbmeta, so the key does not matter. Everything of PICO
#: OS's the system runs is the headset's own build's: its partitions and its backup
#: (docs/internals/installed-system.md#pico-oss-files).
VERIFIED_FIRMWARES = {("5.13.7", "global", "true")}
SAME_CODE_FIRMWARES = {
    ("5.13.3", "global", "true"),
    ("5.13.8", "global", "true"),
    ("5.13.3", "global", ""),
    ("5.13.7", "global", ""),
    ("5.13.8", "global", ""),
}
#: China's builds of a version the install accepts, seko and sek. Their XBL and AOP are other code than the
#: verified global build's (`overpressure bootchain`); a China unit on 5.13.7 seko has run the system on top of
#: them (overpressure/phoenix#119), and the way back is the headset's own backup, as on every build. Each is in
#: firmware.json, so the install's stock check compares the backup with PICO's own package of it.
CHINA_FIRMWARES = {("5.13.7", "cn", "true"), ("5.13.7", "cn", "")}
#: Panels the kernel's driver and tree know, as the bootloader names them to the stock kernel.
VERIFIED_PANELS = ("sharp_ls026b3sa",)
#: The PICO 4 among the headsets PICO OS's one package serves, as PICO OS tells them apart: the model from
#: the serial number (vendor pxr.vendorhw.check.sh: "PICO 4", "PICO 4 Pro", "PICO 4 Enterprise") and the
#: memory from the bootloader's report (vendor init.customize.config.sh: "DDR4" or "DDR5"). The Pro and
#: Enterprise share the PICO 4's fingerprint; their LPDDR5 needs another Firehose loader and memory setup.
MODEL_PROPERTIES = {"model": "pxr.vendorhw.product.model", "ddr_type": "ro.vendor.ddr_type"}
VERIFIED_MODEL = {"model": "PICO 4", "ddr_type": "DDR4"}
#: The headsets whose EDL backup may be read, though nothing is written to them: EDL has run on each with the
#: loader of its memory (unlockfiles.files_for), the install has not.
BACKUP_MODELS = (VERIFIED_MODEL, {"model": "PICO 4 Enterprise", "ddr_type": "DDR5"})


def firmware_region(fingerprint: str) -> str:
    """Return a PICO 4 fingerprint's region: global for its product Phoenix_ovs, cn for Phoenix."""
    product = fingerprint.split("/")[1] if fingerprint.count("/") >= 1 else ""
    return "global" if product.lower().endswith("_ovs") else "cn"


def firmware_support(identity: dict) -> str:
    """Return how the install supports a saved identity's PICO OS build; refuse one it does not."""
    fingerprint = identity.get("fingerprint", "")
    return check_firmware(fingerprint.split("/")[3], identity.get("oem_state", ""), firmware_region(fingerprint))


def check_firmware(version: str, oem_state: str, region: str = "global") -> str:
    """Return whether a PICO OS build is verified, the same code before the kernel or China's; refuse any other."""
    # sek builds report ro.oem.state empty; firmware.json and `match` call that false.
    state = "true" if str(oem_state).lower() == "true" else ""
    build = (version, region, state)
    if build in VERIFIED_FIRMWARES:
        return "verified"
    if build in SAME_CODE_FIRMWARES:
        return "the verified build's code before the kernel"
    if build in CHINA_FIRMWARES:
        return "a China build: its own code before the kernel"
    accepted = ", ".join(sorted({v for v, _r, _s in VERIFIED_FIRMWARES | SAME_CODE_FIRMWARES}))
    china = ", ".join(sorted({v for v, _r, _s in CHINA_FIRMWARES}))
    msg = (
        f"PICO OS {version} ({region}, ro.oem.state {oem_state}) is not supported: this build has not been compared "
        f"with the supported ones (overpressure bootchain). Supported: the global builds {accepted} and the China "
        f"build {china}, seko and sek. Nothing was changed (docs/use/install.md#what-you-need)"
    )
    raise ValueError(msg)


def check_model(identity: dict, *, backup: bool = False) -> None:
    """Refuse a PICO 4 Pro or Enterprise, which PICO OS's fingerprint does not tell from the PICO 4.

    An identity saved before the probe read these has neither field and stays as it was; a probe now always
    records both, and an empty value (PICO OS did not say) is refused like a wrong one. For a @p backup, which
    only reads the headset, the models of BACKUP_MODELS pass too.
    """
    if backup and {key: identity.get(key) for key in MODEL_PROPERTIES} in BACKUP_MODELS:
        return
    for key, verified in VERIFIED_MODEL.items():
        if key in identity and identity[key] != verified:
            said = identity[key] or "nothing"
            msg = (
                f"PICO OS reports {MODEL_PROPERTIES[key]} as {said}, not the original PICO 4's {verified}: the "
                "PICO 4 Pro and Enterprise are not verified (their LPDDR5 memory needs another loader and setup); "
                "nothing was changed (docs/use/install.md#what-you-need)"
            )
            raise ValueError(msg)


def check_panel(cmdline: str) -> str:
    """Return the panel the bootloader named on the stock kernel's command line, if verified.

    Another panel stays dark on Valve's kernel: the PICO 4 has been sold with a second one, an
    Innolux NT57900.
    """
    found = re.search(r"\bmsm_drm\.dsi_display0=qcom,mdss_dsi_([a-z0-9_]+?)_\d+_(?:video|cmd)\b", cmdline)
    if not found:
        msg = (
            "The kernel command line names no panel: refusing to install "
            "(docs/internals/device-preparation.md#verified-hardware)"
        )
        raise ValueError(msg)
    if found.group(1) not in VERIFIED_PANELS:
        msg = (
            f"Panel {found.group(1)} is not verified, only {', '.join(VERIFIED_PANELS)}: "
            "refusing to install (docs/internals/device-preparation.md#verified-hardware)"
        )
        raise ValueError(msg)
    return found.group(1)


#: What PICO OS's adb shell may read about the panel, one command: SELinux keeps it from the kernel's
#: command line, not from the display service's log at boot (Dpps: "panel_name <panel>_90hz_video_mode_dsi_panel")
#: or SurfaceFlinger's display name (the panel's name with spaces, cut to 13 characters, "sharp ls026b3").
PANEL_PROBE = (
    "cat /proc/cmdline 2>&1; logcat -d -s Dpps 2>&1 | grep -m1 panel_name; dumpsys SurfaceFlinger --display-id 2>&1"
)


def check_panel_in_pico_os(output: str) -> str:
    """Return the verified panel from PANEL_PROBE's output on PICO OS, or refuse.

    The kernel's command line where the shell may read it (check_panel), else the display service's full
    name while the log still holds the boot, else SurfaceFlinger's short one, which tells the PICO 4's two
    panels apart. overpressure's recovery checks the command line again before the system is written.
    """
    if "msm_drm.dsi_display0=" in output:
        return check_panel(output)
    found = re.search(r"\bpanel_name ([a-z0-9_]+?)_\d+hz_(?:video|cmd)_mode_dsi_panel\b", output)
    if found:
        name = found.group(1)
    else:
        shown = re.search(r'\(HWC display 0\).*?displayName="([^"]*)"', output)
        if not shown or not shown.group(1):
            msg = (
                "PICO OS names no display panel: refusing to install "
                "(docs/internals/device-preparation.md#verified-hardware)"
            )
            raise ValueError(msg)
        short = {panel.replace("_", " ")[:13]: panel for panel in VERIFIED_PANELS}
        name = short.get(shown.group(1), shown.group(1).replace(" ", "_"))
    if name not in VERIFIED_PANELS:
        msg = (
            f"Panel {name} is not verified, only {', '.join(VERIFIED_PANELS)}: "
            "refusing to install (docs/internals/device-preparation.md#verified-hardware)"
        )
        raise ValueError(msg)
    return name


#: PICO OS's init service (PxrInitService in libpxrinit.so) checks the lens and fan MCU on every start and updates
#: it when its version differs from the file PICO OS carries (/system/etc/mcubin/); once that is over, whether an
#: update ran, finished or failed, it sets this property to 1 (docs/internals/cooling.md#an-mcu-that-answers-f1).
MCU_DONE = "sys.pxr.init.status"
#: The service's log lines for an update that failed in this start.
MCU_FAILED = "FW/OTA FAILED|FW_OTA_FAILED"
#: One look: the property, then the first failure line the log still holds (the shell's status stays 0).
MCU_PROBE = f"getprop {MCU_DONE}; logcat -d -s PxrInitService 2>&1 | grep -m1 -E '{MCU_FAILED}'; true"
MCU_SECONDS = 900
MCU_WAITING = (
    "PICO OS is checking the headset's lens and fan controller (its MCU) and may update it. Keep the headset on "
    "your head with the cable in until this step goes on: an update that the headset's sleep interrupts leaves "
    "the controller without its program, and the headset without its fan and lens adjustment."
)
MCU_UPDATE_FAILED = (
    "PICO OS's update of the headset's lens and fan controller (its MCU) failed in this start; leaving PICO OS "
    "now would leave the headset without its fan. Restart the headset (hold the power button, then Restart), keep "
    "it on your head with the cable in until PICO OS's home appears, then start again: PICO OS checks the "
    "controller on every start and updates it again."
)


#: adb's own answer for a headset it does not reach, on the probe's first line: gone from USB, offline, or not
#: allowed to use (USB debugging's prompt not answered) ("adb.exe: device 'SERIAL' not found", "error: device
#: offline"). It is no answer of PICO OS, so it says nothing of the MCU.
ADB_ERROR = re.compile(
    r"^(?:adb(?:\.exe)?|error): device (?:'[^']*' )?(not found|offline|unauthorized)", re.MULTILINE | re.IGNORECASE
)
#: Seconds adb may not reach the headset before the wait for the MCU stops: a moment of USB's own is waited out.
ADB_SECONDS = 30.0
#: What the owner does when adb does not reach the headset, by adb's answer.
ADB_FIX = {
    "not found": "check that the cable is in and PICO OS runs (its home on the panels), then start again",
    "offline": "unplug the headset, plug it in again, wait for PICO OS's home, then start again",
    "unauthorized": (
        "put the headset on, allow USB debugging for this computer (tick Always allow from this computer), then "
        "start again"
    ),
}


class McuUpdateFailedError(process.Final, RuntimeError):
    """PICO OS's update of the MCU failed in this start: waiting does not cure it, a restart of PICO OS does."""


class AdbUnreachedError(process.Final, RuntimeError):
    """adb does not reach the headset: no MCU check is waited for, the owner reconnects it."""


def wait_mcu(  # noqa: PLR0913  # adb and the serial, the runner and the clock; the note and the bound
    adb: str,
    serial: str,
    runner: Callable[..., str],
    clock: process.Timing,
    *,
    note: Callable[[str], None] = print,
    seconds: float = MCU_SECONDS,
) -> None:
    """Wait until PICO OS is through with the lens and fan MCU; refuse to go on after a failed update.

    Every way out of PICO OS (into EDL or the bootloader) waits here first: PICO OS's first start
    after a restore or a reset may update the MCU, and an update cut short leaves it answering
    only F1 (docs/internals/cooling.md#an-mcu-that-answers-f1). The log may no longer hold the lines of a
    long setup; the acceptance check on the installed system names such an MCU too. adb's own answer for a
    headset it does not reach (ADB_ERROR) is no check in progress: it stops the wait once it stayed so for
    ADB_SECONDS, saying what to do.
    """
    told = False
    unreached: float | None = None

    def probe() -> str:
        try:
            return runner([adb, "-s", serial, "shell", MCU_PROBE], 30)
        except (RuntimeError, ValueError) as exc:  # a runner that checks the exit status: adb's error is its output
            output = getattr(exc, "output", None)
            text = output if isinstance(output, str) else str(exc)
            if ADB_ERROR.search(text) is None:
                raise
            return text

    def over() -> None:
        nonlocal told, unreached
        output = probe()
        gone = ADB_ERROR.search(output)
        if gone is not None:
            kind = gone.group(1).lower()
            now = clock.monotonic()
            unreached = now if unreached is None else unreached
            if now - unreached >= ADB_SECONDS:
                msg = f"The headset does not answer over adb (adb: device {kind}): {ADB_FIX[kind]}."
                raise AdbUnreachedError(msg)
            msg = f"adb does not reach the headset (device {kind})"
            raise RuntimeError(msg)
        unreached = None
        lines = output.splitlines()
        failed = next((line.strip() for line in lines[1:] if re.search(MCU_FAILED, line)), "")
        if failed:
            msg = f"{MCU_UPDATE_FAILED} (PICO OS's log: {failed})"
            raise McuUpdateFailedError(msg)
        if not lines or lines[0].strip() != "1":
            if not told:
                note(MCU_WAITING)
                told = True
            msg = "PICO OS has not finished its check of the MCU"
            raise RuntimeError(msg)

    process.until("PICO OS's check of the lens and fan MCU", seconds, over, clock, interval=5)


def read_identity(path: Path, *, backup: bool = False) -> dict:
    """Read the saved identity; refuse another headset or an unverified firmware (@p backup: check_model)."""
    identity = json.loads(path.read_text(encoding="utf-8"))
    if identity.get("schema") != 1 or not identity.get("serial"):
        msg = "Invalid device identity"
        raise ValueError(msg)
    fp = identity.get("fingerprint", "")
    if not re.fullmatch(r"Pico/[Pp]hoenix(?:_ovs)?/PICOA8110:10/[^/]+/[^\s]+", fp):
        msg = "This workflow supports original PICO 4 A8110/phoenix only"
        raise ValueError(msg)
    firmware_support(identity)
    check_model(identity, backup=backup)
    chip_id(str(identity["chip_id"]))
    return identity


class Commands(devicecli.DeviceCommands):
    """The PICO 4's device commands: overpressure's, its identity's checks, and its unlock with its token."""

    MODEL_PROPERTIES = MODEL_PROPERTIES
    IDENTITY = Path("backup/phoenix/device.json")
    WITH_IDENTITY = (*devicecli.DeviceCommands.WITH_IDENTITY, "unlock")
    #: restore-abl writes boot back too: the restore's debug start had its own (tooling/stock/debugstart.py).
    RESTORE_PARTITIONS = r"(?:abl|boot)(?:_[ab])?"
    #: Whether the command being run is the backup, the one EDL command that writes nothing.
    backing_up = False

    def settings(self) -> localconfig.Settings:
        """Return the PICO 4's settings (.env)."""
        return localconfig.load()

    def read_identity(self, path: Path) -> dict:
        """Read the saved identity: the original PICO 4 on a verified firmware, for the backup BACKUP_MODELS too."""
        return read_identity(path, backup=self.backing_up)

    def dispatch(self, args: argparse.Namespace) -> None:
        """Run one device command, its identity checked for what the command does."""
        self.backing_up = args.command == "backup"
        super().dispatch(args)

    def add_own(self, sub: argparse._SubParsersAction) -> None:
        """Add the token, the unlock files and the unlock."""
        token = sub.add_parser("token", help="derive an OEM command offline; execute nothing")
        token.add_argument("chip_id")
        sub.add_parser(
            "fetch-unlock-files", help="the engineering ABL and Firehose loader from PICO's public downloads"
        ).add_argument(
            "--memory",
            choices=unlockfiles.MEMORIES,
            default="DDR4",
            help="the headset's memory as PICO OS reports it (ro.vendor.ddr_type); it picks the loader",
        )
        p = sub.add_parser("unlock", help="preview by default; --execute operates on the headset")
        self.add_identity(p)
        p.add_argument("--fastboot", help="fastboot to run (default: the settings' tool)")
        p.add_argument("--serial", help="fastboot serial, if different from ADB")
        p.add_argument("--accept-data-loss", action="store_true")

    def run_own(self, args: argparse.Namespace, identity: dict | None) -> bool:
        """Run the token, the unlock files, or (with the identity and its backup checked) the unlock."""
        if args.command == "token":
            print("fastboot oem " + unlock_token(chip_id(args.chip_id)) + " unlock")
            return True
        if args.command == "fetch-unlock-files":
            unlockfiles.fetch(localconfig.load(), memory=args.memory)
            return True
        if args.command != "unlock" or identity is None:
            return False
        # A fresh bootloader session first: on a locked headset the engineering ABL lands in fastboot
        # after refusing to boot PICO OS, and in that session the unlock flags cannot be saved (00000050).
        # Engineering ABL needs permissive mode before writing the unlock flags.
        # Otherwise 00000050 can leave apparently unlocked, nonpersistent state.
        commands = [
            ["reboot", "bootloader"],
            ["oem", unlock_token(identity["chip_id"]), "unlock"],
            ["oem", "setenforce", "0"],
            ["flashing", "unlock"],
            ["flashing", "unlock_critical"],
            ["reboot", "bootloader"],
        ]
        if not args.execute:
            for command in commands:
                print(subprocess.list2cmdline([args.fastboot, "-s", args.serial or identity["serial"], *command]))
            return True
        if not args.accept_data_loss:
            msg = "Unlock wipes user data; execution requires --accept-data-loss"
            raise ValueError(msg)
        serial = android.select_device(args.fastboot, args.serial or identity["serial"], devicecli.run)
        for command in commands:
            if command == ["reboot", "bootloader"]:
                devicecli.restart_bootloader(args.fastboot, serial)
            else:
                devicecli.unlock_step(args.fastboot, serial, command)
        android.check_unlock(args.fastboot, serial, critical=True, runner=devicecli.run)
        print(
            "Normal and critical unlock confirmed after bootloader reboot. "
            "See docs/internals/device-preparation.md for reset, RAM testing and stock ABL restoration."
        )
        return True


COMMANDS = Commands()
#: The command line (the registry runs a command's main).
main = COMMANDS.main
