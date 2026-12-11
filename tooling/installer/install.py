# SPDX-License-Identifier: Unlicense
"""The PICO 4's installer: four stages from a new computer to the installed system; the upgrade; the way back.

    overpressure install [--json] [--plan] [--restart STAGE]
    overpressure upgrade|restore [--json] [--plan] [--restart STAGE]

It strings together what the window's steps and the device and dev commands already do; the
builds and the dev commands run as the steps' command lines (runner.process), so nothing here
is a second copy of a command line. What it adds is what an owner otherwise does by hand: the
serials (found and written to .env), the identity and panel checks before anything is written,
the EDL backup's LUNs, the unlock's fastboot serial and the Wi-Fi profile.

1. computer: the host tools, the unlock files, then the doctor's checks (what fails becomes one
   message with its fixes).
2. connect: developer mode and USB debugging (an action ask), exactly one adb device, its
   identity (device probe), firmware and panel; an unverified one is refused here.
3. prepare (writes): one data-loss consent, the EDL backup (printgpt for the LUNs and the EDL
   serial, device backup, verify-backup), the backup against PICO's own build (stock-check), the
   engineering ABL (dev stage-abl), the unlock (device unlock), the images from the backup's boot and
   recovery (recovery ramdisk image, Valve's kernel, dev image, boot image; each skips when its output
   is there), overpressure's recovery (dev flash, dev connect).
4. install: Wi-Fi and the owner's SSH key (forms, optional), dev install in its two halves (the
   headset builds the system; then boot, keys, PICO OS's files and the start), the Wi-Fi profile over
   SSH (the password on stdin only), then "unplug it and put it on".

What the window asks before the start (the consent, the forms, the plug-in) is a task without a row
(Task.shown): it runs in its place and asks there only when nothing answered it early. Two levels
only: stages and tasks, no task of parts.

The upgrade (upgrade_stages) checks this computer, makes this version's images from the backup,
then dev flash, dev connect and dev install in its two halves: the data partition stays.
The way back (restore_stages) checks the backup file by file, then with one consent brings back
PICO OS's system, boot, recovery and fresh data, a task each (dev restore --installed --only PART,
unless PICO OS runs already), waits for PICO OS's setup and USB debugging, and returns the stock
bootloader (cycle --restore-only).

The waits for the headset in a new USB mode (fastboot, overpressure's recovery) run here, not in a
child program: one that runs out asks the owner to plug the headset in again, or to fix a USB link that
has no address, and waits once more (overpressure's install.replug_until), instead of failing the task.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from devices.phoenix.tooling import ADB_MODE, FASTBOOT_MODE, GADGET, USB_MODES, localconfig
from devices.phoenix.tooling import doctor as checks
from devices.phoenix.tooling import kernel as pinned_kernel
from devices.phoenix.tooling.development import device, devloop, unlockfiles
from devices.phoenix.tooling.stock import debugstart, image, knowngood
from overpressure.api.v2 import (
    REPO,
    android,
    doctor,
    install,
    qualcomm,
    recovery,
    roles,
    stockcheck,
    usbaccess,
    usblink,
)
from overpressure.api.v2 import backup as backups
from overpressure.api.v2 import recovery_ramdisk as recovery_ramdisk_build
from overpressure.api.v2.headset import INSTALL
from overpressure.api.v2.install import Context, Failed, NoBackup, Stage, Task
from overpressure.api.v2.process import until

from . import texts

if TYPE_CHECKING:
    from collections.abc import Callable

    from overpressure.api.v2.doctor import Check
    from overpressure.api.v2.headset import Headset

T = TypeVar("T")
ROOT = REPO
Settings = localconfig.Settings
KEY = Settings.key
#: What the installer finds out and writes itself, so the doctor's check of it does not count.
PROVIDED = {
    ".env",
    KEY("adb_serial"),
    KEY("fastboot_serial"),
    KEY("edl_serial"),
    "identity",
    "EDL backup",
}
#: What the installer does not use, so the doctor's checks for it do not count: the system is built on the
#: headset (the build container is for builds on this computer), and every recovery it starts runs on Valve's
#: kernel, which takes Windows' NCM driver as it is (the initialization is the acceptance runner's alone).
NOT_INSTALLED = {doctor.BUILDS, checks.STOCK_KERNEL_LINK}
#: How long the headset has to reach fastboot.
FASTBOOT_SECONDS = 180
#: How long a headset started from fastboot has to leave it, then to come back if it cannot start PICO OS.
LEAVE_FASTBOOT_SECONDS, BACK_IN_FASTBOOT_SECONDS = 30, 120
#: How long the owner has to bring the headset into EDL mode by hand.
EDL_SECONDS = 180
#: How long PICO OS, started from PICO's stock bootloader, has to answer adb (Plan.pico_os_from_fastboot).
PICO_OS_SECONDS = 180
#: The record of the owner's choice to download on this computer first (texts.DOWNLOADS).
DOWNLOAD_HERE = "here"
#: The restore's record of the owner's choice to keep USB debugging on in PICO OS (texts.USB_DEBUGGING).
KEEP_DEBUGGING = "keep-usb-debugging"
#: The restore's record that PICO OS's boot image has no debug start (debugstart.supported): the owner turns USB
#: debugging on in its first start.
NO_DEBUG_START = "no-debug-start"
#: The restore's record that the whole backup over EDL wrote PICO OS's debug start (restore_everything): its first
#: start answers adb, and the bootloader step writes the backup's boot back. A record without it (an earlier
#: restore's) means the stock boot went back over EDL and the owner turns USB debugging on.
DEBUG_START = "debug-start"
#: How long the headset's build takes, with sending it: the first one downloads about 2.2 GB and builds for about
#: 9 minutes, an upgrade's build is incremental, 3 to 4 minutes
#: (docs/internals/installed-system.md#built-on-the-headset).
INSTALL_ESTIMATE = "about 14 min"
UPGRADE_ESTIMATE = "about 7 min"


def link_problem() -> str:
    """Return why the PICO 4's USB link is up without its address, and the fix; empty when it is not."""
    return usblink.problem(GADGET)


def replug_until[T](ctx: Context, what: str, seconds: float, operation: Callable[[], T]) -> T:
    """Wait as overpressure's install.replug_until does, for the PICO 4: its USB modes, its USB link."""
    return install.replug_until(ctx, what, seconds, operation, modes=USB_MODES, link=link_problem)


class AskingDev(recovery.InRun[Settings], devloop.Dev):
    """The dev loop for the installer's own steps (overpressure's InRun): replug asks, serials recorded."""

    def __init__(self, ctx: Context, work: Path) -> None:
        """Work on the headset .env names, in @p work, for a task's @p ctx."""
        super().__init__(ctx.settings(Settings), work, clock=ctx.clock)
        self.ctx = ctx

    def link_problem(self) -> str:
        """Return why the PICO 4's USB link is up without its address (link_problem)."""
        return link_problem()


