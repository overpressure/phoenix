# SPDX-License-Identifier: Unlicense
"""The PICO 4 (2022, codename phoenix, Snapdragon XR2) in overpressure.

Its host tooling: the recovery boot image (from the headset's own boot partition in its backup; the
overpressure's recovery in recovery runs it on Valve's kernel), PICO OS's files from that backup, EDL,
fastboot and ADB, the acceptance runner, the development loop and the acceptance cycle; the system
runs on Valve's kernel, overpressure/linux's release that kernel.json pins, and the headset
builds it itself. Python 3.12+ (the app's)
with the standard library and overpressure's pinned packages (pyproject.toml); the formats it
shares with other headsets come from the overpressure package.
"""

from __future__ import annotations

import ipaddress
import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from overpressure.api.v2 import backup, look, qualcomm, recovery, roles, ssh, update, usblink, wifi
from overpressure.api.v2 import headset as headsets
from overpressure.api.v2 import install as engine
from overpressure.api.v2.headset import (
    INSTALL,
    Action,
    AfterInstall,
    BackupSet,
    Command,
    Headset,
    Info,
    Param,
    Step,
    Workflow,
    tools_step,
)
from overpressure.api.v2.localconfig import parse
from overpressure.api.v2.usbaccess import UsbMode

from .installer import texts  # the owner's words alone: it imports nothing of this package

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overpressure.api.v2.doctor import Check, Host
    from overpressure.api.v2.headset import Found
    from overpressure.api.v2.install import Ask, Stage

#: The PICO 4 on USB, as the host's tools open it (checked on this unit): PICO OS with USB debugging,
#: the bootloader's fastboot and EDL. overpressure's recovery and the installed system are a USB network.
ADB_MODE = UsbMode("PICO OS with USB debugging", "2d40", "00b7")
FASTBOOT_MODE = UsbMode(
    "fastboot mode",
    "18d1",
    "d00d",
    driver="Google's USB driver (android_winusb.inf), from developer.android.com/studio/run/win-usb",
)
#: PICO OS with USB debugging off (its first-time setup after a restore or a rescue): no adb, its own functions.
NO_DEBUGGING = UsbMode("PICO OS without USB debugging", "2d40", "00b6")
USB_MODES = (ADB_MODE, FASTBOOT_MODE, qualcomm.EDL_MODE)
#: Its values for overpressure's runtime, written once in initramfs/etc/overpressure/headset (overpressure's
#: recovery and the installed system source them): its names, its USB link, its programs, its data partition.
VALUES = parse((Path(__file__).resolve().parents[1] / "initramfs/etc/overpressure/headset").read_text(encoding="utf-8"))
#: The headset's address on its USB link, and the PC's.
HOST, HOST_IP = VALUES["OP_IP"], VALUES["OP_HOST_IP"]
#: overpressure's recovery's and installed system's USB network gadget (usb-gadget): the runtime's generic IDs, its
#: product string, the network and the one lease it hands the PC, and the NetworkManager profile a fix adds.
GADGET = usblink.Gadget(
    "1d6b",
    "0104",
    VALUES["OP_USB_PRODUCT"],
    str(ipaddress.ip_interface(f"{HOST}/{VALUES['OP_PREFIX']}").network),
    HOST_IP,
    "overpressure-phoenix",
)
#: The way out of a stale EDL session: the power button ends EDL mode, and the next attempt enters it afresh.
EDL_RESTART = (
    "Hold the power button for about 10 s until the headset restarts, keep the cable in, then run the step "
    "again: the headset enters EDL mode afresh."
)
#: The installer's other workflows (overpressure/headset.py, Workflow).
UPGRADE, RESTORE, CHECK, RESCUE = "upgrade", "restore", "check", "rescue"
#: The dev loop's subcommands that touch the headset: all but its two builds (image, boot-image).
DEV_ON_HEADSET = (
    "stage-abl",
    "flash",
    "connect",
    "check",
    "reboot",
    "restore",
    "normal",
    "recovery",
    "installed",
    "release-check",
    "support-bundle",
    "install",
    "restore-partition",
    "ssh",
    "edl",
)


