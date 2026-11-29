# SPDX-License-Identifier: Unlicense
"""Development loop on a headset in development mode.

The headset stays in development mode between tasks: the engineering ABL, the dev image as the
maintenance stage 1 in recovery, and the installed system on Valve's kernel in boot, super and
userdata. Each attempt goes into the maintenance stage 1, installs and runs the acceptance
runner's stage-2 checks on the installed system; nothing is restored when a task ends. The
device-side deadlines return the maintenance stage 1 to fastboot, where "dev reboot" picks it
up. "dev restore", then "overpressure cycle --restore-only", return it to stock.
Settings come from .env (devices/phoenix/tooling/localconfig.py); the SSH key, images and check
results live in out/dev/.

  overpressure dev stage-abl         engineering ABL through EDL, then PICO OS
  overpressure dev image             in out/dev/: the dev image for recovery (stage 1 on Valve's
                                               kernel) and the runner's boot image (stage 1 on the stock kernel)
  overpressure dev boot-image        the installed system's boot image, out/kernel/valve-boot.img
  overpressure dev flash             write the dev image to recovery (fastboot) and start it
  overpressure dev connect           stage-1 login (the Windows NCM initialization only for a stage 1
                                               on the stock kernel)
  overpressure dev recovery          into the maintenance stage 1, until dev normal
  overpressure dev install [SYSTEM]  boot, super and data from it; starts the installed system
                                               (--on-headset: the headset builds the system image itself;
                                               --packages DIR: with its changed recipes from that checkout)
  overpressure dev normal            from the maintenance stage 1 into the installed system
  overpressure dev installed         connect to the running installed system
  overpressure dev check             the acceptance checks on the installed system
  overpressure dev release-check     the automated part of docs/release-checklist.md
  overpressure dev support-bundle    logs for a bug report, identifiers masked
  overpressure dev ssh COMMAND...    run a command on the headset
  overpressure dev reboot            what misc and boot select, also from fastboot
  overpressure dev edl               into EDL mode from PICO OS, stage 1 or the installed system
  overpressure dev restore           leave development mode: PICO OS from the backup
  overpressure dev restore-partition PARTITION   one partition from the backup
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from devices.phoenix.kernel import recovery_image
from overpressure.api.v1 import (
    REPO,
    android,
    avb,
    bootimg,
    contract,
    maintenance,
    process,
    qualcomm,
    usbaccess,
    usblink,
    windows_ncm,
)
from overpressure.api.v1 import (
    backup as backups,
)
from overpressure.api.v1.fastboot import flash as flash_image
from overpressure.api.v1.headset import manifest
from overpressure.api.v1.process import run

from . import FASTBOOT_MODE, GADGET, USB_MODES, device, localconfig, prefetch, stockfiles
from . import hardware_test as hw
from .cycle import Headset

if TYPE_CHECKING:
    from collections.abc import Callable

    from overpressure.api.v1.process import Timing

T = TypeVar("T")
ROOT = REPO
WORK = ROOT / "out" / "dev"
HOST = "172.16.42.1"
RUN_ID = "dev-loop"
CONTACT = contract.CONTACT  # uptime of the last command (recovery-watch)
REACHED, REACH_SECONDS = maintenance.REACHED, maintenance.REACH_SECONDS
#: How long the headset has to show up in EDL mode after its system's restart into it (about 17 s), and why not.
EDL_SECONDS = 90.0
EDL_NOT_REACHED = (
    "the headset is not the one device in EDL mode: its kernel may not restart into it (phoenix/7.2-10 or newer "
    "does), or another EDL device is connected"
)
ARCHIVE = ROOT / "out" / "userspace" / "pico4-userspace.tar.zst"
#: Boot images the dev loop writes through fastboot: the dev image to recovery, stock boot back.
BOOT_PARTITIONS = ("boot", "recovery")
SYSTEM = ROOT / "out" / "userspace" / "pico4-system.img"
#: Written by "dev install": PICO OS's system and data are gone, "dev restore" brings them back.
INSTALLED = maintenance.INSTALLED
#: The installed system's identity file (on the data partition, pico4-install keys), as test-run is
#: the dev image's.
INSTALL_ID = maintenance.INSTALL_ID
#: Partitions "dev restore-partition" writes back from the backup through fastboot.
RESTORABLE = ("boot", "recovery", "misc")
#: The parts of an installed system's restore, in order ("dev restore --only"), and the backup's images each writes.
RESTORE_PARTS = ("system", "data", "recovery")
RESTORE_IMAGES = {"system": ("super", "boot"), "data": (), "recovery": ("recovery",)}
#: Command-line word naming the partition a dev image was written for (overpressure.part=recovery).
PART_MARK = maintenance.PART_MARK
#: This boot's random ID: a reboot is over once another one answers.
BOOT_ID = maintenance.BOOT_ID
#: What the installed system shows: PID 1's name, its install ID and the SoC serial.
INSTALLED_PROOF = maintenance.INSTALLED_PROOF
#: The start of an image that tells whether a partition may hold it (write_partition).
PREFIX_BYTES = maintenance.PREFIX_BYTES
#: Where the headset builds its own system: its data partition's /var/tmp (build_on_headset).
HEADSET_BUILD = "var/tmp/pico4-build"
HEADSET_BUILD_SECONDS = maintenance.BUILD_SECONDS
#: The headset's loopback port where this PC's connection is during its build: a SOCKS proxy (ssh -R).
HEADSET_PROXY_PORT = maintenance.PROXY_PORT
#: What the headset's build reads, by its path there: overpressure's package (elfdeps) and pyproject.toml, then this
#: headset's scripts, userspace definition, the stage-1 values it shares, prebuilt helpers and version.
BUILD_TREE = (
    "pyproject.toml",
    "overpressure",
    "devices/phoenix/scripts",
    "devices/phoenix/src",
    "devices/phoenix/userspace",
    "devices/phoenix/initramfs/etc/overpressure",  # the values the runtime sources, also in the image
    "devices/phoenix/prebuilt",
    "devices/phoenix/headset.json",
    "devices/phoenix/kernel/release.json",  # the kernel's tag, which the image's version file names
)


#: This headset's folder: a development checkout (its own Git) or a downloaded release (headset.json).
HERE = Path(__file__).resolve().parents[1]


def _git(*words: str) -> str:
    """Return git's answer about this headset's checkout, "" for a release (no Git of its own) or a failure."""
    if not (HERE / ".git").exists():
        return ""  # a release: git -C would answer for the overpressure checkout around it
    try:
        return subprocess.run(  # noqa: S603  # git on this headset's checkout, fixed words
            ["git", "-C", str(HERE), *words],  # noqa: S607  # git from PATH, where the owner has one
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _released(name: str) -> str:
    """Return a field git archive filled into a release's headset.json (commit, date), "" in a checkout."""
    value = str(manifest(HERE).get(name, ""))
    return "" if value.startswith("$Format") else value


