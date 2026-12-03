# How it works

How each part of the PICO 4's system works and why, from the boot to Valve's VR session, with the verified results of
each part. For using the headset see [use](../use/README.md); for building and testing it, [develop](../develop/README.md).

| Document | Contents |
| --- | --- |
| [installed-system.md](installed-system.md) | the installed system: layout, how it starts, boot modes, boot images, built on the headset |
| [installer.md](installer.md) | the installer: the look at the headset, install, upgrade, the way back to PICO OS |
| [device-preparation.md](device-preparation.md) | identity, EDL backups, the engineering bootloader, unlock, verified hardware |
| [recovery.md](recovery.md) | overpressure's recovery |
| [kernel.md](kernel.md) | Valve's kernel on the PICO 4: its release, the display, the DSPs, the changes in overpressure/linux, the results |
| [graphics.md](graphics.md) | the GPU, Valve's Mesa, the panels and their refresh rates |
| [userspace.md](userspace.md) | the system image: where its packages come from, how it starts, flavours, the build, memory |
| [audio.md](audio.md) | the speakers and the microphone, PICO OS's calibration |
| [network.md](network.md) | Wi-Fi and internet over the USB cable |
| [xr/README.md](xr/README.md) | the XR hardware and the Monado driver: IMU, lenses, cameras, head tracking, room view, controllers |
| [session.md](session.md) | Valve's VR session: gamescope, SteamVR, the Steam client, games |
| [onboarding.md](onboarding.md) | the first-run setup and Overpressure Settings |
| [steam-link.md](steam-link.md) | PC VR through Steam Link |
| [desktop.md](desktop.md) | KDE Plasma in VR and desktop mode |
| [cooling.md](cooling.md) | the fan, the thermal policy, the VR CPU limits, the hardware and battery limits |
| [security.md](security.md) | logins, listening services, what is protected and what is not |
| [distribution.md](distribution.md) | what the project publishes, where every other file comes from, what is taken from PICO OS |
| [background.md](background.md) | the PICO 4 beside the Steam Frame, related public projects, Valve's licensing |

## The steps

The system was built in six steps, each with its document; what an owner gets is in the [README](../../README.md),
what comes next in the GitHub issues.

| Step | Status | Document |
| --- | --- | --- |
| 1 Recoverable device (EDL backups, engineering ABL, unlock, restore) | done | [device-preparation.md](device-preparation.md) |
| 2 Linux shell (Alpine initramfs, USB NCM/SSH, read-only storage) | verified on hardware | [recovery.md](recovery.md), [hardware-testing.md](../develop/hardware-testing.md) |
| 3 Native graphics (Valve's Mesa on msm, compressed scanout on both panels) | verified | [graphics.md](graphics.md) |
| 4 SteamOS-compatible userspace (Holo Core aarch64 + Steam Frame systemd 257.7) | verified | [userspace.md](userspace.md) |
| 5 XR hardware: IMU, Monado driver, lenses and IPD, cameras, controllers (inputs, vibration, positions), 6DoF (PICO OS's libSlam on the CDSP; Basalt selectable), colour room view | verified worn | [xr/README.md](xr/README.md) |
| 6 Valve's VR session: gamescope + SteamVR with `driver_monado` in direct mode through Turnip's display WSI | verified worn; 90 fps on the Frame's compositor path; the Steam client signs in, its library runs games through Proton and FEX, Android apps through Lepton, Steam Link from a PC; heavy games run at what the GPU allows | [session.md](session.md) |
