# SPDX-License-Identifier: Unlicense
"""The PICO 4's settings in .env (PICO4_ keys; env.example lists them).

They describe one particular headset: its serials, its EDL backup and the private files its
workflow uses (the Firehose loader, the engineering ABL, edl-ng). What every Qualcomm Android
headset names is overpressure's DeviceSettings; the engineering ABL and the firmware are the
PICO 4's own. Its private files are in its own folders, backup/phoenix/ and assets/phoenix/ (CODENAME), so
that another headset shares the computer; take_over moves them there from the shared backup/ and assets/ an
earlier release used.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from overpressure.api.v2 import localconfig as _base

from . import FIRMWARE
from .development.unlockfiles import ENGINEERING_ABL_SHA256

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@dataclass
class Settings(_base.DeviceSettings):
    """One PICO 4's settings: its serials, its backup and the private files its workflow uses."""

    PREFIX = "PICO4_"
    CODENAME = "phoenix"

    loader_ddr5: str = "assets/firehose-ddr5.elf"  #: the loader of a headset with LPDDR5
    engineering_abl: str = "assets/engineering-abl.elf"
    engineering_abl_sha256: str = ENGINEERING_ABL_SHA256
    firmware: str = FIRMWARE


def load(path: Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
    """Read the PICO 4's settings from @p path (.env by default) and @p environ (the process's)."""
    return _base.load(Settings, path, environ)


def take_over() -> list[str]:
    """Move the backups, identity records and private files an earlier release kept in backup/ and assets/ here.

    Each is a rename on the same disk (overpressure's localconfig.take_over); return what moved.
    """
    return _base.take_over(Settings)