def _relative(path: Path, root: Path) -> str:
    """Return PATH relative to ROOT in .env's spelling when it is under ROOT, else absolute."""
    for inside, base in ((path, root), (path.resolve(), root.resolve())):
        if inside == base or base in inside.parents:
            return inside.relative_to(base).as_posix()
    return str(path)


#: The firmware every default names; device.mk repeats it.
FIRMWARE = "5.13.7-global-seko"
FIRMWARES = (FIRMWARE,)
_firmware = Param(
    "firmware",
    "Firmware",
    FIRMWARE,
    "choice",
    FIRMWARES,
    "the PICO OS build in firmware.json whose stock kernel the image takes",
)
# The kernel's build folder lives in /var/tmp on purpose: the build container's volume, on a Linux file system and kept.
#: The kernel build's folder (kernel-build), on the Linux side.
KERNEL_BUILD = "/var/tmp/pico4-kernel-build"  # noqa: S108  # a root-owned build folder, not a temporary file


class Phoenix(Headset):
    """The PICO 4: its commands, the window's steps and its doctor checks."""

    info = Info(
        "phoenix",
        "PICO 4",
        "Qualcomm Snapdragon XR2 (SM8250)",
        "Valve's kernel 7.2 in boot, and under overpressure's recovery in recovery",
    )

    def commands(self) -> dict[str, Command]:
        """Return the command words of overpressure and their modules."""
        return {
            "build": Command(
                "stock.image",
                "build the recovery boot image from the headset's backup (or another boot.img)",
                keep=True,
            ),
            "inspect": Command("stock.image", "analyse a stock boot image and its kernel configuration", keep=True),
            "match": Command("stock.image", "find the firmware.json entry for a headset's fingerprint", keep=True),
            "assets": Command("stock.assets", "every file the system takes from PICO OS, from the headset's backup"),
            "stock-files": Command(
                "stock.stockfiles", "PICO OS's files for the data partition, from the headset's backup"
            ),
            "bootchain": Command(
                "stock.bootchain", "each PICO OS build's boot chain against the verified one, from PICO's OTAs"
            ),
            "known-good": Command(
                "stock.knowngood", "firmware.json's stock check (check, fingerprint) from PICO's packages"
            ),
            "device": Command(
                "development.device",
                "identity, EDL backups, engineering ABL, unlock and restore",
                headset=("probe", "check-unlocked", "backup", "stage", "unlock", "restore-abl", "restore-all"),
            ),
            "hwtest": Command("development.hardware_test", "preflight and the bounded acceptance runner", headset=True),
            "dev": Command(
                "development.devloop",
                "the development loop: overpressure's recovery, install, checks",
                headset=DEV_ON_HEADSET,
            ),
            "cycle": Command(
                "development.cycle", "unattended acceptance cycle that ends on stock boot and ABL", headset=True
            ),
            "kernel": Command("kernel", "the pinned release of overpressure/linux: download, check, contracts"),
            "rescue": Command(
                "installer.rescue",
                "PICO OS back without a backup, from PICO's own downloads over EDL",
                headset=("look", "write"),
            ),
        }

    def steps(self) -> Sequence[Step]:
        """Return the window's steps, in the order a new headset goes through them."""
        return (
            tools_step(),
            Step(
                "recovery-ramdisk",
                "Recovery ramdisk image",
                "Image",
                ("build", "--firmware", "{firmware}"),
                "The Alpine initramfs with the stock kernel: out/pico4-recovery-FIRMWARE.img.",
                (_firmware,),
            ),
            Step(
                "recovery-image",
                "Dev image (overpressure's recovery)",
                "Image",
                ("dev", "image"),
                "out/dev/dev-boot.img and the whole-partition recovery image from the recovery ramdisk image.",
            ),
            Step(
                "kernel",
                "Valve's kernel",
                "Image",
                ("kernel", "fetch"),
                "The release of overpressure/linux that kernel.json pins (about 30 MB), checked by "
                "hash, into out/kernel.",
            ),
            Step(
                "kernel-build",
                "Valve's kernel, built here",
                "Image",
                ("kernel", "build", "{work}"),
                "Instead of the download: the pinned commit of overpressure/linux (280 MB) built in the build "
                "image the release was built with and checked against the release's hashes, into out/kernel.",
                (Param("work", "Build folder (container volume)", KERNEL_BUILD, "path"),),
            ),
            Step(
                "boot-image",
                "Boot image",
                "Image",
                ("dev", "boot-image"),
                "out/kernel/valve-boot.img: Valve's kernel, its device tree and the command line that starts "
                "the system.",
            ),
            Step(
                "unlock-files",
                "Unlock files",
                "Headset",
                ("device", "fetch-unlock-files"),
                "The engineering ABL and Firehose loader from PICO's public downloads, checked by hash.",
            ),
            Step(
                "prefetch",
                "Downloads for the headset",
                "Headset",
                ("dev", "prefetch", "{flavour}"),
                "Everything the headset's build downloads (Valve's packages, Holo's rootfs, the project's packages), "
                "into cache/headset/phoenix before the install writes the headset, each file checked; the install "
                "sends them along.",
                (
                    Param(
                        "flavour",
                        "System",
                        "",
                        help="the system to build (steamos); empty: the one this computer installed last, else steamos",
                        option="--flavour",
                    ),
                ),
            ),
            Step(
                "preflight",
                "Preflight on PICO OS",
                "Headset",
                ("hwtest", "preflight", "{serial}"),
                "Runs the recovery ramdisk's programs on the real kernel from adb shell, without root, before any "
                "bootloader work; PICO OS keeps running. Takes the newest rootfs tar in out/.",
                (Param("serial", "ADB serial", "", help="empty: the only authorized device"),),
            ),
            Step(
                "stage-abl",
                "Enter development mode: engineering ABL",
                "Headset",
                ("dev", "stage-abl"),
                "From PICO OS: the engineering ABL through EDL, checked against the backup.",
                writes=True,
            ),
            Step(
                "flash",
                "Flash the dev image",
                "Headset",
                ("dev", "flash"),
                "Writes the dev image to recovery (fastboot, verified by readback) and starts it.",
                writes=True,
            ),
            Step(
                "connect",
                "Connect to the recovery",
                "Headset",
                ("dev", "connect"),
                "The recovery login over the USB network link (on Windows the NCM initialization, for a recovery on "
                "the stock kernel only).",
            ),
            Step(
                "recovery",
                "overpressure's recovery",
                "Headset",
                ("dev", "recovery"),
                'Every boot stays in overpressure\'s recovery (recovery) until "Normal boot".',
            ),
            Step(
                "install",
                "Install the system",
                "Headset",
                ("dev", "install", "{format_data}", "{download_on_headset}", "{flavour}"),
                "From overpressure's recovery: the headset builds its system on the data partition and puts it in "
                "super; then boot, the keys and PICO OS's files, and it starts.",
                (
                    Param("format_data", "Format the data partition", "0", "flag", option="--format-data"),
                    Param(
                        "download_on_headset",
                        "The headset downloads everything itself",
                        "0",
                        "flag",
                        option="--download-on-headset",
                    ),
                    Param(
                        "flavour",
                        "System",
                        "",
                        help="the system to build (steamos); empty: the one this computer installed last, else steamos",
                        option="--flavour",
                    ),
                ),
                writes=True,
            ),
            Step(
                "installed",
                "Connect to the installed system",
                "Headset",
                ("dev", "installed"),
                "Reconnects to the installed system after a reboot.",
            ),
            Step(
                "check",
                "Acceptance checks",
                "Headset",
                ("dev", "check"),
                "The acceptance runner's stage-2 checks on the installed system.",
            ),
            Step(
                "release-check",
                "Release checks",
                "Headset",
                ("dev", "release-check"),
                "The release checklist's automated part (docs/develop/releasing.md), a result file in out/release.",
            ),
            Step(
                "support-bundle",
                "Support bundle",
                "Headset",
                ("dev", "support-bundle"),
                "The logs a bug report needs, identifiers masked, into out/support.",
            ),
            Step("reboot", "Reboot", "Headset", ("dev", "reboot"), "What misc and boot select, also from fastboot."),
            Step(
                "edl",
                "EDL mode",
                "Headset",
                ("dev", "edl"),
                "Into EDL mode from PICO OS, overpressure's recovery or the installed system, without the buttons.",
            ),
            Step(
                "normal",
                "Normal boot",
                "Headset",
                ("dev", "normal"),
                "Clears the recovery request in misc: the installed system starts again.",
                writes=True,
            ),
            Step(
                "restore",
                "Back to stock: boot",
                "Headset",
                ("dev", "restore"),
                "Leaves development mode: the backup's system, boot and recovery, fresh data, then PICO OS.",
                writes=True,
            ),
            Step(
                "restore-abl",
                "Back to stock: verify and restore the ABL",
                "Headset",
                ("cycle", "--restore-only"),
                'After "Back to stock: boot": verified stock boot and ABL, PICO OS.',
                writes=True,
            ),
            Step(
                "restore-all",
                "Back to stock: the whole backup over EDL",
                "Headset",
                ("cycle", "--restore-all", "{debug_start}"),
                "For a headset in EDL mode that no bootloader starts: every partition of its backup written back and "
                "read back, then PICO OS's first setup.",
                (
                    Param(
                        "debug_start",
                        "PICO OS's first start with USB debugging on",
                        "0",
                        "flag",
                        option="--debug-start",
                    ),
                ),
                writes=True,
            ),
            Step(
                "rescue-look",
                "Rescue: look at the headset in EDL mode",
                "Headset",
                ("rescue", "look"),
                "Read-only: the serial, the partition table and the boot chain, which names the PICO OS build.",
            ),
            Step(
                "rescue-prepare",
                "Rescue: that build's package",
                "Headset",
                ("rescue", "prepare"),
                "PICO's full package of the build (about 3.7 GB), its images rebuilt and super laid out anew; the "
                "headset is not needed.",
            ),
            Step(
                "rescue-write",
                "Rescue: PICO OS over EDL",
                "Headset",
                ("rescue", "write", "--execute"),
                "The ABL, boot, recovery, dtbo, both vbmeta and super written and read back; data and misc cleared.",
                writes=True,
            ),
        )

    def dependencies(self) -> Sequence[Callable[[Host], list[Check]]]:
        """Return the PICO 4's doctor checks."""
        from .doctor import probes  # noqa: PLC0415  # doctor imports this package: a top-level import is circular

        return probes()

    def usb_modes(self) -> Sequence[UsbMode]:
        """Return the PICO 4's USB modes: adb in PICO OS, fastboot, EDL."""
        return USB_MODES

    def install_plan(self) -> Sequence[Stage]:
        """Return the installer's stages (tooling/installer/install.py)."""
        from .installer.install import Plan  # noqa: PLC0415  # install imports this package's modules: a top-level import is circular

        return Plan(self).stages()

    def questions(self, workflow: str, found: Found | None = None) -> Sequence[Ask]:
        """Return what WORKFLOW asks before it starts: the connection, the system, the consent, Wi-Fi, the SSH key.

        The latest look (@p found) leaves out the connection it shows already: for the install PICO OS answering
        adb (USB debugging on and allowed) or this computer's recovery answering (an install that goes on),
        for the upgrade and the restore the headset there in any state the look can read. A consent and the forms are
        always asked. A restore of our system that takes no key of this computer's (another computer installed it)
        asks first how it reaches the headset: with the owner's own private key, or in EDL mode by hand.
        """
        state = found.state if found is not None else ""
        answering = state == headsets.MAKER and bool(found and found.facts)  # adb lists it, its properties read
        # This computer's system or overpressure's recovery answers with its key (facts read): plugged in, past PICO OS.
        ours = state == headsets.OVERPRESSURE and bool(found and found.facts)
        there = state not in ("", headsets.ABSENT, headsets.UNKNOWN)
        flavour = engine.flavour_ask(self.flavours())  # SteamOS, or another system (headset.json)
        # Our system that takes no key of this computer's: the restore asks how it reaches it (a key, or by hand).
        keyless = state == headsets.OVERPRESSURE and bool(found and found.note == look.NO_KEY)
        asked = {
            INSTALL: (
                *(() if answering or ours else (texts.PLUG_IN,)),
                *((flavour,) if flavour else ()),
                texts.CONSENT,
                texts.DOWNLOADS,
                wifi.ASK,
                ssh.PUBLIC_KEY,
            ),
            UPGRADE: (texts.DOWNLOADS, *(() if there else (texts.UPGRADE_PLUG_IN,))),
            RESTORE: (
                *((roles.reach_ask(recovery_by_hand=True),) if keyless else ()),
                texts.RESTORE_CONSENT,
                texts.USB_DEBUGGING,
                *(() if there else (texts.RESTORE_PLUG_IN,)),
            ),
            RESCUE: (texts.RESCUE_CONSENT,),
            CHECK: (texts.PUT_DOWN,),
        }
        return asked.get(workflow, ())

    def update_build(self) -> update.Build:
        """Return what this release's update is made of: the tree an install sends, its stamps, the boot's kernel.

        The kernel files are the two the installed system's boot image takes from kernel.json's release: Image.gz
        and the device tree its build names.
        """
        from .development import devloop  # noqa: PLC0415  # devloop imports this package's modules: circular otherwise

        pin = json.loads((devloop.HERE / "kernel.json").read_text(encoding="utf-8"))
        kernel = {name: pin["files"][name] for name in ("Image.gz", f"{pin['build']['dtb']}.dtb")}
        profile = devloop.PROFILE
        sources = tuple(
            (name, recovery.tree_source(profile.headset_dir, devloop.HERE, name)) for name in profile.build_tree
        )
        return update.Build(
            sources=sources, epoch=devloop.source_date_epoch(), commit=devloop.source_commit(), kernel=kernel
        )

    def workflows(self) -> Sequence[Workflow]:
        """Return the installer's workflows: install, upgrade, back to PICO OS, and the check."""
        return (
            Workflow(
                INSTALL,
                "Install",
                "Replaces PICO OS with the SteamOS-compatible system. Your headset is backed up to this computer "
                "first; its apps, games and data are erased.",
                erases=True,
            ),
            Workflow(
                UPGRADE,
                "Upgrade",
                "Your headset builds this version of the system and installs it over the one this computer "
                "installed. Your Steam account, games, settings and Wi-Fi stay.",
            ),
            Workflow(
                RESTORE,
                "Restore to stock",
                "Brings back PICO OS and its bootloader from your headset's backup, as it came. The system and "
                "everything on it is erased.",
                erases=True,
            ),
            Workflow(
                RESCUE,
                "Rescue PICO OS",
                "For a headset without a backup that starts nothing useful: PICO OS goes back from PICO's own "
                "downloads over EDL mode, the build its firmware has. Everything on it is erased; about 3.7 GB are "
                "downloaded.",
                erases=True,
            ),
            Workflow(
                CHECK,
                "Check the headset",
                "A few minutes of checks with the headset on a table: the system, the head IMU and SteamVR "
                "with the controllers, ticked off one by one. Nothing is changed.",
                changes=False,
            ),
        )

    def plan(self, workflow: str) -> Sequence[Stage]:
        """Return the stages of WORKFLOW (tooling/installer/install.py)."""
        from .installer.install import Plan  # noqa: PLC0415  # install imports this package's modules: a top-level import is circular

        plan = Plan(self)
        return {
            INSTALL: plan.stages,
            UPGRADE: plan.upgrade_stages,
            RESTORE: plan.restore_stages,
            CHECK: plan.check_stages,
            RESCUE: plan.rescue_stages,
        }[workflow]()

    def workflow_problem(self, workflow: str) -> str:
        """Return why WORKFLOW cannot run now: the upgrade, the check and the restore need the headset's backup.

        Its identity proves the headset that answers is this one and unlocks its bootloader's writes, its partition
        tables give the sizes, and the upgrade and the restore write PICO OS's files from it. Which computer installed
        the system does not matter: the look offers what the headset lets this computer do.
        """
        if workflow in (UPGRADE, CHECK, RESTORE) and not (self.backup_set().folder / "manifest.json").is_file():
            return f"This computer has no backup of your headset: {backup.HOW_TO_IMPORT}."
        return ""

    def assess(self) -> Found:
        """Look at the headset on USB without changing it (tooling/installer/look.py): what runs, what fits."""
        from . import localconfig  # noqa: PLC0415  # they import this package's modules: circular otherwise
        from .development import devloop  # noqa: PLC0415  # they import this package's modules: circular otherwise
        from .installer.look import Look  # noqa: PLC0415  # look imports this package's modules: circular otherwise

        look = Look(localconfig.load(), devloop.WORK, engine.OUT, self.info.codename)
        look.backup_there = (self.backup_set().folder / "manifest.json").is_file
        return look.found(USB_MODES, qualcomm.EDL_MODE)

    def after_install(self) -> AfterInstall:
        """Return the finished page: sign in to Steam, after a check if the owner likes (the app adds Save logs)."""
        return AfterInstall(
            "Unplug it and put it on",
            "Your headset is ready. Unplug the cable, put it on and sign in to Steam. To check it first, keep it on "
            "a table for a few minutes.",
            (Action("Check the headset", workflow=CHECK),),
        )

    def finished_page(self, workflow: str) -> AfterInstall:
        """Return the finished page of WORKFLOW: the install's, the upgrade's, the check's or the way back's.

        Each offers what makes sense right after it: the install and the upgrade a check, nothing else.
        """
        if workflow == UPGRADE:
            return AfterInstall(
                "Upgraded",
                "Unplug the cable and put the headset on: your account, games, settings and Wi-Fi are as you left "
                "them.",
                (Action("Check the headset", workflow=CHECK),),
            )
        if workflow == CHECK:
            return AfterInstall(
                "Checked",
                "Every check ran; what it found is listed with each one. Unplug the cable and put the headset on.",
            )
        if workflow == RESTORE:
            return AfterInstall(
                "Back on PICO OS",
                "Put the headset on and go through PICO OS's setup: it starts fresh. Its bootloader stays unlocked, "
                "and your backup stays on this computer.",
            )
        if workflow == RESCUE:
            return AfterInstall(
                "PICO OS is back",
                "Put the headset on and go through PICO OS's setup. To install the system again, turn on developer "
                "mode and USB debugging there.",
            )
        return self.after_install()

    def backup_set(self) -> BackupSet:
        """Return the backup .env names, with what the way back needs on another computer.

        overpressure's recovery in recovery takes this computer's SSH key only, the installed system's
        record says a system is installed, and the serials name the headset to adb and fastboot. The key
        goes along once the install has made it: before, this computer put no recovery on the
        headset, and the way back needs none (a backup can be exported right after it is made).
        """
        from . import localconfig  # noqa: PLC0415  # they import this package's modules: circular otherwise
        from .development import devloop  # noqa: PLC0415  # they import this package's modules: circular otherwise

        settings = localconfig.load()
        serials = {
            localconfig.Settings.key(name): getattr(settings, name)
            for name in ("adb_serial", "fastboot_serial", "edl_serial")
            if getattr(settings, name)
        }
        names = ("id_ed25519", "id_ed25519.pub", recovery.INSTALLED)
        files = {name: devloop.WORK / name for name in names if (devloop.WORK / name).is_file()}
        return BackupSet(settings.path("backup"), settings.path("identity"), files, serials)

    def adopt_backup(self, imported: BackupSet) -> None:
        """Record the backup as the way back, and the serials it came with where none are recorded."""
        from overpressure.api.v2 import REPO  # noqa: PLC0415  # only here
        from overpressure.api.v2 import localconfig as base  # noqa: PLC0415  # only here

        from . import localconfig  # noqa: PLC0415  # it imports this package's modules: circular otherwise

        settings = localconfig.load()
        values = {
            localconfig.Settings.key("backup"): _relative(imported.folder, REPO),
            localconfig.Settings.key("identity"): _relative(imported.identity, REPO),
        }
        for key, value in imported.settings.items():
            name = key[len(localconfig.Settings.PREFIX) :].lower()
            if key.startswith(localconfig.Settings.PREFIX) and hasattr(settings, name) and not getattr(settings, name):
                values[key] = value
        base.update(values)
        print("Recorded: " + ", ".join(sorted(values)))

    def settle_files(self) -> None:
        """Move the backups and private files an earlier release kept in backup/ and assets/ into this headset's own."""
        from . import localconfig  # noqa: PLC0415  # it imports this package's modules: circular otherwise

        localconfig.take_over()

    def support_files(self, folder: Path) -> None:
        """Add the dev loop's logs of its newest steps, and the headset's own bundle when its installed system answers.

        Only the dev loop's state and the text files of the named runs go in (SUPPORT_RUNS): out/dev also holds
        this computer's SSH key, PICO OS's files and images. overpressure masks the serials in the text files; the
        headset's bundle (pico4-support-bundle) masks its own.
        """
        import shutil  # noqa: PLC0415  # only here

        from . import localconfig  # noqa: PLC0415  # they import this package's modules: circular otherwise
        from .development import devloop  # noqa: PLC0415  # they import this package's modules: circular otherwise

        work = devloop.WORK
        for name in ("state.json", "dev-image.json"):
            if (work / name).is_file():
                shutil.copy2(work / name, folder / name)
        for prefix in SUPPORT_RUNS:
            runs = sorted(p for p in work.glob(prefix + "*") if p.is_dir())[-SUPPORT_NEWEST:]
            for path in (p for run in runs for p in sorted(run.rglob("*"))):
                if path.is_file() and path.suffix in SUPPORT_SUFFIXES and path.stat().st_size <= SUPPORT_LARGEST:
                    target = folder / "dev" / path.relative_to(work)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
        dev = devloop.Dev(localconfig.load(), work)
        try:
            if dev.installed_running():
                dev.support_bundle(folder / "headset-bundle.tar.gz")
            else:
                (folder / "headset-bundle.txt").write_text(NO_HEADSET_BUNDLE, encoding="utf-8")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            (folder / "headset-bundle.txt").write_text(f"The headset's own bundle failed: {exc}\n", encoding="utf-8")

    def support_masks(self) -> dict[str, str]:
        """Return the unlock token and the SoC ID it comes from, as a bug report shows them instead.

        The unlock writes its fastboot command lines into its log, the token in them; the token is derived from
        the SoC ID, so both identify the headset like its serials. Without an identity record there is neither.
        """
        import json  # noqa: PLC0415  # only here

        from . import localconfig  # noqa: PLC0415  # they import this package's modules: circular otherwise
        from .development import device  # noqa: PLC0415  # they import this package's modules: circular otherwise

        try:
            identity = json.loads(localconfig.load().path("identity").read_text(encoding="utf-8"))
            chip = qualcomm.chip_id(str(identity["chip_id"]))
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        return {device.unlock_token(chip): "<unlock token>", str(chip): "<chip id>", f"0x{chip:x}": "<chip id>"}


#: What a bug report takes from out/dev: the newest runs of these dev loop steps, their text files up to a size.
SUPPORT_RUNS = ("stage-abl-", "check-")
SUPPORT_NEWEST = 3
SUPPORT_SUFFIXES = (".log", ".json", ".txt")
SUPPORT_LARGEST = 2 << 20
NO_HEADSET_BUNDLE = (
    "The installed system did not answer over SSH, so the headset's own logs are not in here: with the system "
    "running and the cable in, save the logs again.\n"
)

HEADSET = Phoenix()
