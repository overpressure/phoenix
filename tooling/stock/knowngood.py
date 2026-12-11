# SPDX-License-Identifier: Unlicense
"""The known-good images of a PICO OS build's partitions: firmware.json's pins, by partition (overpressure#38).

A build in firmware.json is found by its whole fingerprint (each PICO 4 build has its own). Its rescue pins the
size and SHA-256 of each member of PICO's full package the rescue reads; PARTITIONS are the ones that are the
image of a partition the backup holds. Its check pins every other partition PICO's package writes and the
installed system keeps or reads: the rest of the boot chain, the modem, dsp and bluetooth partitions, and the
logical partitions in super, each as the package's block list rebuilds it (within: "super"). The DDR5 images are
the PICO 4 Pro's. overpressure.stockcheck compares each with the backup's first bytes of that partition.
"""

from __future__ import annotations

from devices.phoenix.tooling.stock.image import CATALOG
from overpressure.api.v2 import ota, stockcheck

#: firmware.json's members that are the image of a partition, and the partition.
PARTITIONS = {
    "firmware-update/xbl.elf": "xbl",
    "firmware-update/xbl_config.elf": "xbl_config",
    "firmware-update/aop.mbn": "aop",
    "firmware-update/tz.mbn": "tz",
    "firmware-update/hyp.mbn": "hyp",
    "firmware-update/abl.elf": "abl",
    "firmware-update/dtbo.img": "dtbo",
    "firmware-update/vbmeta.img": "vbmeta",
    "firmware-update/vbmeta_system.img": "vbmeta_system",
    "boot.img": "boot",
    "recovery.img": "recovery",
}


def pins(fingerprint: str, catalog: dict | None = None) -> tuple[str, tuple[stockcheck.Pin, ...]] | None:
    """Return the firmware.json build with @p fingerprint and its partitions' pins; None for a build it lacks."""
    builds = ota.load_catalog(CATALOG) if catalog is None else catalog
    for key, build in builds.items():
        if fingerprint and build.get("fingerprint") == fingerprint:
            rescue = build.get("rescue", {})
            pins = [
                stockcheck.Pin(partition, rescue[member]["size"], rescue[member]["sha256"])
                for member, partition in PARTITIONS.items()
                if member in rescue
            ]
            pins += [
                stockcheck.Pin(partition, pin["size"], pin["sha256"], within=pin.get("within", ""))
                for partition, pin in build.get("check", {}).items()
            ]
            return key, tuple(pins)
    return None
