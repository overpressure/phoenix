# SPDX-License-Identifier: Unlicense
"""The files the unlock and EDL need, from PICO's own public downloads for the PICO Neo 3.

They stay out of the repository (docs/internals/distribution.md): each owner fetches them. Only these members
are read from the archives over HTTP ranges, a few MB out of about 5 GB, and checked by hash. Each has several
sources: PICO's archive on its hosts, copies of the archive elsewhere and the file itself, read fastest first, each
one that fails left out for the run (overpressure's ota.read_pinned). PICO's certificate for static.us-pui expired
on 2026-12-07: that host serves the same archive over plain HTTP, and the hash decides.

The same package holds two Firehose loaders: the PICO 4 (LPDDR4X) runs prog_firehose_ddr.elf, and a PICO 4
Enterprise (LPDDR5) has run prog_firehose_lite.elf. Which one a headset takes follows from the memory PICO OS
reports (files_for).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from overpressure.api.v2 import ota

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

#: The hashes these downloads were verified with; PICO4_ENGINEERING_ABL_SHA256 defaults to this one.
ENGINEERING_ABL_SHA256 = "446eb09a169eb8e8a25f3ecb9865c08b7ac8cd7636d366a8c450d59dfdbe118a"


class Locations(Protocol):
    """Where the settings put each file: localconfig.Settings, or a test's fake."""

    def path(self, name: str) -> Path:
        """Return the path the setting @p name names."""


@dataclass(frozen=True)
class UnlockFile(ota.PinnedMember):
    """One file the unlock needs: the archive member it comes from, and where it lives."""

    setting: str  #: the setting naming where it lives (assets/ by default)


#: The PICO Neo 3 OTA that holds the engineering ABL.
ABL_ZIP = "update_PicoNeo3_4.6.3-202203312043-RELEASE-user-neo3-b678-55ecdee5d1_SEKSA-B678.zip"
#: A public PICO tools repository with the engineering ABL, at the commit that added it.
TOOLS_REPOSITORY = (
    "https://raw.githubusercontent.com/chaixshot/more-picohaxx-tool/623d5a444e7182da07067dbdb75113b4fb8b3bad"
)
#: The PICO Neo 3 package that holds the Firehose loader.
LOADER_ZIP = "SEKSA-pico_rls_neo3-mol-tob-pui-4.8.0-20220622-falconcv3-user-20221017-225305-32g-b1981.zip"

#: The unlock files of the original PICO 4 (LPDDR4X), the ones the installer downloads.
FILES = (
    UnlockFile(
        setting="engineering_abl",
        url=f"https://zstatic.us-pui.picovr.com/syspackage_web/{ABL_ZIP}",
        member="firmware-update/abl.elf",
        size=151552,
        sha256=ENGINEERING_ABL_SHA256,
        mirrors=(f"https://alistatic.pui.picovr.com/syspackage_web/{ABL_ZIP}",),
        copies=(f"{TOOLS_REPOSITORY}/tools/engineering/abl.elf",),
    ),
    UnlockFile(
        setting="loader",
        url=f"https://static.us-pui.picovr.com/{LOADER_ZIP}",
        member=f"{LOADER_ZIP.removesuffix('.zip')}/prog_firehose_ddr.elf",
        size=675320,
        sha256="d05711c81d07e426ab44a25dd9f4a391c0ddcbe251a935babb2532ca84ebdce1",
        mirrors=(
            f"http://static.us-pui.picovr.com/{LOADER_ZIP}",
            # A driver site's copy of the same package.
            f"https://fichiers.touslesdrivers.com/73482/{LOADER_ZIP}",
        ),
    ),
)
#: The Firehose loader for the headsets with LPDDR5, from the same package.
DDR5_LOADER = UnlockFile(
    setting="loader_ddr5",
    url=f"https://static.us-pui.picovr.com/{LOADER_ZIP}",
    member=f"{LOADER_ZIP.removesuffix('.zip')}/prog_firehose_lite.elf",
    size=675208,
    sha256="a033cab1d10a584a11643207d5ed9a6ad25932e8b4eb9738362ce0d4f84617a3",
    mirrors=(
        f"http://static.us-pui.picovr.com/{LOADER_ZIP}",
        f"https://fichiers.touslesdrivers.com/73482/{LOADER_ZIP}",
    ),
    copies=(f"{TOOLS_REPOSITORY}/tools/firehoses/prog_firehose_lite.elf",),
)
#: The memories PICO OS reports (ro.vendor.ddr_type).
MEMORIES = ("DDR4", "DDR5")


def files_for(memory: str = "DDR4") -> tuple[UnlockFile, ...]:
    """Return the files a headset with @p memory (PICO OS's ro.vendor.ddr_type) needs."""
    if memory not in MEMORIES:
        msg = f"no Firehose loader is known for the memory {memory or 'PICO OS does not name'}"
        raise ValueError(msg)
    if memory == "DDR5":
        return (*(item for item in FILES if item.setting != "loader"), DDR5_LOADER)
    return FILES


def fetch(
    settings: Locations,
    log: Callable[[str], None] = print,
    read: Callable[[UnlockFile], bytes] | None = None,
    *,
    memory: str = "DDR4",
) -> list[Path]:
    """Each file not yet there, into the place its setting names; a hash mismatch writes nothing."""
    return [ota.fetch_pinned(item, settings.path(item.setting), log, read) for item in files_for(memory)]
