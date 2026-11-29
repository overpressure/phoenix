# SPDX-License-Identifier: Unlicense
"""The PICO 4 on USB, looked at without changing it (Headset.assess, headset interface 1.11).

The quickest first, each bounded by seconds: the USB bus for EDL mode (enumeration only: an EDL loader's session
would have to be ended by hand; without pyusb this system's own device listing, read once), fastboot when the bus
holds the headset in fastboot mode (which bootloader, locked or not), PICO OS over adb (its build, the model, the
bootloader's lock, the battery), the headset's own system on its USB network (SSH's port, then its first process,
over this computer's key), and PICO OS with USB debugging off (its setup, after a restore or a rescue). Where
neither the bus nor a listing can be read, fastboot is asked last. Nothing is written, restarted or started on the
headset; on this computer adb's server may start, and on Linux it is stopped again before fastboot looks
(cycle.Headset.release_adb). What fits each state is a workflow of the installer.
"""

from __future__ import annotations

import contextlib
import subprocess
from typing import TYPE_CHECKING, cast

from overpressure.api.v1 import headset as headsets
from overpressure.api.v1 import look as base
from overpressure.api.v1.headset import Found
from overpressure.api.v1.usbaccess import UsbMode

from . import device
from .cycle import Headset as CycleHeadset

if TYPE_CHECKING:
    from .localconfig import Settings

HOST = "172.16.42.1"
PORT_SECONDS = base.PORT_SECONDS
#: What PICO OS is asked over adb, one line each, in this order.
PROPERTIES = (
    "ro.build.fingerprint",
    "ro.oem.state",
    "ro.boot.flash.locked",
    *device.MODEL_PROPERTIES.values(),
)
#: Its battery, after the properties: dumpsys's level line.
BATTERY = "dumpsys battery | grep -m1 'level:'"
ANSWERED, OWN_SYSTEM = base.ANSWERED, base.OWN_SYSTEM
#: What to do in each state that offers nothing, in the owner's words.
ALLOW_DEBUGGING = "Put the headset on and allow USB debugging for this computer, then look again."
REBOOT_FROM_RECOVERY = "The headset is in PICO OS's recovery: choose Reboot system now on the headset."
EDL_WAY_OUT = base.EDL_WAY_OUT
NOT_ANSWERING = base.NOT_ANSWERING
NO_KEY = base.NO_KEY
#: PICO OS with USB debugging off (its first-time setup, after a restore or a rescue): no adb, its own functions.
NO_DEBUGGING = UsbMode("PICO OS without USB debugging", "2d40", "00b6")
TURN_ON_DEBUGGING = (
    "PICO OS runs with USB debugging off. Finish its setup on the headset, then turn on developer mode (Settings, "
    "General, About: tap the software version seven times) and USB debugging (Developer), and look again."
)


class Look(base.Look):
    """One look at the PICO 4 on overpressure's look: PICO OS over adb, its bootloader, and the rescue in EDL mode."""

    STOCK_WITHOUT_DEBUGGING = NO_DEBUGGING
    TURN_ON_DEBUGGING = TURN_ON_DEBUGGING
    STOCK = "PICO OS"

    def edl_workflows(self) -> tuple[str, ...]:
        """Return what fits the headset in EDL mode: the restore, or without this computer's backup the rescue."""
        return ("restore",) if self.backup_there() else ("rescue",)

    def maker_system(self) -> Found | None:
        """Return PICO OS over adb (pico_os)."""
        return self.pico_os()

    def pico_os(self) -> Found | None:
        """Return PICO OS when adb lists the headset: its build, whether it is supported, and what fits."""
        adb = self.settings.tool("adb")
        try:
            rows = self.adb_rows(adb)
        except (OSError, subprocess.SubprocessError):
            return None
        states = set(rows.values())
        if "recovery" in states or "sideload" in states:
            return Found(headsets.RECOVERY, "PICO OS recovery", note=REBOOT_FROM_RECOVERY)
        ready = [serial for serial, state in rows.items() if state == "device"]
        if not ready:
            if "unauthorized" in states:
                return Found(headsets.MAKER, "PICO OS", note=ALLOW_DEBUGGING)
            return None
        serial = self.settings.adb_serial if self.settings.adb_serial in ready else ready[0]
        command = "; ".join([*(f"getprop {p}" for p in PROPERTIES), BATTERY])
        try:
            lines = self.runner([adb, "-s", serial, "shell", command], 15, check=False).splitlines()
        except (OSError, subprocess.SubprocessError):
            return Found(headsets.MAKER, "PICO OS", note=NOT_ANSWERING)
        return maker_found(lines)

    def bootloader(self) -> Found | None:
        """Return the headset in fastboot: the engineering bootloader (and its lock) or PICO's stock one."""
        headset = CycleHeadset(cast("Settings", self.settings), self.work, self.runner, self.clock)
        with contextlib.suppress(OSError, subprocess.SubprocessError, RuntimeError):
            abl = headset.fastboot_abl()
            if abl is not None:
                engineering, unlocked = abl
                which = ("Engineering, unlocked" if unlocked else "Engineering, locked") if engineering else "Stock"
                return Found(headsets.BOOTLOADER, "Bootloader", "", (("Bootloader", which),), ("install", "restore"))
        return None


def maker_found(lines: list[str]) -> Found:
    """Return the look at PICO OS from its answers (PROPERTIES, then the battery's line)."""
    values = [line.strip() for line in lines]
    values += [""] * (len(PROPERTIES) + 1 - len(values))
    fingerprint, oem_state, locked, model, memory, battery = values[: len(PROPERTIES) + 1]
    parts = fingerprint.split("/")
    version = parts[3] if len(parts) > 3 else ""  # noqa: PLR2004  # Pico/<product>/<device>:<sdk>/<version>/...
    facts = [("Model", model or "Unknown"), ("Bootloader", "Locked" if locked == "1" else "Unlocked")]
    level = battery.rpartition(":")[2].strip()
    if level.isdigit():
        facts.append(("Battery", f"{level} %"))
    if (model, memory) != (device.VERIFIED_MODEL["model"], device.VERIFIED_MODEL["ddr_type"]):
        note = f"This is a {model or 'headset PICO OS does not name'}: only the original PICO 4 is supported."
        return Found(headsets.MAKER, "PICO OS", version, tuple(facts), note=note)
    region = device.firmware_region(fingerprint)
    try:
        device.check_firmware(version, oem_state, region)
    except ValueError:
        note = f"PICO OS {version} ({region}) is not supported yet: nothing can be installed on it."
        return Found(headsets.MAKER, "PICO OS", version, tuple(facts), note=note)
    return Found(headsets.MAKER, "PICO OS", version, tuple(facts), ("install",))


_port_open = base.port_open