class Plan(roles.Roles[Settings]):
    """The PICO 4's installer plan on overpressure's roles; tests pass the folders and the host's hooks."""

    settings_class = Settings
    usb_modes = USB_MODES
    adb_mode = ADB_MODE
    PROVIDED = PROVIDED
    NOT_INSTALLED = NOT_INSTALLED
    PLUG_IN = texts.PLUG_IN
    STOCK = "PICO OS"
    EDL_WHERE = texts.EDL_WHERE
    STALE_EDL_WHERE = texts.STALE_EDL_WHERE
    RESTORE_PLUG_IN = texts.RESTORE_PLUG_IN
    EDL_BY_HAND = texts.EDL_BY_HAND
    RECOVERY_BY_HAND = texts.RECOVERY_BY_HAND
    STOPPED_EARLY = texts.STOPPED_EARLY
    STUCK = texts.STUCK
    EDL_RESTORE = texts.EDL_RESTORE
    LEAVE_FASTBOOT_SECONDS = LEAVE_FASTBOOT_SECONDS
    BACK_IN_FASTBOOT_SECONDS = BACK_IN_FASTBOOT_SECONDS
    EDL_SECONDS = EDL_SECONDS
    LINK_LOST_WHERE = texts.LINK_LOST_WHERE
    #: Whether a backup that is not PICO's own build stops the install (stock_check): not yet, it warns until
    #: installs in the field show the check gives no false alarm (overpressure#38).
    STOCK_MISMATCH_STOPS = False

    def __init__(  # noqa: PLR0913  # the headset; where things live and the host's hooks keyword-only for tests
        self,
        headset: Headset,
        *,
        root: Path = ROOT,
        work: Path = devloop.WORK,
        computer: Callable[[], list[Check]] | None = None,
        edl_count: Callable[[], int] = qualcomm.edl_devices,
        factory_reset: bool = False,
        edl_denied: Callable[[], bool] | None = None,
    ) -> None:
        """Install through @p headset's steps; @p factory_reset adds the owner's reset after the unlock.

        @p edl_denied tells whether this user may not open the EDL device (tests; Linux's device files otherwise).
        """
        super().__init__(headset, root=root, work=work, computer=computer, edl_count=edl_count, edl_denied=edl_denied)
        self.factory_reset = factory_reset
        #: What overpressure's recovery image is built from: overpressure's runtime, the overlay and the recipe.
        self.recovery_ramdisk_sources: tuple[Path, ...] = (
            recovery_ramdisk_build.RUNTIME,
            image.OVERLAY,
            Path(image.__file__),
        )

    # -- the PICO 4's answers to overpressure's roles ----------------------------------------------
    def client(self, ctx: Context) -> AskingDev:
        """Return the dev loop for a task's @p ctx: its waits ask for a replug."""
        return AskingDev(ctx, self.work)

    def link(self, ctx: Context) -> devloop.Dev:
        """Return the dev loop for one command over the USB link."""
        return devloop.Dev(ctx.settings(Settings), self.work)

    def step_values(self, ctx: Context, key: str) -> dict[str, str]:
        """Return the step's values: the firmware of .env; where the install's downloads come from; the system.

        The system is the one the install's owner chose (recorded by prefetch); the upgrade names none, and
        builds the one this computer installed.
        """
        step = self.steps[key]
        values = {"firmware": ctx.settings(Settings).firmware} if any(p.name == "firmware" for p in step.params) else {}
        if key == "install":
            values["download_on_headset"] = "0" if ctx.recall("prefetch") == DOWNLOAD_HERE else "1"
        if key in ("install", "prefetch"):
            values[install.FLAVOUR] = ctx.recall(install.FLAVOUR)
        if key == "restore-all":  # PICO OS's first start a debug start where its boot has one (restore_everything)
            values["debug_start"] = "1" if ctx.recall("restore-all") == DEBUG_START else "0"
        return values

    def prefetch(self, ctx: Context) -> None:
        """Download everything the headset's build needs on this computer, when the owner chose so (recorded).

        The install records the system the owner chose first: its downloads are that system's, and so is the
        build.
        """
        flavour = install.flavour_ask(self.headset.flavours())
        if ctx.engine.workflow == INSTALL and flavour is not None:
            chosen = install.chosen_flavour(self.headset.flavours(), ctx.ask(flavour))
            ctx.remember(chosen, key=install.FLAVOUR)
        here = ctx.ask(texts.DOWNLOADS).get("here") == "1"
        ctx.remember(DOWNLOAD_HERE if here else "")
        if not here:
            ctx.note(texts.DOWNLOADS_ON_HEADSET)
            return
        self.run_step(ctx, "prefetch")

    @staticmethod
    def put_down(ctx: Context) -> None:
        """Ask the owner to leave the headset on a table for the checks."""
        ctx.ask(texts.PUT_DOWN)

    def rescue_stages(self) -> tuple[Stage, ...]:
        """Return the rescue: PICO OS back without a backup, from PICO's own package of the headset's build (rescue)."""
        in_edl = "Nothing was written to your headset; it may be in EDL mode (its lenses stay dark). " + texts.AGAIN
        return (
            Stage(
                "computer",
                "Check this computer",
                "The host tools and the EDL loader from PICO's public downloads. The headset is not needed yet.",
                (
                    self.tools_task(),
                    self.step_task(
                        "unlock-files",
                        "Download the EDL loader",
                        "about 2 min",
                        done=self.unlock_files_there,
                        where=texts.UNCHANGED,
                    ),
                ),
            ),
            Stage(
                "look",
                "Look at the headset",
                "EDL mode, then a read-only look: the headset's serial, its partition table and its boot chain, "
                "which names its PICO OS build. A PICO 4 Pro or Enterprise, or a build the installer does not know, "
                "stops here.",
                (
                    # Done only while the headset is in EDL mode: a rerun after it left (the download took long,
                    # it restarted) brings it back first.
                    Task(
                        "edl",
                        "Start EDL mode",
                        self.rescue_edl,
                        "about 1 min",
                        done=lambda _ctx: self.edl_count() == 1,
                        where=in_edl,
                    ),
                    self.step_task("rescue-look", "Read which PICO 4 and build it is", "a minute", where=in_edl),
                ),
            ),
            Stage(
                "rescue",
                "Rescue PICO OS",
                "PICO's package of that build is downloaded and its images rebuilt; then PICO OS's bootloader, "
                "system, boot and recovery are written over EDL mode, each read back, and its data starts fresh. "
                "Keep the cable in.",
                (
                    self.step_task("rescue-prepare", "Download PICO OS's package", "about 20 min", where=in_edl),
                    Task("consent", "Your consent", self.consent_rescue, where=in_edl, shown=False),
                    self.step_task(
                        "rescue-write",
                        "Write PICO OS over EDL",
                        "about 15 min",
                        where="The headset is in EDL mode with PICO OS written up to where it stopped; what was "
                        "written was read back. Keep the cable in and start the installer again: the rescue can be "
                        "repeated.",
                    ),
                    Task(
                        "start",
                        "Start PICO OS",
                        self.rescue_start,
                        "about 2 min",
                        where="PICO OS is written; hold the power button for about 10 s, and it starts again "
                        "into its setup.",
                    ),
                ),
            ),
        )

    def rescue_edl(self, ctx: Context) -> None:
        """Bring the headset into EDL mode: by itself from PICO OS or our systems when one answers, else by hand."""
        if self.edl_count() == 1:
            return
        ctx.progress(None, "Starting EDL mode")
        try:
            AskingDev(ctx, self.work).to_edl()
        except RuntimeError:
            ctx.note("Neither PICO OS nor the headset's own system answers: EDL mode by hand, then.")
            self.edl_by_hand(ctx)

    def consent_rescue(self, ctx: Context) -> None:
        """Ask before the rescue writes: it erases whatever is on the headset."""
        ctx.ask(texts.RESCUE_CONSENT)

    def rescue_start(self, ctx: Context) -> None:
        """Restart the headset out of EDL mode: PICO OS starts its first-time setup."""
        settings = ctx.settings(Settings)
        ctx.output(qualcomm.reboot_argv(settings.edl_program(), settings.path("loader")), 60)
        qualcomm.drain_until_gone(ctx.clock, reader=self.usb_reader)  # Linux: read its last message

    def check_stages(self) -> tuple[Stage, ...]:
        """Return the check workflow: the headset left alone, then the stage-2 checks one by one.

        It changes nothing: the install and the upgrade end once the system starts, and their finished pages
        offer it. Each part is a task, so the window's checklist ticks off as each part passes.
        """
        return (
            Stage(
                "check",
                "Check the headset",
                "A few minutes of checks with the headset lying still on a table: the system, the head IMU, and "
                "SteamVR on the panels with the controllers. Nothing is changed on the headset.",
                (
                    Task(
                        "put-down",
                        "Put the headset on a table",
                        self.put_down,
                        "",
                        where=texts.CHECK_WHERE,
                        shown=False,
                    ),
                    self.step_task("installed", "Connect to the system", "a few seconds", where=texts.CHECK_WHERE),
                    self.check_part_task("system", "Check the system, its storage, fan and graphics", "about 1 min"),
                    self.check_part_task("imu", "Check the head IMU", "about 20 s"),
                    self.check_part_task("session", "Check SteamVR on the panels, with the controllers", "about 4 min"),
                ),
            ),
        )

    def recovery_ramdisk(self, ctx: Context) -> Path:
        """Return the recovery ramdisk image of the firmware in .env."""
        return self.out(f"pico4-recovery-{ctx.settings(Settings).firmware}.img")

    # -- 1. this computer -------------------------------------------------------------------

    @staticmethod
    def unlock_files_there(ctx: Context) -> bool:
        """Tell whether the unlock files are where .env names them, with their known hashes."""
        settings = ctx.settings(Settings)
        return all(file_sha256(settings.path(f.setting)) == f.sha256 for f in unlockfiles.FILES)

    # -- 2. the build ---------------------------------------------------------------------------
    def build_done(self, key: str) -> Callable[[Context], bool]:
        """Return the done check of the build step @p key: its outputs are there, not older than their inputs."""
        kernel = self.out("kernel", "Image.gz")
        dev = self.work

        outputs: dict[str, Callable[[Context], bool]] = {
            # Built again when overpressure's runtime, this headset's overlay or its recipe changed since (an update
            # of either): an older image would put the old overpressure's recovery on the headset.
            "recovery-ramdisk": lambda ctx: self.newer(self.recovery_ramdisk(ctx), *self.recovery_ramdisk_sources),
            "recovery-image": lambda ctx: (
                self.newer(dev / "dev-image.json", self.recovery_ramdisk(ctx), kernel)
                and (dev / "dev-recovery.img").is_file()
            ),
            "kernel": lambda _ctx: pinned_kernel.current(self.out("kernel")),
            "boot-image": lambda _ctx: self.newer(
                self.out("kernel", "valve-boot.img"), kernel, dev / "dev-recovery.img"
            ),
        }
        return outputs[key]

    # -- 3. the headset over USB ------------------------------------------------------------------

    @staticmethod
    def running_build(ctx: Context) -> str | None:
        """Return the build fingerprint of the PICO OS the headset runs now; None when PICO OS does not answer."""
        settings = ctx.settings(Settings)
        if not settings.adb_serial:
            return None
        rows = android.device_rows(ctx.output([settings.tool("adb"), "devices"], 30, check=False), ("device",))
        if settings.adb_serial not in rows:
            return None
        argv = [settings.tool("adb"), "-s", settings.adb_serial, "shell", "getprop", "ro.build.fingerprint"]
        found = ctx.output(argv, 15, check=False).strip()
        return found if found.startswith("Pico/") else None

    def prepared_or(self, task: str) -> Callable[[Context], bool]:
        """Return the done check of a task before overpressure's recovery: done by a run, or the headset prepared.

        A task recorded done runs again whenever its check says otherwise: prepared alone (False until this
        computer's recovery answers) repeated the finding, the checks and even the writes after a run
        that stopped between the unlock and overpressure's recovery.
        """
        return lambda ctx: self.prepared(ctx) or ctx.completed(task)

    def identity(self, ctx: Context) -> None:
        """Read the headset's identity (device probe) unless the saved one is this headset; refuse an unverified one."""
        settings = ctx.settings(Settings)
        path = settings.path("identity")
        if path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8")).get("serial")
            except (OSError, ValueError, AttributeError):
                saved = None
            if saved != settings.adb_serial:
                msg = (
                    f"{path} describes another headset, and a record is never overwritten: move it away to "
                    "install this one."
                )
                raise Failed(msg, texts.NOTHING_CHANGED)
            running = self.running_build(ctx)
            if running is not None and running != self.saved_build(path):
                path = self.new_identity(ctx, path, running)
        else:
            ctx.run(
                self.command(
                    "device", "probe", "--adb", settings.tool("adb"), "--serial", settings.adb_serial, "--output", path
                )
            )
        try:
            record = device.read_identity(path)
        except (OSError, ValueError, KeyError) as exc:
            raise Failed(str(exc), texts.NOTHING_CHANGED + " PICO OS keeps running as it is.") from exc
        ctx.log(f"identity: PICO OS {record['fingerprint'].split('/')[3]}, {device.firmware_support(record)}")

    @staticmethod
    def saved_build(path: Path) -> str:
        """Return the build fingerprint a saved identity record holds, empty when it cannot be read."""
        try:
            return str(json.loads(path.read_text(encoding="utf-8")).get("fingerprint", ""))
        except (OSError, ValueError, AttributeError):
            return ""

    def new_identity(self, ctx: Context, old: Path, running: str) -> Path:
        """Save a new identity record for the headset's new PICO OS build beside @p old, and name it in .env.

        The old record and its backup stay as they are: they describe the build the headset ran then. The
        backup task then takes a new backup, since the named backup is of another identity (backup_there).
        """
        settings = ctx.settings(Settings)
        name = "device-" + dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S") + ".json"
        path = old.with_name(name)
        ctx.note(
            f"PICO OS changed since {old.name} was saved ({build_version(self.saved_build(old))} to "
            f"{build_version(running)}): a new record ({name}) and a new backup are made. The old ones stay as "
            "they are."
        )
        ctx.run(
            self.command(
                "device", "probe", "--adb", settings.tool("adb"), "--serial", settings.adb_serial, "--output", path
            )
        )
        ctx.set_setting(KEY("identity"), path.relative_to(REPO).as_posix() if path.is_relative_to(REPO) else str(path))
        return path

    def check_headset(self, ctx: Context) -> None:
        """Check the headset before anything is written: its identity and firmware, then its display panel."""
        self.identity(ctx)
        self.panel(ctx)

    def panel(self, ctx: Context) -> None:
        """Refuse a display panel Valve's kernel does not drive, from what PICO OS tells its adb shell."""
        settings = ctx.settings(Settings)
        argv = [settings.tool("adb"), "-s", settings.adb_serial, "shell", device.PANEL_PROBE]
        output = ctx.output(argv, 60, check=False)
        try:
            name = device.check_panel_in_pico_os(output)
        except ValueError as exc:
            raise Failed(str(exc), texts.NOTHING_CHANGED + " PICO OS keeps running as it is.") from exc
        ctx.log(f"panel {name}, verified")

    # -- 4. preparing the headset ---------------------------------------------------------------

    def before_edl(self, ctx: Context, settings: localconfig.Settings) -> None:
        """Wait until PICO OS is through with its MCU before it leaves for EDL mode (mcu_settled)."""
        self.mcu_settled(ctx, settings)

    def saved_identity(self, ctx: Context) -> dict:
        """Return the saved identity record (device probe's)."""
        return device.read_identity(ctx.settings(Settings).path("identity"))

    def verify_backup(self, ctx: Context, folder: Path) -> None:
        """Check every file of the backup in @p folder (device verify-backup)."""
        ctx.run(self.command("device", "verify-backup", "--backup", folder))

    def stock_check(self, ctx: Context) -> None:
        """Compare the backup's boot chain, boot and recovery with PICO's own package of the headset's build.

        A build firmware.json lacks is not compared; a mismatch warns (STOCK_MISMATCH_STOPS), and the log, which
        Save logs brings, names the build and every partition.
        """
        fingerprint = self.saved_identity(ctx).get("fingerprint", "")
        found = knowngood.pins(fingerprint)
        if found is None:
            ctx.log(f"stock check: no known-good images of {fingerprint}")
            ctx.note(texts.stock_unknown(fingerprint), "warning")
            return
        build, pins = found
        ctx.progress(None, f"Comparing the backup with PICO OS {build}")
        result = stockcheck.check(ctx.settings(Settings).path("backup"), build, pins)
        ctx.log(f"stock check: {result.summary()}")
        if result.ok:
            ctx.note(texts.stock_matches(build))
            return
        text = texts.stock_differs(build, result.differs, result.missing)
        if self.STOCK_MISMATCH_STOPS:
            raise Failed(text, texts.NOTHING_CHANGED + " PICO OS keeps running as it is.")
        ctx.note(text + " " + texts.STOCK_GOES_ON, "warning")

    def mcu_settled(self, ctx: Context, settings: localconfig.Settings) -> None:
        """Wait until PICO OS is through with the lens and fan MCU, before the headset leaves it (device.wait_mcu)."""
        try:
            device.wait_mcu(
                settings.tool("adb"),
                settings.adb_serial,
                lambda argv, timeout: ctx.output(argv, timeout, check=False),
                ctx.clock,
                # A check in progress is the task's progress, not something to do: the run waits it out.
                note=lambda _text: ctx.progress(None, "PICO OS checks its lens and fan controller"),
            )
        except RuntimeError as exc:
            raise Failed(str(exc), texts.STILL_PICO_OS) from exc

    def backup_there(self, ctx: Context) -> bool:
        """Tell whether .env names a complete backup of this headset (by sizes: each write checks the hashes)."""
        settings = ctx.settings(Settings)
        folder = settings.path("backup")
        if not settings.edl_serial or checks.backup_check(folder).status != doctor.OK:
            return False
        try:
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            return manifest.get("identity") == device.read_identity(settings.path("identity"))
        except (OSError, ValueError, KeyError):
            return False

    def capture_backup(
        self, ctx: Context, settings: localconfig.Settings, folder: Path, luns: list[int], *, resume: bool = False
    ) -> None:
        """Read every partition but userdata into @p folder (device backup, edl-ng's dumps); @p resume goes on."""
        ctx.run(
            self.command(
                "device",
                "backup",
                "--identity",
                settings.path("identity"),
                "--backup",
                folder,
                "--loader",
                settings.path("loader"),
                "--edl-backend",
                "edl-ng",
                "--edl",
                settings.edl_program(),
                "--edl-luns",
                *map(str, luns),
                "--execute",
                "--confirm-device",
                settings.adb_serial,
                *(["--resume"] if resume else []),
            )
        )

    def unlock(self, ctx: Context) -> None:
        """Into fastboot, its serial to .env, then the unlock (it wipes PICO OS's data)."""
        settings = ctx.settings(Settings)
        fastboot = settings.tool("fastboot")

        denial = usbaccess.Denial(ctx.clock)

        def listed() -> dict[str, str]:
            output = ctx.output([fastboot, "devices"], 30, check=False)
            denial.see(usbaccess.unusable(output, FASTBOOT_MODE), lambda: usbaccess.message(FASTBOOT_MODE, USB_MODES))
            # "SERIAL no permissions ...": in fastboot, but not usable yet (udev grants it a moment late).
            return android.device_rows(output, ("fastboot", "no"))

        try:
            self.wait_fastboot(ctx, settings, listed)
        except usbaccess.NoAccessError as exc:
            raise Failed(str(exc), texts.FASTBOOT_WHERE) from exc
        ctx.run(
            self.command(
                "device",
                "unlock",
                "--identity",
                settings.path("identity"),
                "--backup",
                settings.path("backup"),
                "--fastboot",
                fastboot,
                "--serial",
                ctx.settings(Settings).fastboot_serial,
                "--execute",
                "--confirm-device",
                settings.adb_serial,
                "--accept-data-loss",
            )
        )

    def wait_fastboot(self, ctx: Context, settings: localconfig.Settings, listed: Callable[[], dict[str, str]]) -> None:
        """Bring the headset into fastboot unless it is there; write its serial to .env."""

        def release() -> None:  # Linux: the adb server can keep hold of the headset in fastboot
            android.release_usb(settings.tool("adb"), lambda argv: ctx.output(argv, 15, check=False))

        release()
        if not listed():
            self.mcu_settled(ctx, settings)
            ctx.output([settings.tool("adb"), "-s", settings.adb_serial, "reboot", "bootloader"], 30)
            release()  # that command started the server again
        ctx.progress(None, "The headset restarts into its bootloader")

        def one() -> str:
            rows = listed()
            if len(rows) != 1 or set(rows.values()) != {"fastboot"}:
                msg = "expected exactly one device in fastboot"
                raise RuntimeError(msg)
            return next(iter(rows))

        serial = replug_until(ctx, "fastboot mode", FASTBOOT_SECONDS, one)
        ctx.set_setting(KEY("fastboot_serial"), serial)

    @staticmethod
    def consent(ctx: Context) -> None:
        """Ask for the one data-loss consent of the run."""
        ctx.ask(texts.CONSENT)

    def reset(self, ctx: Context) -> None:
        """Have the owner reset PICO OS and set it up again; wait until it answers adb with USB debugging."""
        self.find(ctx, texts.FACTORY_RESET, instruct=True)

    # -- 5. the install ------------------------------------------------------------------------

    # -- the way back -------------------------------------------------------------------------------
    def check_backup(self, ctx: Context) -> None:
        """Verify the backup .env names, file by file, and that it is the saved identity's headset."""
        settings = ctx.settings(Settings)
        folder = settings.path("backup")
        if not (folder / "manifest.json").is_file():
            raise NoBackup(folder, "the way back to PICO OS writes it", texts.NOTHING_CHANGED)
        ctx.progress(None, "Checking every file of the backup")
        ctx.run(self.command("device", "verify-backup", "--backup", folder))
        if not self.backup_there(ctx):
            msg = f"The backup in {folder} is not of the headset {settings.path('identity')} describes."
            raise Failed(
                msg,
                f"{texts.NOTHING_CHANGED} Name this headset's own backup in .env ({KEY('backup')}). {texts.AGAIN}",
            )
        running = self.running_build(ctx)
        backed_up = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["identity"]["fingerprint"]
        if running is not None and running != backed_up:
            msg = (
                f"PICO OS {build_version(running)} runs on the headset, but the backup in {folder} is of "
                f"{build_version(backed_up)}: restoring it would put back another build's system next to this "
                "build's firmware."
            )
            raise Failed(
                msg, f"{texts.NOTHING_CHANGED} PICO OS runs as it is: there is nothing to restore from this backup."
            )

    def stage_abl(self, ctx: Context) -> None:
        """Write the engineering bootloader (dev stage-abl); from the stock bootloader in fastboot, through PICO OS.

        adb takes the headset from PICO OS to EDL mode, and the engineering bootloader left in fastboot by an
        earlier run is staged already (cycle.Headset.staged_and_locked). The stock bootloader in fastboot can do
        neither, but it starts PICO OS, which is still there before the install writes (pico_os_from_fastboot);
        only when PICO OS does not answer does the owner put the headset into EDL mode by hand.
        """
        if self.edl_count() != 1:
            dev = AskingDev(ctx, self.work)
            if dev.other_abl_in_fastboot() and not self.pico_os_from_fastboot(ctx, dev):
                ctx.note(texts.STOCK_FASTBOOT)
                self.edl_by_hand(ctx)
        self.run_step(ctx, "stage-abl")

    def pico_os_from_fastboot(self, ctx: Context, dev: devloop.Dev) -> bool:
        """Start PICO OS from PICO's stock bootloader in fastboot; tell whether it answers adb within PICO_OS_SECONDS.

        It does not when its system is gone (then the bootloader comes back), or when PICO OS waits in its setup
        without USB debugging for this computer.
        """
        ctx.progress(None, "Starting PICO OS from its bootloader")
        if not dev.start_from_fastboot() or self.back_in_fastboot(ctx, dev):
            return False
        until = ctx.clock.monotonic() + PICO_OS_SECONDS
        while not self.stock_running(ctx):
            if ctx.clock.monotonic() >= until:
                return False
            ctx.clock.sleep(5)
        return True

    def bootloader_first(self, ctx: Context) -> None:
        """Write the stock bootloader from EDL mode, which the owner enters by hand, then wait for PICO OS.

        The restore's stock bootloader step (cycle --restore-only) starts from EDL when the headset is the one EDL
        device there: it checks the headset and its boot partition, writes the stock bootloader and starts PICO OS.
        """
        self.edl_by_hand(ctx)
        self.run_step(ctx, "restore-abl")
        ctx.remember(roles.BOOTLOADER_WRITTEN)

    def restore_stages(self) -> tuple[Stage, ...]:
        """Return the way back to stock: the backup checked, PICO OS's system, its setup, the stock bootloader."""
        written = "Keep the cable in and start the installer again: the restore can be repeated."
        return (
            Stage(
                "backup",
                "Check the backup",
                "The host tools and the unlock files, then every file of your headset's backup is checked against "
                "its manifest. The headset is not needed yet.",
                (
                    self.tools_task(),
                    # The backup over EDL needs the loader, and its debug start the engineering ABL (restore_all).
                    self.step_task(
                        "unlock-files",
                        "Download the unlock files",
                        "about 2 min",
                        done=self.unlock_files_there,
                        where=texts.UNCHANGED,
                    ),
                    Task("verify-backup", "Check the backup", self.check_backup, "about 5 min", where=texts.UNCHANGED),
                ),
            ),
            Stage(
                "restore",
                "Restore PICO OS",
                "Erases the system: PICO OS's own system, boot and recovery go back from the backup, and its data "
                "starts fresh. About 20 minutes; keep the cable in.",
                (
                    Task(
                        "consent",
                        "Your consent",
                        self.consent_restore,
                        done=lambda ctx: ctx.completed("system"),
                        where=texts.UNCHANGED,
                        shown=False,
                    ),
                    Task(
                        roles.START_RECOVERY,
                        "Start overpressure's recovery",
                        self.restore_start_recovery,
                        "about 1 min",
                        done=self.recovery_started,
                        where="The headset is in its bootloader or overpressure's recovery, or the system still runs; "
                        "nothing was written. " + texts.AGAIN,
                    ),
                    Task(
                        "restore-all",
                        "Write your backup over EDL",
                        self.restore_everything,
                        "about 15 min",
                        self.steps["restore-all"].writes,
                        done=lambda ctx: (
                            ctx.recall(roles.START_RECOVERY) != roles.EDL_ONLY or ctx.completed("restore-all")
                        ),
                        where="The headset is in EDL mode or turned off. Nothing is written before it is known to be "
                        "yours; after that, its partitions are written back up to where it stopped, each read back. "
                        + written,
                    ),
                    Task(
                        "system",
                        "Write PICO OS's system",
                        # Its first start a debug start: the restore goes on from it without the owner (debugstart).
                        self.restore_system,
                        "about 15 min",
                        writes=True,
                        done=self.restore_written("system"),
                        where="The headset waits in overpressure's recovery; PICO OS's system may be half written. "
                        + written,
                    ),
                    Task(
                        "data",
                        "Make fresh data",
                        self.restore_part("data"),
                        "about 1 min",
                        writes=True,
                        done=self.restore_written("data"),
                        where="The headset waits in overpressure's recovery with PICO OS's system written back. "
                        + written,
                    ),
                    Task(
                        roles.STOCK_RECOVERY,
                        "Write PICO OS's recovery",
                        self.restore_part("recovery"),
                        "about 2 min",
                        writes=True,
                        done=self.restore_written("recovery"),
                        where="The headset is in overpressure's recovery or its bootloader, or PICO OS is starting. "
                        + written,
                    ),
                    Task(
                        "bootloader-first",
                        "Write the stock bootloader first",
                        self.bootloader_first,
                        "about 10 min",
                        writes=True,
                        done=lambda ctx: ctx.recall(roles.START_RECOVERY) != roles.STOCK_STUCK,
                        where="The headset is in EDL mode or starting PICO OS; its bootloader may still be the "
                        "engineering one. " + written,
                    ),
                ),
            ),
            Stage(
                "pico-os",
                "Back to PICO OS",
                "PICO OS starts with USB debugging on for this once, then its own boot and bootloader go back. Nothing "
                "to do: keep the cable in.",
                (
                    Task(
                        "pico-os",
                        "Wait for PICO OS's first start",
                        self.pico_os_setup,
                        "about 5 min",
                        where="PICO OS runs on the headset with its stock system. " + texts.AGAIN,
                    ),
                    self.step_task(
                        "restore-abl",
                        "Write the stock bootloader",
                        "about 10 min",
                        # The whole backup over EDL wrote the stock bootloader too; only its debug start's boot
                        # is left to go back.
                        done=lambda ctx: (
                            ctx.recall("bootloader-first") == roles.BOOTLOADER_WRITTEN
                            or (
                                ctx.recall(roles.START_RECOVERY) == roles.EDL_ONLY
                                and ctx.recall("restore-all") != DEBUG_START
                            )
                        ),
                        where="PICO OS runs; its bootloader may still be the engineering one. " + written,
                    ),
                    Task("restored", "Finish the restore", self.restored, ""),
                ),
            ),
        )

    @staticmethod
    def debug_started(ctx: Context) -> bool:
        """Tell whether this restore wrote PICO OS's system, whose first start is the debug start (debugstart).

        Through overpressure's recovery unless its boot image had none; over EDL when it recorded one.
        """
        route = ctx.recall(roles.START_RECOVERY)
        if route == roles.EDL_ONLY:
            return ctx.recall("restore-all") == DEBUG_START
        return route not in (roles.STOCK_RAN, roles.STOCK_STUCK) and ctx.recall("system") != NO_DEBUG_START

    def restore_everything(self, ctx: Context) -> None:
        """Write the whole backup over EDL, PICO OS's first start a debug start where its boot image has one.

        As through overpressure's recovery (restore_system): PICO OS's first start answers adb by itself, under the
        engineering ABL, whose SELinux lets the owner's USB debugging choice be stored then (cycle.restore_all), and
        the bootloader step writes the backup's boot and ABL back. A boot image without one starts PICO OS the stock
        way, recorded, and the owner turns USB debugging on.

        The headset must be in EDL mode entered afresh, whose first session names its serial. One that still runs an
        earlier session's loader names none (on Linux every later session meets it): the device command writes
        nothing and turns it off (overpressure's device restore-all), and the owner puts it into EDL mode again,
        once. A headset still in EDL mode after a failure stays there, for the owner to read why.
        """
        _path, boot = backups.verified_partition(ctx.settings(Settings).path("backup"), "boot")
        debug = debugstart.supported(boot)
        if not debug:
            ctx.note(texts.NO_DEBUG_START, "warning")
        ctx.remember(DEBUG_START if debug else NO_DEBUG_START)
        self.edl_by_hand(ctx)  # a restore started again after it was turned off
        try:
            self.run_step(ctx, "restore-all")
        except Failed as exc:
            if self.edl_count() == 1:
                raise
            ctx.note(f"{exc} The restore starts again once the headset is in EDL mode.")
            self.edl_by_hand(ctx)
            self.run_step(ctx, "restore-all")

    def restore_system(self, ctx: Context) -> None:
        """Write PICO OS's system back, its first start a debug start where its boot image has one (debugstart).

        A boot image without one (a PICO OS build whose ramdisk has no debug_ramdisk) starts PICO OS the stock way,
        recorded, and its first start then waits for the owner's USB debugging, as after the whole backup over EDL.
        """
        _path, boot = backups.verified_partition(ctx.settings(Settings).path("backup"), "boot")
        if debugstart.supported(boot):
            ctx.remember("")
            self.restore_part("system", "--debug-start")(ctx)
            return
        ctx.note(texts.NO_DEBUG_START, "warning")
        ctx.remember(NO_DEBUG_START)
        self.restore_part("system")(ctx)

    def pico_os_setup(self, ctx: Context) -> None:
        """Wait for PICO OS over adb, then for its check of the MCU (its first start may update it).

        After the debug start adb answers by itself; after the whole backup over EDL the owner turns USB debugging
        on. With the owner's choice (USB_DEBUGGING), USB debugging is then stored for PICO OS's later starts, which
        keeps it on after the restore (debugstart.SWITCH_ON).
        """
        settings = ctx.settings(Settings)
        # adb answers long before PICO OS has started: its framework, which takes the switch, comes later.
        if self.debug_started(ctx):  # it answers by itself: nothing for the owner to do
            self.find(ctx, waiting="PICO OS starts")
            ctx.progress(None, "PICO OS finishes starting")
            until("PICO OS's start", 300, lambda: self.booted(ctx, settings), ctx.clock)
        else:
            self.find(ctx, texts.PICO_OS_SETUP, instruct=True)
            ctx.instruct_until(texts.PICO_OS_SETUP, "PICO OS's start", 300, lambda: self.booted(ctx, settings))
        self.mcu_settled(ctx, settings)
        if ctx.recall("consent") == KEEP_DEBUGGING:
            self.keep_debugging(ctx, settings)

    def consent_restore(self, ctx: Context) -> None:
        """Ask for the restore's one consent, then whether USB debugging stays on in PICO OS (recorded)."""
        ctx.ask(texts.RESTORE_CONSENT)
        keep = ctx.ask(texts.USB_DEBUGGING).get("keep") == "1"
        ctx.remember(KEEP_DEBUGGING if keep else "")

    @staticmethod
    def booted(ctx: Context, settings: Settings) -> str:
        """Return once PICO OS has finished starting (sys.boot_completed); raise while it has not."""
        done = ctx.output(
            [settings.tool("adb"), "-s", settings.adb_serial, "shell", "getprop sys.boot_completed"], 15, check=False
        ).strip()
        if done != "1":
            msg = "PICO OS has not finished starting"
            raise RuntimeError(msg)
        return done

    @staticmethod
    def keep_debugging(ctx: Context, settings: Settings) -> None:
        """Store USB debugging for PICO OS's later starts (debugstart.SWITCH_ON); told when it was not stored."""
        stored = ctx.output(
            [settings.tool("adb"), "-s", settings.adb_serial, "shell", debugstart.SWITCH_ON], 60, check=False
        )
        if debugstart.STORED not in stored.split():
            ctx.note(texts.DEBUGGING_UNSWITCHED, "warning")

    @staticmethod
    def adb_state(ctx: Context, settings: Settings) -> str:
        """Return the headset's adb state once it answers ("device"); raise while it does not."""
        state = ctx.output([settings.tool("adb"), "-s", settings.adb_serial, "get-state"], 15, check=False).strip()
        if state != "device":
            msg = "PICO OS does not answer over adb"
            raise RuntimeError(msg)
        return state

    @staticmethod
    def switch_debugging(ctx: Context, settings: Settings, command: str) -> None:
        """Run PICO OS's USB debugging switch @p command over adb; its own end may cut the connection."""
        ctx.output([settings.tool("adb"), "-s", settings.adb_serial, "shell", command], 60, check=False)

    def restored(self, ctx: Context) -> None:
        """End the restore: USB debugging as the owner chose (off as a fresh PICO OS has it, or kept on)."""
        settings = ctx.settings(Settings)
        try:
            answering = bool(self.adb_state(ctx, settings))
        except RuntimeError:
            answering = False
        if ctx.recall("consent") == KEEP_DEBUGGING:
            if not answering:  # only what went otherwise than chosen: the finished page says the rest
                ctx.note(texts.DEBUGGING_LOST, "warning")
        elif answering and self.debug_started(ctx):
            self.switch_debugging(ctx, settings, debugstart.SWITCH_OFF)

    # -- the upgrade ----------------------------------------------------------------------------
    def plug_in_upgrade(self, ctx: Context) -> None:
        """Ask the owner to plug in the headset with its installed system, unless its own system answers already."""
        if self.link(ctx).answers():
            return
        ctx.ask(texts.UPGRADE_PLUG_IN)

    def upgrade_stages(self) -> tuple[Stage, ...]:
        """Return the upgrade: this computer, this version's boot images, the system built and installed on the headset.

        The kernel and the boot image are made on every upgrade, the system on the headset (its build is
        incremental): only that tells whether this version changed them. The data partition stays.
        """
        computer = self.stages()[0]
        rebuilt = {"kernel", "boot-image"}
        tasks = tuple(
            Task(t.id, t.title, t.run, t.estimate, t.writes, None if t.id in rebuilt else t.done, t.where)
            for t in self.image_tasks(texts.NOTHING_CHANGED + " " + texts.AGAIN)
        )
        system, start = self.install_tasks(
            UPGRADE_ESTIMATE,
            "The headset is in overpressure's recovery; the old system may be replaced already. "
            "Keep the cable in and start the installer again: the install can be repeated.",
        )
        return (
            Stage(
                computer.id,
                computer.title,
                "What the upgrade needs on this computer: the host tools and the packages that changed since the last "
                "install are downloaded, anything else is explained. The headset is not needed.",
                computer.tasks[:1] + computer.tasks[2:],
            ),
            Stage(
                "build",
                "Prepare the upgrade",
                "This version's recovery and boot images, made on this computer in a few minutes from "
                "your backup's boot and recovery partitions; the headset is not needed.",
                tasks,
            ),
            Stage(
                "install",
                "Install the upgrade",
                "overpressure's recovery starts on the headset and builds the new system itself, from public downloads "
                "through this computer's connection; then it starts. Your data stays. "
                + texts.INSTALL_TIME
                + " Keep the cable in.",
                (
                    Task(
                        "plug-in",
                        "Connect the headset",
                        self.plug_in_upgrade,
                        "",
                        where=texts.UNCHANGED,
                        shown=False,
                    ),
                    # This version's recovery goes to recovery first: the install runs in it.
                    self.start_recovery_task(
                        "Update overpressure's recovery",
                        "Your headset is in its bootloader (fastboot) or overpressure's recovery. " + texts.AGAIN,
                    ),
                    system,
                    start,
                ),
            ),
        )

    def image_tasks(self, where: str) -> list[Task]:
        """Return the tasks that make overpressure's recovery and the boot images from the headset's own backup.

        The recovery ramdisk image takes the backup's boot partition, the dev and boot images its recovery: nothing of
        PICO OS's is downloaded. overpressure's recovery runs on Valve's kernel, so the kernel comes first.
        """
        return [
            self.step_task(
                "recovery-ramdisk",
                "Make overpressure's recovery",
                "about 2 min",
                where=where,
                done=self.build_done("recovery-ramdisk"),
            ),
            self.step_task(
                "kernel", "Download Valve's kernel", "about 1 min", where=where, done=self.build_done("kernel")
            ),
            self.step_task(
                "recovery-image",
                "Make the recovery image",
                "about 2 min",
                where=where,
                done=self.build_done("recovery-image"),
            ),
            self.step_task(
                "boot-image",
                "Make the system's boot image",
                "about 1 min",
                where=where,
                done=self.build_done("boot-image"),
            ),
        ]

    def tools_task(self) -> Task:
        """Return the task that downloads this computer's host tools (tools step)."""
        return self.step_task(
            "tools", "Download the host tools", "about 1 min", done=self.tools_there, where=texts.UNCHANGED
        )

    def install_tasks(self, estimate: str, where: str) -> tuple[Task, Task]:
        """Return the install's two halves as tasks: the system built on the headset, then the rest and its start.

        Each runs the install step's dev install with --only (overpressure.recovery.BUILD_ONLY, START_ONLY);
        sending the build stays in the first: its stream feeds the headset's build.
        """

        def half(only: str) -> Callable[[Context], None]:
            def run(ctx: Context) -> None:
                ctx.run([*self.argv(ctx, "install"), "--only", only])

            return run

        writes = self.steps["install"].writes
        return (
            Task("system", "Build the system on the headset", half(recovery.BUILD_ONLY), estimate, writes, where=where),
            Task(
                "install",
                "Install it and start it",
                half(recovery.START_ONLY),
                "about 2 min",
                writes,
                where="The system is built on the headset, which is in overpressure's recovery or starting the "
                "system. Keep the cable in and start the installer again: this can be repeated.",
            ),
        )

    # -- the plan ---------------------------------------------------------------------------------
    def stages(self) -> tuple[Stage, ...]:
        """Return the four stages."""
        prepare_writes = ("stage-abl", "unlock", *(("reset",) if self.factory_reset else ()), "flash")
        prepare = [
            Task(
                "consent",
                "Your consent",
                self.consent,
                done=lambda ctx: self.prepared(ctx) or self.consented(ctx, ("backup", *prepare_writes)),
                where=texts.UNCHANGED,
                shown=False,
            ),
            Task(
                "backup",
                "Back up the headset",
                self.backup,
                "about 5 min",
                done=lambda ctx: self.prepared(ctx) or self.backup_there(ctx),
                where="Your headset may be in EDL mode (its lenses stay dark); nothing was written to it. Keep "
                "the cable in and start the installer again: it goes on from there. To return to PICO OS "
                "instead, hold the power button for about 10 s.",
            ),
            Task(
                "stock-check",
                "Compare the backup with PICO's build",
                self.stock_check,
                "under a minute",
                done=self.prepared,
                where=texts.UNCHANGED,
            ),
            Task(
                "stage-abl",
                "Write the engineering bootloader",
                self.stage_abl,
                "about 5 min",
                writes=True,
                done=self.prepared_or("stage-abl"),
                where="Your headset may be in EDL mode with the engineering bootloader not or only partly "
                "written, or in its bootloader (fastboot). Keep the cable in and start the installer again; if it "
                "fails again, get help: your backup holds the stock bootloader.",
            ),
            Task(
                "unlock",
                "Unlock the bootloader",
                self.unlock,
                "about 2 min",
                writes=True,
                done=self.prepared_or("unlock"),
                where="Your headset is in its bootloader (fastboot) or in PICO OS. Keep the cable in and start "
                "the installer again: the unlock can be repeated.",
            ),
        ]
        if self.factory_reset:
            prepare.append(
                Task(
                    "reset",
                    "Reset PICO OS",
                    self.reset,
                    "about 10 min",
                    done=self.prepared_or("reset"),
                    where=texts.NOTHING_CHANGED + " " + texts.AGAIN,
                )
            )
        recovery_where = (
            "Your headset is in its bootloader (fastboot) or starting overpressure's recovery. Keep the cable "
            "in and start the installer again."
        )
        # The images take the backup's boot and recovery; the headset waits in fastboot or PICO OS meanwhile.
        prepare += self.image_tasks(
            "Your headset is unlocked and waits in its bootloader (fastboot) or in PICO OS. Keep the cable in and "
            "start the installer again: it goes on from there."
        )
        prepare.append(self.start_recovery_task("Start overpressure's recovery", recovery_where))
        installed_where = "The system is installed. Keep the cable in and start the installer again."
        return (
            Stage(
                "computer",
                "Check this computer",
                "What the install needs on this computer: the host tools, the unlock files and every package the "
                "system is built from are downloaded (about 2.6 GB), anything else is explained. The headset is not "
                "needed.",
                (
                    self.tools_task(),
                    self.step_task(
                        "unlock-files",
                        "Download the unlock files",
                        "about 2 min",
                        done=self.unlock_files_there,
                        where=texts.UNCHANGED,
                    ),
                    Task(
                        "doctor",
                        "Check the rest of this computer",
                        self.check_computer,
                        "under a minute",
                        where=texts.UNCHANGED,
                    ),
                    # Before anything is written: a connection that drops now changes nothing on the headset.
                    Task(
                        "prefetch",
                        "Download the system's packages",
                        self.prefetch,
                        "about 10 min",
                        where=texts.UNCHANGED,
                    ),
                ),
            ),
            Stage(
                "connect",
                "Connect your headset",
                "Turn on developer mode and USB debugging, then plug the headset in. The installer finds it and "
                "checks that the install has run on a headset like it. Nothing is written to it. A headset this "
                "computer prepared already, in overpressure's recovery, goes on with the install.",
                (
                    Task(
                        "find",
                        "Find the headset",
                        self.find,
                        "a few seconds",
                        done=self.prepared_or("find"),
                        where=texts.UNCHANGED,
                    ),
                    Task(
                        "identity",
                        "Check the headset, its firmware and its panel",
                        self.check_headset,
                        "a few seconds",
                        done=self.prepared_or("identity"),
                        where=texts.UNCHANGED,
                    ),
                ),
            ),
            Stage(
                "prepare",
                "Prepare your headset",
                "Erases the headset: a backup of its storage to this computer first, your way back to PICO OS; "
                "then the engineering bootloader, the unlock and overpressure's recovery, made here from the "
                "backup's own boot and recovery partitions.",
                tuple(prepare),
            ),
            Stage(
                "install",
                "Install",
                "Wi-Fi and your SSH key if you like; then the headset builds the system itself, from public "
                "downloads through this computer's connection, and it starts. "
                + texts.INSTALL_TIME
                + " Keep the cable in.",
                (
                    Task("wifi", "Wi-Fi", self.wifi, "", where=texts.IN_RECOVERY, shown=False),
                    Task("ssh-key", "Your SSH key", self.ssh_key, "", where=texts.IN_RECOVERY, shown=False),
                    *self.install_tasks(
                        INSTALL_ESTIMATE,
                        "The headset is in overpressure's recovery; PICO OS's system may be gone already. "
                        "Keep the cable in and start the installer again: the install can be repeated.",
                    ),
                    Task(
                        "wifi-profile",
                        "Set up Wi-Fi",
                        self.wifi_profile,
                        "a few seconds",
                        writes=True,
                        where=installed_where,
                    ),
                ),
            ),
        )


def build_version(fingerprint: str) -> str:
    """Return the PICO OS version a build fingerprint names (Pico/PRODUCT/DEVICE:10/VERSION/...), else the whole."""
    parts = fingerprint.split("/")
    return parts[3] if len(parts) > 3 else fingerprint  # noqa: PLR2004  # the version's place in a fingerprint


def file_sha256(path: Path) -> str:
    """Return a file's SHA-256, empty when it is not there or empty."""
    return backups.digest(path)["sha256"] if path.is_file() and path.stat().st_size else ""
