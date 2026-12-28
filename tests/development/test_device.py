# SPDX-License-Identifier: Unlicense
"""The PICO 4's device tool: its unlock token and unlock, its identity's checks, its panels, against fakes.

overpressure tests the device commands every headset shares (probe, backup, stage, restore-abl, restore-all, the
bootloader's restart) in its tests/test_devicecli.py.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from devices.phoenix.tooling.development import device, hardware_test, unlockfiles


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class ProtocolTests(unittest.TestCase):
    def test_vectors(self):
        # 1234567 = 0x12d687, masked to 0x12d206; max ID masks to 0xf7f3f37f.
        for number, token in ((0, "pico0"), (1, "picoX"), (1234567, "picoXDHD0B"), (0xFFFFFFFF, "picoMBM9M9BM")):
            self.assertEqual(device.unlock_token(number), token)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.identity = self.root / "device.json"
        self.record: dict[str, Any] = {
            "schema": 1,
            "serial": "ABC",
            "chip_id": 1234567,
            "fingerprint": "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/build:user/dev-keys",
            "oem_state": "true",
        }
        self.identity.write_text(json.dumps(self.record))
        self.backup = self.root / "backup"
        self.backup.mkdir()
        (self.backup / "abl.bin").write_bytes(b"original stock ABL")
        self.manifest = {
            "schema": 1,
            "identity": self.record,
            "files": {"abl.bin": device.devicecli.digest(self.backup / "abl.bin")},
        }
        (self.backup / "manifest.json").write_text(json.dumps(self.manifest))

    def args(self, command: str) -> list[str]:
        return [command, "--identity", str(self.identity), "--backup", str(self.backup)]

    def call(self, args: list[str]) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return device.main(args)

    def test_the_unlocks_preview_never_contacts_tools(self):
        with patch.object(device.devicecli, "run") as run:
            self.assertEqual(self.call(self.args("unlock")), 0)
            run.assert_not_called()

    def test_a_tampered_backup_blocks_the_unlock(self):
        (self.backup / "abl.bin").write_bytes(b"tampered")
        with patch.object(device.devicecli, "run") as run:
            self.assertEqual(self.call([*self.args("unlock"), "--execute", "--confirm-device", "ABC"]), 1)
            run.assert_not_called()

    def test_wrong_device_and_missing_wipe_ack(self):
        err = io.StringIO()
        with patch.object(device.devicecli, "run") as run, contextlib.redirect_stderr(err):
            self.assertEqual(device.main([*self.args("unlock"), "--execute", "--confirm-device", "OTHER"]), 1)
            self.assertEqual(device.main([*self.args("unlock"), "--execute", "--confirm-device", "ABC"]), 1)
            run.assert_not_called()
        self.assertIn("--confirm-device", err.getvalue())
        self.assertIn("--accept-data-loss", err.getvalue())

    def test_unknown_firmware_blocks_execution(self):
        self.record["fingerprint"] = self.record["fingerprint"].replace("5.13.7", "5.14.0")
        self.identity.write_text(json.dumps(self.record))
        with patch.object(device.devicecli, "run") as run:
            self.assertEqual(self.call(self.args("unlock")), 1)
            run.assert_not_called()

    def test_the_global_builds_with_the_verified_code_pass(self):
        same = "the verified build's code before the kernel"
        for version, state, support in (
            ("5.13.7", "true", "verified"),
            ("5.13.3", "true", same),
            ("5.13.8", "true", same),
            # sek: the seko build again with another AVB key; the install keeps the headset's own vbmeta.
            ("5.13.3", "", same),
            ("5.13.7", "", same),
            ("5.13.8", "", same),
            ("5.13.7", "false", same),  # as firmware.json and match call an empty state
        ):
            self.record["fingerprint"] = f"Pico/Phoenix_ovs/PICOA8110:10/{version}/build:user/dev-keys"
            self.record["oem_state"] = state
            self.identity.write_text(json.dumps(self.record))
            with self.subTest(version=version, state=state):
                # The saved record stays as it is: backups compare it as a whole.
                self.assertEqual(device.read_identity(self.identity), self.record)
                self.assertEqual(device.firmware_support(self.record), support)

    def test_the_china_builds_of_5_13_7_pass(self):
        for product, state in (("Phoenix", "true"), ("Phoenix", ""), ("phoenix", "false")):
            self.record["fingerprint"] = f"Pico/{product}/PICOA8110:10/5.13.7/build:user/dev-keys"
            self.record["oem_state"] = state
            self.identity.write_text(json.dumps(self.record))
            with self.subTest(product=product, state=state):
                self.assertEqual(device.read_identity(self.identity), self.record)
                self.assertEqual(device.firmware_support(self.record), "a China build: its own code before the kernel")

    def test_every_other_build_is_refused_with_its_reason(self):
        for product, version, state, reason in (
            ("Phoenix", "5.13.8", "true", "has not been compared"),
            ("Phoenix", "5.13.3", "", "the China build 5.13.7"),
            ("Phoenix_ovs", "5.13.9", "true", "has not been compared"),
            ("Phoenix_ovs", "5.12.0", "true", "has not been compared"),
        ):
            self.record["fingerprint"] = f"Pico/{product}/PICOA8110:10/{version}/build:user/dev-keys"
            self.record["oem_state"] = state
            self.identity.write_text(json.dumps(self.record))
            with self.subTest(product=product, version=version, state=state):
                with self.assertRaisesRegex(ValueError, reason):
                    device.read_identity(self.identity)
                with self.assertRaisesRegex(ValueError, "Nothing was changed"):
                    device.read_identity(self.identity)

    def test_other_pico_headsets_are_refused(self):
        for model in (
            "Pico/Phoenix_ovs/PICOA9210:10/5.13.7/x:user/dev-keys",  # another model number
            "Pico/Sparrow/PICOA8110:10/5.13.7/x:user/dev-keys",  # another codename
            "Pico/Hermes/A7H10:10/5.13.7/x:user/dev-keys",
        ):
            self.record["fingerprint"] = model
            self.identity.write_text(json.dumps(self.record))
            with self.assertRaisesRegex(ValueError, "original PICO 4"):
                device.read_identity(self.identity)

    def test_the_pico_4_pro_and_enterprise_are_refused(self):
        # They share the PICO 4's fingerprint; PICO OS tells them apart by model and memory.
        for model, ddr in (
            ("PICO 4 Pro", "DDR5"),
            ("PICO 4 Enterprise", "DDR5"),
            ("PICO 4 Pro", "DDR4"),
            ("PICO 4", "DDR5"),
        ):
            self.record.update(model=model, ddr_type=ddr)
            self.identity.write_text(json.dumps(self.record))
            with self.assertRaisesRegex(ValueError, "Pro and Enterprise are not verified"):
                device.read_identity(self.identity)
        # A probe that got no answer is refused too; the PICO 4 itself passes.
        self.record.update(model="", ddr_type="DDR4")
        self.identity.write_text(json.dumps(self.record))
        with self.assertRaisesRegex(ValueError, "as nothing"):
            device.read_identity(self.identity)
        self.record.update(model="PICO 4", ddr_type="DDR4")
        self.identity.write_text(json.dumps(self.record))
        self.assertEqual(device.read_identity(self.identity)["model"], "PICO 4")
        # An identity saved before the probe read them stays valid.
        del self.record["model"], self.record["ddr_type"]
        self.identity.write_text(json.dumps(self.record))
        device.read_identity(self.identity)

    def test_an_enterprise_can_be_backed_up_and_not_written(self):
        self.record.update(model="PICO 4 Enterprise", ddr_type="DDR5")
        self.identity.write_text(json.dumps(self.record))
        self.manifest["identity"] = self.record
        (self.backup / "manifest.json").write_text(json.dumps(self.manifest))
        loader = self.root / "loader.elf"
        loader.write_bytes(b"loader")
        edl = ["--loader", str(loader), "--edl", "edl-ng"]
        backup = ["backup", "--identity", str(self.identity), "--backup", str(self.root / "new"), *edl]
        backup += ["--edl-luns", "0"]

        def refused(command: list[str]) -> bool:
            errors = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                code = device.main(command)
            return code == 1 and "Pro and Enterprise are not verified" in errors.getvalue()

        self.assertEqual(self.call(backup), 0)
        # After the backup in the same process, every command that writes is refused still.
        restore = [*self.args("restore-abl"), *edl, "--partition", "abl", "--readback", str(self.root / "read")]
        stage = [*self.args("stage"), *edl, "--partition", "abl", "--readback", str(self.root / "read")]
        stage += ["--image", str(loader), "--sha256", "0"]
        for command in (restore, stage, [*self.args("restore-all"), *edl], self.args("unlock")):
            self.assertTrue(refused(command), command[0])
        # The Pro has the same memory, but nothing has run on it.
        self.record["model"] = "PICO 4 Pro"
        self.identity.write_text(json.dumps(self.record))
        self.assertTrue(refused(backup))

    def test_the_probe_records_model_and_memory(self):
        answers = {
            "ro.build.fingerprint": "Pico/Phoenix_ovs/PICOA8110:10/5.13.7/x:user/dev-keys",
            "ro.oem.state": "true",
            "pxr.vendorhw.product.model": "PICO 4",
            "ro.vendor.ddr_type": "DDR4",
        }

        def run(argv: list[str], *_: object, **__: object) -> str:
            return answers.get(argv[-1], "0x1234")

        output = self.identity.with_name("probed.json")
        with (
            patch.object(device.devicecli, "run", side_effect=run),
            patch.object(device.android, "select_device", return_value="ABC"),
        ):
            self.call(["probe", "--adb", "adb", "--output", str(output)])
        record = json.loads(output.read_text())
        self.assertEqual((record["model"], record["ddr_type"]), ("PICO 4", "DDR4"))

    def test_hwtest_runs_the_settings_adb_and_fastboot_unless_named(self):
        class ParsedError(Exception):
            pass

        given: list[tuple[object, object]] = []

        def stop(args: object) -> None:
            given.append((getattr(args, "adb", None), getattr(args, "fastboot", "-")))
            raise ParsedError

        preflight = ["preflight", "--rootfs", "x.tar"]
        flash = ["flash-run", "--serial", "A", "--image", "i", "--backup", "b", "--confirm-device", "A"]
        with patch.object(device.COMMANDS, "default_tools", side_effect=stop):
            for argv in (preflight, flash, [*flash, "--adb", "/opt/adb"]):
                with self.assertRaises(ParsedError):
                    hardware_test.main(argv)
        self.assertEqual(given, [(None, "-"), (None, None), ("/opt/adb", None)])

    def test_the_panel_decides(self):
        sharp = "console=x msm_drm.dsi_display0=qcom,mdss_dsi_sharp_ls026b3sa_90_video: overpressure.part=recovery"
        self.assertEqual(device.check_panel(sharp), "sharp_ls026b3sa")
        with self.assertRaisesRegex(ValueError, "nt57900.*not verified"):
            device.check_panel("msm_drm.dsi_display0=qcom,mdss_dsi_innolux_nt57900_90_video:")
        with self.assertRaisesRegex(ValueError, "names no panel"):
            device.check_panel("console=x")

    def test_the_panel_in_pico_os(self):
        # PANEL_PROBE's output on PICO OS 5.13.7, where the shell may not read the command line.
        denied = "cat: /proc/cmdline: Permission denied\n"
        log = (
            "11-09 11:07:36.430   927  1623 I Dpps    : DppsFactoryImpSDM::GetLtmXmlParser():842 "
            "panel_name {}_90hz_video_mode_dsi_panel\n"
        )
        shown = 'Display 1234 (HWC display 0): port=129 pnpId=QCM displayName="{}"\n'
        sharp = denied + log.format("sharp_ls026b3sa") + shown.format("sharp ls026b3")
        self.assertEqual(device.check_panel_in_pico_os(sharp), "sharp_ls026b3sa")
        # The log has rotated past the boot: SurfaceFlinger's short name.
        self.assertEqual(device.check_panel_in_pico_os(denied + shown.format("sharp ls026b3")), "sharp_ls026b3sa")
        # The other panel, by either source.
        with self.assertRaisesRegex(ValueError, "nt57900_innolux is not verified"):
            device.check_panel_in_pico_os(denied + log.format("nt57900_innolux"))
        with self.assertRaisesRegex(ValueError, "innolux_nt57 is not verified"):
            device.check_panel_in_pico_os(denied + shown.format("innolux nt57"))
        # Nothing readable: refused.
        for output in (denied, denied + shown.format("")):
            with self.assertRaisesRegex(ValueError, "names no display panel"):
                device.check_panel_in_pico_os(output)
        # A readable command line decides, as before.
        cmdline = "msm_drm.dsi_display0=qcom,mdss_dsi_innolux_nt57900_90_video:\n" + shown.format("sharp ls026b3")
        with self.assertRaisesRegex(ValueError, "nt57900 is not verified"):
            device.check_panel_in_pico_os(cmdline)

    def test_the_unlock_files_are_checked_before_they_are_written(self):
        root = self.root

        class Settings:
            def path(self, name: str) -> Path:
                return root / "assets" / f"{name}.elf"

        with self.assertRaisesRegex(ValueError, "not the known file"):
            unlockfiles.fetch(Settings(), log=lambda _: None, read=lambda _: b"other")
        self.assertFalse((self.root / "assets" / "engineering_abl.elf").exists())
        self.assertEqual({f.setting for f in unlockfiles.FILES}, {"engineering_abl", "loader"})
        for item in unlockfiles.FILES:
            self.assertTrue(item.url.startswith("https://"))
            self.assertRegex(item.sha256, "^[0-9a-f]{64}$")

    def test_the_memory_picks_the_loader(self):
        # An unknown memory gets no loader rather than a guessed one.
        def loaders(memory: str) -> list[str]:
            files = unlockfiles.files_for(memory)
            return [f.member.rpartition("/")[2] for f in files if f.setting != "engineering_abl"]

        self.assertEqual(loaders("DDR4"), ["prog_firehose_ddr.elf"])
        self.assertEqual(loaders("DDR5"), ["prog_firehose_lite.elf"])
        with self.assertRaisesRegex(ValueError, "no Firehose loader is known"):
            unlockfiles.files_for("")

    def restarting_headset(self, commands: list[list[str]], gone: int = 2) -> Any:  # noqa: ANN401  # device.run's fake
        """Fake fastboot for a headset that leaves USB for @p gone listings after each restart into its bootloader."""
        state = {"gone": 0}

        def fake(command: list[str], timeout: float = 60) -> str:  # noqa: ARG001  # device.run's signature
            commands.append(command)
            if command[-1] == "devices":
                if state["gone"]:
                    state["gone"] -= 1
                    return ""
                return "ABC fastboot"
            if command[-2:] == ["reboot", "bootloader"]:
                state["gone"] = gone
            if command[-1] == "device-info":
                return "Device unlocked: true\nDevice critical unlocked: true"
            return "OKAY"

        return fake

    def test_unlock_checks_after_reboot_and_stops_on_failure(self):
        commands = []
        fake = self.restarting_headset(commands)
        args = [*self.args("unlock"), "--execute", "--confirm-device", "ABC", "--accept-data-loss"]
        with (
            patch.object(device.devicecli, "run", side_effect=fake),
            patch.object(device.devicecli, "CLOCK", FakeClock()),
        ):
            self.assertEqual(self.call(args), 0)
        sent = [command[3:] for command in commands if command[-1] != "devices"]
        # A fresh bootloader session first: a locked headset is in the fastboot its failed boot left,
        # where the unlock flags cannot be saved. The OEM authorization belongs to the new session.
        self.assertEqual(sent[0], ["reboot", "bootloader"])
        self.assertEqual(sent[1][0], "oem")
        self.assertEqual(sent[1][-1], "unlock")
        # Real engineering ABL rejected persistent unlock writes until permissive
        # mode was enabled. Normal unlock must also precede critical unlock.
        self.assertEqual(
            sent[2:5],
            [
                ["oem", "setenforce", "0"],
                ["flashing", "unlock"],
                ["flashing", "unlock_critical"],
            ],
        )
        self.assertEqual(sent[-2], ["reboot", "bootloader"])
        self.assertEqual(sent[-1], ["oem", "device-info"])
        with patch.object(device.devicecli, "run", side_effect=["ABC fastboot", ValueError("failure")]) as run:
            self.assertEqual(self.call(args), 1)
            self.assertEqual(run.call_count, 2)

        # Unlocked before (a new install after the way back): the bootloader refuses the unlock as
        # done, as the PICO 4's does; the check after the reboot still decides.
        def unlocked_before(command: list[str], timeout: float = 60) -> str:  # noqa: ARG001  # device.run's signature
            if command[-2:] in (["flashing", "unlock"], ["flashing", "unlock_critical"]):
                msg = "Command failed (1): FAILED (remote: '\\tDevice already : unlocked!')"
                raise ValueError(msg)
            return fake(command)

        commands.clear()
        with (
            patch.object(device.devicecli, "run", side_effect=unlocked_before),
            patch.object(device.devicecli, "CLOCK", FakeClock()),
        ):
            self.assertEqual(self.call(args), 0)
        self.assertEqual(commands[-1][-2:], ["oem", "device-info"])
        commands.clear()
        locked = self.restarting_headset(commands)

        def still_locked(command: list[str], timeout: float = 60) -> str:
            return "Device unlocked: false" if command[-1] == "device-info" else locked(command, timeout)

        with (
            patch.object(device.devicecli, "run", side_effect=still_locked),
            patch.object(device.devicecli, "CLOCK", FakeClock()),
        ):
            self.assertEqual(self.call(args), 1)


if __name__ == "__main__":
    unittest.main()
