# SPDX-License-Identifier: Unlicense
"""The PICO 4's checks for overpressure doctor.

They cover its settings and private files, the tools that talk to it and, on Windows, the NCM
initialization that only a recovery on the stock kernel needs (the acceptance runner's): Valve's kernel
takes Windows' NCM driver as it is, so the installer leaves that check out, and it is optional here.
Its builds' Linux side (the userspace, the system image and the kernel) runs in the build
container, which overpressure.doctor checks for every headset. PICO OS's files come from the
headset's own backup at the install (tooling/stock/stockfiles.py): no extracted assets are needed. What
every Qualcomm Android headset checks is overpressure.doctor's; the identity and the engineering
ABL are the PICO 4's.

Like every doctor check they only look: version queries, file sizes and the small files' hashes.
The EDL backup's images are not hashed here (gigabytes); every write checks them against the
manifest anyway.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from overpressure.api.v2 import REPO, backup, doctor
from overpressure.api.v2.doctor import HEADSET, MISSING, OK, OPTIONAL, WARNING, Check, Host

from . import FIRMWARE, GADGET, USB_MODES, localconfig
from .development import device

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .localconfig import Settings

EDL = "EDL (development mode, way back)"
FIRMWARE_VERSION = FIRMWARE.split("-")[0]
BACKUP_FIX = "overpressure device backup (docs/internals/device-preparation.md)"
#: What the Windows NCM initialization is needed for: the acceptance runner's the recovery on the stock kernel alone.
STOCK_KERNEL_LINK = "the USB link of a recovery on the stock kernel on Windows (acceptance runner)"


def settings_checks(host: Host, settings: Settings | None = None, root: Path = REPO) -> list[Check]:
    """Check .env, the serials, the identity, the EDL backup and the private files EDL needs."""
    s = settings or localconfig.load()
    checks = [doctor.env_check(root, HEADSET), *doctor.serial_checks(s, HEADSET, EDL)]
    identity = s.path("identity")
    try:
        record = device.read_identity(identity)
        version = record["fingerprint"].split("/")[3]
        checks.append(Check("identity", HEADSET, OK, f"{identity.name}: {version}", role=doctor.INSTALLER))
    except (OSError, ValueError, KeyError, IndexError) as exc:
        checks.append(
            Check(
                "identity",
                HEADSET,
                MISSING,
                str(exc)[:120],
                "overpressure device probe (docs/internals/device-preparation.md)",
                doctor.INSTALLER,
            )
        )
    checks.append(backup_check(s.path("backup")))
    loader = "the headset's signed Firehose loader (docs/internals/device-preparation.md)"
    checks.append(doctor.loader_check(s, EDL, loader))
    checks.append(engineering_abl_check(s))
    checks.append(doctor.edl_tool_check(host, s, EDL))
    return checks


def engineering_abl_check(s: Settings) -> Check:
    """Check the engineering ABL, which the installer downloads with the unlock files, against its pinned hash."""
    abl = s.path("engineering_abl")
    if not abl.is_file():
        fix = "docs/internals/device-preparation.md"
        return Check("engineering ABL", EDL, MISSING, f"no {abl}", fix, doctor.INSTALLER)
    if s.engineering_abl_sha256 and backup.digest(abl)["sha256"] != s.engineering_abl_sha256.lower():
        return Check(
            "engineering ABL",
            EDL,
            MISSING,
            f"{abl.name}: sha256 differs from PICO4_ENGINEERING_ABL_SHA256",
            "the exact engineering ABL the hash names",
            doctor.INSTALLER,
        )
    return Check(
        "engineering ABL",
        EDL,
        OK if s.engineering_abl_sha256 else WARNING,
        abl.name + ("" if s.engineering_abl_sha256 else ": no PICO4_ENGINEERING_ABL_SHA256 to check it against"),
        "" if s.engineering_abl_sha256 else "set PICO4_ENGINEERING_ABL_SHA256 in .env",
        doctor.INSTALLER,
    )


def backup_check(folder: Path) -> Check:
    """Check the EDL backup: its manifest, and every file in it present at its recorded size."""
    return doctor.backup_check(folder, HEADSET, BACKUP_FIX)


def tool_checks(host: Host, settings: Settings | None = None) -> list[Check]:
    """Check adb and fastboot by their version queries."""
    return doctor.tool_checks(host, settings or localconfig.load(), HEADSET)


def ncm_checks(host: Host, settings: Settings | None = None) -> list[Check]:
    """Windows only: the Python with pyusb and libusb-package, and UsbDk behind it.

    Only the acceptance runner's the recovery on the stock kernel needs them, so what is missing is optional.
    """
    if host.platform != "win32":
        return []
    return [
        dataclasses.replace(
            check, needed_for=STOCK_KERNEL_LINK, status=OPTIONAL if check.status == MISSING else check.status
        )
        for check in doctor.ncm_checks(host, settings or localconfig.load())
    ]


def usb_checks(host: Host) -> list[Check]:
    """Check the USB access: udev rules for PICO OS, fastboot and EDL mode on Linux, their drivers on Windows."""
    return [*doctor.usb_check(host, USB_MODES), *doctor.driver_check(host, USB_MODES)]


def link_checks(host: Host) -> list[Check]:
    """Linux only, while the headset's own system is plugged in: its USB link has the headset's address."""
    return doctor.link_check(host, GADGET)


def probes() -> tuple[Callable[[Host], list[Check]], ...]:
    """Return the PICO 4's checks, each called with the host."""
    return (settings_checks, tool_checks, ncm_checks, usb_checks, link_checks)
