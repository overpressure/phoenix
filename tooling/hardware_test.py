# SPDX-License-Identifier: Unlicense
"""Bounded, serial-bound PICO 4 tests: the preflight on PICO OS, and flash-run with the stock boot restored."""

from __future__ import annotations

import functools
import json
import time
from pathlib import Path

from overpressure.api.v1 import REPO, acceptance, contract, stage1
from overpressure.api.v1.evidence import require

from . import device, userspace

ROOT = Path(__file__).resolve().parent.parent  # devices/phoenix
#: The boot image header versions whose fields the stock and test images are compared by.
MAX_HEADER_VERSION = 2
#: What PICO OS shows to identify the headset, one line each.
IDENTITY_COMMANDS = (
    "getprop ro.build.fingerprint",
    "getprop ro.oem.state",
    "cat /sys/devices/soc0/serial_number",
    "getprop sys.boot_completed",
)
#: What stage 1 shows to prove it is this test run on this headset: the run ID and the SoC serial.
STAGE1_PROOF = (contract.TEST_RUN, "/sys/devices/soc0/serial_number")
PROOF_COMMAND = "; ".join(f"cat {path}" for path in STAGE1_PROOF)


prepare_image = stage1.prepare_image
#: overpressure's acceptance runner's names, as the PICO 4's tooling knows them.
proven = acceptance.proven
PROOF_COMMAND, STAGE1_PROOF = acceptance.PROOF_COMMAND, acceptance.STAGE1_PROOF
validate_preflight, validate_report = acceptance.validate_preflight, acceptance.validate_report
prepare_restore_image = acceptance.prepare_restore_image
system_counted_read_only = acceptance.system_counted_read_only
manifest_archive_sha256 = functools.partial(acceptance.manifest_archive_sha256, prefix="pico4")
userspace_state = functools.partial(acceptance.userspace_state, prefix="pico4")


