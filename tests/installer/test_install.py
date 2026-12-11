# SPDX-License-Identifier: Unlicense
"""The PICO 4's installer plan against fakes: tasks, done checks, serials, refusals and the Wi-Fi secret."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar
from unittest import mock

from devices.phoenix.tests.stock.test_debugstart import stock_boot
from devices.phoenix.tooling import HEADSET, localconfig
from devices.phoenix.tooling import doctor as checks
from devices.phoenix.tooling.development import devloop
from devices.phoenix.tooling.installer import install as plan
from devices.phoenix.tooling.installer import texts
from devices.phoenix.tooling.stock import debugstart
from overpressure.api.v2 import backup as backups
from overpressure.api.v2 import doctor, recovery, roles, stockcheck, tools, usbaccess, wifi
from overpressure.api.v2.doctor import Check
from overpressure.api.v2.headset import BackupSet
from overpressure.api.v2.install import Ask, Context, Engine, Failed, Stage, Task
from overpressure.api.v2.process import until

if TYPE_CHECKING:
    from collections.abc import Callable

#: Made-up values: no real headset's.
ADB, FASTBOOT, EDL = "ADBFAKE1", "FBFAKE1", "0A1B2C3D"
PASSWORD = "correct horse battery"  # noqa: S105  # a made-up secret the tests look for
FINGERPRINT = "Pico/Phoenix_ovs/PICOA8110:10/{}/test:user/dev-keys"
SHARP = "console=ttyMSM0 msm_drm.dsi_display0=qcom,mdss_dsi_sharp_ls026b3sa_2160_video: other=1"
INNOLUX = "msm_drm.dsi_display0=qcom,mdss_dsi_nt57900_innolux_2160_video:"
PRINTGPT = f"""[INFO]  Serial Number: {EDL}
[INFO]  --- GPT Header LUN 0 ---
[INFO]  --- Partitions LUN 0 ---
[INFO]  --- GPT Header LUN 1 ---
[INFO]  --- Partitions LUN 1 ---
[INFO]  --- GPT Header LUN 2 ---
"""


def edl_by_hand(edl: list[int]) -> Callable[..., object]:
    """Return a context's instruct_until that has the owner put the headset in EDL mode, then waits for it."""

    def instruct(ask: Ask, _what: str, _seconds: float, operation: Callable[[], object]) -> object:
        if ask.id == "edl":
            edl[0] = 1
        return operation()

    return instruct


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Recorder:
    def __init__(self, answers: dict[str, dict]):
        self.events: list[dict] = []
        self.answers = answers

    def start(self, stop: Callable[[], None]) -> None:
        pass

    def emit(self, event: dict) -> None:
        self.events.append(event)

    def answer(self, ask: Ask) -> dict | None:
        answer = self.answers.get(ask.id)
        if isinstance(answer, list):  # one answer per ask, then none (declined)
            return answer.pop(0) if answer else None
        return answer

    def finished(self):
        return next(e for e in self.events if e["event"] == "finished")


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        patcher = mock.patch.object(tools, "CACHE", self.root / "cache" / "tools")
        patcher.start()
        self.addCleanup(patcher.stop)
        # The installer's own waits for the headset (into fastboot, overpressure's recovery's login) on a stand-in.
        patcher = mock.patch.object(plan, "AskingDev")
        self.dev = patcher.start()
        self.addCleanup(patcher.stop)
        self.dev.return_value.other_abl_in_fastboot.return_value = False  # PICO OS, not its bootloader
        self.env = self.root / ".env"
        self.identity = self.root / "backup" / "device.json"
        self.backup = self.root / "backup" / "stock"
        self.env.write_text(
            "\n".join(
                [
                    f"PICO4_IDENTITY={self.identity.as_posix()}",
                    f"PICO4_BACKUP={self.backup.as_posix()}",
                    f"PICO4_LOADER={(self.root / 'firehose.elf').as_posix()}",
                    f"PICO4_ENGINEERING_ABL={(self.root / 'abl.elf').as_posix()}",
                    f"PICO4_EDL={(self.root / 'edl-ng').as_posix()}",
                    f"PICO4_PLATFORM_TOOLS={(self.root / 'pt').as_posix()}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        mine = {k: v for k, v in os.environ.items() if not k.startswith("PICO4_")}  # .env's, not this host's
        environ = mock.patch.dict(os.environ, mine, clear=True)
        environ.start()
        self.addCleanup(environ.stop)
        self.version = "5.13.7"
        self.model = "PICO 4"
        self.cmdline = SHARP
        self.mcu = ["1\n"]  # PICO OS's answers to the MCU probe, the last one repeated
        self.running: str | None = None  # the PICO OS version the headset runs now; None: it does not answer that
        self.edl = 0
        self.restarting: list[int] = []  # the EDL count's next answers while a restart into EDL runs
        self.fastboot = False
        self.spawned: list[tuple[list[str], bytes | None, bool]] = []
        self.captured: list[list[str]] = []
        self.checks: list[Check] = []
        self.plan = plan.Plan(
            HEADSET,
            root=self.root,
            work=self.root / "out" / "dev",
            computer=lambda: self.checks,
            edl_count=lambda: self.restarting.pop(0) if self.restarting else self.edl,
        )
        self.leftovers: list[int] = []  # what a broken session's loader still sends
        self.plan.stale_reader = lambda: self.leftovers.pop(0) if self.leftovers else 0

    # -- the fakes -----------------------------------------------------------------------------
    def spawn(self, argv: list[str], stdin: bytes | None, writes: bool, line: Callable[[str], None]) -> int:  # noqa: FBT001  # the Spawn signature
        self.spawned.append((argv, stdin, writes))
        if "probe" in argv:
            output = Path(argv[argv.index("--output") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "schema": 1,
                "serial": argv[argv.index("--serial") + 1],
                "fingerprint": FINGERPRINT.format(self.version),
                "oem_state": "true",
                "chip_id": 1234567,
                "model": self.model,
                "ddr_type": "DDR4",
            }
            output.write_text(json.dumps(record), encoding="utf-8")
        line("ok")
        return 0

    def capture(self, argv: list[str], _timeout: float) -> tuple[int, str]:  # noqa: C901, PLR0911  # one answer per command
        self.captured.append(argv)
        text = " ".join([Path(argv[0]).stem, *argv[1:]])
        if text == "adb devices":
            return 0, f"List of devices attached\n{ADB}\tdevice\n"
        if "cat /proc/cmdline" in text:
            return 0, self.cmdline
        if "getprop sys.pxr.init.status" in text:
            return 0, self.mcu.pop(0) if len(self.mcu) > 1 else self.mcu[0]
        if text.endswith("reboot edl"):
            self.edl = 1
            return 0, ""
        if "reset --mode Edl" in text:
            self.restarting = [1, 1, 1, 0, 0]  # still there a while, then gone, then back (as the PICO 4)
            return 0, ""
        if "reset --mode Reset" in text:  # out of EDL, into PICO OS
            self.edl = 0
            return 0, ""
        if text.endswith("shell getprop ro.build.fingerprint"):  # not the boot check, which asks for it too
            return 0, FINGERPRINT.format(self.running) if self.running else ""
        if "getprop sys.boot_completed" in text:
            return 0, "1\nPico/Phoenix_ovs/PICOA8110:10/5.13.7/x:user/dev-keys"
        if "printgpt" in text:
            return 0, PRINTGPT
        if text.endswith("reboot bootloader"):
            self.fastboot = True
            return 0, ""
        if text == "fastboot devices":
            return 0, f"{FASTBOOT}\tfastboot\n" if self.fastboot else ""
        return 0, ""

    def run_stages(self, ids: tuple[str, ...], answers: dict[str, dict], workflow: str = "install") -> Recorder:
        plans = {"install": self.plan.stages, "check": self.plan.check_stages}
        stages = [s for s in plans[workflow]() if s.id in ids]
        ui = Recorder(answers)
        engine = Engine(
            HEADSET.info,
            stages,
            ui,
            root=self.root / "out" / "install",
            env=self.env,
            spawn=self.spawn,
            capture=self.capture,
            clock=FakeClock(),
        )
        engine.run()
        return ui

    def ctx(self) -> Context:
        engine = Engine(HEADSET.info, (), Recorder({}), root=self.root / "out" / "install", env=self.env)
        task = Task("t", "T", lambda _ctx: None)
        return Context(engine, Stage("s", "S", "", (task,)), task)

    def settings(self) -> localconfig.Settings:
        return localconfig.load(self.env, {})

    def commands(self) -> list[str]:
        return [" ".join(argv[argv.index("phoenix") + 1 :][:2]) for argv, _, _ in self.spawned if "phoenix" in argv]

    @staticmethod
    def yes(*ids: str) -> dict[str, dict]:
        return {i: {"answer": i, "accepted": True, "values": {}} for i in ids}

    def stock_backup(self, partitions: dict[str, bytes]) -> tuple[Context, Recorder]:
        """Save an identity and a backup of @p partitions; return a stock check's context and what it showed."""
        self.backup.mkdir(parents=True, exist_ok=True)
        record = {"schema": 1, "serial": ADB, "fingerprint": FINGERPRINT.format("5.13.7"), "oem_state": "true"}
        record |= {"chip_id": 1234567, "model": "PICO 4", "ddr_type": "DDR4"}
        self.identity.write_text(json.dumps(record), encoding="utf-8")
        for name, data in partitions.items():
            (self.backup / name).parent.mkdir(parents=True, exist_ok=True)
            (self.backup / name).write_bytes(data)
        files = {name: backups.digest(self.backup / name) for name in partitions}
        (self.backup / "manifest.json").write_text(json.dumps({"schema": 1, "files": files}), encoding="utf-8")
        ui = Recorder({})
        engine = Engine(HEADSET.info, (), ui, root=self.root / "out" / "install", env=self.env)
        self.addCleanup(engine.close_logs)
        task = Task("stock-check", "T", lambda _ctx: None)
        return Context(engine, Stage("prepare", "S", "", (task,)), task), ui

    @staticmethod
    def shown(ui: Recorder, event: str) -> list:
        return [(e["level"], e["text"]) if event == "note" else e["line"] for e in ui.events if e["event"] == event]

    # -- the tests -------------------------------------------------------------------------------
    def test_the_stages_and_their_tasks(self):
        stages = self.plan.stages()
        self.assertEqual([s.id for s in stages], ["computer", "connect", "prepare", "install"])
        images = ["recovery-ramdisk", "kernel", "recovery-image", "boot-image"]
        self.assertEqual(
            [[t.id for t in s.tasks] for s in stages],
            [
                # Everything the headset's build downloads, before the headset is needed (#133).
                ["tools", "unlock-files", "doctor", "prefetch"],
                ["find", "identity"],
                # The images take the backup's boot and recovery: after the backup, before the flash.
                ["consent", "backup", "stock-check", "stage-abl", "unlock", *images, "flash"],
                # The install's two halves; the checks are a workflow of their own, which the finished page offers.
                ["wifi", "ssh-key", "system", "install", "wifi-profile"],
            ],
        )
        # Two levels only: no task of parts. What the window asks before the start has no row.
        self.assertFalse([t.id for s in stages for t in s.tasks if t.parts])
        self.assertEqual([t.id for s in stages for t in s.tasks if not t.shown], ["consent", "wifi", "ssh-key"])
        writes = [t.id for s in stages for t in s.tasks if t.writes]
        self.assertEqual(writes, ["stage-abl", "unlock", "flash", "system", "install", "wifi-profile"])
        self.assertTrue(all(t.done is not None for t in stages[2].tasks if t.id in images))
        self.assertTrue(all(t.where for s in stages[1:] for t in s.tasks))
        reset = plan.Plan(HEADSET, factory_reset=True).stages()[2]
        self.assertEqual([t.id for t in reset.tasks][4:6], ["unlock", "reset"])
        self.assertTrue(HEADSET.install_plan())

    def test_a_headset_prepared_already_goes_on_with_the_install_without_pico_os(self):
        # Its progress is gone (a new release of this tooling starts over), and the headset is in this computer's
        # overpressure's recovery: PICO OS may be gone, so nothing may wait for it or write the bootloader again.
        self.dev.return_value.recovery_running.return_value = True
        self.dev.return_value.holds_dev_image.return_value = True
        ui = self.run_stages(("connect", "prepare"), {})
        self.assertEqual(ui.finished()["status"], "done")
        self.assertFalse([e for e in ui.events if e["event"] == "ask"])
        self.assertFalse([argv for argv in self.captured if Path(argv[0]).stem in ("adb", "fastboot")])
        # Only the images are made (here, on this computer): nothing reads the headset over EDL or writes to it.
        self.assertEqual(self.commands(), ["build --firmware", "kernel fetch", "dev image", "dev boot-image"])
        skipped = {e["task"] for e in ui.events if e["event"] == "task" and e.get("status") == "skipped"}
        self.assertLessEqual({"find", "identity", "backup", "stage-abl", "unlock", "flash"}, skipped)
        # The consent has no row: no event of it reaches the window.
        self.assertNotIn("consent", {e.get("task") for e in ui.events if e["event"] in ("task", "progress")})

    def test_a_run_that_stopped_after_the_unlock_goes_on_from_there(self):
        # overpressure's recovery does not answer yet: what the stopped run did stays done. Before, prepared alone
        # was the done check, so a rerun waited for PICO OS again (the headset sits in fastboot), asked the consent
        # again and wrote the engineering bootloader and the unlock once more.
        self.dev.return_value.recovery_running.return_value = False
        self.dev.return_value.holds_dev_image.return_value = False
        spawn = self.spawn

        def kernel_fails(argv: list[str], stdin: bytes | None, writes: bool, line: Callable[[str], None]) -> int:  # noqa: FBT001  # the Spawn signature
            return 1 if "kernel" in argv and "fetch" in argv else spawn(argv, stdin, writes, line)

        self.spawn = kernel_fails  # the stopped run's spawn
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual((ui.finished()["status"], ui.finished()["task"]), ("failed", "kernel"))
        self.spawn = spawn  # the next run's
        self.spawned.clear()
        self.plan = plan.Plan(
            HEADSET, root=self.root, work=self.root / "out" / "dev", computer=lambda: self.checks, edl_count=lambda: 0
        )
        with mock.patch.object(self.plan, "backup_there", return_value=True):  # the stopped run's backup is there
            ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        ran = [e["task"] for e in ui.events if e["event"] == "task" and e.get("status") == "running"]
        self.assertFalse({"find", "identity", "backup", "stage-abl", "unlock"} & set(ran), ran)
        # No plug-in: the headset was found. The consent again, as it covers the flash still to come (and, the
        # removed task gone from what it covers, no more once the flash is done).
        self.assertEqual([e["id"] for e in ui.events if e["event"] == "ask"], ["consent"])
        self.assertNotIn("dev stage-abl", self.commands())
        # Every write it covers done: no consent any more (it named a task the install no longer has).
        with mock.patch.object(self.plan, "backup_there", return_value=True):
            ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual([e["id"] for e in ui.events if e["event"] == "ask"], [])

    def test_a_prepared_headset_with_an_earlier_recovery_system_gets_this_one(self):
        # The images were made anew: recovery's earlier one would be refused by the install, so the flash runs.
        self.dev.return_value.recovery_running.return_value = True
        self.dev.return_value.holds_dev_image.return_value = False
        ui = self.run_stages(("connect", "prepare"), {})
        self.assertEqual(ui.finished()["status"], "done")
        self.assertFalse([e for e in ui.events if e["event"] == "ask"])
        self.assertEqual(self.commands()[-1:], ["dev flash"])
        self.assertFalse({"device probe", "device backup", "dev stage-abl", "device unlock"} & set(self.commands()))

    def test_the_builds_run_the_steps_command_lines_and_the_headset_builds_the_system(self):
        argv = self.plan.argv(self.ctx(), "recovery-ramdisk")
        self.assertEqual(argv[-4:], ["phoenix", "build", "--firmware", "5.13.7-global-seko"])
        # Neither the install nor the upgrade needs the build container: the headset builds the system itself.
        for stages in (self.plan.stages(), self.plan.upgrade_stages()):
            linux = [
                t.id for s in stages for t in s.tasks if t.id in self.plan.steps and self.plan.steps[t.id].linux_root
            ]
            self.assertEqual(linux, [])

    def test_build_done_checks_look_at_the_outputs(self):
        ctx = self.ctx()
        out = self.root / "out"
        done = {t.id: t.done for t in self.plan.image_tasks("")}
        self.assertFalse(any(check(ctx) for check in done.values() if check))
        out.mkdir(parents=True, exist_ok=True)
        source = self.root / "runtime" / "svc"
        source.parent.mkdir()
        source.write_text("x")
        self.plan.recovery_ramdisk_sources = (source.parent,)
        image = out / "pico4-recovery-5.13.7-global-seko.img"
        image.write_text("x")
        os.utime(source, (1000, 1000))
        self.assertTrue(done["recovery-ramdisk"](ctx))  # ty: ignore[call-non-callable]  # every build has one
        # An update of overpressure's runtime or of the headset's overlay builds overpressure's recovery again.
        later = image.stat().st_mtime + 10
        os.utime(source, (later, later))
        self.assertFalse(done["recovery-ramdisk"](ctx))  # ty: ignore[call-non-callable]  # every build has one

    def test_connect_and_prepare_find_the_serials_and_write_them_to_env(self):
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        s = self.settings()
        self.assertEqual((s.adb_serial, s.edl_serial, s.fastboot_serial), (ADB, EDL, FASTBOOT))
        self.assertEqual(
            self.commands(),
            [
                "device probe",
                "device backup",
                "device verify-backup",
                "dev stage-abl",
                "device unlock",
                "build --firmware",
                "kernel fetch",
                "dev image",
                "dev boot-image",
                "dev flash",
            ],
        )
        # The backup's LUNs from overpressure's partition table, the unlock's serial from the PICO 4's fastboot wait.
        backup = next(argv for argv, _, _ in self.spawned if "backup" in argv and "--execute" in argv)
        luns = backup[backup.index("--edl-luns") + 1 : backup.index("--execute")]
        self.assertEqual(luns, ["1", "2", "0"])
        self.assertEqual(backup[backup.index("--confirm-device") + 1], ADB)
        unlock = next(argv for argv, _, _ in self.spawned if "unlock" in argv)
        self.assertIn("--accept-data-loss", unlock)
        self.assertEqual(unlock[unlock.index("--serial") + 1], FASTBOOT)
        text = self.env.read_text(encoding="utf-8")
        self.assertEqual(text.count("PICO4_ADB_SERIAL="), 1)
        self.assertIn(f"PICO4_IDENTITY={self.identity.as_posix()}", text)  # the other lines stay

    def test_pico_os_is_left_only_once_it_is_through_with_the_mcu(self):
        self.mcu = ["", "0\n", "1\n"]  # not set yet, still checking, then through
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        texts = [" ".join(c) for c in self.captured]
        first_probe = next(i for i, t in enumerate(texts) if "sys.pxr.init.status" in t)
        self.assertLess(first_probe, next(i for i, t in enumerate(texts) if t.endswith("reboot edl")))
        notes = [e["text"] for e in ui.events if e["event"] == "note"]
        self.assertFalse([n for n in notes if "lens and fan controller" in n])  # the task's progress, not a note
        shown = [e.get("text", "") for e in ui.events if e["event"] == "progress"]
        self.assertIn("PICO OS checks its lens and fan controller", shown)

    def test_a_headset_adb_does_not_reach_is_not_taken_for_an_mcu_check(self):
        # After a failed EDL entry: adb's own answer, every time, is no MCU check in progress.
        self.mcu = ["adb.exe: device 'SERIAL' not found\n"]
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "backup"))
        self.assertIn("does not answer over adb (adb: device not found)", finished["error"])
        self.assertIn("check that the cable is in", finished["error"])
        self.assertNotIn("SERIAL", finished["error"])
        notes = [e["text"] for e in ui.events if e["event"] == "note"]
        self.assertFalse(any("lens and fan controller" in n for n in notes))
        self.assertFalse(any("reboot" in " ".join(c) for c in self.captured))

    def test_a_moment_without_adb_is_waited_out_and_a_real_check_still_waited_for(self):
        self.mcu = ["error: device offline\n", "adb: device unauthorized.\n", "0\n", "1\n"]
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        # The real check is the task's progress, not a note: there is nothing for the owner to do.
        notes = [e["text"] for e in ui.events if e["event"] == "note"]
        self.assertFalse([n for n in notes if "lens and fan controller" in n])
        shown = [e.get("text", "") for e in ui.events if e["event"] == "progress"]
        self.assertIn("PICO OS checks its lens and fan controller", shown)

    def test_a_failed_mcu_update_keeps_the_headset_in_pico_os(self):
        self.mcu = ["1\n11-13 10:00:00.000  901  944 E PxrInitService: FW/OTA FAILED BECAUSE OF SYSTEM SUSPEND!\n"]
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "backup"))
        self.assertIn("Restart the headset", finished["error"])
        self.assertIn("SYSTEM SUSPEND", finished["error"])
        self.assertEqual(finished["where"], texts.STILL_PICO_OS)
        self.assertFalse(any("reboot" in " ".join(c) for c in self.captured))

    def test_an_unsupported_firmware_is_refused_before_any_write(self):
        self.version = "5.13.9"
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "identity"))
        self.assertIn("5.13.9", finished["error"])
        self.assertIn("Nothing was changed", finished["where"])
        self.assertEqual(self.commands(), ["device probe"])
        self.assertFalse(any("reboot" in " ".join(c) for c in self.captured))
        self.assertNotIn("consent", [e.get("id") for e in ui.events if e["event"] == "ask"])

    def test_a_pico_4_pro_is_refused_before_any_write(self):
        self.model = "PICO 4 Pro"
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "identity"))
        self.assertIn("PICO 4 Pro", finished["error"])
        self.assertEqual(self.commands(), ["device probe"])
        self.assertNotIn("consent", [e.get("id") for e in ui.events if e["event"] == "ask"])

    def test_an_unverified_panel_is_refused_before_any_write(self):
        self.cmdline = INNOLUX
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        self.assertEqual((ui.finished()["status"], ui.finished()["task"]), ("failed", "identity"))
        self.assertIn("nt57900", ui.finished()["error"])
        self.assertEqual(self.commands(), ["device probe"])
        self.cmdline = "cat: /proc/cmdline: Permission denied"
        self.spawned.clear()
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["task"], "identity")  # a panel that cannot be read is refused too

    def test_the_panel_from_surfaceflinger_where_the_command_line_is_closed(self):
        # PICO OS's adb shell may not read /proc/cmdline; SurfaceFlinger names the panel.
        self.cmdline = 'cat: /proc/cmdline: Permission denied\nDisplay 1 (HWC display 0): displayName="sharp ls026b3"'
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["status"], "done")
        self.assertTrue(any("panel sharp_ls026b3sa, verified" in e.get("line", "") for e in ui.events))

    def test_another_headsets_identity_is_not_overwritten(self):
        self.identity.parent.mkdir(parents=True)
        self.identity.write_text(json.dumps({"schema": 1, "serial": "SOMEONE"}))
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["task"], "identity")
        self.assertIn("another headset", ui.finished()["error"])
        self.assertEqual(self.commands(), [])

    def test_a_saved_identity_of_this_headset_is_not_probed_again(self):
        self.identity.parent.mkdir(parents=True)
        self.identity.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "serial": ADB,
                    "fingerprint": FINGERPRINT.format("5.13.7"),
                    "oem_state": "true",
                    "chip_id": 7,
                }
            )
        )
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["status"], "done")
        self.assertEqual(self.commands(), [])  # no device probe: only the panel is read, over adb

    def test_the_check_workflow_runs_each_part(self):
        # #74: the headset on a table, then one row per part (each part's warnings: tests/test_roles.py).
        ui = self.run_stages(("check",), self.yes("put-down"), workflow="check")
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        self.assertEqual(self.commands(), ["dev installed", "dev check", "dev check", "dev check"])
        parts = [argv[-3:] for argv, _, _ in self.spawned if "check" in argv]
        self.assertEqual(parts, [["--installer", "--part", p] for p in ("system", "imu", "session")])

    def test_the_checks_start_only_with_the_headset_put_down(self):
        answers = {"put-down": {"answer": "put-down", "accepted": False, "values": {}}}
        ui = self.run_stages(("check",), answers, workflow="check")
        self.assertEqual(ui.finished()["status"], "stopped")
        self.assertEqual(self.commands(), [])

    def saved_identity(self, version: str) -> None:
        self.identity.parent.mkdir(parents=True, exist_ok=True)
        record = {"schema": 1, "serial": ADB, "fingerprint": FINGERPRINT.format(version), "oem_state": "true"}
        self.identity.write_text(json.dumps(record | {"chip_id": 7}))

    def test_a_saved_identity_of_the_build_the_headset_still_runs_is_kept(self):
        self.saved_identity("5.13.7")
        self.running = "5.13.7"
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["status"], "done")
        self.assertEqual(self.commands(), [])
        self.assertEqual(self.settings().identity, self.identity.as_posix())

    def test_pico_os_updated_since_the_record_gets_a_new_record_and_keeps_the_old(self):
        # #66: an owner updated PICO OS after the first backup; the old record and backup describe the old build.
        self.saved_identity("5.13.7")
        old = self.identity.read_text()
        self.running = self.version = "5.13.8"
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        self.assertEqual(self.commands(), ["device probe"])
        new = Path(self.settings().identity)
        self.assertNotEqual(new, self.identity)
        self.assertTrue(new.name.startswith("device-"), new)
        self.assertIn("/5.13.8/", json.loads(new.read_text())["fingerprint"])
        self.assertEqual(self.identity.read_text(), old)  # a record is never overwritten
        notes = [e["text"] for e in ui.events if e["event"] == "note"]
        self.assertTrue(any("5.13.7 to 5.13.8" in n for n in notes), notes)

    def test_a_backup_of_the_old_build_no_longer_counts_after_an_update(self):
        self.saved_identity("5.13.7")
        self.running = self.version = "5.13.8"
        with mock.patch.object(plan.checks, "backup_check", return_value=mock.Mock(status=plan.doctor.OK)):
            self.backup.mkdir(parents=True)
            manifest = {"identity": json.loads(self.identity.read_text())}
            (self.backup / "manifest.json").write_text(json.dumps(manifest))
            self.env.write_text(self.env.read_text() + f"PICO4_EDL_SERIAL={EDL}\n")
            ctx = self.ctx()
            self.assertTrue(self.plan.backup_there(ctx))
            self.run_stages(("connect",), self.yes("plug-in"))
            self.assertFalse(self.plan.backup_there(self.ctx()))

    def test_a_headset_whose_pico_os_does_not_answer_keeps_its_record(self):
        # In its bootloader after the engineering bootloader, or another system runs: nothing to compare.
        self.saved_identity("5.13.7")
        self.running = None
        ui = self.run_stages(("connect",), self.yes("plug-in"))
        self.assertEqual(ui.finished()["status"], "done")
        self.assertEqual(self.commands(), [])

    def test_the_restore_refuses_a_backup_of_another_build_than_pico_os_runs(self):
        self.saved_identity("5.13.7")
        self.backup.mkdir(parents=True)
        (self.backup / "manifest.json").write_text(json.dumps({"identity": json.loads(self.identity.read_text())}))
        ctx = self.ctx()
        with (
            mock.patch.object(ctx, "run"),
            mock.patch.object(self.plan, "backup_there", return_value=True),
            mock.patch.object(self.plan, "running_build", return_value=FINGERPRINT.format("5.13.8")),
            self.assertRaisesRegex(plan.Failed, "5.13.8 runs on the headset, but the backup .* is of 5.13.7"),
        ):
            self.plan.check_backup(ctx)
        # PICO OS that does not answer (a stuck headset) or runs the backup's build: the restore goes on.
        for running in (None, FINGERPRINT.format("5.13.7")):
            with (
                mock.patch.object(ctx, "run"),
                mock.patch.object(self.plan, "backup_there", return_value=True),
                mock.patch.object(self.plan, "running_build", return_value=running),
            ):
                self.plan.check_backup(ctx)

    # -- Linux: a headset this user may not open (no udev rule) ----------------------------------
    def listing(self, tool: str, reply: Callable[[], str]) -> None:
        """Answer TOOL devices with REPLY from now on."""
        original = self.capture

        def capture(argv: list[str], timeout: float) -> tuple[int, str]:
            if Path(argv[0]).stem == tool and argv[1:] == ["devices"]:
                self.captured.append(argv)
                return 0, reply()
            return original(argv, timeout)

        self.capture = capture  # ty: ignore[invalid-assignment]  # the test's own capture in the method's place

    def test_fastboot_without_access_stops_the_unlock_before_anything_else(self):
        self.listing("fastboot", lambda: f"{FASTBOOT}\tno permissions; see [x]\n")
        ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "unlock"))
        self.assertIn("may not use the headset in fastboot mode", finished["error"])
        self.assertEqual(finished["where"], texts.FASTBOOT_WHERE)
        self.assertNotIn("device unlock", self.commands())
        # It is in fastboot already: no restart into the bootloader that adb could not send anyway.
        self.assertFalse(any(" ".join(c).endswith("reboot bootloader") for c in self.captured))

    def test_fastboot_that_leaves_out_a_device_it_may_not_read_stops_the_unlock_too(self):
        # fastboot does not list a device it may not even open read-only; the bus still shows it (Linux).
        self.listing("fastboot", lambda: "")
        with mock.patch.object(
            usbaccess, "denied", lambda mode: [Path("/dev/bus/usb/001/006")] if mode.product == "d00d" else []
        ):
            ui = self.run_stages(("connect", "prepare"), self.yes("plug-in", "consent"))
        finished = ui.finished()
        self.assertEqual((finished["status"], finished["task"]), ("failed", "unlock"))
        self.assertIn("may not use the headset in fastboot mode", finished["error"])

    def test_a_backup_that_goes_on_tells_device_backup_to_resume(self):
        # overpressure's backup decides whether this headset's unfinished backup goes on; device backup goes on.
        ctx = mock.Mock()
        for resume in (True, False):
            self.plan.capture_backup(ctx, self.settings(), self.backup, [1, 2, 0], resume=resume)
            argv = ctx.run.call_args.args[0]
            self.assertEqual(argv[argv.index("--edl-luns") + 1 : argv.index("--execute")], ["1", "2", "0"])
            self.assertEqual("--resume" in argv, resume)

    def test_declining_the_consent_writes_nothing(self):
        answers = self.yes("plug-in")
        answers["consent"] = {"answer": "consent", "accepted": False, "values": {}}
        ui = self.run_stages(("connect", "prepare"), answers)
        self.assertEqual(ui.finished()["status"], "stopped")
        self.assertEqual(self.commands(), ["device probe"])

    def test_the_wifi_password_reaches_the_headset_on_stdin_only(self):
        answers = {"wifi": {"answer": "wifi", "accepted": True, "values": {"ssid": "Home Net", "password": PASSWORD}}}
        answers |= self.yes("ssh-key")
        ui = self.run_stages(("install",), answers)
        self.assertEqual(ui.finished()["status"], "done", ui.finished())
        # The install enrolls the keys, then the profile goes over the dev loop's SSH (its secrets: test_roles.py).
        self.assertEqual(self.commands(), ["dev install", "dev install"])
        halves = [argv[-2:] for argv, _, _ in self.spawned if "install" in argv]
        self.assertEqual(halves, [["--only", "build"], ["--only", "start"]])
        ssh = [(argv, data) for argv, data, _ in self.spawned if data is not None]
        self.assertEqual(len(ssh), 1)
        argv, data = ssh[0]
        self.assertIn(wifi.FILE, argv[-1])
        self.assertIn(f"psk={PASSWORD}".encode(), data or b"")

    def test_the_doctor_ignores_what_the_installer_provides(self):
        self.checks = [
            Check("PICO4_ADB_SERIAL", doctor.HEADSET, doctor.MISSING, "empty"),
            Check("EDL backup", doctor.HEADSET, doctor.MISSING, "none"),
            Check(
                "build container image",
                doctor.BUILDS,
                doctor.MISSING,
                "not pulled",
                "overpressure container pull",
            ),
            Check("git config", "build", doctor.WARNING, "none", "git config"),
            # Every recovery the installer starts runs on Valve's kernel: no NCM initialization, no UsbDk.
            Check("NCM Python and UsbDk", checks.STOCK_KERNEL_LINK, doctor.MISSING, "no UsbDk", "winget"),
        ]
        # What the PICO 4's installer provides or does not use (overpressure's filter: tests/test_roles.py).
        ui = self.run_stages(("computer",), {})
        doctor_task = [e for e in ui.events if e["event"] == "task" and e["task"] == "doctor"]
        self.assertEqual(doctor_task[-1]["status"], "done")
        logged = [e["line"] for e in ui.events if e["event"] == "log" and e.get("task") == "doctor"]
        self.assertIn("warning: git config (build): none", logged)  # what it looks at is logged
        self.assertFalse(any("PICO4_ADB_SERIAL" in line for line in logged))
        self.assertFalse(any("EDL backup" in line for line in logged))
        self.assertFalse(any("build container" in line for line in logged))  # the headset builds the system
        self.assertFalse(any("UsbDk" in line for line in logged))

    # -- the backup against PICO's own build (overpressure#38) --------------------------------------
    STOCK_IMAGES: ClassVar[dict[str, bytes]] = {"aop": b"PICO's aop " * 40, "boot": b"PICO's boot " * 90}

    def stock_pins(self) -> tuple[str, tuple[stockcheck.Pin, ...]]:
        pins = [stockcheck.Pin(n, len(i), hashlib.sha256(i).hexdigest()) for n, i in self.STOCK_IMAGES.items()]
        return "5.13.7-global-seko", tuple(pins)

    def test_a_backup_of_picos_own_build_is_told_so(self):
        ctx, ui = self.stock_backup(
            {
                "lun4/aop.bin": self.STOCK_IMAGES["aop"] + bytes(512),
                "lun4/boot.bin": self.STOCK_IMAGES["boot"] + bytes(512),
            }
        )
        with mock.patch.object(plan.knowngood, "pins", return_value=self.stock_pins()) as pins:
            self.plan.stock_check(ctx)
        pins.assert_called_once_with(FINGERPRINT.format("5.13.7"))
        self.assertIn("stock check: 5.13.7-global-seko: 2 of 2 match", self.shown(ui, "log"))
        self.assertEqual(self.shown(ui, "note"), [("info", texts.stock_matches("5.13.7-global-seko"))])

    def test_a_backup_that_is_not_picos_build_warns_and_the_install_goes_on(self):
        ctx, ui = self.stock_backup({"lun4/aop.bin": b"changed " + self.STOCK_IMAGES["aop"]})
        with mock.patch.object(plan.knowngood, "pins", return_value=self.stock_pins()):
            self.plan.stock_check(ctx)
        self.assertIn(
            "stock check: 5.13.7-global-seko: 0 of 2 match; differ: aop; not in the backup: boot", self.shown(ui, "log")
        )
        text = texts.stock_differs("5.13.7-global-seko", ("aop",), ("boot",))
        self.assertEqual(self.shown(ui, "note"), [("warning", f"{text} {texts.STOCK_GOES_ON}")])
        self.assertIn("aop differs from PICO's own package; the backup holds no boot", text)

    def test_once_it_stops_a_mismatch_stops_before_anything_is_written(self):
        ctx, ui = self.stock_backup({"lun4/aop.bin": b"changed " + self.STOCK_IMAGES["aop"]})
        with (
            mock.patch.object(plan.knowngood, "pins", return_value=self.stock_pins()),
            mock.patch.object(plan.Plan, "STOCK_MISMATCH_STOPS", new=True),
            self.assertRaises(Failed) as stopped,
        ):
            self.plan.stock_check(ctx)
        self.assertIn("aop differs", str(stopped.exception))
        self.assertEqual(self.shown(ui, "note"), [])

    def test_a_build_without_known_images_is_not_compared(self):
        ctx, ui = self.stock_backup({})
        self.plan.stock_check(ctx)  # firmware.json has no build with the test's fingerprint
        self.assertEqual(self.shown(ui, "note"), [("warning", texts.stock_unknown(FINGERPRINT.format("5.13.7")))])


