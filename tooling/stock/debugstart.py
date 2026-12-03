# SPDX-License-Identifier: Unlicense
"""PICO OS's debug start: its first start after a restore with USB debugging on, so the restore goes on unattended.

The restore's last step leaves PICO OS through EDL mode, which it enters by adb, and a fresh data partition starts
with USB debugging off. PICO OS 5.13.7's init carries Android 10's debug ramdisk (boot-debug.img): on an unlocked
headset, a boot ramdisk holding force_debuggable makes the first-stage init take adb_debug.prop, loaded above every
other property file, and userdebug_plat_sepolicy.cil, which replaces the platform's SELinux policy, for that start.
The image here is the backup's own boot image with those three files added: the properties turn adb on without an
authorization (the USB functions mtp,adb, which the vendor's init also copies to the framework's setting, and
ro.adb.secure 0); the policy is PICO OS's own platform policy, unchanged, so the start keeps the stock rules. The
engineering bootloader, under which the restore starts PICO OS first (also over EDL: cycle.restore_all), starts it
unlocked and with SELinux permissive, which lets adb's shell set the vendor's USB property (SWITCH_ON); under the
stock bootloader SELinux enforces and refuses it. The restore's bootloader step writes the backup's boot image and
stock bootloader back (cycle --restore-only).

Nothing of it is kept: the properties are read at start-up only, and the framework stores no setting it did not
change. Setting the vendor's USB property again once PICO OS has started is what keeps USB debugging on
(SWITCH_ON).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from overpressure.api.v2 import bootimg
from overpressure.api.v2.assets import BackupFolder

if TYPE_CHECKING:
    from pathlib import Path

#: The properties of the debug start, loaded above every other property file (Android 10's adb_debug.prop).
#: persist.vendor.usb.config too: the vendor's init copies it to persist.sys.usb.config when it is set.
PROPERTIES = b"""# overpressure: PICO OS's debug start after a restore (tooling/stock/debugstart.py)
ro.adb.secure=0
persist.sys.usb.config=mtp,adb
persist.vendor.usb.config=mtp,adb
ro.force.debuggable=1
"""
#: The ramdisk's files that make the start a debug start (Android 10's first-stage init).
MARK, PROPS, POLICY = "force_debuggable", "adb_debug.prop", "userdebug_plat_sepolicy.cil"
#: PICO OS's platform SELinux policy, in its system partition.
PLATFORM_POLICY = "/system/etc/selinux/plat_sepolicy.cil"
#: The image's name in the dev loop's work folder.
IMAGE = "first-start-boot.img"


def supported(stock: bytes) -> bool:
    """Tell whether the stock boot image @p stock can start PICO OS as a debug start: its ramdisk has debug_ramdisk.

    Android 10's first-stage init needs that folder; a PICO OS build without it starts the stock way, and the
    restore waits for the owner's USB debugging instead.
    """
    return "debug_ramdisk" in bootimg.ramdisk_tree(bootimg.parse(stock)).nodes


def image(stock: bytes, policy: bytes) -> bytes:
    """Return the stock boot image @p stock with the debug start's files added; @p policy: the platform's policy."""
    boot = bootimg.parse(stock)
    tree = bootimg.ramdisk_tree(boot)
    if "debug_ramdisk" not in tree.nodes:
        msg = "the stock boot image's ramdisk has no debug_ramdisk: its init has no debug start"
        raise ValueError(msg)
    if not policy.strip():
        msg = "the platform's SELinux policy is empty"
        raise ValueError(msg)
    tree.add_file(MARK, b"")
    tree.add_file(PROPS, PROPERTIES)
    tree.add_file(POLICY, policy)
    return bootimg.with_ramdisk(boot, tree, failed="the debug start's boot image failed validation")


def platform_policy(backup: Path) -> bytes:
    """Return PICO OS's platform SELinux policy from the system partition in super of the headset's @p backup."""
    with BackupFolder(backup, {"system.img": ("super", "system")}) as folder:
        return folder.ext4("system.img").read(PLATFORM_POLICY)


def build(backup: Path, stock: Path, out: Path) -> Path:
    """Write the debug start's boot image to @p out from the backup's boot image @p stock and its system; return it."""
    data = image(stock.read_bytes(), platform_policy(backup))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return out


#: Developer mode on, then USB debugging stored for PICO OS's later starts, with no restart of adb; it prints STORED.
#: The vendor's init copies persist.vendor.usb.config to persist.sys.usb.config, the USB functions the framework
#: starts with, whenever it is set, and init stores what it sets in persist.* once the stored properties are loaded
#: (the debug start's own values are not: they are loaded before). PICO OS's switch in Developer settings cannot do
#: it over adb: its off stops adbd with every process adb started, before its on comes.
STORED = "stored"
SWITCH_ON = (
    "settings put global development_settings_enabled 1 && setprop persist.vendor.usb.config mtp,adb && sync && "
    f"echo {STORED}"
)
#: USB debugging off, as its switch in Developer settings turns it off.
SWITCH_OFF = "settings put global adb_enabled 0"