class Runner(acceptance.AcceptanceRunner):
    """The PICO 4's acceptance run on overpressure's runner: its checks of the installed system, its words."""

    FINGERPRINT = r"Pico/[Pp]hoenix(?:_ovs)?/PICOA8110:10/\S+"
    STOCK = "PICO OS"
    NAME = "an original PICO 4"
    PREFIX = "pico4"
    PREFLIGHT_SCRIPT = ROOT / "scripts/preflight-device.sh"
    PREFLIGHT_DIR_VARIABLE = "PICO4_PREFLIGHT_DIR"
    STATUS_MARKER = b"PICO 4 Linux"
    REBOOT = "pico4-reboot"

    def authorization(self, chip_id: int) -> list[str]:
        """Return the engineering ABL's per-session authorization for a write (its unlock token)."""
        return ["oem", device.unlock_token(chip_id), "unlock"]

    def userspace_checks(self, state: dict) -> None:
        """Everything checked in a running stage 2, in the order each feature builds on the last."""
        self.system_checks(state)
        if state["sensor_data"]:
            self.head_imu(state)
            self.session_checks(state)

    #: The parts the installer's check runs one by one (dev check --part), each one task of its checklist.
    PARTS = ("system", "imu", "session")

    def part_checks(self, state: dict, part: str) -> None:
        """Run one part of the stage-2 checks: the system, the head IMU, or Valve's session with SteamVR.

        A part the system was not built with (no sensor data, no SteamVR) has nothing to check and passes.
        """
        if part == "system":
            self.system_checks(state)
        elif part == "imu":
            if state.get("sensor_data"):
                self.head_imu(state)
            else:
                print("   this system has no head IMU data: nothing to check", flush=True)
        elif part == "session":
            if state.get("sensor_data") and state.get("steamvr"):
                self.session_checks(state)
            else:
                print("   this system has no Valve session: nothing to check", flush=True)
        else:
            msg = f"unknown part {part!r}: one of {', '.join(self.PARTS)}"
            raise ValueError(msg)

    def system_checks(self, state: dict) -> None:
        """Check the installed system: systemd, storage, the USB link, the session's units, fan, power, graphics."""
        self.installed = bool(state.get("installed"))
        output = self.ssh("pico4-userspace-check --wait 240; echo EXIT=$?", 300)
        report, _, code = output.rpartition("EXIT=")
        (self.folder / "userspace-check.json").write_text(report.strip() + "\n", encoding="utf-8")
        for name, command in (
            ("journal", "journalctl -b --no-pager -o short-monotonic"),
            ("units", "systemctl list-units --all --no-pager --plain"),
            ("analyze", "systemd-analyze; systemd-analyze blame --no-pager | head -n 40"),
            ("dmesg", "dmesg"),
        ):
            self.evidence(f"userspace-{name}.txt", command)
        value = json.loads(report)
        state["check"] = {
            k: value.get(k) for k in ("status", "errors", "systemd", "versions", "vulkan", "fan", "power")
        }
        state["warnings"] = userspace.power_warnings(value.get("power"))
        self.save()
        for warning in state["warnings"]:
            print(f"   warning: {warning}", flush=True)
        repair = userspace.mcu_fault(value.get("fan"))
        require(repair is None, repair or "")
        require(code.strip() == "0", "Userspace check failed")
        userspace.validate_check(value, require_vulkan=state["gpu_firmware"])
        # The storage and identity guarantees of stage 1 must hold in stage 2.
        self.assertions("-userspace")

    def head_imu(self, state: dict) -> None:
        """Step 5: stream the head IMU through the sensor DSP (docs/xr.md).

        The check needs the headset still. The installer's check measures again while it moved, a few times,
        and a headset that never lies still is a warning: its IMU streams, it was only not checked at rest.
        """
        print(">> head IMU: sensor DSP and SSC stream", flush=True)
        for name, command in (
            ("sensors-units", "systemctl status --no-pager -l pico4-slpi pico4-sensorspd"),
            ("sensors-list", "pico4-imu list accel gyro"),
        ):
            self.evidence(f"userspace-{name}.txt", command)
        attempts = userspace.IMU_STILL_ATTEMPTS if self.installer_check else 1
        code, value, moved = "", {}, False
        for attempt in range(1, attempts + 1):
            output = self.ssh(
                f"pico4-imu stream --rate {userspace.IMU_RATE_HZ:g} --seconds 10 --check --orientation; echo EXIT=$?",
                120,
            )
            report, _, code = output.rpartition("EXIT=")
            (self.folder / "userspace-imu.json").write_text(report.strip() + "\n", encoding="utf-8")
            value = json.loads(report)
            state["imu"] = {k: value.get(k) for k in ("status", "failures", "streams", "orientation")}
            self.save()
            moved = code.strip() != "0" and userspace.imu_moved(value)
            if not moved:
                break
            if attempt < attempts:
                print(
                    f"   the headset moved during the IMU check: leave it still, again in "
                    f"{userspace.IMU_STILL_WAIT_SECONDS} s",
                    flush=True,
                )
                time.sleep(userspace.IMU_STILL_WAIT_SECONDS)
        if moved and self.installer_check:
            print(f"   warning: {userspace.IMU_MOVED}", flush=True)
            self.result.setdefault("warnings", []).append(userspace.IMU_MOVED)
            self.save()
            return
        require(code.strip() == "0", "Head IMU check failed")
        userspace.validate_imu(value)

    def session_checks(self, state: dict) -> None:
        """Valve's session with SteamVR on the panels, the session paused for it and started again after."""
        if state.get("steamvr"):
            paused = self.pause_session()
            try:
                self.valve_session(state)
            finally:
                if paused:
                    self.resume_session()

    def pause_session(self) -> bool:
        """Stop the session for Valve's session check; True if it ran.

        Valve's session holds the panels and the controller radio (SteamVR's
        driver_monado). The session's stop returns before the user manager has
        stopped SteamVR and the Steam client, so this waits for them (bounded):
        a check started earlier lost the controller radio and frames.
        """
        for name, command in (
            (
                "session",
                (
                    "loginctl list-sessions --no-pager; loginctl user-status steamos --no-pager -l; "
                    "runuser -u steamos -- env XDG_RUNTIME_DIR=/run/user/1000 "
                    "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus "
                    "systemctl --user list-units --no-pager --plain"
                ),
            ),
        ):
            self.evidence(f"userspace-{name}.txt", command)
        output = self.ssh(
            "if systemctl is-active -q pico4-session.service; then systemctl stop pico4-session.service; "
            f"for i in $(seq {userspace.SESSION_STOP_SECONDS}); do "
            f"pgrep -u {userspace.SESSION_USER} -x '{userspace.SESSION_PROCESSES}' >/dev/null || break; "
            "sleep 1; done; echo SESSION-PAUSED; fi",
            userspace.SESSION_STOP_SECONDS + 60,
        )
        return "SESSION-PAUSED" in output

    def resume_session(self) -> None:
        """Start the session again, unless Valve's session check already did."""
        self.ssh(
            "systemctl is-active -q pico4-session.service || { systemctl reset-failed pico4-session.service; "
            "systemctl start pico4-session.service; }; true",
            90,
        )

    def valve_session(self, state: dict) -> None:
        """Step 6: Valve's VR session with gamescope and SteamVR on the panels (docs/session.md).

        The check runs gamescope-session.target briefly (it heats the headset
        quickly, docs/cooling.md), then returns to the configured session.
        driver_monado gives SteamVR the headset and controllers.
        """
        print(">> Valve's session: gamescope and SteamVR with driver_monado", flush=True)
        # The tests before it warmed the headset; let it cool first (bounded).
        started, hottest = time.monotonic(), None
        while True:
            try:
                hottest = float(
                    self.ssh(
                        "cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | "
                        "awk '$1 < 200000 && $1 > m {m = $1} END {print m / 1000}'",
                        30,
                    )
                )
            except ValueError:
                break
            if (
                hottest < userspace.VALVE_SESSION_START_C
                or time.monotonic() - started > userspace.VALVE_SESSION_COOLDOWN_SECONDS
            ):
                break
            time.sleep(5)
        state["valve_session_cooldown"] = {"seconds": round(time.monotonic() - started), "hottest_c": hottest}
        self.save()
        # Its stderr (systemctl's notes among it) stays out of the JSON. The check takes up to 180 s for the
        # startup, 20 s and up to 180 s more until Steam's web helpers are quiet, then the measured seconds.
        output = self.ssh(
            f"pico4-valve-session-check --seconds {userspace.VALVE_SESSION_SECONDS} "
            "2>/run/overpressure/valve-session.log; echo EXIT=$?",
            600,
        )
        report, _, code = output.rpartition("EXIT=")
        (self.folder / "userspace-valve-session.json").write_text(report.strip() + "\n", encoding="utf-8")
        logs = f"/home/{userspace.SESSION_USER}/.local/share/Steam/logs"
        for name, command in (
            ("valve-session.log", "cat /run/overpressure/valve-session.log"),
            ("valve-vrcompositor.txt", f"cat {logs}/vrcompositor.txt"),
            ("valve-vrserver.txt", f"tail -n 400 {logs}/vrserver.txt"),
            ("valve-journal.txt", "journalctl -b --no-pager -o short-monotonic _UID=1000 | tail -n 2000"),
        ):
            self.evidence(f"userspace-{name}", command)
        value = json.loads(report)
        frames = value.get("frames") if isinstance(value.get("frames"), dict) else {}
        state["valve_session"] = {
            **{
                k: value.get(k)
                for k in (
                    "status",
                    "errors",
                    "startup_seconds",
                    "session",
                    "compositor",
                    "devices",
                    "max_temp_c",
                    "fan",
                )
            },
            "frames": {k: frames.get(k) for k in ("target", "commits", "commit_hz", "vblank_hz", "late")},
            "performance": value.get("performance"),
        }
        self.save()
        print(
            f"   integration: {value.get('status')}; {userspace.format_valve_performance(value.get('performance'))}",
            flush=True,
        )
        warnings = userspace.validate_valve_session(value, installer=self.installer_check)
        if not warnings:
            require(code.strip() == "0", "Valve session check failed")
        for warning in warnings:
            print(f"   warning: {warning}", flush=True)
            self.result.setdefault("warnings", []).append(warning)
        self.save()


def newest_rootfs(out: Path = REPO / "out") -> Path:
    """Return the newest stage-1 root file system tar the image build wrote."""
    tars = sorted(out.glob("pico4-stage1-*-rootfs.tar"), key=lambda p: p.stat().st_mtime)
    if not tars:
        msg = "no rootfs tar in out/: run overpressure build first"
        raise SystemExit(msg)
    return tars[-1]


def main(argv: list[str] | None = None) -> int:
    """Run the acceptance runner's command line: preflight or flash-run (overpressure's, with the PICO 4's runner)."""
    return acceptance.main(Runner, argv, default_tools=device.COMMANDS.default_tools, rootfs=newest_rootfs)
