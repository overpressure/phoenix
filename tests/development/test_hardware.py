# SPDX-License-Identifier: Unlicense
"""The PICO 4's acceptance runner and its checks of the installed system, against a fake headset.

The fake answers adb, fastboot, SSH and HTTP; overpressure's tests cover the runner's scaffolding
(overpressure.acceptance).
"""

import argparse
import contextlib
import gzip
import io
import json
import os
import tarfile
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import patch

from devices.phoenix.tooling.development import device, devloop
from devices.phoenix.tooling.development import hardware_test as hw
from overpressure.api.v1 import bootimg, cpio, evidence

#: The session check's error without both controllers.
CONTROLLERS = hw.userspace.CONTROLLERS_MISSING
#: The fake headset's SoC ID.
CHIP_ID = 1234567


def report(run_id: str) -> bytes:
    """Build the headset's report archive for this run."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, content in (("summary.txt", b"kernel"), ("system.txt", run_id.encode()), ("dmesg.txt", b"boot")):
            entry = tarfile.TarInfo("report/" + name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return output.getvalue()


class FakeClock:
    """Virtual time for the runner: waits and deadlines pass without real sleeping."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)


class HarnessTests(unittest.TestCase):
    INFO: ClassVar[dict] = {"kernel": "Linux version 4.19.81 test", "stock": "test"}

    @classmethod
    def setUpClass(cls) -> None:
        # One source image for every test: Windows' real-time scan of a freshly written
        # boot image costs about a quarter of a second on its first read.
        cls.shared = tempfile.TemporaryDirectory()
        cls.image = Path(cls.shared.name) / "stage1.img"
        tree = cpio.Tree()
        tree.add_file("etc/overpressure/build-info", json.dumps(cls.INFO).encode())
        tree.add_file("init", b"#!/bin/sh\n", 0o755)
        tree.add_file("usr/libexec/overpressure/recovery-watch", b"#!/bin/sh\n", 0o755)
        tree.add_file(
            "etc/inittab",
            b"::respawn:/usr/libexec/overpressure/svc recovery-watch\n"
            b"::restart:/usr/libexec/overpressure/switch-userspace\n",
        )
        tree.add_file("usr/bin/pico4-userspace", b"#!/bin/sh\n", 0o755)
        tree.add_file("usr/libexec/overpressure/overpressure-init", b"#!/bin/sh\n", 0o755)
        tree.mkdir("root", 0o700)
        cls.image.write_bytes(bootimg.BootImage(2, 4096, b"kernel", gzip.compress(tree.to_cpio()), dtb=b"dtb").pack())

    @classmethod
    def tearDownClass(cls) -> None:
        cls.shared.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.image
        self.info = dict(self.INFO)
        self.clock = FakeClock()
        for module in (hw, evidence):
            clock = patch.object(module, "time", self.clock)
            clock.start()
            self.addCleanup(clock.stop)
        self.args = argparse.Namespace(
            command="flash-run",
            serial="ABC",
            fastboot_serial=None,
            adb="adb",
            fastboot="fastboot",
            ssh="ssh",
            ssh_keygen="ssh-keygen",
            image=self.source,
            out=self.root / "flash-results",
            host="172.16.42.1",
            boot_timeout=1,
            report_timeout=1,
            recovery_timeout=3,
            backup=self.root / "backup",
            confirm_device="ABC",
        )
        self.calls = []
        self.stock = True
        self.scenario = ""
        self.restored = False
        # The verified backup that flash-run restores the stock boot image from.
        self.args.backup.mkdir()
        stock = bootimg.parse(self.source.read_bytes())
        stock.ramdisk = b"original stock ramdisk"
        (self.args.backup / "boot.bin").write_bytes(stock.pack().ljust(65536, b"\0"))
        backup_manifest: dict[str, Any] = {
            "schema": 1,
            "identity": {
                "schema": 1,
                "serial": "ABC",
                "fingerprint": "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/test:user/dev-keys",
                "oem_state": "true",
                "chip_id": CHIP_ID,
            },
            "files": {"boot.bin": hw.acceptance.backups.digest(self.args.backup / "boot.bin")},
        }
        (self.args.backup / "manifest.json").write_text(json.dumps(backup_manifest))
        self.runner = hw.Runner(self.args)

    def userspace_check(self):
        value = {
            "schema": 1,
            "status": "passed",
            "errors": [],
            "systemd": {"pid1": "/usr/lib/systemd/systemd", "version": "257.7", "state": "running", "failed_units": []},
            "dev": {"fstype": "devtmpfs", "missing_nodes": [], "udev_devices": 300},
            "storage": {"root": "/dev/sda7", "installed": True, "writable_block_devices": []},
            "seats": ["seat0"],
            "usb_link": {"status": "up", "now": "usb0 02:00:00:00:00:01 up 172.16.42.1/24"},
            "session": {
                "user": "steamos",
                "user_state": "active",
                "service": "active",
                "target": "gamescope-session.target",
                "target_state": "active",
                "failed_units": [],
                "monado_socket": "active",
                "monado_service": "inactive",
            },
            "fan": {"service": "active", "state": self.FAN_STATE},
            "vulkan": {"status": "skipped", "result": None},
        }
        if self.scenario == "userspace-check":
            value.update(status="failed", errors=["no failed units"])
            value["systemd"].update(state="degraded", failed_units=["sshd.service"])
        return json.dumps(value) + "\nEXIT=" + ("1" if value["status"] == "failed" else "0")

    # `pico4-fan state` (docs/cooling.md).
    FAN_STATE: ClassVar[dict] = {
        "profile": "late",
        "duty": 30,
        "reason": "table",
        "boost": False,
        "rpm": 5700,
        "hottest": "cpu-1-4-usr",
        "hottest_mean_c": 61.2,
        "error": None,
    }

    # What systemctl writes to stderr when it stops a socket-activated service.
    SYSTEMCTL_NOTE = (
        "Stopping 'pico4-monado.service', but its triggering units are still active:\npico4-monado.socket\n"
    )

    def fake_command(self, argv: Sequence[object], timeout: float = 30) -> str:
        output = self.fake_device(argv, timeout)
        if str(argv[0]) == "ssh" and isinstance(output, str):
            # As on the headset: SSH passes systemctl's note on unless the command discards it.
            command = str(argv[-1])
            stops = command.count("systemctl stop pico4-monado.service")
            if stops > command.count("systemctl stop pico4-monado.service 2>/dev/null") or (
                command.startswith("pico4-valve-session-check") and "2>" not in command
            ):
                output = self.SYSTEMCTL_NOTE + output
        return output

    def fake_device(self, command_line: Sequence[object], _timeout: float = 30) -> str:
        argv = list(map(str, command_line))
        self.calls.append(argv)
        if argv[0] == "ssh-keygen":
            (self.runner.folder / "id_ed25519").write_text("private")
            (self.runner.folder / "id_ed25519.pub").write_text("ssh-ed25519 AAAATEST")
            return ""
        fakes = {"adb": self.fake_adb, "fastboot": self.fake_fastboot, "ssh": lambda a: self.fake_ssh(a[-1])}
        if argv[0] in fakes:
            return fakes[argv[0]](argv)
        raise AssertionError(argv)

    def fake_adb(self, argv: list[str]) -> str:
        if "getprop ro.build.fingerprint" in argv[-1]:
            if not self.stock:
                msg = "Android did not return"
                raise ValueError(msg)
            return f"Pico/Phoenix_ovs/PICOA8110:10/5.13.7/test:user/dev-keys\ntrue\n{CHIP_ID}\n1"
        if "preflight.sh" in argv[-1] and "OP_PREFLIGHT_DIR=" in argv[-1]:
            return "PREFLIGHT: 21 passed, 0 failed"
        if argv[-2:] == ["reboot", "bootloader"]:
            self.stock = False
        return ""

    def fake_fastboot(self, argv: list[str]) -> str:
        answers = {"devices": "ABC fastboot", "device-info": "Device unlocked: true"}
        if argv[-1] in answers:
            return answers[argv[-1]]
        if argv[-2:] == ["getvar", "all"]:
            return "(bootloader) partition-size:boot: 0x10000"
        if argv[3:5] == ["flash", "boot"] and Path(argv[-1]).name == "stock-boot.img":
            self.restored = True
        if argv[-1] == "reboot":
            self.stock = self.restored if self.runner.boot_attempted else True
        return "OKAY"

    def fake_imu(self, command: str) -> str:
        self.assertIn("--rate 500 ", command)
        stream = {
            "samples": 5120,
            "rate_hz": 511.95,
            "non_increasing_timestamps": 0,
            "config": {"sample_rate_hz": 500.0},
            "mean": [9.7, 0.0, 1.5],
        }
        failed = self.scenario == "imu"
        # The headset moves: every measurement ("moved"), or only the first ("moved-once").
        self.imu_runs = getattr(self, "imu_runs", 0) + 1
        moving = self.scenario == "moved" or (self.scenario == "moved-once" and self.imu_runs == 1)
        if moving:
            failed = True
        gyro = stream | {"std": [0.4, 0.6, 0.8] if moving else [0.002, 0.002, 0.003]}
        failure = (
            "gyro: mean [0.02, 0.05, 0.2] rad/s (not still, or uncalibrated)" if moving else "accel: |g| 3.0 m/s^2"
        )
        return (
            json.dumps(
                {
                    "schema": 1,
                    "seconds": 10,
                    "requested_rate_hz": 500.0,
                    "streams": {"accel": stream, "gyro": gyro},
                    "orientation": {},
                    "status": "fail" if failed else "pass",
                    "failures": [failure] if failed else [],
                }
            )
            + "\nEXIT="
            + ("1" if failed else "0")
        )

    def fake_valve_session(self, command: str) -> str:
        self.assertIn("--seconds 30", command)
        failed = self.scenario == "valve"
        off = self.scenario == "controllers-off"  # a fresh install: the controllers are still off
        return (
            json.dumps(
                {
                    "schema": 1,
                    "status": "failed" if failed or off else "passed",
                    "errors": ["steamvr.service is failed"] if failed else [CONTROLLERS] if off else [],
                    "seconds": 30,
                    "startup_seconds": 21,
                    "session": {
                        "target": "gamescope-session.target",
                        "target_state": "active",
                        "steamvr": "failed" if failed else "active",
                        "gamescope": "active",
                        "failed_units": [],
                        "restored": "active",
                    },
                    "compositor": {
                        "started": True,
                        "gamescope_client": True,
                        "asserts": 0,
                        "present_wait_errors": 2689,
                    },
                    "frames": {
                        "target": "msm",
                        "commits": 2700,
                        "commit_hz": 89.7,
                        "vblank_hz": 90.0,
                        "late": 2,
                    },
                    "devices": [
                        {"index": 0, "position": [-0.01, 1.61, 0.07], "rotation": [-2.5, -1.56, 2.42]},
                        {"index": 1, "position": [0.09, 0.96, -0.6], "rotation": [-0.27, 0.05, 0.86]},
                        {"index": 2, "position": [0.48, 0.96, -0.24], "rotation": [-0.31, -0.13, -0.93]},
                    ][: 1 if off else 3],
                    "max_temp_c": {"before": 80.1, "after_run": 92.3},
                    "fan": {"before": self.FAN_STATE, "after_run": {**self.FAN_STATE, "duty": 50}},
                    "performance": {
                        "status": "failed" if self.scenario == "slow" else "passed",
                        "failures": ["52.0 commits/s, below 85.5"] if self.scenario == "slow" else [],
                        "commit_hz": 52.0 if self.scenario == "slow" else 90.0,
                        "late_percent": 0.1,
                        "stalls": 0,
                        "hottest_c": 61.5,
                        "window_seconds": 30.0,
                    },
                }
            )
            + "\nEXIT="
            + ("1" if failed or off else "0")
        )

    def fake_ssh(self, command: str) -> str:  # noqa: C901, PLR0911, PLR0912  # a fake headset: one branch per command
        programs = {
            "pico4-userspace-check": lambda _command: self.userspace_check(),
            "pico4-imu stream": self.fake_imu,
            "pico4-valve-session-check": self.fake_valve_session,
        }
        for program, answer in programs.items():
            if command.startswith(program):
                return answer(command)
        if command.startswith("if systemctl is-active -q pico4-session.service; then"):
            return "SESSION-PAUSED" if getattr(self, "session_running", True) else ""
        if command.startswith("systemctl is-active -q pico4-session.service ||"):
            self.resumed_session = True
            return ""
        answers = {
            "cat /etc/overpressure/build-info": json.dumps(self.info),
            "uname -m": "aarch64",
            "uname -r": "7.2.0-pico4" if self.installed_system else "4.19.81",
            "id -u": "0",
            "cat /proc/mounts": "/dev/root / ext4 ro,noatime 0 0\n/dev/sda16 /data ext4 rw,noatime 0 0"
            if self.installed_system
            else "rootfs / rootfs rw 0 0",
        }
        if command in answers:
            return answers[command]
        if command.startswith("cat /sys/class/thermal/thermal_zone*/temp"):
            return "61.2"
        if command.startswith(("pico4-imu list", "systemctl status")):
            return "sensor evidence"
        if "test-run" in command:
            return f"{self.runner.run_id}\n{CHIP_ID}"
        if "SHELL-" in command:
            return "SHELL-42"
        if command.startswith("[ -e /.overpressure-writable ]"):
            return ""
        if command.startswith("for d in /sys/class/block"):
            return (
                "BLOCK sda 0\nBLOCK sda7 1\nBLOCK sda16 0\nBLOCK sda9 1"
                if self.installed_system
                else "BLOCK sda 1\nBLOCK sda1 1"
            )
        if command.startswith("head -c "):
            return self.runner.result["boot_sha256"] + "  -"
        if command.startswith("test -s"):
            return "READY"
        if "pico4-reboot" in command:
            self.stock = "bootloader" not in command
        return "boot log"

    def fake_http(self, endpoint: str, _timeout: float = 15) -> bytes:
        if endpoint == "cgi-bin/status":
            return b"PICO 4 Linux"
        if endpoint == "cgi-bin/log?boot":
            return self.runner.run_id.encode()
        return report(self.runner.run_id)

    installed_system = False

    def stage2_checks(
        self,
        *,
        firmware: bool = False,
        sensors: bool = False,
        steamvr: bool = False,
        installer: bool = False,
        part: str = "",
    ) -> dict[str, Any]:
        """Run the stage-2 checks as `dev check` runs them on the installed system; return their state."""
        self.installed_system = True
        self.imu_runs = 0
        self.info = {"kernel": "Linux version 7.2.0-pico4 test", "stock": "test"}
        dev = SimpleNamespace(s=SimpleNamespace(adb_serial="ABC"), ssh_argv=lambda command: ["ssh", command])
        # A stand-in with only what DevChecks uses of a Dev.
        self.runner = devloop.DevChecks(cast("devloop.Dev", dev), self.root / "check", self.info, {"chip_id": CHIP_ID})
        self.runner.installer_check = installer
        self.state: dict[str, Any] = {
            "installed": True,
            "gpu_firmware": firmware,
            "sensor_data": sensors,
            "steamvr": steamvr,
        }
        with (
            patch.object(self.runner, "command", side_effect=self.fake_command),
            patch.object(hw.time, "sleep"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            if part:
                self.runner.part_checks(self.state, part)
            else:
                self.runner.userspace_checks(self.state)
        return self.state

    def execute(self):
        with (
            patch.object(self.runner, "command", side_effect=self.fake_command),
            patch.object(self.runner, "http", side_effect=self.fake_http),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return self.runner.execute()

    def test_userspace_check_and_storage_on_the_installed_system(self):
        state = self.stage2_checks()
        self.assertEqual(state["check"]["status"], "passed")
        self.assertEqual(state["check"]["fan"], {"service": "active", "state": self.FAN_STATE})
        self.assertTrue((self.runner.folder / "userspace-check.json").exists())
        self.assertTrue((self.runner.folder / "storage-userspace.txt").exists())

    def test_a_failed_userspace_check_stops_the_stage2_checks(self):
        self.scenario = "userspace-check"
        with self.assertRaisesRegex(ValueError, "Userspace check failed"):
            self.stage2_checks(sensors=True, steamvr=True)
        self.assertFalse(any(c[0] == "ssh" and "pico4-imu" in c[-1] for c in self.calls))

    def test_head_imu_is_checked_with_sensor_data(self):
        for scenario, failed in (("", False), ("imu", True)):
            with self.subTest(scenario or "passing"):
                self.setUp()
                self.scenario = scenario
                if failed:
                    with self.assertRaisesRegex(ValueError, "Head IMU check failed"):
                        self.stage2_checks(sensors=True)
                else:
                    self.stage2_checks(sensors=True)
                self.assertEqual(self.state["imu"]["status"], "fail" if failed else "pass")
                self.assertTrue((self.runner.folder / "userspace-imu.json").exists())
                self.assertTrue((self.runner.folder / "userspace-sensors-list.txt").exists())

    def test_a_headset_that_moved_is_measured_again_by_the_installer(self):
        # #74: the installer's check measures again while the headset moves, then only warns.
        self.scenario = "moved-once"
        self.stage2_checks(sensors=True, installer=True, part="imu")
        self.assertEqual((self.imu_runs, self.state["imu"]["status"]), (2, "pass"))
        self.assertNotIn("warnings", self.runner.result)
        self.setUp()
        self.scenario = "moved"
        self.stage2_checks(sensors=True, installer=True, part="imu")
        self.assertEqual(self.imu_runs, 3)
        self.assertEqual(self.runner.result["warnings"], [hw.userspace.IMU_MOVED])

    def test_a_moving_headset_fails_the_developers_check_and_a_broken_imu_always(self):
        self.scenario = "moved"
        with self.assertRaisesRegex(ValueError, "Head IMU check failed"):
            self.stage2_checks(sensors=True, part="imu")
        self.assertEqual(self.imu_runs, 1)
        self.setUp()
        self.scenario = "imu"  # still, but wrong: no retry, no warning
        with self.assertRaisesRegex(ValueError, "Head IMU check failed"):
            self.stage2_checks(sensors=True, installer=True, part="imu")
        self.assertEqual(self.imu_runs, 1)

    def test_each_part_runs_alone(self):
        self.stage2_checks(sensors=True, steamvr=True, part="system")
        self.assertIn("check", self.state)
        self.assertNotIn("imu", self.state)
        self.assertFalse(any(c[0] == "ssh" and "pico4-valve-session-check" in c[-1] for c in self.calls))
        self.setUp()
        self.stage2_checks(sensors=True, steamvr=True, part="session")
        self.assertIn("valve_session", self.state)
        self.assertNotIn("check", self.state)
        self.setUp()
        # A system without the feature has nothing to check in that part.
        self.stage2_checks(part="session")
        self.assertNotIn("valve_session", self.state)
        self.setUp()
        with self.assertRaisesRegex(ValueError, "unknown part"):
            self.stage2_checks(part="cameras")

    def test_valve_session_is_checked_with_steamvr(self):
        for scenario, message in (
            ("", None),
            ("valve", "Valve session check failed"),
            ("slow", "missed its performance limits"),
        ):
            with self.subTest(scenario or "passing"):
                self.setUp()
                self.scenario = scenario
                if message:
                    with self.assertRaisesRegex(ValueError, message):
                        self.stage2_checks(sensors=True, steamvr=True)
                else:
                    self.stage2_checks(sensors=True, steamvr=True)
                valve = self.state["valve_session"]
                self.assertEqual((valve["frames"]["target"], len(valve["devices"])), ("msm", 3))
                self.assertEqual(valve["fan"]["after_run"]["duty"], 50)
                self.assertEqual(valve["performance"]["status"], "failed" if scenario == "slow" else "passed")
                self.assertEqual(self.state["valve_session_cooldown"], {"seconds": 0, "hottest_c": 61.2})
                self.assertTrue((self.runner.folder / "userspace-valve-session.json").exists())
                self.assertTrue((self.runner.folder / "userspace-valve-vrcompositor.txt").exists())
                # The session comes back, also after a failed check.
                self.assertTrue(self.resumed_session)

    def test_controllers_off_fail_dev_check_and_only_warn_in_the_installers_check(self):
        # #59: dev check counts every check; the installer's only warns.
        self.scenario = "controllers-off"
        with self.assertRaisesRegex(ValueError, "both controllers"):
            self.stage2_checks(sensors=True, steamvr=True)
        self.setUp()
        self.scenario = "controllers-off"
        self.stage2_checks(sensors=True, steamvr=True, installer=True)
        self.assertEqual(len(self.runner.result["warnings"]), 1)
        self.assertIn("no controllers", self.runner.result["warnings"][0])

    def test_valve_session_skipped_without_steamvr(self):
        state = self.stage2_checks(sensors=True)
        self.assertNotIn("valve_session", state)
        self.assertFalse(any("pico4-valve-session-check" in command[-1] for command in self.calls))

    def test_head_imu_skipped_without_sensor_data(self):
        state = self.stage2_checks()
        self.assertNotIn("imu", state)
        self.assertFalse(any(c[0] == "ssh" and "pico4-imu" in c[-1] for c in self.calls))

    def test_a_flash_run_takes_the_pico_4_s_words_and_its_unlock_token(self):
        # PICO OS's fingerprint, the preflight's hook and restart program, the status page's mark and pico4-reboot:
        # a run on overpressure's runner with the PICO 4's words passes and comes back to PICO OS, stock boot restored.
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.runner.result["boot_restore"], "android_boot_verified")
        self.assertTrue(hw.Runner.PREFLIGHT_HOOK and hw.Runner.PREFLIGHT_HOOK.is_file())  # its checks in the preflight
        self.assertTrue(any(cmd[-1].endswith("/hook.sh") for cmd in self.calls if cmd[0] == "adb"))
        self.assertTrue(any("OP_REBOOT=pico4-reboot" in cmd[-1] for cmd in self.calls if cmd[0] == "adb"))
        self.assertTrue(any("pico4-reboot bootloader" in cmd[-1] for cmd in self.calls))
        # The engineering ABL's unlock token, from the SoC ID, before each boot write and in the commands by hand.
        token = ["oem", device.unlock_token(CHIP_ID), "unlock"]
        fastboot = [cmd[3:] for cmd in self.calls if cmd[0] == "fastboot" and cmd[-1] != "devices"]
        writes = [n for n, words in enumerate(fastboot) if words[:2] == ["flash", "boot"]]
        self.assertEqual([fastboot[n - 1] for n in writes], [token, token])
        self.assertEqual(self.runner.result["manual_restore_commands"][0][3:], token)


class PreflightDefaultTests(unittest.TestCase):
    def test_the_newest_rootfs_tar(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            for i, name in enumerate(("pico4-stage1-a-rootfs.tar", "pico4-stage1-b-rootfs.tar", "other.tar")):
                (out / name).write_bytes(b"")
                os.utime(out / name, (1000 + i, 1000 + i))
            os.utime(out / "pico4-stage1-a-rootfs.tar", (5000, 5000))
            self.assertEqual(hw.newest_rootfs(out).name, "pico4-stage1-a-rootfs.tar")
            with self.assertRaises(SystemExit):
                hw.newest_rootfs(out / "missing")


class UserspaceStateTests(unittest.TestCase):
    def test_the_pico_4_s_userspace_is_known_by_its_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            # The archive goes once the system image is built; pico4-userspace.manifest.json tells what it was.
            archive = Path(folder) / "pico4-userspace.tar.zst"
            sha = "0" * 64
            manifest = {"archive": {"sha256": sha}, "packages": {}}
            archive.with_name("pico4-userspace.manifest.json").write_text(json.dumps(manifest))
            self.assertEqual(hw.userspace_state(archive)["sha256"], sha)
            self.assertEqual(hw.manifest_archive_sha256(archive), sha)


if __name__ == "__main__":
    unittest.main()