def source_commit() -> str:
    """Return this headset's commit as the build records it (git describe, a release's), "unknown" without."""
    return _git("describe", "--always", "--dirty", "--abbrev=12") or _released("commit")[:12] or "unknown"


def source_date_epoch() -> int:
    """Return the build's time: this commit's (as the container build takes it), else headset.json's."""
    found = _git("log", "-1", "--format=%ct") or _released("date")
    return int(found) if found.isdigit() else int((HERE / "headset.json").stat().st_mtime)


#: The install's parts as its progress names them (progress.begin), in tooling/install.py's order (INSTALL_PARTS).
SEND, BUILD, WRITE, START = maintenance.SEND, maintenance.BUILD, maintenance.WRITE, maintenance.START
#: Seconds without an answer after a reboot before the Windows NCM initialization (only a stage 1 on the
#: stock kernel needs it; it disturbs a working link).
NCM_RETRY_SECONDS = maintenance.LINK_RETRY_SECONDS
BATTERY, MIN_WRITE_PERCENT = maintenance.BATTERY, maintenance.MIN_WRITE_PERCENT


#: A release boots to the graphical target within this (docs/release-checklist.md; 10 to 11 s measured).
MAX_BOOT_SECONDS = 13.0
#: pico4-suspend-check's result on the headset; SSH over USB drops at the wake, so the check runs detached.
SUSPEND_RESULT = "/run/pico4-suspend-check.json"
#: The check takes about a minute (two tones, a 20 s suspend); the link comes back within seconds.
SUSPEND_DEADLINE_SECONDS = 240
#: The still gate runs on a session that has been up this long (docs/release-checklist.md): the
#: acceptance check restarts SteamVR, and a tracker just started still settles.
SETTLED_SECONDS = 120
#: Seconds since SteamVR became active, on the headset.
SESSION_AGE = (
    "echo $(( $(cut -d. -f1 /proc/uptime) - $(systemctl --user -M steamos@.host show steamvr "
    "-p ActiveEnterTimestampMonotonic --value) / 1000000 ))"
)
_SPAN = re.compile(r"(?:(\d+)min )?(\d+(?:\.\d+)?)(ms|s)\b")


def _span_seconds(text: str) -> float:
    """Return systemd-analyze's span ("1min 2.5s", "823ms", "9.026s") in seconds."""
    match = _SPAN.fullmatch(text.strip())
    if not match:
        msg = f"not a systemd time span: {text!r}"
        raise ValueError(msg)
    minutes, value, unit = match.groups()
    return int(minutes or 0) * 60 + float(value) / (1000 if unit == "ms" else 1)


def graphical_seconds(analyze: str) -> float:
    """Return the seconds from the kernel's start to the graphical target, from systemd-analyze time."""
    kernel = re.search(r"in (.+?) \(kernel\)", analyze)
    graphical = re.search(r"graphical\.target reached after (.+?) in userspace", analyze)
    if not kernel or not graphical:
        msg = "systemd-analyze names no kernel time or no graphical target (still starting?)"
        raise RuntimeError(msg)
    return _span_seconds(kernel.group(1)) + _span_seconds(graphical.group(1))


def still_gate_lost(output: str) -> bool:
    """Tell whether pico4-still-gate's line shows a lost pose (or names no poses at all)."""
    found = re.search(r"(\d+) poses, (\d+) lost", output)
    return found is None or int(found.group(2)) > 0


