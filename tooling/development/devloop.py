# SPDX-License-Identifier: Unlicense
"""Development loop on a headset in development mode.

The headset stays in development mode between tasks: the engineering ABL, the dev image as the
overpressure's recovery in recovery, and the installed system on Valve's kernel in boot, super and
userdata. Each attempt goes into overpressure's recovery, installs and runs the acceptance
runner's stage-2 checks on the installed system; nothing is restored when a task ends. The
device-side deadlines return overpressure's recovery to fastboot, where "dev reboot" picks it
up. "dev restore", then "overpressure cycle --restore-only", return it to stock.
Settings come from .env (devices/phoenix/tooling/localconfig.py); the SSH key, images and check
results live in out/dev/.

  overpressure dev stage-abl         engineering ABL through EDL, then PICO OS
  overpressure dev image             in out/dev/: the dev image for recovery (the recovery on Valve's
                                               kernel) and the runner's boot image (the recovery on the stock kernel)
  overpressure dev boot-image        the installed system's boot image, out/kernel/valve-boot.img
  overpressure dev flash             write the dev image to recovery (fastboot) and start it
  overpressure dev connect           recovery login
  overpressure dev recovery          into overpressure's recovery, until dev normal
  overpressure dev install           the headset builds its system and installs it: boot, super, data;
                                               starts it (--packages DIR: with its changed recipes from that
                                               checkout of overpressure/packages); without --boot, the pinned
                                               kernel's boot image, fetched and made again where out/kernel differs
  overpressure dev normal            from overpressure's recovery into the installed system
  overpressure dev installed         connect to the running installed system
  overpressure dev check             the acceptance checks on the installed system
  overpressure dev release-check     the automated part of docs/develop/releasing.md#release-checklist
  overpressure dev support-bundle    logs for a bug report, identifiers masked
  overpressure dev ssh COMMAND...    run a command on the headset
  overpressure dev reboot            what misc and boot select, also from fastboot
  overpressure dev edl               into EDL mode from PICO OS, the recovery or the installed system
  overpressure dev restore           leave development mode: PICO OS from the backup
  overpressure dev restore-partition PARTITION   one partition from the backup
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from devices.phoenix.tooling import FASTBOOT_MODE, GADGET, HOST, USB_MODES, VALUES, localconfig, prefetch
from devices.phoenix.tooling import kernel as pinned_kernel
from devices.phoenix.tooling.development import boot_images
from devices.phoenix.tooling.stock import debugstart, stockfiles
from overpressure.api.v2 import (
    REPO,
    acceptance,
    contract,
    devcli,
    process,
    qualcomm,
    recovery,
    usblink,
)
from overpressure.api.v2 import (
    backup as backups,
)
from overpressure.api.v2.headset import FLAVOURS, manifest
from overpressure.api.v2.process import run

from . import device
from . import hardware_test as hw
from .cycle import Headset

if TYPE_CHECKING:
    from collections.abc import Callable

    from overpressure.api.v2.process import Timing

T = TypeVar("T")
ROOT = REPO
WORK = ROOT / "out" / "dev"
RUN_ID = "dev-loop"
#: Boot images the dev loop writes through fastboot: the dev image to recovery, stock boot back.
BOOT_PARTITIONS = ("boot", "recovery")
#: Partitions "dev restore-partition" writes back from the backup through fastboot.
RESTORABLE = ("boot", "recovery", "misc")
#: The parts of an installed system's restore, in order ("dev restore --only"), and the backup's images each writes.
RESTORE_PARTS = ("system", "data", "recovery")
RESTORE_IMAGES = {"system": ("super", "boot"), "data": (), "recovery": ("recovery",)}
#: Where the headset builds its own system: its data partition's /var/tmp (build_on_headset).
HEADSET_BUILD = "var/tmp/pico4-build"
#: What the headset's build reads, by its path there: overpressure's package (elfdeps) and pyproject.toml, then this
#: headset's sources, userspace definition (its build hooks with it), the recovery values it shares, prebuilt helpers
#: and version.
BUILD_TREE = (
    "pyproject.toml",
    "overpressure",
    "devices/phoenix/src",
    "devices/phoenix/userspace",
    "devices/phoenix/initramfs/etc/overpressure",  # the values the runtime sources, also in the image
    "devices/phoenix/prebuilt",
    "devices/phoenix/headset.json",
    "devices/phoenix/kernel.json",  # the kernel's tag, which the image's version file names
    "devices/phoenix/boot.json",  # the boot image's recipe: an update's install makes the boot image with it
)


#: This headset's folder: a development checkout (its own Git) or a downloaded release (headset.json).
HERE = Path(__file__).resolve().parents[2]


def boot_image_of(image: Path, commit: str, recovery: Path) -> bool:
    """Tell whether @p image is the installed system's boot image of the kernel at @p commit, made after its inputs.

    Its record (IMAGE.json, which boot_images.py writes) names the kernel's banner, whose "#" names the commit; the
    image must be newer than the kernel beside it and the dev image @p recovery, as the installer's step asks.
    """
    try:
        record = json.loads(image.with_name(image.name + ".json").read_text(encoding="utf-8"))
        made = image.stat().st_mtime
        inputs = max((image.parent / "Image.gz").stat().st_mtime, recovery.stat().st_mtime)
    except (OSError, ValueError):
        return False
    banner = str((record.get("build_info") or {}).get("kernel", ""))
    return f" #{commit[:12]} " in banner and made >= inputs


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


#: A release boots to the graphical target within this (docs/develop/releasing.md#release-checklist; 10 to 11 s
#: measured).
MAX_BOOT_SECONDS = 13.0
#: pico4-suspend-check's result on the headset; SSH over USB drops at the wake, so the check runs detached.
SUSPEND_RESULT = "/run/pico4-suspend-check.json"
#: The check takes about a minute (two tones, a 20 s suspend); the link comes back within seconds.
SUSPEND_DEADLINE_SECONDS = 240
#: The still gate runs on a session that has been up this long (docs/develop/releasing.md#release-checklist): the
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


#: The PICO 4's names for overpressure's recovery client: earlier recoveries know pico4-install.
PROFILE = recovery.Profile(
    stock=VALUES["OP_STOCK"],
    image_prefix=VALUES["OP_IMAGE_PREFIX"],
    headset_dir=VALUES["OP_HEADSET_DIR"],
    build_tree=BUILD_TREE,
    host=HOST,
    installer="pico4-install",
    reboot=VALUES["OP_REBOOT"],
    data_label=VALUES["OP_DATA_LABEL"],
    run_id=RUN_ID,
)


class Dev(Headset, recovery.QualcommRecovery[localconfig.Settings]):
    """The development loop's steps on a headset in development mode, on overpressure's recovery client."""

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
    LINK_WAITS = frozenset({"recovery SSH", "installed system", "the recovery or the installed system"})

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

    # -- the PICO 4's answers to overpressure's recovery client ------------------------------
    def same_headset(self, serial: str) -> bool:
        """Tell whether the SoC serial the installed system shows is this headset's (its identity's chip ID)."""
        return qualcomm.chip_id(serial) == self.identity()["chip_id"]

    def partition_size(self, name: str) -> int:
        """Return the size of partition @p name, from the backup's partition tables."""
        return qualcomm.partition_size(self.s.path("backup"), name)

    def before_leaving_stock(self) -> None:
        """Wait until PICO OS is through with the lens and fan MCU before it restarts into the bootloader."""
        device.wait_mcu(self.s.tool("adb"), self.s.adb_serial, self.run, self.clock)

    def check_before_install(self) -> None:
        """Refuse a display panel Valve's kernel does not drive, by the running recovery's command line."""
        device.check_panel(self.ssh("cat /proc/cmdline", 10))

    def installed_started(self) -> None:
        """Record dev check's state: the build the running system was made from, by its manifest on this PC.

        The image names its build (usr/share/pico4/userspace-build.sha256: its manifest's hash), and the install
        keeps that manifest in out/headset.
        """
        build = self.ssh("cat /usr/share/pico4/userspace-build.sha256", 10).strip()
        found = next(
            (m for m in sorted(self.out.glob("*/pico4-userspace.manifest.json")) if acceptance.build_id(m) == build),
            None,
        )
        if found is not None:
            state = acceptance.userspace_state(found)
            state["installed"] = True
            state["booted"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
            (self.work / "state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(f"installed system running (build {build[:12]})")

    def build_epoch(self) -> int:
        """Return this headset's commit's time (source_date_epoch)."""
        return source_date_epoch()

    def build_commit(self) -> str:
        """Return this headset's commit (source_commit)."""
        return source_commit()

    def authorize_fastboot(self) -> None:
        """Send the engineering ABL's per-session authorization for a write, as the acceptance runner does."""
        self.fastboot("oem", device.unlock_token(self.identity()["chip_id"]), "unlock")

    def recovery_ramdisk_image(self) -> Path:
        """Return the recovery ramdisk image of the firmware in .env (overpressure build)."""
        return ROOT / "out" / f"pico4-recovery-{self.s.firmware}.img"

    def with_kernel(self, recovery: bytes, stock_path: Path) -> bytes:
        """Return the recovery image on Valve's kernel, as the installed system runs (boot_images.py).

        The same kernel for the headset's build wherever it runs, the fan's MCU driver, Windows 11's own NCM driver.
        The stock kernel stays in dev-boot.img for the acceptance runner.
        """
        kernel = self.work.parent / "kernel"
        if not (kernel / "Image.gz").exists():
            msg = f"missing {kernel / 'Image.gz'}: run overpressure kernel fetch"
            raise ValueError(msg)
        base = self.work / "dev-recovery-stock-kernel.img"
        base.write_bytes(recovery)
        try:
            return boot_images.build(kernel, stock_path, base)
        finally:
            base.unlink()

    def kernel_record(self) -> dict[str, str]:
        """Return the recovery image's kernel for its record: Valve's."""
        return {"recovery_kernel": "valve"}

    def headset_folder(self) -> Path:
        """Return this headset's folder (HERE)."""
        return HERE

    def prefetch_cache(self) -> Path:
        """Return the PICO 4's downloads on this computer (tooling/prefetch.py)."""
        return prefetch.CACHE

    def stock_recovery(self) -> tuple[Path, bytes]:
        """Return the headset's stock recovery partition image from its EDL backup, checked against the manifest."""
        folder = self.s.path("backup")
        if not (folder / "manifest.json").is_file():
            msg = backups.missing(folder, "the boot images are made from it") + " Or name it in .env (PICO4_BACKUP)."
            raise ValueError(msg)
        return backups.verified_partition(folder, "recovery")

    def prepare_stock(self) -> str:
        """Make the archive of PICO OS's files from the headset's own backup; return its manifest's SHA-256.

        The install makes it before anything is written: a backup whose files cannot be read (a PICO OS
        build whose libraries are not known) stops the install while the headset is still as it was.
        """
        archive = self.work / "stock-files.tar.gz"
        return stockfiles.manifest_sha256(
            stockfiles.from_backup(self.s.path("backup"), archive, log=lambda _line: None)
        )

    def first_start_boot(self, stock: Path) -> Path:
        """Return PICO OS's debug start after a restore (tooling/stock/debugstart.py), made from the backup's boot.

        The restore's bootloader step writes @p stock back (cycle --restore-only).
        """
        return debugstart.build(self.s.path("backup"), stock, self.work / debugstart.IMAGE)

    def authenticate(self) -> None:
        """Refuse an SSH endpoint that is not this headset's dev image; mark the recovery authenticated."""
        if not acceptance.proven(self.ssh(acceptance.PROOF_COMMAND, 10), RUN_ID, self.identity()["chip_id"]):
            msg = "the SSH endpoint is not this headset's dev image"
            raise RuntimeError(msg)
        self.ssh(f"touch {contract.TEST_AUTHENTICATED}", 10)

    def boot_build_info(self) -> dict:
        """Return the build information of the running boot image: the record whose kernel runs.

        The installed system's boot image, or a one-shot test image (out/kernel/*.img.json, which
        boot_images.py writes). Without a matching record, the running kernel's release alone.
        """
        release = self.ssh("uname -r", 10).strip()
        for record in sorted((self.work.parent / "kernel").glob("*.img.json")):
            info = json.loads(record.read_text(encoding="utf-8")).get("build_info") or {}
            if info.get("boot") == "direct" and info.get("kernel", "").startswith(f"Linux version {release} "):
                return info
        return {"kernel": f"Linux version {release} "}

    def install(  # noqa: PLR0913  # the install's options, keyword-only
        self,
        *,
        format_data: bool = False,
        boot: Path | None = None,
        packages: Path | None = None,
        send_downloads: bool = True,
        only: str = "",
        flavour: str = "",
    ) -> None:
        """Install as overpressure's dev loop does; without @p boot, the pinned kernel's boot image (pinned_boot_image).

        An install once wrote the kernel out/kernel held before the pin moved, while the system named the new pin.
        """
        super().install(
            format_data=format_data,
            boot=boot or self.pinned_boot_image(),
            packages=packages,
            send_downloads=send_downloads,
            only=only,
            flavour=flavour,
        )

    def pinned_boot_image(self) -> Path:
        """Return out/kernel/valve-boot.img of kernel.json's kernel, made again unless it is that kernel's.

        The pinned release's files are fetched where out/kernel's differ; boot_image_of tells the image's kernel.
        """
        folder = self.work.parent / "kernel"
        pin = pinned_kernel.release()
        pinned_kernel.fetch(folder, pin)
        image = folder / "valve-boot.img"
        if not boot_image_of(image, pin.commit, self.work / "dev-recovery.img"):
            print(f"{image.name}: made again for {pin.tag}", flush=True)
            self.boot_image()
        return image

    def boot_image(self) -> Path:
        """Build the installed system's boot image from what the steps before made (docs/internals/installed-system.md).

        Valve's kernel, its device tree and the command line that starts the system image in super:
        no recovery, no keys and no firmware (the system image holds them).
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
        code = boot_images.main(
            ["--direct", "--boot", str(kernel), str(stock), str(self.work / "dev-recovery.img"), str(out)]
        )
        if code:
            msg = "the boot image failed"
            raise RuntimeError(msg)
        return out

    def release_check(self, *, attended: bool = False) -> int:
        """Run the release checklist's automated checks, with a session up (docs/develop/releasing.md).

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
        print("The worn checks stay yours: docs/develop/releasing.md#release-checklist")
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
        """Run pico4-suspend-check detached and wait for its result file (docs/develop/hardware-testing.md).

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


#: The command line's help: this module's own words.
DESCRIPTION = __doc__


class Commands(devcli.DevCommands):
    """The PICO 4's development loop: overpressure's commands and its own (the engineering ABL, its checks)."""

    description = DESCRIPTION

    def make(self) -> Dev:
        """Return the dev loop on the headset .env names."""
        return Dev(localconfig.load())

    def add_own(self, sub: argparse._SubParsersAction) -> None:
        """Add the engineering ABL, the checks, the boot image, the release check, the logs and the downloads."""
        sub.add_parser("stage-abl")
        check = sub.add_parser("check")
        check.add_argument(
            "--installer",
            action="store_true",
            help="the installer's check: controllers SteamVR does not see, missed performance limits and a headset "
            "that moved during the IMU check only warn",
        )
        check.add_argument(
            "--part",
            choices=DevChecks.PARTS,
            default="",
            help="one part only: the system, the head IMU or Valve's session",
        )
        sub.add_parser(
            "boot-image", help="out/kernel/valve-boot.img from out/kernel, out/dev and the backup's recovery"
        )
        release = sub.add_parser(
            "release-check", help="the automated part of the release checklist (docs/develop/releasing.md)"
        )
        release.add_argument("--attended", action="store_true", help="also what needs someone near: tones, a suspend")
        bundle = sub.add_parser("support-bundle", help="logs for a bug report, identifiers masked, into out/support")
        bundle.add_argument("--output", type=Path)
        fetch = sub.add_parser("prefetch", help="what the headset's build downloads, into cache/headset/phoenix first")
        fetch.add_argument(
            "--flavour",
            choices=sorted(k for k, f in FLAVOURS.items() if f.available),
            help="the system the build makes (default: the one this computer installed last, else steamos)",
        )

    def before_headset(self, args: argparse.Namespace) -> int | None:
        """Fetch the downloads before the install touches the headset: no headset needed."""
        if args.command != "prefetch":
            return None
        try:
            prefetch.prefetcher(args.flavour or recovery.installed_flavour(WORK)).run()
        except (ValueError, OSError) as exc:
            print(f"error: {exc}; nothing on the headset changed", file=sys.stderr)
            return 1
        return 0

    def run_own(self, dev: recovery.Recovery, args: argparse.Namespace) -> int | None:  # noqa: PLR0911  # one per command
        """Run the PICO 4's own commands."""
        if not isinstance(dev, Dev):
            return None
        if args.command == "stage-abl":
            folder = WORK / ("stage-abl-" + dt.datetime.now(dt.UTC).astimezone().strftime("%Y%m%d-%H%M%S"))
            folder.mkdir(parents=True)
            Headset(dev.s, folder).stage_abl()
            return 0
        if args.command == "check":
            return dev.check(installer=args.installer, part=args.part)
        if args.command == "boot-image":
            print(dev.boot_image())
            return 0
        if args.command == "release-check":
            return dev.release_check(attended=args.attended)
        if args.command == "support-bundle":
            print(dev.support_bundle(args.output))
            return 0
        return None


main = Commands().main
