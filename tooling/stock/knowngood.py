# SPDX-License-Identifier: Unlicense
"""The known-good images of a PICO OS build's partitions: firmware.json's pins, by partition (overpressure#38).

A build in firmware.json is found by its whole fingerprint (each PICO 4 build has its own). Its rescue pins the
size and SHA-256 of each member of PICO's full package the rescue reads; PARTITIONS are the ones that are the
image of a partition the backup holds. Its check pins every other partition PICO's package writes and the
installed system keeps or reads: the rest of the boot chain, the modem, dsp and bluetooth partitions, and the
logical partitions in super, each as the package's block list rebuilds it (within: "super"). The DDR5 images are
the PICO 4 Pro's. overpressure.stockcheck compares each with the backup's first bytes of that partition.

    overpressure known-good [BUILD...] [--work DIR]   # firmware.json's check and fingerprint from PICO's packages

The command reads each build's package from the fastest of PICO's hosts: its fingerprint from the metadata (an entry
that names another one is refused before the download), the raw images, and each logical partition's block list,
downloaded into DIR/BUILD and rebuilt there, one at a time, then removed. About 3.6 GB per build; a download that
breaks resumes on the next run. The rescue's pins come from `overpressure rescue pin`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from devices.phoenix.tooling.stock.image import CATALOG
from overpressure.api.v2 import REPO, ota, payload, stockcheck

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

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
#: The check's raw images: each partition and its member of PICO's package (the rescue pins none of them).
RAW = {
    "devcfg": "firmware-update/devcfg.mbn",
    "cmnlib": "firmware-update/cmnlib.mbn",
    "cmnlib64": "firmware-update/cmnlib64.mbn",
    "imagefv": "firmware-update/imagefv.elf",
    "qupfw": "firmware-update/qupv3fw.elf",
    "dsp": "firmware-update/dspso.bin",
    "modem": "firmware-update/NON-HLOS.bin",
    "bluetooth": "firmware-update/BTFM.bin",
}
#: The check's logical partitions in super, each as the package's block list rebuilds it.
LOGICAL = ("system", "vendor", "product", "odm")
#: The package's metadata: its post-build line is the build's fingerprint.
METADATA = "META-INF/com/android/metadata"
#: Where the command downloads and rebuilds the block images, a folder per build.
WORK = REPO / "cache" / "known-good"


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


def fingerprint(metadata: str) -> str:
    """Return the build fingerprint a package's @p metadata names (its post-build line); "" without one."""
    for line in metadata.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "post-build":
            return value.strip()
    return ""


def _digest(path: Path) -> dict:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return {"size": path.stat().st_size, "sha256": h.hexdigest()}


def pin(
    src: payload.Source, work: Path, *, expect: str = "", log: Callable[[str], None] = print
) -> tuple[str, dict[str, dict]]:
    """Return the fingerprint of the package @p src reads and its check: each partition's size and SHA-256.

    The raw images are read whole (CRC-32 checked); each logical partition's block list is downloaded into @p work,
    rebuilt there and removed once hashed. A package whose fingerprint is not @p expect (when given) is refused
    with ValueError before anything is downloaded.
    """
    infos = ota.zip_infos(src)
    found = fingerprint(ota.read_member(src, METADATA, log).decode("utf-8", "replace"))
    if not found or (expect and found != expect):
        msg = f"the package names the fingerprint {found or '(none)'}, not {expect}"
        raise ValueError(msg)
    check: dict[str, dict] = {}
    for partition, member in RAW.items():
        data = ota.read_member(src, member, log)
        check[partition] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    work.mkdir(parents=True, exist_ok=True)
    for name in LOGICAL:
        members = [work / f"{name}.transfer.list", work / f"{name}.new.dat.br"]
        for path in members:
            ota.download_member(src, infos[path.name], path, log)
        image = work / f"{name}.img"
        ota.rebuild_image(work, name, image, log)
        check[name] = {**_digest(image), "within": "super"}
        for path in (*members, image):
            path.unlink()
    work.rmdir()
    return found, check


def write(path: Path, build: str, found: str, check: Mapping[str, Mapping]) -> None:
    """Write @p found and @p check into firmware.json's @p build, keeping its other fields and the file's layout."""
    catalog = json.loads(path.read_text(encoding="utf-8"))
    entry = catalog["builds"][build]
    entry["fingerprint"] = found
    entry["check"] = dict(check)
    with path.open("w", encoding="utf-8", newline="\n") as stream:  # 3.9: no write_text(newline=)
        stream.write(json.dumps(catalog, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    """Pin the stock check of firmware.json's builds from PICO's packages."""
    ap = argparse.ArgumentParser(prog="overpressure known-good", description=main.__doc__)
    ap.add_argument("builds", nargs="*", metavar="BUILD", help="firmware.json's builds (default: all)")
    ap.add_argument("--work", type=Path, default=WORK, help="where the block images are rebuilt (default: %(default)s)")
    args = ap.parse_args(argv)
    catalog = ota.load_catalog(CATALOG)
    unknown = [build for build in args.builds if build not in catalog]
    if unknown:
        print(f"error: not in firmware.json: {', '.join(unknown)}", file=sys.stderr)
        return 2
    for build in args.builds or list(catalog):
        entry = catalog[build]
        try:
            src = payload.open_source(ota.fastest(ota.sources(entry), entry["zip_size"]))
            found, check = pin(src, args.work / build, expect=entry.get("fingerprint", ""))
        except (OSError, ValueError) as exc:
            print(f"error: {build}: {exc}", file=sys.stderr)
            return 1
        write(CATALOG, build, found, check)
        print(f"{build}: {len(check)} partitions pinned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