#: The PICO 4's names for overpressure's maintenance client: earlier maintenance systems know pico4-install.
PROFILE = maintenance.Profile(
    stock="PICO OS",
    image_prefix="pico4",
    headset_dir="devices/phoenix",
    build_tree=BUILD_TREE,
    host=HOST,
    installer="pico4-install",
    reboot="pico4-reboot",
    session_unit="pico4-session.service",
    data_label="pico4-data",
    run_id=RUN_ID,
)


class Dev(Headset, maintenance.Maintenance[localconfig.Settings]):
    """The development loop's steps on a headset in development mode, on overpressure's maintenance client."""

    profile = PROFILE
    usb_modes = USB_MODES
    fastboot_mode = FASTBOOT_MODE

    def __init__(  # noqa: PLR0913  # the headset and its folders; tests pass the host's fakes
        self,
        settings: localconfig.Settings,
        work: Path = WORK,
        runner: Callable[..., str] = run,
        clock: Timing = time,
        edl_count: Callable[[], int] | None = None,
        *,
        out: Path = ROOT / "out",
    ) -> None:
        """Work on the headset @p settings name, with keys, images and results in @p work; tests pass fakes.

        @p out holds the local builds whose archive the installed system may come from (dev check's state).
        """
        work.mkdir(parents=True, exist_ok=True)
        super().__init__(settings, work, runner, clock, *([edl_count] if edl_count else []))
        self.work = work
        self.out = out

    #: The waits for the headset's own systems, over its USB network link.
    LINK_WAITS = frozenset({"stage-1 SSH", "installed system", "stage 1 or the installed system"})

    def until(self, name: str, seconds: float, operation: Callable[[], T]) -> T:
        """Wait as the cycle does; a wait over the USB link that runs out names a link without the headset's address.

        Linux: another NetworkManager profile can take the headset's interface (usblink); a replug would not help.
        """
        try:
            return super().until(name, seconds, operation)
        except RuntimeError as exc:
            wrong = usblink.problem(GADGET) if name in self.LINK_WAITS and not isinstance(exc, process.Final) else ""
            if not wrong:
                raise
            msg = f"{exc}\n{wrong}"
            raise RuntimeError(msg) from exc

    def identity(self) -> dict:
        """Return the headset's saved identity, checked."""
        return device.read_identity(self.s.path("identity"))

    # -- the PICO 4's answers to overpressure's maintenance client ------------------------------
    def same_headset(self, serial: str) -> bool:
        """Tell whether the SoC serial the installed system shows is this headset's (its identity's chip ID)."""
        return qualcomm.chip_id(serial) == self.identity()["chip_id"]

    def partition_size(self, name: str) -> int:
        """Return the size of partition @p name, from the backup's partition tables."""
        return qualcomm.partition_size(self.s.path("backup"), name)

    def before_leaving_stock(self) -> None:
        """Wait until PICO OS is through with the lens and fan MCU before it restarts into the bootloader."""
        device.wait_mcu(self.s.tool("adb"), self.s.adb_serial, self.run, self.clock)

    def before_login(self) -> None:
        """Initialize Windows' NCM driver for a maintenance stage 1 on the stock kernel (stage1_ncm), before a login."""
        ncm = self.stage1_ncm()
        if ncm:
            self.until("NCM gadget", 120, lambda: self.run(windows_ncm.command(ncm, self.s.fastboot_serial), 30))

    def link_retry(self) -> None:
        """Initialize Windows' NCM driver once when nothing answered after a restart (stage 1 on the stock kernel)."""
        ncm = self.stage1_ncm()
        if ncm:
            self.run(windows_ncm.command(ncm, self.s.fastboot_serial), 30)

    def check_before_install(self) -> None:
        """Refuse a display panel Valve's kernel does not drive, by the running stage 1's command line."""
        device.check_panel(self.ssh("cat /proc/cmdline", 10))

    def installed_started(self) -> None:
        """Record dev check's state: the archive the running system image was built from, if a local build made it.

        By its manifest (out/userspace, or another build's output folder): the archive itself goes once the system
        image is built.
        """
        archive = self.ssh("cat /usr/share/pico4/userspace-archive.sha256", 10).strip()
        local = [
            self.out / "userspace" / ARCHIVE.name,
            *sorted(m.with_name(ARCHIVE.name) for m in self.out.glob("*/pico4-userspace.manifest.json")),
        ]
        found = next((p for p in local if hw.manifest_archive_sha256(p) == archive), None)
        if found is not None:
            state = hw.userspace_state(found)
            state["installed"] = True
            state["booted"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
            (self.work / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(f"installed system running (from archive {archive[:12]})")

    def build_epoch(self) -> int:
        """Return this headset's commit's time (source_date_epoch)."""
        return source_date_epoch()

    def build_commit(self) -> str:
        """Return this headset's commit (source_commit)."""
        return source_commit()

    def headset_folder(self) -> Path:
        """Return this headset's folder (HERE)."""
        return HERE

    def prefetch_cache(self) -> Path:
        """Return the PICO 4's downloads on this computer (tooling/prefetch.py)."""
        return prefetch.CACHE

    def install(self, system: Path = SYSTEM, **options: object) -> None:
        """Install @p system (out/userspace's by default) as overpressure's maintenance client does."""
        super().install(system, **options)  # ty: ignore[invalid-argument-type]  # the options are install's

    def stock_recovery(self) -> tuple[Path, bytes]:
        """Return the headset's stock recovery partition image from its EDL backup, checked against the manifest."""
        folder = self.s.path("backup")
        if not (folder / "manifest.json").is_file():
            msg = backups.missing(folder, "the boot images are made from it") + " Or name it in .env (PICO4_BACKUP)."
            raise ValueError(msg)
        return backups.verified_partition(folder, "recovery")

    def image(self) -> None:
        """Build the dev image for recovery (and boot) in out/dev."""
        source = ROOT / "out" / f"pico4-stage1-{self.s.firmware}.img"
        if not source.exists():
            msg = f"missing {source}: run overpressure build --firmware {self.s.firmware}"
            raise ValueError(msg)
        key = self.work / "id_ed25519"
        if not key.exists():
            self.run([self.s.ssh_keygen, "-q", "-t", "ed25519", "-N", "", "-f", key])
        # Long deadlines: the dev image waits for the next attempt instead of rebooting.
        info = hw.prepare_image(
            source,
            self.work,
            RUN_ID,
            key.with_name("id_ed25519.pub").read_bytes(),
            connect_timeout=600,
            test_timeout=3600,
        )
        (self.work / "test-boot.img").replace(self.work / "dev-boot.img")
        # The same image for recovery, marked so stage 1 can tell which partition started it.
        # Booting recovery, the ABL loads the device-tree overlay from the image itself
        # (recovery_dtbo); without one it falls back to fastboot. It comes from the headset's own stock
        # recovery in its EDL backup (as stage 1's boot image), the whole partition with its AVB footer,
        # so it stays private like the rest of out/dev.
        stock_path, stock = self.stock_recovery()
        dtbo = bootimg.parse(stock).recovery_dtbo
        if not dtbo:
            msg = "the stock recovery image has no recovery_dtbo"
            raise RuntimeError(msg)
        boot = bootimg.parse((self.work / "dev-boot.img").read_bytes())
        recovery = boot.with_cmdline(f"{boot.full_cmdline} {PART_MARK}recovery")
        recovery.recovery_dtbo = dtbo
        recovery = recovery.pack()
        if bootimg.parse(recovery).recovery_dtbo != dtbo:
            msg = "the recovery image failed validation"
            raise RuntimeError(msg)
        # recovery is a chained AVB partition: the whole partition, with stock's vbmeta behind it.
        recovery = avb.with_stock_vbmeta(stock, recovery)
        # The maintenance stage 1 runs on Valve's kernel, as the installed system does: the same
        # kernel for the headset's build wherever it runs, the fan's MCU driver, Windows 11's own NCM
        # driver. The stock kernel stays in dev-boot.img for the acceptance runner.
        kernel = self.work.parent / "kernel"
        if not (kernel / "Image.gz").exists():
            msg = f"missing {kernel / 'Image.gz'}: run overpressure kernel fetch"
            raise ValueError(msg)
        base = self.work / "dev-recovery-stock-kernel.img"
        base.write_bytes(recovery)
        try:
            recovery = recovery_image.build(kernel, stock_path, base)
        finally:
            base.unlink()
        (self.work / "dev-recovery.img").write_bytes(recovery)
        info["recovery_sha256"] = hashlib.sha256(recovery).hexdigest()
        info["recovery_kernel"] = "valve"
        (self.work / "dev-image.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        print(f"out/dev/dev-boot.img {info['boot_sha256']}")
        print(f"out/dev/dev-recovery.img {info['recovery_sha256']}")

    def prepare_stock(self) -> str:
        """Make the archive of PICO OS's files from the headset's own backup; return its manifest's SHA-256.

        The install makes it before anything is written: a backup whose files cannot be read (a PICO OS
        build whose libraries are not known) stops the install while the headset is still as it was.
        """
        archive = self.work / "stock-files.tar.gz"
        return stockfiles.manifest_sha256(
            stockfiles.from_backup(self.s.path("backup"), archive, log=lambda _line: None)
        )

    def to_edl(self) -> None:
        """From PICO OS (ADB, as enter_edl), stage 1 or stage 2 (SSH) into EDL mode, as the one EDL device there.

        Our systems restart with the argument "edl", which Valve's kernel turns into EDL mode (qcom_scm sets the
        boot ROM's bit, the restart is a warm one); pico4-reboot -r passes it in stage 1, which has no systemd. A
        kernel without that restart starts the system again instead, and the wait runs out saying so.
        """
        if self.edl_count() == 1:
            return
        self.release_adb()
        adb_rows = android.device_rows(self.run([self.s.tool("adb"), "devices"], 30, check=False), ("device",))
        self.release_adb()  # that look started the adb server again
        if self.s.adb_serial and self.s.adb_serial in adb_rows:
            self.enter_edl()
            return
        self.reach()
        self.ssh_reboot("systemctl reboot --reboot-argument=edl 2>/dev/null || pico4-reboot -r edl")

        def one() -> None:
            if self.edl_count() != 1:
                raise RuntimeError(EDL_NOT_REACHED)

        self.until("EDL mode", EDL_SECONDS, one)
        usbaccess.require(qualcomm.EDL_MODE, USB_MODES, self.clock)

    def again_in_edl(self) -> None:
        """Enter EDL mode again after free_edl's normal restart, from PICO OS or our own systems (to_edl)."""

        def started() -> None:
            self.release_adb()
            rows = android.device_rows(self.run([self.s.tool("adb"), "devices"], 30, check=False), ("device",))
            self.release_adb()
            if not (self.s.adb_serial in rows or self.answers()):
                msg = "neither PICO OS nor the headset's own system answers yet"
                raise RuntimeError(msg)

        self.until("PICO OS or the headset's own system", 300, started)
        self.to_edl()

    def check_boot_partition(self, image: Path, name: str = "boot") -> None:
        """Run the acceptance runner's checks before it writes a boot image.

        An unlocked bootloader and exactly one non-slotted partition of that name, of the
        backed-up size.
        """
        if name not in BOOT_PARTITIONS:
            msg = f"{name} is not a boot image partition"
            raise ValueError(msg)
        try:
            state = self.fastboot("oem", "device-info")
        except RuntimeError:
            state = self.fastboot("getvar", "unlocked")
        if not android.unlocked(state):
            msg = "the bootloader is locked or its state is unknown"
            raise RuntimeError(msg)
        size = android.single_partition_size(self.fastboot("getvar", "all"), name)
        if size is None:
            msg = f"only a single, non-slotted {name} partition is supported"
            raise RuntimeError(msg)
        _, expected = self.stock_partition(name)
        if size != expected["size"] or image.stat().st_size > expected["size"]:
            msg = f"the {name} partition or the image does not fit the backup's {name} size"
            raise RuntimeError(msg)

    def flash_boot(self, image: Path, name: str = "boot") -> None:
        """Write a boot image to boot or recovery, then start that partition's image."""
        self.to_fastboot()
        self.check_boot_partition(image, name)
        # The engineering ABL's per-session authorization, as the acceptance runner sends it.
        self.fastboot("oem", device.unlock_token(self.identity()["chip_id"]), "unlock")
        # A whole-partition image (recovery's) goes sparse, as the ABL crashed on a large raw one.
        flash_image(self.fastboot, name, image)
        self.fastboot("reboot", *([] if name == "boot" else [name]))

    def restore_partition(self, name: str, *, reboot: bool = True) -> None:
        """Write a partition back from the backup through fastboot.

        The image must match the backup manifest and the partition its backed-up size.
        """
        if name not in RESTORABLE:
            msg = f"{name} is not restored through fastboot"
            raise ValueError(msg)
        stock, expected = self.stock_partition(name)
        if backups.digest(stock) != expected:
            msg = f"{stock} differs from the backup manifest"
            raise RuntimeError(msg)
        self.to_fastboot()
        size = android.single_partition_size(self.fastboot("getvar", "all"), name)
        if size is None or size != expected["size"]:
            msg = f"the {name} partition does not match the backup"
            raise RuntimeError(msg)
        self.fastboot("oem", device.unlock_token(self.identity()["chip_id"]), "unlock")
        # The ABL crashed receiving the 100 MiB recovery raw; sparse, it gets the data blocks.
        flash_image(self.fastboot, name, stock, above=0, sparse_path=self.work / f"restore-{name}.simg")
        if reboot:
            self.fastboot("reboot")
        print(f"{name} restored from the backup")

    def flash(self) -> None:
        """Write the dev image to recovery, where it starts as the maintenance stage 1."""
        image = self.work / "dev-recovery.img"
        if not image.exists():
            msg = "run overpressure dev image first"
            raise ValueError(msg)
        self.s.require("adb_serial", "fastboot_serial")
        self.flash_boot(image, "recovery")
        print("dev image flashed to recovery; the maintenance stage 1 is starting")

    def authenticate(self) -> None:
        """Refuse an SSH endpoint that is not this headset's dev image; mark the stage 1 authenticated."""
        if not hw.proven(self.ssh(hw.PROOF_COMMAND, 10), RUN_ID, self.identity()["chip_id"]):
            msg = "the SSH endpoint is not this headset's dev image"
            raise RuntimeError(msg)
        self.ssh(f"touch {contract.TEST_AUTHENTICATED}", 10)

    def stage1_ncm(self) -> Path | None:
        """Return the Windows NCM initialization's Python when the maintenance stage 1 needs it, else None.

        Only the stock kernel needs it (a dev image without recovery_kernel "valve" in its record); Valve's
        kernel takes Windows 11's NCM driver as it is, and the initialization disturbs a working link.
        """
        record = self.work / "dev-image.json"
        try:
            valve = json.loads(record.read_text(encoding="utf-8")).get("recovery_kernel") == "valve"
        except (OSError, ValueError):
            valve = False
        return None if valve else self.s.ncm()

    def boot_build_info(self) -> dict:
        """Return the build information of the running boot image: the record whose kernel runs.

        The installed system's boot image, or a one-shot test image (out/kernel/*.img.json, which
        recovery_image.py writes). Without a matching record, the running kernel's release alone.
        """
        release = self.ssh("uname -r", 10).strip()
        for record in sorted((self.work.parent / "kernel").glob("*.img.json")):
            info = json.loads(record.read_text(encoding="utf-8")).get("build_info") or {}
            if info.get("boot") == "direct" and info.get("kernel", "").startswith(f"Linux version {release} "):
                return info
        return {"kernel": f"Linux version {release} "}

    def boot_image(self) -> Path:
        """Build the installed system's boot image from what the steps before made (docs/install.md).

        Valve's kernel, its device tree and the command line that starts the system image in super:
        no stage 1, no keys and no firmware (the system image holds them).
        """
        kernel, out = self.work.parent / "kernel", self.work.parent / "kernel" / "valve-boot.img"
        needed = {
            kernel / "Image.gz": "the Valve's kernel step",
            self.work / "dev-recovery.img": "the dev image step",
        }
        for path, hint in needed.items():
            if not path.exists():
                msg = f"missing {path}: run {hint} first"
                raise ValueError(msg)
        stock, _ = self.stock_recovery()
        code = recovery_image.main(
            ["--direct", "--boot", str(kernel), str(stock), str(self.work / "dev-recovery.img"), str(out)]
        )
        if code:
            msg = "the boot image failed"
            raise RuntimeError(msg)
        return out

    def release_check(self, *, attended: bool = False) -> int:
        """Run the automated checks of docs/release-checklist.md on the installed system with a session up.

        Each runs whatever the others found, and the result file is the release's record.
        """
        folder = self.work.parent / "release" / dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        checks = {"listeners": "pico4-listeners", "still gate": "pico4-still-gate 60"}
        results: dict = {"acceptance": "passed" if self.check() == 0 else "failed"}
        # The boot this runs on: the checklist starts from a fresh one.
        try:
            seconds = graphical_seconds(self.ssh("systemd-analyze time", 30))
            results["boot time"] = {
                "status": "passed" if seconds <= MAX_BOOT_SECONDS else "failed",
                "output": f"graphical target {seconds:.1f} s after the kernel's start (at most {MAX_BOOT_SECONDS:g} s)",
            }
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            results["boot time"] = {"status": "failed", "output": str(exc)[-2000:]}
        self.wait_settled()
        for name, command in checks.items():
            try:
                results[name] = {"status": "passed", "output": self.ssh(command, 600)}
            except (RuntimeError, subprocess.TimeoutExpired) as exc:  # each check fails on its own
                results[name] = {"status": "failed", "output": str(exc)[-2000:]}
        if attended:
            try:
                results["suspend with sound"] = self.suspend_check()
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
                results["suspend with sound"] = {"status": "failed", "output": str(exc)[-2000:]}
        # pico4-still-gate only measures; the checklist wants the headset tracked throughout.
        gate = results["still gate"]
        if gate["status"] == "passed" and still_gate_lost(gate["output"]):
            gate["status"] = "failed"
            gate["output"] += "\nthe tracker lost the headset (the checklist wants it tracked throughout)"
        results["version"] = self.ssh("cat /usr/share/pico4/version", 10, check=False)
        (folder / "result.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        failed = [k for k, v in results.items() if v == "failed" or (isinstance(v, dict) and v["status"] == "failed")]
        print(f"{folder / 'result.json'}: " + (f"FAILED {', '.join(failed)}" if failed else "automated checks passed"))
        print("The worn checks stay yours: docs/release-checklist.md")
        return 1 if failed else 0

    def wait_settled(self) -> None:
        """Wait until the session has been up SETTLED_SECONDS (at once when its age can't be read)."""
        try:
            age = int(self.ssh(SESSION_AGE, 30).strip())
        except (RuntimeError, subprocess.TimeoutExpired, ValueError):
            return
        if 0 <= age < SETTLED_SECONDS:
            print(f">> the session is {age} s old: waiting {SETTLED_SECONDS - age} s for it to settle")
            self.clock.sleep(SETTLED_SECONDS - age)

    def suspend_check(self) -> dict:
        """Run pico4-suspend-check detached and wait for its result file (docs/hardware-testing.md).

        SSH over USB drops at the wake, which would end a check run in the SSH session itself.
        """
        unit = f"pico4-suspend-check-{int(self.clock.monotonic())}"
        self.ssh(f"rm -f {SUSPEND_RESULT}; systemd-run --unit={unit} --collect --no-block pico4-suspend-check", 30)
        end = self.clock.monotonic() + SUSPEND_DEADLINE_SECONDS
        while self.clock.monotonic() < end:
            self.clock.sleep(5)
            try:
                out = self.ssh(f"cat {SUSPEND_RESULT} 2>/dev/null || true", 15).strip()
            except (RuntimeError, subprocess.TimeoutExpired):
                continue  # the link is down while it sleeps
            if out:
                result = json.loads(out)
                return {"status": "passed" if result.get("status") == "passed" else "failed", "output": out}
        msg = f"no {SUSPEND_RESULT} within {SUSPEND_DEADLINE_SECONDS} s: look at the headset"
        raise RuntimeError(msg)

    def support_bundle(self, output: Path | None = None) -> Path:
        """Run pico4-support-bundle on the headset and fetch its archive.

        Its member list is printed, so the owner sees what would be sent.
        """
        lines = self.ssh("pico4-support-bundle", 300).splitlines()
        if not lines or not lines[0].startswith("/"):
            msg = "pico4-support-bundle gave no archive"
            raise RuntimeError(msg)
        remote = lines[0]
        print("\n".join(lines[1:]), flush=True)
        output = output or self.work.parent / "support" / Path(remote).name
        output.parent.mkdir(parents=True, exist_ok=True)
        # Binary: not through the text-decoding runner.
        with output.open("wb") as target:
            subprocess.run(  # noqa: S603  # ssh with the dev loop's own key and host, no shell
                [str(a) for a in self.ssh_argv(f"cat {remote}; rm -f {remote}")], stdout=target, check=True, timeout=120
            )
        return output

    def check(self, *, installer: bool = False, part: str = "") -> int:
        """Run the acceptance runner's stage-2 checks on the installed system; 0 when they pass.

        The @p installer's check records controllers SteamVR does not see, missed performance limits and a
        headset that moved during the IMU check as warnings in result.json, not failures. @p part runs one
        part only (DevChecks.PARTS), as the installer's check workflow does, one task each.
        """
        state = json.loads((self.work / "state.json").read_text(encoding="utf-8"))
        stamp = dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S")
        folder = self.work / (f"check-{stamp}" + (f"-{part}" if part else ""))
        checks = DevChecks(self, folder, self.boot_build_info(), self.identity())
        checks.installer_check = installer
        name = f"stage-2 checks: {part}" if part else "stage-2 checks"
        run = (
            (lambda: checks.part_checks(dict(state), part)) if part else (lambda: checks.userspace_checks(dict(state)))
        )
        try:
            checks.step(name, run)
            checks.result["status"] = "passed"
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001  # whatever stops the checks is their result
            checks.result.update(status="failed", error=str(exc) or "Interrupted")
        checks.save()
        print(f"{checks.result['status'].upper()}: {folder / 'result.json'}")
        return 0 if checks.result["status"] == "passed" else 1

    def reboot(self) -> None:
        """Reboot the headset, also from fastboot, where a device deadline leaves it; no flash needed.

        It starts the maintenance stage 1 while misc holds its request (dev recovery), else what
        boot holds, the installed system.
        """
        (self.work / "state.json").unlink(missing_ok=True)
        fastboot = self.s.tool("fastboot")
        previous = ""
        self.release_adb()
        if self.s.fastboot_serial and self.s.fastboot_serial in self.run([fastboot, "devices"], 30, check=False):
            self.fastboot("reboot")
        else:
            try:
                previous = self.boot_id()
            except RuntimeError:
                previous = ""
            self.ssh_reboot("systemctl reboot 2>/dev/null || pico4-reboot")
        # The boot that answers next must be another one; no fixed wait for the reboot.
        self.clock.sleep(3)
        if (self.work / INSTALLED).exists() and self.started(previous) == "installed":
            self.wait_installed(previous)
            return
        self.connect()

    def restore(self, *, installed: bool = False, only: str | None = None) -> None:
        """Leave the loop: the backup's stock boot image, then PICO OS. ABL stays engineering.

        With the system installed (dev install, as this computer's record says or @p installed tells
        for a headset another computer installed), PICO OS's system, recovery and data come back too;
        @p only: one part of that (restore_installed).
        """
        self.s.require("adb_serial", "fastboot_serial")
        if installed or only or (self.work / INSTALLED).exists():
            self.restore_installed(only)
            return
        stock, expected = self.stock_boot()
        if backups.digest(stock) != expected:
            msg = f"{stock} differs from the backup manifest"
            raise RuntimeError(msg)
        self.flash_boot(stock)
        (self.work / "state.json").unlink(missing_ok=True)
        print(f"PICO OS: {self.wait_pico_os()}")

    def restore_installed(self, only: str | None = None) -> None:
        """Bring back PICO OS as the backup has it, from the maintenance stage 1.

        Super and boot are written back (checked against the manifest, read back), userdata and
        metadata wiped (PICO OS's own data was not in the backup; it formats both and starts its
        first-time setup), misc cleared; then stock recovery goes back through fastboot, and PICO
        OS starts. @p only: one of those parts (RESTORE_PARTS), from where the installer's earlier
        tasks left the headset: system and data in a running maintenance stage 1, recovery from it
        or from fastboot.
        """
        parts = RESTORE_PARTS if only is None else (only,)
        images = {}
        for name in (name for part in parts for name in RESTORE_IMAGES[part]):
            path, expected = self.stock_partition(name)
            if backups.digest(path) != expected:
                msg = f"{path} differs from the backup manifest"
                raise RuntimeError(msg)
            images[name] = path
        if only is None:
            # A fresh maintenance boot from wherever the headset is: the installed system, the
            # maintenance stage 1 or fastboot (connect alone waits for a stage 1 that may not run).
            self.recovery()
        if "system" in parts:
            self.check_battery()
            self.write_partition("super", images["super"], 3600)
            self.write_partition("boot", images["boot"], 300)
        if "data" in parts:
            self.wipe_data()
        if "recovery" not in parts:
            return
        self.restore_partition("recovery")
        (self.work / INSTALLED).unlink(missing_ok=True)
        (self.work / "state.json").unlink(missing_ok=True)
        print(
            "PICO OS is starting with fresh data: its first-time setup follows on the headset "
            "(ADB stays off until developer mode is enabled again)"
        )


class DevChecks(hw.Runner):
    """The acceptance runner's stage-2 checks, through the dev loop's SSH key."""

    def __init__(self, dev: Dev, folder: Path, build_info: dict, identity: dict) -> None:
        """Check the installed system of @p dev, with evidence in @p folder."""
        super().__init__(argparse.Namespace(command="dev-check", out=folder, serial=dev.s.adb_serial, host=HOST))
        self.dev = dev
        self.run_id = RUN_ID
        self.baseline = {"chip_id": identity["chip_id"]}
        self.result["build_info"] = build_info

    def ssh(self, command: str, timeout: float = 30) -> str:
        """Run @p command on the headset through the dev loop's key; return its output."""
        return self.command(self.dev.ssh_argv(command), timeout)


UnreachableError = maintenance.UnreachableError
unreachable = maintenance.unreachable
DOWNLOAD_HOSTS = maintenance.DOWNLOAD_HOSTS


def unanswered(*, linux: bool | None = None) -> str:
    """Return why the headset cannot be restarted into fastboot, and what to check, in the owner's words."""
    return maintenance.unanswered(PROFILE.stock, HOST, linux=linux)


def main(argv: list[str] | None = None) -> int:  # noqa: C901, PLR0912, PLR0915  # one branch per command word
    """Run the development loop's command line."""
    ap = argparse.ArgumentParser(
        prog="overpressure dev", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    for name in (
        "stage-abl",
        "image",
        "flash",
        "connect",
        "check",
        "reboot",
        "normal",
        "recovery",
        "installed",
        "edl",
    ):
        sub.add_parser(name)
    sub.choices["check"].add_argument(
        "--installer",
        action="store_true",
        help="the installer's check: controllers SteamVR does not see, missed performance limits and a headset "
        "that moved during the IMU check only warn",
    )
    sub.choices["check"].add_argument(
        "--part", choices=DevChecks.PARTS, default="", help="one part only: the system, the head IMU or Valve's session"
    )
    sub.add_parser("boot-image", help="out/kernel/valve-boot.img from out/kernel, out/dev and the backup's recovery")
    release = sub.add_parser("release-check", help="the automated part of docs/release-checklist.md")
    release.add_argument("--attended", action="store_true", help="also what needs someone near: tones, a suspend")
    bundle = sub.add_parser("support-bundle", help="logs for a bug report, identifiers masked, into out/support")
    bundle.add_argument("--output", type=Path)
    inst = sub.add_parser("install")
    inst.add_argument("system", nargs="?", type=Path, default=SYSTEM)
    inst.add_argument("--format-data", action="store_true", help="format userdata even if it holds data")
    inst.add_argument("--boot", type=Path, help="the boot image to install instead of out/kernel/valve-boot.img")
    inst.add_argument(
        "--on-headset", action="store_true", help="the headset builds the system image itself, no build here"
    )
    inst.add_argument(
        "--packages",
        type=Path,
        metavar="DIR",
        help="with --on-headset: a checkout of overpressure/packages, whose changed recipes the headset builds",
    )
    restore = sub.add_parser("restore", help="back to PICO OS from the backup: system, boot, recovery, fresh data")
    restore.add_argument(
        "--installed", action="store_true", help="the system is installed, also where this computer did not record it"
    )
    restore.add_argument(
        "--only",
        choices=RESTORE_PARTS,
        help="one part of an installed system's restore, the headset in stage 1 (recovery: or in fastboot)",
    )
    restore_part = sub.add_parser("restore-partition")
    restore_part.add_argument("partition", choices=RESTORABLE)
    restore_part.add_argument("--no-reboot", action="store_true")
    shell = sub.add_parser("ssh")
    shell.add_argument("words", nargs="+")
    sub.add_parser("prefetch", help="what the headset's build downloads, into cache/headset/phoenix first")
    args = ap.parse_args(argv)
    if args.command == "prefetch":  # before the install touches the headset: no headset needed
        try:
            prefetch.prefetcher().run()
        except (ValueError, OSError) as exc:
            print(f"error: {exc}; nothing on the headset changed", file=sys.stderr)
            return 1
        return 0
    dev = Dev(localconfig.load())
    try:
        if args.command == "stage-abl":
            folder = WORK / ("stage-abl-" + dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S"))
            folder.mkdir(parents=True)
            Headset(dev.s, folder).stage_abl()
        elif args.command == "check":
            return dev.check(installer=args.installer, part=args.part)
        elif args.command == "install":
            dev.install(
                args.system,
                format_data=args.format_data,
                boot=args.boot,
                on_headset=args.on_headset,
                packages=args.packages,
            )
        elif args.command == "boot-image":
            print(dev.boot_image())
        elif args.command == "release-check":
            return dev.release_check(attended=args.attended)
        elif args.command == "support-bundle":
            print(dev.support_bundle(args.output))
        elif args.command == "restore":
            dev.restore(installed=args.installed, only=args.only)
        elif args.command == "restore-partition":
            dev.restore_partition(args.partition, reboot=not args.no_reboot)
        elif args.command == "ssh":
            print(dev.ssh(" ".join(args.words), 600, check=False))
        elif args.command == "edl":  # Headset.edl runs edl-ng
            dev.to_edl()
            print("the headset is in EDL mode; edl-ng's reset or a long press of the power key starts it again")
        else:
            getattr(dev, args.command)()
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