class AfterInstallTests(unittest.TestCase):
    def test_the_finished_page_offers_only_the_check(self):
        after = HEADSET.after_install()
        self.assertEqual(after.title, "Unplug it and put it on")
        self.assertIn("sign in to Steam", after.text)
        check = [("Check the headset", "", "check")]
        self.assertEqual([(a.label, a.step, a.workflow) for a in after.actions], check)
        self.assertEqual([(a.label, a.step, a.workflow) for a in HEADSET.finished_page("upgrade").actions], check)
        self.assertEqual(HEADSET.finished_page("check").title, "Checked")
        self.assertEqual(HEADSET.finished_page("check").actions, ())
        self.assertEqual(HEADSET.finished_page("restore").actions, ())
        keys = {step.key for step in HEADSET.steps()}
        workflows = {w.key for w in HEADSET.workflows()}
        for workflow in workflows:
            for action in HEADSET.finished_page(workflow).actions:
                self.assertTrue(action.step in keys or action.workflow in workflows, action)
        self.assertEqual(HEADSET.finished_page("restore").title, "Back on PICO OS")
        self.assertIn("unlocked", HEADSET.finished_page("restore").text)


class BackupSetTests(unittest.TestCase):
    def test_the_export_carries_what_the_way_back_needs_and_an_import_names_it(self):
        settings = localconfig.Settings(adb_serial="ADB1", fastboot_serial="", edl_serial="EDL1")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(localconfig, "load", return_value=settings):
            work = Path(folder)
            with mock.patch.object(devloop, "WORK", work):
                # Right after the backup: no key yet, as the install makes it with overpressure's recovery.
                self.assertEqual(HEADSET.backup_set().files, {})
                for name in ("id_ed25519", "id_ed25519.pub"):
                    (work / name).write_text("key", encoding="utf-8")
                here = HEADSET.backup_set()
                self.assertEqual(sorted(here.files), ["id_ed25519", "id_ed25519.pub"])
                (work / recovery.INSTALLED).write_text("{}", encoding="utf-8")
                self.assertIn(recovery.INSTALLED, HEADSET.backup_set().files)
            self.assertEqual(here.settings, {"PICO4_ADB_SERIAL": "ADB1", "PICO4_EDL_SERIAL": "EDL1"})
            self.assertEqual(here.folder, settings.path("backup"))
            saved = {}
            imported = BackupSet(
                settings.path("backup").with_name("stock-2"),
                settings.path("identity"),
                {},
                {"PICO4_ADB_SERIAL": "OTHER", "PICO4_FASTBOOT_SERIAL": "FB1", "PICO4_NOPE": "x"},
            )
            with mock.patch("overpressure.localconfig.update", side_effect=saved.update):
                HEADSET.adopt_backup(imported)
        self.assertEqual(saved["PICO4_BACKUP"], "backup/phoenix/stock-2")
        self.assertEqual(saved["PICO4_FASTBOOT_SERIAL"], "FB1")  # .env had none
        self.assertNotIn("PICO4_ADB_SERIAL", saved)  # .env's own stays
        self.assertNotIn("PICO4_NOPE", saved)

    def test_a_backup_made_before_the_ssh_key_exports_and_imports(self):
        # An install that stopped after its backup: Export backup had refused the missing key.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stock, identity = root / "backup" / "stock-1", root / "backup" / "device.json"
            (stock / "lun4").mkdir(parents=True)
            (stock / "lun4" / "abl.bin").write_bytes(b"abl" * 100)
            ident = {"serial": ADB, "chip_id": "0x1"}
            files = {"lun4/abl.bin": backups.digest(stock / "lun4" / "abl.bin")}
            (stock / "manifest.json").write_text(json.dumps({"schema": 1, "identity": ident, "files": files}))
            identity.write_text(json.dumps(ident), encoding="utf-8")
            settings = localconfig.Settings(adb_serial=ADB, edl_serial=EDL, backup=str(stock), identity=str(identity))
            with (
                mock.patch.object(localconfig, "load", return_value=settings),
                mock.patch.object(devloop, "WORK", root / "out" / "dev"),
            ):
                bundle = HEADSET.backup_set()
            archive = root / "phoenix.overpressure-backup.tar"
            backups.export_archive(bundle, "phoenix", archive, say=lambda _line: None)
            elsewhere = BackupSet(root / "other" / "stock-1", root / "other" / "device.json", {}, {})
            (root / "other").mkdir()
            imported = backups.import_archive(archive, "phoenix", elsewhere, say=lambda _line: None)
            self.assertTrue((imported.folder / "lun4" / "abl.bin").is_file())
            self.assertEqual(imported.files, {})


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: 0)

    def test_the_workflows_in_order_with_their_plans(self):
        self.assertEqual([w.key for w in HEADSET.workflows()], ["install", "upgrade", "restore", "rescue", "check"])
        self.assertEqual([w.erases for w in HEADSET.workflows()], [True, False, True, True, False])
        # The check leaves the install's record: it changes nothing.
        self.assertFalse(next(w for w in HEADSET.workflows() if w.key == "check").changes)
        self.assertEqual([s.id for s in self.plan.check_stages()], ["check"])
        # Nothing of the check writes to the headset.
        self.assertFalse(any(t.writes for s in self.plan.check_stages() for t in s.tasks))
        self.assertEqual([s.id for s in self.plan.upgrade_stages()], ["computer", "build", "install"])
        self.assertEqual([s.id for s in self.plan.restore_stages()], ["backup", "restore", "pico-os"])
        # Two levels only, and no row for what the window asks before the start.
        plans = (self.plan.upgrade_stages(), self.plan.restore_stages(), self.plan.check_stages())
        every = [t for p in (*plans, self.plan.rescue_stages()) for s in p for t in s.tasks]
        self.assertFalse([t.id for t in every if t.parts])
        self.assertEqual(sorted({t.id for t in every if not t.shown}), ["consent", "plug-in", "put-down"])
        self.assertEqual([s.id for s in self.plan.rescue_stages()], ["computer", "look", "rescue"])
        rescue = [t for s in self.plan.rescue_stages() for t in s.tasks]
        # Nothing writes before the consent, which comes after the download.
        ids = [t.id for t in rescue]
        self.assertEqual([t.id for t in rescue if t.writes], ["rescue-write"])
        self.assertLess(ids.index("rescue-prepare"), ids.index("consent"))
        self.assertLess(ids.index("consent"), ids.index("rescue-write"))
        # EDL mode is done only while the headset is in it: a rerun after it left brings it back first.
        edl = next(t for t in rescue if t.id == "edl")
        self.assertFalse(edl.done is not None and edl.done(mock.Mock()))
        in_edl = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: 1)
        edl = next(t for s in in_edl.rescue_stages() for t in s.tasks if t.id == "edl")
        self.assertTrue(edl.done is not None and edl.done(mock.Mock()))

    def test_every_task_that_can_fail_says_where_the_headset_is_and_what_next(self):
        # Its where is what a failure shows unless the failure says more; only the closing notes have none.
        plan = self.plan
        plans = (plan.stages(), plan.upgrade_stages(), plan.restore_stages(), plan.check_stages(), plan.rescue_stages())
        for stages in plans:
            for task in (t for s in stages for t in s.tasks if t.id not in ("ready", "restored", "checked")):
                self.assertTrue(task.where, task.id)
                self.assertTrue("again" in task.where or "get help" in task.where, (task.id, task.where))

    def test_the_upgrade_rebuilds_the_system_and_keeps_the_data(self):
        stages = {s.id: s for s in self.plan.upgrade_stages()}
        self.assertNotIn("unlock-files", [t.id for t in stages["computer"].tasks])
        # The packages that changed are downloaded before the headset is plugged in.
        self.assertEqual([t.id for t in stages["computer"].tasks], ["tools", "doctor", "prefetch"])
        self.assertFalse(stages["computer"].tasks[-1].writes)
        build = {t.id: t for t in stages["build"].tasks}
        self.assertEqual({k for k, t in build.items() if t.done is None}, {"kernel", "boot-image"})
        tasks = [t.id for t in stages["install"].tasks]
        # This version's recovery is written first: the headset's build and the write need its tools.
        self.assertEqual(tasks, ["plug-in", "flash", "system", "install"])
        self.assertEqual([t.id for t in stages["install"].tasks if t.writes], ["flash", "system", "install"])
        self.assertNotIn("--format-data", " ".join(self.plan.steps["install"].argv))

    def test_the_restore_asks_once_and_writes_only_after_the_backup_is_checked(self):
        stages = self.plan.restore_stages()
        tasks = [t for s in stages for t in s.tasks]
        writes = [t.id for t in tasks if t.writes]
        # Each part its own task, so a retry goes on from the part that failed.
        self.assertEqual(
            writes, ["restore-all", "system", "data", roles.STOCK_RECOVERY, "bootloader-first", "restore-abl"]
        )
        ids = [t.id for t in tasks]
        # The backup over EDL needs the loader, and its debug start the engineering ABL (#172), before any write.
        self.assertEqual([t.id for t in stages[0].tasks], ["tools", "unlock-files", "verify-backup"])
        self.assertLess(ids.index("verify-backup"), ids.index("consent"))
        self.assertLess(ids.index("consent"), ids.index(roles.START_RECOVERY))
        self.assertLess(ids.index(roles.START_RECOVERY), ids.index("system"))
        self.assertEqual(self.plan.steps["restore-abl"].argv, ("cycle", "--restore-only"))

    def test_the_engineering_bootloader_from_the_stock_bootloader_in_fastboot_goes_through_edl_by_hand(self):
        # adb needs PICO OS and the stock bootloader's EDL command the unlock token: the owner's hands it is.
        ctx = mock.Mock()
        ctx.clock = FakeClock()
        edl = [0]
        install_plan = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: edl[0])
        task = next(t for s in install_plan.stages() for t in s.tasks if t.id == "stage-abl")
        self.assertTrue(task.writes)
        ctx.instruct_until.side_effect = edl_by_hand(edl)
        order: list[str] = []
        with (
            mock.patch.object(plan, "AskingDev") as dev,
            mock.patch.object(install_plan, "run_step", side_effect=lambda _ctx, key: order.append(key)),
        ):
            dev.return_value.other_abl_in_fastboot.return_value = True
            dev.return_value.start_from_fastboot.return_value = False  # PICO OS does not start from it
            task.run(ctx)
            self.assertEqual(ctx.note.call_args.args[0], texts.STOCK_FASTBOOT)
            self.assertEqual(ctx.instruct_until.call_args.args[0].id, "edl")
            self.assertEqual(order, ["stage-abl"])

            # From PICO OS, or in EDL already: no ask, the step goes on as before.
            for in_edl, in_fastboot in ((0, False), (1, True)):
                ctx.reset_mock(side_effect=True)
                edl[0] = in_edl
                order.clear()
                dev.return_value.other_abl_in_fastboot.return_value = in_fastboot
                task.run(ctx)
                ctx.ask.assert_not_called()
                self.assertEqual(order, ["stage-abl"])

    def test_the_stock_bootloader_in_fastboot_starts_pico_os_and_adb_takes_it_to_edl_without_hands(self):
        # PICO OS is still there before the install writes: started from the bootloader, it answers adb, and the
        # engineering bootloader's step enters EDL mode from it (adb reboot edl).
        ctx = mock.Mock()
        ctx.clock = FakeClock()
        install_plan = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: 0)
        task = next(t for s in install_plan.stages() for t in s.tasks if t.id == "stage-abl")
        answers = iter([False, False, True])  # PICO OS answers adb on the third look
        order: list[str] = []
        with (
            mock.patch.object(plan, "AskingDev") as dev,
            mock.patch.object(install_plan, "run_step", side_effect=lambda _ctx, key: order.append(key)),
            mock.patch.object(install_plan, "stock_running", side_effect=lambda _ctx: next(answers, True)),
        ):
            dev.return_value.other_abl_in_fastboot.return_value = True
            dev.return_value.start_from_fastboot.return_value = True
            dev.return_value.fastboot_listed.return_value = False  # it left fastboot
            task.run(ctx)
            ctx.ask.assert_not_called()
            self.assertEqual(order, ["stage-abl"])

            # PICO OS that never answers (its setup, no USB debugging): EDL by hand after the wait.
            ctx.reset_mock()
            install_plan.stock_running = lambda _ctx: False  # ty: ignore[invalid-assignment]  # the fake
            edl = [0]
            install_plan.edl_count = lambda: edl[0]
            ctx.instruct_until.side_effect = edl_by_hand(edl)
            start = ctx.clock.now
            task.run(ctx)
            self.assertEqual(ctx.note.call_args.args[0], texts.STOCK_FASTBOOT)
            self.assertEqual(ctx.instruct_until.call_args.args[0].id, "edl")
            self.assertGreaterEqual(ctx.clock.now - start, plan.PICO_OS_SECONDS)

    def test_a_headset_found_in_edl_gets_its_whole_backup_over_edl_instead_of_the_other_writes(self):
        # No bootloader starts it any more: the whole backup, boot chain and stock bootloader with it. overpressure's
        # restore_start_recovery records EDL_ONLY (tests/test_roles.py); the PICO 4's plan skips and runs by it.
        ctx = mock.Mock()
        ctx.recall.side_effect = lambda task: roles.EDL_ONLY if task == roles.START_RECOVERY else ""
        ctx.completed.return_value = False
        restore = self.plan
        self.assertEqual(restore.EDL_RESTORE, texts.EDL_RESTORE)
        tasks = {t.id: t for s in restore.restore_stages() for t in s.tasks}
        # The unlock files' check reads this computer's files: not a headset's route.
        done = {
            key: check(ctx) for key, task in tasks.items() if (check := task.done) is not None and key != "unlock-files"
        }
        self.assertFalse(done["restore-all"])
        # The look itself runs on every run with overpressure 2026.12.0b3 and later.
        for key in ("system", "data", roles.STOCK_RECOVERY, "bootloader-first", "restore-abl"):
            self.assertTrue(done[key], key)
        self.assertEqual(restore.steps["restore-all"].argv, ("cycle", "--restore-all", "{debug_start}"))
        # Any other headset skips it.
        ctx.recall.side_effect = lambda _task: ""
        check = tasks["restore-all"].done
        assert check is not None
        self.assertTrue(check(ctx))

    def test_the_whole_backup_over_edl_starts_pico_os_with_usb_debugging_as_the_normal_restore_does(self):
        # Its first start is the debug start too: it answers adb, the owner's USB debugging choice is stored, and the
        # bootloader step writes the backup's boot back. An earlier restore's record (none) wrote the stock boot.
        restore = self.plan
        tasks = {t.id: t for s in restore.restore_stages() for t in s.tasks}
        for supported, recorded, flag in (
            (True, plan.DEBUG_START, ["--debug-start"]),
            (False, plan.NO_DEBUG_START, []),
        ):
            ctx = mock.Mock()
            kept: dict[str, str] = {roles.START_RECOVERY: roles.EDL_ONLY}
            ctx.remember.side_effect = lambda choice, key="", kept=kept: kept.__setitem__(key or "restore-all", choice)
            ctx.recall.side_effect = lambda task, kept=kept: kept.get(task, "")
            with (
                mock.patch.object(plan.backups, "verified_partition", return_value=(Path("boot.img"), b"boot")),
                mock.patch.object(plan.debugstart, "supported", return_value=supported),
            ):
                tasks["restore-all"].run(ctx)
            self.assertEqual(kept["restore-all"], recorded)
            self.assertEqual(ctx.run.call_args.args[0][-1:] == ["--debug-start"], bool(flag), supported)
            self.assertEqual(restore.debug_started(ctx), supported)
            ctx.completed.return_value = False
            check = tasks["restore-abl"].done
            assert check is not None
            self.assertEqual(check(ctx), not supported)  # the debug start's boot goes back; the stock one is there
        ctx.recall.side_effect = lambda task: roles.EDL_ONLY if task == roles.START_RECOVERY else ""
        self.assertFalse(restore.debug_started(ctx))  # an earlier restore over EDL: the owner turns USB debugging on

    def test_a_headset_turned_off_for_a_loader_still_running_goes_into_edl_by_hand_and_the_restore_runs_again(self):
        # phoenix#144: on Linux the loader of an earlier session keeps running and names no serial; overpressure's
        # device restore-all turns the headset off without writing, and the owner puts it into EDL mode afresh.
        edl = [1]
        restore = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: edl[0])
        tasks = {t.id: t for s in restore.restore_stages() for t in s.tasks}
        ctx = mock.Mock()
        ctx.recall.side_effect = lambda task: roles.EDL_ONLY if task == roles.START_RECOVERY else ""
        ctx.instruct_until.side_effect = edl_by_hand(edl)
        said = "device restore-all: the EDL device ran an earlier session's loader, which names no serial"

        def turned_off(_argv: list[str]) -> str:
            if ctx.run.call_count == 1:
                edl[0] = 0
                raise plan.Failed(said)
            return ""

        ctx.run.side_effect = turned_off
        with (
            mock.patch.object(plan.backups, "verified_partition", return_value=(Path("boot.img"), b"boot")),
            mock.patch.object(plan.debugstart, "supported", return_value=True),
        ):
            tasks["restore-all"].run(ctx)
        self.assertEqual(ctx.run.call_count, 2)
        self.assertEqual([c.args[0].id for c in ctx.instruct_until.call_args_list], ["edl"])  # once, after the off
        self.assertIn(said, ctx.note.call_args.args[0])
        # A failure that leaves the headset in EDL mode stops there: the owner reads why, nothing runs again.
        ctx.reset_mock()
        edl[0] = 1
        ctx.run.side_effect = plan.Failed("device restore-all: the EDL device is not the configured headset")
        with (
            mock.patch.object(plan.backups, "verified_partition", return_value=(Path("boot.img"), b"boot")),
            mock.patch.object(plan.debugstart, "supported", return_value=True),
            self.assertRaisesRegex(plan.Failed, "not the configured headset"),
        ):
            tasks["restore-all"].run(ctx)
        self.assertEqual(ctx.run.call_count, 1)
        ctx.instruct_until.assert_not_called()

    def test_a_headset_that_boots_back_into_fastboot_gets_its_stock_bootloader_first_from_edl(self):
        # #39: after an early stop every start ends in fastboot, so PICO OS's setup would wait for ever. overpressure
        # before 2026.12.0b3 records STOCK_STUCK there (later ones send it to EDL mode by hand); the PICO 4's plan
        # writes its bootloader first.
        ctx = mock.Mock()
        ctx.clock = FakeClock()
        ctx.recall.side_effect = lambda task: roles.STOCK_STUCK if task == roles.START_RECOVERY else ""
        ctx.completed.return_value = False
        edl = [0]
        restore = plan.Plan(HEADSET, root=Path("/nowhere"), computer=list, edl_count=lambda: edl[0])
        self.assertEqual(restore.STUCK, texts.STUCK)
        tasks = {t.id: t for s in restore.restore_stages() for t in s.tasks}

        def done(task: str) -> bool:
            check = tasks[task].done
            assert check is not None
            return check(ctx)

        # The system's writes stay skipped; the bootloader goes first, the last stage needs no second write.
        self.assertTrue(all(done(t) for t in ("system", "data", roles.STOCK_RECOVERY)))
        self.assertFalse(done("bootloader-first"))
        self.assertFalse(done("restore-abl"))

        ctx.instruct_until.side_effect = edl_by_hand(edl)
        order: list[str] = []
        ctx.remember.side_effect = lambda choice: order.append(f"remember {choice}")
        with mock.patch.object(restore, "run_step", side_effect=lambda _ctx, key: order.append(key)):
            tasks["bootloader-first"].run(ctx)
        self.assertEqual(ctx.instruct_until.call_args.args[0].id, "edl")
        self.assertEqual(order, ["restore-abl", f"remember {roles.BOOTLOADER_WRITTEN}"])
        ctx.recall.side_effect = lambda task: {
            roles.START_RECOVERY: roles.STOCK_STUCK,
            "bootloader-first": "written",
        }.get(task, "")
        self.assertTrue(done("restore-abl"))

    def test_the_restore_waits_for_pico_os_s_mcu_check_after_its_setup(self):
        clock = FakeClock()
        ctx = mock.Mock(clock=clock)
        ctx.recall.return_value = ""  # the restore wrote PICO OS's system: its first start is the debug start
        ctx.instruct_until.side_effect = lambda _ask, what, seconds, operation: until(what, seconds, operation, clock)
        ctx.settings.return_value = mock.Mock(adb_serial="SERIAL", tool=mock.Mock(return_value="adb"))
        ctx.output.side_effect = lambda argv, *_a, **_k: (
            "0\n"
            if "sys.pxr.init.status" in " ".join(argv)
            else "1\n"
            if "sys.boot_completed" in " ".join(argv)
            else "List of devices attached\nSERIAL\tdevice\n"
        )
        with self.assertRaises(plan.Failed) as failed:
            self.plan.pico_os_setup(ctx)
        # The debug start answers by itself: no instruction, no question, no note, only the task's progress.
        ctx.instruct_until.assert_not_called()
        ctx.ask.assert_not_called()
        ctx.note.assert_not_called()
        self.assertIn("timed out waiting for PICO OS's check", str(failed.exception))
        shown = [c.args[1] for c in ctx.progress.call_args_list]
        self.assertEqual(shown[0], "PICO OS starts")
        self.assertIn("PICO OS checks its lens and fan controller", shown)

    def restore_ctx(
        self, choices: dict[str, str], adb: str = "device", *, stores: bool = True, booting: int = 0
    ) -> tuple[mock.Mock, list[str]]:
        """Return a run's context for the restore's PICO OS tasks, and the adb shell commands it ran.

        @p stores: the headset sets the USB property (it prints the switch's mark); @p booting: how many looks
        PICO OS has not finished starting yet.
        """
        clock = FakeClock()
        ctx = mock.Mock(clock=clock)
        ctx.recall.side_effect = lambda task: choices.get(task, "")
        ctx.instruct_until.side_effect = lambda _ask, what, seconds, operation: until(what, seconds, operation, clock)
        ctx.settings.return_value = mock.Mock(adb_serial="SERIAL", tool=mock.Mock(return_value="adb"))
        shell: list[str] = []
        state = {"booting": booting}

        def output(argv: list[str], *_a: object, **_k: object) -> str:
            text = " ".join(argv)
            if "get-state" in text:
                return adb + "\n"
            if "shell" in argv:
                shell.append(argv[-1])
            if argv[-1] == "getprop sys.boot_completed":
                state["booting"] -= 1
                return "" if state["booting"] >= 0 else "1\n"
            if argv[-1] == debugstart.SWITCH_ON:
                return f"{debugstart.STORED}\n" if stores else "Failed to set property\n"
            return "1\n" if "sys.pxr.init.status" in text else "List of devices attached\nSERIAL\tdevice\n"

        ctx.output.side_effect = output
        return ctx, shell

    def test_the_restore_s_first_start_is_its_debug_start_and_its_end_switches_usb_debugging_off(self):
        system = next(t for s in self.plan.restore_stages() for t in s.tasks if t.id == "system")
        for has_it, last in ((True, ["system", "--debug-start"]), (False, ["--only", "system"])):
            ctx = mock.Mock()
            boot = stock_boot(debug_ramdisk=has_it)
            with (
                mock.patch.object(self.plan, "argv", return_value=["overpressure", "dev", "restore"]),
                mock.patch.object(plan.backups, "verified_partition", return_value=(Path("boot.img"), boot)),
            ):
                system.run(ctx)
            self.assertEqual(ctx.run.call_args.args[0][-2:], last)
            # A PICO OS build without a debug start (no debug_ramdisk): its stock first start, the owner told, and
            # its first start then waits for the owner's USB debugging.
            remembered = ctx.remember.call_args.args[0]
            self.assertEqual(remembered, "" if has_it else plan.NO_DEBUG_START)
            if not has_it:
                self.assertEqual(ctx.note.call_args.args, (texts.NO_DEBUG_START, "warning"))
            ctx.recall.side_effect = lambda task, remembered=remembered: remembered if task == "system" else ""
            self.assertEqual(self.plan.debug_started(ctx), has_it)
        # The owner left USB debugging off: the end switches it off as PICO OS's own switch does.
        ctx, shell = self.restore_ctx({})
        self.plan.restored(ctx)
        self.assertEqual(shell, [debugstart.SWITCH_OFF])
        ctx.note.assert_not_called()  # as chosen: the finished page says the end
        # PICO OS without adb at the end (its setting off already): nothing to switch.
        ctx, shell = self.restore_ctx({}, adb="")
        self.plan.restored(ctx)
        self.assertEqual(shell, [])

    def test_the_downloads_are_the_headsets_unless_the_owner_chose_this_computer(self):
        for ticked, runs, on_headset in (("", [], "1"), ("1", ["prefetch"], "0")):
            ctx = mock.Mock()
            ctx.ask.side_effect = lambda ask, ticked=ticked: {"here": ticked} if ask.id == "downloads" else {}
            with mock.patch.object(self.plan, "run_step") as run_step:
                self.plan.prefetch(ctx)
            self.assertEqual([c.args[1] for c in run_step.call_args_list], runs)
            remembered = ctx.remember.call_args.args[0]
            ctx.recall.side_effect = lambda task, remembered=remembered: remembered if task == "prefetch" else ""
            values = self.plan.step_values(ctx, "install")
            self.assertEqual(values["download_on_headset"], on_headset)
        self.assertTrue(texts.DOWNLOADS.fields[0].choice)  # unticked by default: the headset downloads
        install = next(s for s in HEADSET.steps() if s.key == "install")
        self.assertEqual(install.command({"download_on_headset": "1"})[-1], "--download-on-headset")
        self.assertNotIn("--download-on-headset", install.command({"download_on_headset": "0"}))

    def test_the_install_builds_the_system_the_owner_chose_and_the_upgrade_the_one_installed(self):
        self.assertEqual([f.key for f in HEADSET.flavours()], ["steamos", "overpressure-os"])
        self.assertEqual([f.available for f in HEADSET.flavours()], [True, False])  # overpressure OS: not yet
        steps = {s.key: s for s in HEADSET.steps()}
        for workflow, asked, chosen in (
            ("install", ["flavour", "downloads"], "steamos"),
            ("upgrade", ["downloads"], ""),
        ):
            ctx = mock.Mock()
            ctx.engine.workflow = workflow
            ctx.ask.side_effect = lambda ask: {"flavour": "steamos"} if ask.id == "flavour" else {"here": ""}
            with mock.patch.object(self.plan, "run_step"):
                self.plan.prefetch(ctx)
            self.assertEqual([c.args[0].id for c in ctx.ask.call_args_list], asked)
            kept = {c.kwargs.get("key", ""): c.args[0] for c in ctx.remember.call_args_list}
            self.assertEqual(kept.get("flavour", ""), chosen)
            ctx.recall.side_effect = lambda task, kept=kept: kept.get(task, "")
            for key in ("prefetch", "install"):
                words = steps[key].command(self.plan.step_values(ctx, key))
                # The upgrade names none: dev install and dev prefetch take the one this computer installed.
                self.assertEqual(words[-2:] == ["--flavour", "steamos"], bool(chosen), (workflow, key, words))

    def test_the_upgrade_asks_for_the_cable_only_when_the_headset_does_not_answer(self):
        ctx = mock.Mock()
        link = mock.Mock()
        with mock.patch.object(self.plan, "link", return_value=link):
            link.answers.return_value = True
            self.plan.plug_in_upgrade(ctx)
            ctx.ask.assert_not_called()
            link.answers.return_value = False
            self.plan.plug_in_upgrade(ctx)
        ctx.ask.assert_called_once_with(texts.UPGRADE_PLUG_IN)

    def test_kept_usb_debugging_is_switched_on_as_pico_os_s_own_switch_does_and_checked_at_the_end(self):
        ctx = mock.Mock()
        ctx.ask.side_effect = lambda ask: {"keep": "1"} if ask.id == "usb-debugging" else {}
        self.plan.consent_restore(ctx)
        ctx.remember.assert_called_once_with(plan.KEEP_DEBUGGING)
        # adb answers before PICO OS has finished starting: the switch waits for its end, then stores USB
        # debugging once, as the last command.
        ctx, shell = self.restore_ctx({"consent": plan.KEEP_DEBUGGING}, booting=3)
        self.plan.pico_os_setup(ctx)
        self.assertEqual(shell.count("getprop sys.boot_completed"), 4)
        self.assertLess(shell.index("getprop sys.boot_completed"), shell.index(debugstart.SWITCH_ON))
        self.assertEqual(shell[-1], debugstart.SWITCH_ON)
        self.assertEqual(shell.count(debugstart.SWITCH_ON), 1)
        ctx.note.assert_not_called()
        # The property was not set: told.
        ctx, shell = self.restore_ctx({"consent": plan.KEEP_DEBUGGING}, stores=False)
        self.plan.pico_os_setup(ctx)
        self.assertEqual(ctx.note.call_args.args, (texts.DEBUGGING_UNSWITCHED, "warning"))
        # Developer mode first, then the vendor's USB property, which its init copies to the framework's and stores;
        # never PICO OS's own switch, whose off ends adb's shell before its on.
        switch = debugstart.SWITCH_ON
        self.assertLess(switch.index("development_settings_enabled 1"), switch.index("persist.vendor.usb.config"))
        self.assertIn("setprop persist.vendor.usb.config mtp,adb", switch)
        self.assertNotIn("adb_enabled", switch)
        self.assertTrue(switch.endswith(f"echo {debugstart.STORED}"))
        ctx, shell = self.restore_ctx({"consent": plan.KEEP_DEBUGGING})
        self.plan.restored(ctx)
        self.assertEqual(shell, [])  # kept on: nothing switched
        ctx.note.assert_not_called()  # as chosen
        # It did not stay on: the owner is told how to turn it on.
        ctx, _ = self.restore_ctx({"consent": plan.KEEP_DEBUGGING}, adb="")
        self.plan.restored(ctx)
        self.assertEqual(ctx.note.call_args_list[0].args, (texts.DEBUGGING_LOST, "warning"))
        # Not asked again: the choice is a checkbox, unticked by default.
        ctx = mock.Mock()
        ctx.ask.side_effect = lambda ask: {"keep": ""} if ask.id == "usb-debugging" else {}
        self.plan.consent_restore(ctx)
        ctx.remember.assert_called_once_with("")
        self.assertTrue(texts.USB_DEBUGGING.fields[0].choice)

    def test_after_the_whole_backup_over_edl_the_owner_turns_usb_debugging_on(self):
        ctx, _ = self.restore_ctx({roles.START_RECOVERY: roles.EDL_ONLY})
        self.plan.pico_os_setup(ctx)
        self.assertEqual(ctx.instruct_until.call_args_list[0].args[0].id, "pico-os")
        ctx, shell = self.restore_ctx({roles.START_RECOVERY: roles.EDL_ONLY})
        self.plan.restored(ctx)
        self.assertEqual(shell, [])  # the owner's own setting: left as it is

    def test_the_upgrade_the_check_and_the_restore_need_the_backup_not_a_record_of_an_install(self):
        # Whichever computer installed the system: the look offers what the headset lets this computer do.
        with tempfile.TemporaryDirectory() as folder:
            backup = Path(folder) / "backup"
            with mock.patch.object(HEADSET, "backup_set", return_value=mock.Mock(folder=backup)):
                for workflow in ("upgrade", "check", "restore"):
                    self.assertIn("import", HEADSET.workflow_problem(workflow))
                backup.mkdir()
                (backup / "manifest.json").write_text("{}", encoding="utf-8")
                for workflow in ("upgrade", "check", "restore"):
                    self.assertEqual(HEADSET.workflow_problem(workflow), "")
        self.assertEqual(HEADSET.workflow_problem("install"), "")


if __name__ == "__main__":
    unittest.main()
