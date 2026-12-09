# Valve's VR session

The Steam Frame's VR session on the PICO 4, on Valve's Steam Frame 7.2 kernel.

| | |
| --- | --- |
| Works (worn) | 90 frames/s on both panels; the Steam client signs in and runs its library: x86 games through Proton and FEX, Android apps through Lepton; Steam Link from a PC |
| How | Valve's `gamescope-session.target`: gamescope (OpenVR backend) and SteamVR 2.17.10, whose compositor drives the panels in direct mode through Turnip's display WSI on msm; `driver_monado` supplies the headset and both controllers in 6DoF from the PICO 4 driver of [xr/README.md](xr/README.md) |
| Code | units, drop-ins, scripts and SteamVR files in [`pico4-session`](https://github.com/overpressure/packages/tree/main/phoenix/pico4-session), the checks in [`pico4-checks`](https://github.com/overpressure/packages/tree/main/phoenix/pico4-checks); `pico4-monado`, `overpressure-gamescope`, `overpressure-mangohud`, `pico4-swapchain-usage` in [overpressure/packages](https://github.com/overpressure/packages); setup panel in [pico4-monado's tools](https://github.com/overpressure/packages/tree/main/phoenix/pico4-monado) |
| Results | [kernel.md](kernel.md#results) |

Valve's packages come from the Frame's public repository ([userspace.md](userspace.md)); the build
output stays private.

What the owner meets first, the first-run setup and Overpressure Settings, is in [onboarding.md](onboarding.md);
Steam Link in [steam-link.md](steam-link.md); the desktop in [desktop.md](desktop.md).

## What the Frame runs

From its packages (`deckard-steamvr-session` 1.6.1-8, `deckard-steamvr-rel` r25358740,
`deckard-steam-rel` r1790377368) and the field notes of
[frame-control](https://github.com/saphid/frame-control) and
[steam-frame-nixos](https://github.com/y0usaf/steam-frame-nixos):

```text
sddm (autologin steamos) ─► start-gamescope-session gamescope-session.target   (user manager)
  gamescope-session.service   gamescope --backend openvr --xwayland-count 2 ... (one SteamVR overlay per app)
  steamvr.service             vrstartup → vrserver, vrcompositor, vrdashboard (CEF)
  steam.service               Steam client (-steamos3 -vrgamepadui), unpacked into ~/.local/share/Steam
system: dsp_service, steamvr-program-ble (controller radio firmware), deckard-fpga, v4l2loopback, ...
```

- **Display.** `vrcompositor` drives the panels in *direct mode*: it finds the display through
  `VK_KHR_display`, acquires it with the DRM fd (`VK_EXT_acquire_drm_display`) and paces itself with
  `VK_EXT_display_control`'s vblank events. The Frame's display is also one 4320×2160 DSI connector on `msm`.
- **Tracking.** `driver_cv` with Valve's camera tracking on the Frame's DSP (`dsp_service`), FPGA and
  controller radio; none of this hardware exists on the PICO 4.
- **OpenXR.** SteamVR is the session user's OpenXR runtime (`~/.config/openxr/1/active_runtime.json`).

## How the PICO 4 runs it

| Frame | PICO 4 |
| --- | --- |
| sddm autologin | `pico4-session.service`: a logind session for `steamos` through PAM, whose user manager starts the session target |
| `driver_cv`, `dsp_service`, FPGA, radio firmware | `driver_monado` with the PICO 4 driver of [xr/README.md](xr/README.md) in `vrserver` |
| Direct mode through Valve's Turnip on `msm` | the same, paced by `pico4-swapchain-usage` (four images, one frame ahead, vblanks signalled 5 ms early) |
| DRM syncobjs, System V semaphores | the same; the kernel provides them |
| `driver_frame_hmd`'s SteamVR settings | the session user's `steamvr.vrsettings` ([below](#steamvr-configuration)) |
| Steam client | the same package and unit ([below](#the-steam-client)) |
| — | Monado as a system service, the OpenXR runtime outside Valve's session |

### The session

[`pico4-session.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-session.service) (wanted by
`graphical.target`, needs `/dev/dri/renderD128`) runs
[`/usr/libexec/pico4/session`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/session) as `steamos` (uid 1000)
through the PAM stack [`pico4-session`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-session), without
authentication. `pam_env` runs before `pam_systemd` and sets class `user`, type `wayland` and seat
`seat0` ([`session.pam-env`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/session.pam-env)), as sddm does: a session
without a terminal would not get class `user`, and only with it does logind start the user manager and
count the session as active. gamescope opens the seat through logind (libseat). The unit also pulls in
`pico4-slamd` (the head tracker) and `pico4-vr-performance` (PICO OS's VR CPU limits,
[cooling.md](cooling.md)).

The script waits up to 10 s for the user manager, waits until a previous session's SteamVR has stopped,
resets the user units' failure counters (`systemctl --user reset-failed`) and execs Valve's
`start-gamescope-session` with the target `session-switch` recorded: the one `/etc/overpressure/session.conf`
names (`PICO4_SESSION_TARGET=...`), else the one sddm's autologin names, as on the Frame. That is
`gamescope-session.target`, or `plasma-session.target` in [desktop mode](desktop.md). SteamVR's first
start links it as the OpenXR runtime. There is no session without SteamVR.

Restarts:

- A session that ends by itself starts again after 5 s (`Restart=always`, as sddm's `Relogin=true`).
  Five starts within ten minutes stop it until the next boot or a deliberate start; deliberate restarts
  reset the count first (`systemctl reset-failed pico4-session.service`).
- A SteamVR that ends without a requested stop (a crashed `vrcompositor`) ends the session
  ([`steamvr-ended`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steamvr-ended)). Restarting only SteamVR
  would leave gamescope bound to the dead compositor: every DMA-BUF import of Steam's panel fails and
  the panel never shows. gamescope ignores the stop; its unit's 10 s end it.
- A SteamVR that failed for good (its start limit, [below](#valves-packages)) ends the session through
  `pico4-steamvr-failed.service`; otherwise `gamescope-session.target` stays up without SteamVR and the
  lenses stay dark.
- A requested restart of `steamvr.service` keeps the session and restarts gamescope with it. A
  deliberate stop stays stopped.

[`70-pico4-xr.rules`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-xr/70-pico4-xr.rules) opens the XR hardware
to the `video` group, of which `steamos` is a member: the controller radio (`spidev0.0`), the lens MCU's
UART (`ttyHS1`), the cameras' V4L2 and media nodes, the DRM card nodes and the dma-buf heaps.
`pico4-userspace-check` confirms `steamos` can open `/dev/dri/card0`, `/dev/spidev0.0`, `/dev/ttyHS1`,
`/dev/media0` and `/dev/video0`.

### Valve's packages

The build installs `deckard-steamvr-rel` (SteamVR), `deckard-steamvr-session`, `jq` (its `steamvr`
script), `at-spi2-core` (the dashboard's `vrwebhelper` links ATK and AT-SPI), `xorg-xhost` and
`xorg-xrdb` (`gamescope-onready` runs them) and the Steam client ([below](#the-steam-client)). `sddm`
counts as installed for dependency resolution only (`!sddm` in [packages.txt](https://github.com/overpressure/packages/blob/main/headsets/phoenix/steamos/packages.txt)).

Not extracted (`NoExtract` in [pacman.conf](https://github.com/overpressure/packages/blob/main/headsets/phoenix/steamos/pacman.conf)): the Frame's tracking driver
(`drivers/cv`), the firmware of the Frame's headset, its controller radio and other controllers, the
Windows binaries, and the eye-tracking and calibration tools. The Index, Vive, Touch and Frame controller
resources stay: SteamVR's remapping for the PICO 4's controllers needs their types, and the Frame's
Android games bind only the Frame controller ([Controllers in games](#controllers-in-games)). SteamVR's
Android client stays for Lepton. SteamVR's desktop tools (`vrmonitor`, `overlay_viewer`, `hellovr_sdl`)
are installed without the Qt5 and GLEW they need.

Masked system units: `sddm`, `dsp_service`, `steamvr-program-ble` (a firmware OTA for the Frame's radio,
which must never run against the PICO's station), `steamvr-set-kernel-thread-priorities` (its script
stops at its first entry here; `pico4-kthread-priorities` sets its values), `steamvr-v4l2loopback`,
`steamvr-web-debug-portforward`, `steam-web-debug-portforward`. Masked user units (global):
`steamvr-v4l2cam`, `steamvr-proxmicmute` and `steamos-scheduler` (`scx_lavd` needs an option Valve's
kernel configuration leaves out).
[`pico4-micmute`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-audio/pico4-micmute.service) replaces
`steamvr-proxmicmute`: it mutes PipeWire's default microphone while the wear sensor reports the headset
off the head (`$XDG_RUNTIME_DIR/pico4-worn`, written by the driver). The input method,
`ibus-gamescope`, runs with the Frame's `ibus`.

`steamvr-logs` forwards SteamVR's logs to the journal (identifiers `vrserver`, `vrcompositor`,
`vrclient_*`). Its `inotify_simple` is installed for Python 3.12 only; the build links it into the
image's Python.

**gamescope** is the Frame's version, upstream commit `ea3579ed` (Valve's 3.16.28-1), built as
`overpressure-gamescope` with one fix: its window manager added a window again on ReparentNotify to the root,
and the duplicate entries read a freed Vulkan override surface every vblank, which crashed gamescope
and the session. The patch makes `add_win()` skip a window it already lists (upstream's master still
has the bug). The build bundles libliftoff, vkroots, wlroots, libdisplay-info and wayland-protocols
1.47 statically, as Valve's binary does, with SDL2, AVIF screenshots, libei, PipeWire, DRM and OpenVR.

**MangoHud.** gamescope's session starts `mangoapp`, the Steam client's performance overlay. The Frame's
MangoHud links libraries of its private base, so `overpressure-mangohud` builds upstream's 0.8.4 from its
release archive with bundled subprojects, without NVIDIA support. The build fails if
`gamescope-session` does not start `mangoapp` or the program is missing: gamescope's reaper restarts a
`mangoapp` that cannot start without end. In VR mode each layer of an app's frame is a subview of its
SteamVR overlay (`….layer1` to `….layer7`); `mangoapp`'s window is one of them, so the HUD shows over
apps in gamescope, not over the Steam client's own UI (a SteamVR overlay gamescope forwards). Only the
panels show it, not gamescope's screenshots.

Further adaptations:

| Where | What | Why |
| --- | --- | --- |
| [`gamescope-session.service` drop-in](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/gamescope-session.service.d-50-pico4.conf) | `WLR_LIBINPUT_NO_DEVICES=1` | input comes through SteamVR's overlays and gamescope's EIS socket |
| | `MESA_LOADER_DRIVER_OVERRIDE=zink` | OpenGL on the GPU for Xwayland's glamor (and DRI3 for X11 clients), zink on Turnip ([graphics.md](graphics.md#opengl)) |
| [`steam.service` drop-in](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steam.service.d-50-pico4.conf) | `MESA_LOADER_DRIVER_OVERRIDE=zink` | OpenGL on the GPU for the client, its web helper and its games |
| | `STEAM_EXTRA_ARGS=-cef-use-vulkan` | the web helper composites on ANGLE's Vulkan backend; on its OpenGL backend the UI flickers ([The Steam client](#the-steam-client)) |
| | `STEAM_LAUNCH_WRAPPER_AFFINITY_LIST`, `STEAM_DESKTOP_APP_AFFINITY_LIST` `0xf0` | games on cores 4–7 ([The Steam client](#the-steam-client)) |
| | `STEAM_ENABLE_VOLUME_HANDLER=1` | without it Steam shows the volume keys' popup but leaves the volume alone |
| | `ExecStartPre` `steam-proton-mapping`; `wait-first-run` (`55-pico4-first-run.conf`) | Proton stable instead of Experimental; the [first-run setup](onboarding.md#first-run-setup) |
| [`steamvr.service` drop-in](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steamvr.service.d-50-pico4.conf) | `XRT_COMPOSITOR_SCALE_PERCENTAGE=100` | `driver_monado` recommends the panel's render size, not Monado's 140 % |
| | `PICO4_FRAMES_AHEAD=1`, `PICO4_VSYNC_LEAD_US=5000` | the pacing of [SteamVR's display](#steamvrs-display) |
| | `PICO4_LAZY_DEPTH_CLEAR=1` | the lens distortion pass clears its depth buffer only in the frames that use it ([SteamVR's display](#steamvrs-display)) |
| | `Wants=`, `After=` [`pico4-steamvr-prepare.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-steamvr-prepare.service) | before each start: the shared memory ended processes left goes, and the image's SteamVR settings reach the user's file ([below](#steamvr-configuration)) |
| | `ExecStop=-…vrstartup -shutdown` (exit status ignored) | at a session stop `vrserver` is often gone and the shutdown request exits 255; counted as failed launches, three in a row make Valve's `steamvr-health-check` reset the Steam installation. A crash still fails the unit |
| [`/usr/bin/displays_turn_off_drm_master`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/displays_turn_off_drm_master) | does nothing | stands in for the Frame's tool that `steamvr.service` runs at `ExecStopPost` (a missing program fails the unit) |
| [`pico4-kthread-priorities.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-kthread-priorities.service) | the Frame's values: `gpu-worker` and `crtc_event:N` SCHED_RR 99, `atomic-worker-N` 88, `spi0` and the soundwire interrupt threads 80; workqueues `msm`, `ring0`–`ring3`, `dsi_drm_work_0/1` priority 90 (Valve's `prio` attribute) | SteamVR's threads run at SCHED_RR 99 and would hold back their own submissions and flips; `ring0` at nice 0 delays the compositor's GPU jobs by up to 6 ms |
| `/opt/steamvr/bin/linuxarm64/vrcompositor-launcher` | `cap_sys_nice=eip` | the compositor raises its priority |
| `~/.steam/steam`, `~/.steam/root` | links to `~/.local/share/Steam` | SteamVR finds its logs and Steam through them (the Frame's `RUNSTEAM.sh` makes them) |
| [`steamvr.service` start limit](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/50-pico4-restart-limit.conf) | restarts 25 s apart (`RestartMode=direct`), at most three starts in five minutes, then `pico4-steamvr-failed.service` ends the session | Valve's unit restarts always and a start takes 15–20 s, so systemd's default limit never applies; each start resets the controller radio, so a crash loop buzzed the controllers without end. `RestartMode=direct` keeps the unit out of the failed state between restarts. The session script resets the counter per session |

### The Steam client

`deckard-steam-rel` (a native aarch64 client) installs the client as a 671 MiB bundle,
`/usr/lib/steam/steam.tar.zst`, with Valve's `steam.service`, which `gamescope-session.target` wants.

- **First start.** `steam-health-check --track-started` finds no `~/.local/share/Steam/.install-complete`
  and unpacks the bundle there (2.5 GB, on the data partition). `select_steam.sh` and `RUNSTEAM.sh` then
  run `steamrtarm64/steam -deckard -gamepadui -steamdeck -steamos3 -vrgamepadui`; its UI is a SteamVR
  overlay through gamescope.
- **Update.** The bundle is older than the current client of its beta branch (`linux_arm64_beta_…`), so
  the first start downloads about 650 MB, installs it and restarts (exit status 42), once per release.
- **The client's own setup (OOBE)** does not run. `steamui.so` counts `oobe_completed` and
  `oobe_stage_2_completed` (`CompletedOOBEStage1`, `CompletedOOBE` in `~/.steam/registry.vdf`) as done on
  SteamOS whenever the login controller knows no account, unless `/etc/steamos-oobe-image` (Valve's
  factory image) exists. An empty data partition therefore goes straight to the sign-in, which writes
  both keys. Force OOBE (`ForceOOBE`) runs it only in test mode. On the factory image the recovery is welcome,
  language, time zone, network and update; stage 2, after the login, Steam Controller pairing and
  firmware, controller pairing, underscan and audio. The [first-run setup](onboarding.md#first-run-setup) covers it.
- **Time zone.** The client's setting runs `/usr/bin/steamos-polkit-helpers/steamos-set-timezone ZONE`
  (one of its 62 zones). The image's
  [own helper](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steamos-set-timezone) has timedated set
  a zone of the system's zoneinfo, which
  [polkit](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/50-pico4-timezone.rules) allows the session user.
- **Device type.** `steamclient.so` sets it from the device tree's first `compatible` entry and `model`:
  5001 (Steam Frame) for `qcom` with a model containing `SM8650`; `valve`, `lenovo` and `OEM` entries give
  544 (Deck), 545 (Legion Go S) and 546 (Steam Machine); anything else on SteamOS is 541 (generic). The
  PICO 4's `pico,phoenix` gives 541. The client sends it to Steam's servers; the guided tour, the Frame's
  controller pairing settings, the library's Frame compatibility labels and the hardware names in its
  texts follow it.
- **Guided tour.** The Frame's tour (controller pairing, health, playspace, laser mouse, system button,
  PC pairing) starts in VR only on device type 5001, so not here; replayed from the quick access menu's
  help it shows the generic SteamOS pages. Its done-mark is `Deck_GuidedTourVersionSeen` in
  `localconfig.vdf`.
- **Undeclared libraries.** The current client needs GTK 2 (`libgtk-x11-2.0.so.0` for `steamui.so` and
  `vgui2_s.so`; without it it exits 255 at once) and IBus (`libibus-1.0.so.5` for `steamwebhelper`). No
  aarch64 repository has GTK 2, so the build makes `overpressure-gtk2` from GTK 2.24.33 (libraries and modules
  only); the Frame's repository has `libibus`. The client polls processes with `lsof`. Its `libvideo.so`
  links the FFmpeg 8 and libvpx 6 it brings in `steamrtarm64`, resolving with the image's libva.
- **Repair loop.** The client's health check counts a start that ends within 5 s, or with an error within
  two minutes, as a failure; after five in a row it unpacks the bundle again, undoing any update. SteamVR's
  health check does the same after three failed SteamVR launches in a row (counted in `$XDG_RUNTIME_DIR`,
  cleared by a reboot).
- **Launch timeout.** SteamVR's dashboard shows a spinner until the client's VR interface sets its
  overlay's ready flag; after 120 s it shows "There was an issue launching Steam" with one button,
  "Restart Steam Frame", which restarts the headset. SteamVR names the Frame there on any hardware.
- **Games.** For Windows games the client downloads Proton 11 (ARM64), which runs the game inside Steam
  Linux Runtime 4 for arm64; pressure-vessel's bubblewrap uses the kernel's user namespaces. Beat Saber
  is playable under Proton and FEX, below real time; SteamVR's reprojection carries it to 90 Hz
  (measurements in [kernel.md](kernel.md#results)). Games with an Android build (Cubism) start through Valve's
  Lepton, in a rootless podman container, as on the Frame.
- **Game cores.** `steam-launch-wrapper` pins games to `STEAM_LAUNCH_WRAPPER_AFFINITY_LIST`. Valve's
  `0xf8` (cores 3–7) includes the XR2's core 3, a Cortex-A55 (`cpu_capacity` 351; the A77s 871, the
  prime core 1024). The image sets `0xf0`, cores 4–7, the mask PICO OS's VR service gives a VR app
  (`qvrservice_config.txt`). The GPU's top level is 587 MHz, PICO OS's VR level: the 670 MHz OPP is not
  in this speed bin.
- **Which Proton.** The client takes Valve's per-game recommendation: Proton stable (11.0 ARM64, DXVK
  2.7) for Beat Saber and Pools, Proton Experimental for others (The Lab). Experimental's DXVK 3.1
  requires `storageBuffer8BitAccess`, which Turnip offers only on Adreno 7xx; on the Adreno 650 DXGI
  finds no adapter and the game crashes in `dxgi.dll`. `steam-proton-mapping` (`ExecStartPre`, while the
  client is stopped) maps every game whose latest recommendation is Experimental to Proton stable in
  `config.vdf` as a user mapping (priority 250); the user's own mappings and the rest of the file stay
  unchanged, and new games are covered from the client's next start. On Proton stable The Lab starts with
  head tracking and controllers, far below real time. Inside a game's container SteamVR's client does
  not see `/usr/share/steamvr-monado` and logs "driver not found"; games start without it.
- **UI on the GPU.** On ANGLE's OpenGL backend (zink on Turnip) the client's overlay alternates between
  the new and an older frame from the moment a dialog opens until the next full repaint.
  `-cef-use-vulkan` (`--use-angle=vulkan`, commented out in the Frame's `RUNSTEAM.sh`) puts ANGLE on
  Turnip directly: no flicker, and the web helpers use 0.84 instead of 0.92 cores on the sign-in page.
  CPU compositing (`-cef-disable-gpu-compositing`) does not flicker either but takes 2.06 cores.
- **The Frame's system updater is not installed** (`atomupd-daemon`, `steamos-atomupd-client`): it must
  never run here. The client polls `steamos-select-branch` and `steamos-update`, which call
  `atomupd-manager`; the image's [`atomupd-manager`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/atomupd-manager)
  answers as an up-to-date system on the stable branch (`rel`, "No update available") and refuses to
  switch or update. The image's `/usr/bin/steamos-polkit-helpers/steamos-update` calls it directly (no
  root needed). OS and BIOS checks answer "up to date" (`steamos-update` exit 7, `jupiter-biosupdate
  check` exit 0). Once per start the updater proxy request over D-Bus fails (no `atomupd-daemon`), and
  the Steam Deck's `jupiter-initial-firmware-update check` and `jupiter-dock-updater --check` end in 127,
  as on the Frame: no repository ships them. `steam-runtime-launcher-service` is not packaged for arm64;
  the client disables it.

### Monado as a service

A development runtime outside Valve's session: the driver's OpenXR test clients (`pico4-openxr-pose`,
`pico4-openxr-display`, [xr/README.md](xr/README.md#running-it)) run through it with the session stopped.
[`pico4-monado.socket`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-monado.socket) listens on
`/run/pico4-monado/monado_comp_ipc` (mode 0666); the first client starts
[`pico4-monado.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-monado.service), which takes the
display in direct mode with three swapchain images.

### SteamVR's display

`vrcompositor` presents through `VK_KHR_display` on Turnip's display WSI: one 4320×2160 display at 90 Hz.

- **Pacing and compressed scanout.** [`pico4-swapchain-usage`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-swapchain-usage/pico4-swapchain-usage.c),
  an implicit Vulkan layer active only in `vrcompositor`, removes the storage usage the compositor never
  uses, so its swapchain images can be compressed, and paces it: four images, one frame ahead
  (`PICO4_FRAMES_AHEAD`), vblanks signalled 5 ms early (`PICO4_VSYNC_LEAD_US`). It publishes the lead in
  `$XDG_RUNTIME_DIR/pico4-display-lead-us`, and `driver_monado` predicts that much further.
- **The lens distortion pass's depth clear.** The compositor's last pass, the lens distortion at 4320×2160, has a
  depth buffer for what the system layer draws there, and clears it every frame. While a game shows, nothing in
  the pass tests or writes depth, and without tiling (`VRCOMPOSITOR_TU_DEBUG=sysmem`, Valve's setting) that clear
  is 1.3 of the pass's 2.7 ms. With `PICO4_LAZY_DEPTH_CLEAR=1` the layer begins the pass with a compatible render
  pass that loads no depth, and clears the buffer (`vkCmdClearAttachments`) before the first pipeline that tests or
  writes depth: a frame that draws with depth finds it cleared as before, the others save the clear. At 72 Hz
  with Beat Saber's menu showing, the compositor's GPU time went from 2.69 to 1.36 ms per frame (198 to 101 ms
  per second) with the same pacing (72.0 frames per second, 99.8 % shown once); with the system layer drawn in
  that pass, so with depth in use, the pass takes 4.68 instead of 5.32 ms, the later clear being a draw of 0.67 ms.
  At the GPU's limit that is the difference between frames shown and frames repeated: Beat Saber's menu rendered
  at 2460×2460 per eye, so that it takes 10.5 ms of GPU per frame at 72 Hz as in a song, had 95.3 % of its frames
  shown once instead of 85.6–88.8 %, with the compositor at 2.19 instead of 2.88 ms per refresh.
- **What the check sees.** `msm-frame-stats` reports the web helpers' share of the GPU and how long
  before its vblank each frame's last compositor job ended; a vblank without a job counts as 0. The share
  depends on the client's library home: for a minute or two after the client starts it zooms its art and
  redraws its blur filters (about 12 backdrop blurs of 100 px over a blurred, zooming image, at
  device pixel ratio 1.5) every frame, 55 web frames/s at about 4 ms of GPU each, 22–24 % of the GPU; the
  compositor and the web helpers then fill the 11.1 ms of a refresh, and the margin varies from 0.1 to
  5.3 ms between session starts. Afterwards the panels stay visible and the share is 0 %. The check
  measures after that phase (`msm-frame-stats quiet`). Turnip's tile mode and ANGLE's backend change
  that cost by less than 15 %; the client's own Low Performance Mode (`library_low_perf_mode`, also set
  by Reduce Motion) turns those effects off, and is off as on the Frame. A game that saturates the GPU
  gives 0 ms and fails.
- **Where a frame without a job lost its time.** `msm-frame-stats trace SECONDS PID OUT` records the same
  events with the GPU's submits and flushes and the scheduler's switches; `msm-frame-stats misses OUT`
  splits each late job into the time from the vblank before to its submit, the submit's wait to its flush,
  the GPU's wait and the GPU's own time, against the medians of the frames on time, and names the threads
  that held the submitting thread's core and the other processes' GPU time in that refresh.
- **The compositor crashes at a stop.** About 40 ms after `Cleaning up`, with the render thread and every
  client gone, `vrcompositor` calls a virtual method of a freed object (`vrcompositor+0x106a10`, the
  function with "Unable to release resource of unknown type") and ends with SIGSEGV. Any client overlay
  that ever had an image through `SetOverlayRaw` or `SetOverlayFromFile` triggers it, even a cleared
  1×1 one; images through `SetOverlayTexture` (Vulkan) do not, so the project's panels use Vulkan
  textures. A stop still crashes with the Steam client, the settings and the room view all stopped, so
  the remaining source is unknown (SteamVR's dashboard is untested), as is whether other SteamVR
  installations do this. It costs a core dump of about 6 MB: `coredump.conf.d/50-pico4-limit.conf` keeps
  core dumps within 1 GB, and `steamvr.service`'s result stays clean.

### SteamVR configuration

The session user's [steamvr.vrsettings](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steamvr.vrsettings) (in
`~/.local/share/Steam/config`):

- disables `driver_cv`, `driver_frame_hmd`, `driver_frame_controller`, `driver_indexhmd`,
  `driver_indexcontroller`, `driver_htc` and `driver_prism`, enables and forces `driver_monado`
  (`forcedDriver`, `activateMultipleDrivers` off, `requireHmd`), and sets `enableLinuxVulkanAsync`:
  without it the compositor creates no compute queue and stops at an assertion; with it, it shares
  Turnip's single queue;
- carries the Frame's compositor, dashboard, power and tessellation settings from
  `frame_hmd_additional.vrsettings`, which SteamVR loads only with the Frame's driver: the Facet renderer,
  the system layer in the distortion pass (1400×1400), simplified and achromatic distortion
  shaders, scanout scaling, overlay quality 1, the blue dome, 72 Hz as the default per-app refresh rate.
  Left out are only eye tracking, cameras, VR link, the CV driver and SteamOS power profiles. One value
  differs: the system layer is drawn without MSAA (`renderSystemLayerInDistortPassMSAA` 0, the Frame's 3),
  which saves the compositor about 2 ms of GPU per refresh whenever Steam's library, the dashboard or the
  keyboard shows, and worn, in a blind comparison, looked the same;
- follows the wear sensor for standby: `driver_monado` reports `/proximity` ([xr/README.md](xr/README.md)) and
  `power.pauseCompositorOnStandby` is on;
- carries the Frame's room-setup settings: a prompt for room setup when a game starts without a play
  area (`promptForChaperoneAtGameLaunch`, `requireChaperoneAtGameLaunch` off), no floor detection at the
  start, no automatic re-centring of the play area or on user interaction, boundary style 2.

The file lives on the data partition, copied from the image only on an install's first boot, and SteamVR
rewrites it; [`steamvr-settings`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steamvr-settings) sets every key
of the image's copy (`/usr/share/pico4/steamvr.vrsettings`) in it before each start and keeps all others.
It runs in `pico4-steamvr-prepare.service`, which `steamvr.service` waits for: Valve's unit starts SteamVR
in an `ExecStartPre=` of its own, so a step added to its `ExecStartPre=` ran once `vrserver` and
`vrcompositor` had read the file, and `vrserver` then wrote its own values back over the image's. A newer
image's setting never took effect. Before it, [`shm-clean`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/shm-clean)
removes the shared memory ended processes left in `/dev/shm`: a SteamVR restart ends the Steam client
with Valve's session, and it leaves its buffers there (`u1000-Shm_*`, up to 60 MB a restart, a few
hundred MB with a game running), in memory until the next boot; once `/dev/shm` is full, Steam and
wineserver end with SIGBUS. It removes the session user's files that no process maps or holds open and
that have not changed for a minute, and FEX's `fex-<pid>-stats` of ended processes, and nothing while a
`vrcompositor` runs, whose maps its capabilities close to the user. The next Steam client is not running
yet then, as Valve's `steam.service` starts after `steamvr.service`; it uses some of the same names again.
[openvrpaths.vrpath](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/openvrpaths.vrpath) (in `~/.config/openvr`) registers
`/usr/share/steamvr-monado` as an external driver, the runtime in `/opt/steamvr` and configuration and
logs under `~/.local/share/Steam`; `steamvr_first_init.sh` keeps both files. `pico4-monado` installs
`driver_monado.so` in `bin/linuxarm64`, where SteamVR for linuxarm64 looks (Monado's install says
`linux64`).

[`monado-steamvr-pico4.patch`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/monado-steamvr-pico4.patch) adapts
`driver_monado`:

- the render target is one eye (2160×2160): OpenVR asks per eye, Monado's screen spans both;
- the controllers' pose is the PICO 4 aim pose, the frame of their render models, which are PICO OS's
  own (`{monado}pico4_controller_left`, `_right`, [controllers.md](xr/controllers.md#inputs-poses-and-vibration)), with a haptic output;
- positions marked valid count, not only tracked ones, so controllers not yet acquired appear where the
  arm model places them;
- inputs a controller lacks are left out: one profile serves both hands, A/B on the right, X/Y on the left;
- the headset answers `IVRDisplayComponent_003`'s `ComputeInverseDistortion` with the exact inverse of
  its lens function (`pico4_hmd_compute_inverse_distortion`, a bisection along the ray from the lens
  centre). The Facet renderer builds its distortion mesh from it; SteamVR's numeric inversion fails at
  the border of the view, where stretched triangles flicker magenta during head turns.

SteamVR's dashboard has default bindings only for some controller types, so
[`pico4-vrcompositor-bindings.json`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-vrcompositor-bindings.json)
is the profile's `default_bindings` for `openvr.component.vrcompositor`: a press of `/input/system` (PICO
button right, menu button left) toggles the dashboard, a double press the room view
([room-view.md](xr/room-view.md)), and holding the PICO button recenters; the right controller's Capture button
(`/input/menu`) takes a screenshot, as on PICO OS. The aim pose is the laser. Each hand has
the whole laser mouse, as Valve binds the Touch controllers, which share the PICO 4's layout; one controller
is enough for the desktop:

| Input | Laser |
| --- | --- |
| Trigger | left click |
| Joystick click | right click (as on the Frame) |
| Grip | middle click |
| A or X | home |
| B or Y | back |
| Joystick | scroll |

The dashboard's content is the Steam client's VR UI (`vrgamepadui`), so it shows once the client runs.

#### Controllers in games

SteamVR has its own type for the PICO 4's controllers, `pico_controller`: a stub profile and a remapping
(`default_pico_controller_profile.json`, `default_pico_controller_remapping.json` in SteamVR's
`resources/input`) with inputs under Touch's names. A game gets its own bindings for that type, or its
Touch bindings with Touch simulated, or its Index, Vive or OpenXR generic bindings remapped. vrserver
creates those source types from the resource-only drivers `oculus`, `indexcontroller` and `htc`; without
them the remapping fails ("Could not find input profile for controller type: oculus_touch"). Monado's
generated type, `monado_bytedance_pico4_controller`, has no game bindings and no remapping, so it gives
games no input.

The driver therefore reports `pico_controller` with
[`pico4-controller-profile.json`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-controller-profile.json)
(installed as `pico4_controller_profile.json`), whose `remapping` is SteamVR's own file.
`monado-steamvr-pico-controller.patch` names the inputs as SteamVR's profile does: trigger (value, click,
touch), grip (value, click), joystick (x, y, click, touch), A/B or X/Y (click, touch), `/input/system`
(menu button left, PICO button right), `/input/menu` on the right (the Capture button; on the left it is the
same button as `/input/system`, so the profile names it once) and the haptic output. The poses are the render model's components
(`aim`, `tip`, `grip`, `handgrip`, `openxr_aim`, `openxr_grip`; `tooling/controllers/controllermodel.py`).

The Frame's Android games (Cubism) bind only the Frame controller
(`/interaction_profiles/valve/frame_controller_valve`). The image keeps the Frame controller's SteamVR
resources (without firmware), and the build adds its layout
([frame-controller-remapping.json](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/frame-controller-remapping.json)) to
`default_pico_controller_remapping.json`, the only remapping SteamVR reads for `pico_controller`.
Without it those controllers stay at the origin without input.

### Performance and heat

Measured results are in [kernel.md](kernel.md#results) and [cooling.md](cooling.md); open work in
[the issues](https://github.com/overpressure/phoenix/issues).

## Build

The session's parts are packages of the userspace (overpressure's `build/build-userspace.sh`,
[building.md](../develop/building.md#the-userspace-build)):

| Package | Sources | Installs |
| --- | --- | --- |
| `pico4-swapchain-usage` | [pico4-swapchain-usage](https://github.com/overpressure/packages/tree/main/phoenix/pico4-swapchain-usage), [PKGBUILD](https://github.com/overpressure/packages/blob/main/phoenix/pico4-swapchain-usage/PKGBUILD) | `libVkLayer_PICO4_swapchain_usage.so` |
| `overpressure-mangohud` | MangoHud 0.8.4 release archive, [PKGBUILD](https://github.com/overpressure/packages/blob/main/common/overpressure-mangohud/PKGBUILD) | `mangoapp`, `mangohud`, `mangohudctl`, the MangoHud layer |
| `pico4-monado` | [PKGBUILD](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/PKGBUILD) and patches, [pico4-monado](https://github.com/overpressure/packages/tree/main/phoenix/pico4-monado) | `monado-service`, the OpenXR runtime, `driver_monado` |
| `overpressure-gamescope` | upstream gamescope at `ea3579ed` and two patches (a window added once; [clicks](desktop.md) for windows that are not Steam's) | gamescope |
| `deckard-steamvr-rel`, `deckard-steamvr-session` | the Frame's repository | SteamVR in `/opt/steamvr`; the session's scripts and user units |
| `steamdeck-kde-presets`; Plasma, kwin, Dolphin, Konsole | the Frame's repository; Holo's | [the desktop](desktop.md) |

[`pico4-session`](https://github.com/overpressure/packages/tree/main/phoenix/pico4-session) adds the units, drop-ins, PAM stack, session script and the SteamVR
files, [`pico4-xr`](https://github.com/overpressure/packages/tree/main/phoenix/pico4-xr) the udev rules, [`pico4-checks`](https://github.com/overpressure/packages/tree/main/phoenix/pico4-checks) `pico4-valve-session-check`.

## Run

Valve's session starts at boot. As root on the headset (`overpressure dev ssh COMMAND...`),
minding the heat:

```sh
systemctl restart pico4-session.service
runuser -u steamos -- env HOME=/home/steamos XDG_RUNTIME_DIR=/run/user/1000 \
  timeout 3 /opt/steamvr/bin/linuxarm64/vrcmd --pollposes      # SteamVR's device poses
```

Through the Monado service, with the session stopped:

```sh
systemctl stop pico4-session.service
XDG_RUNTIME_DIR=/run/pico4-monado pico4-openxr-display 30
systemctl stop pico4-monado.service             # releases the hardware
systemctl start pico4-session.service
```

SteamVR's logs are in `/home/steamos/.local/share/Steam/logs`.

### pico4-valve-session-check

[`pico4-valve-session-check [--seconds SECONDS]`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-checks/pico4-valve-session-check)
runs Valve's session for a bounded time and returns to the configured one:

1. It saves `session.conf`, stops the Monado service, records the hottest thermal zone (below 200 °C),
   removes SteamVR's old logs, selects `gamescope-session.target` and restarts `pico4-session.service`.
2. It waits up to 180 s for the compositor's "Startup Complete". Once `vrserver` answers it sets
   `power.turnOffScreensTimeout` to an hour, since a still headset off the head would enter standby
   after 5 s and pause the compositor. It waits 20 s for the dashboard's startup stalls, then until the
   Steam client's web helpers take less than 2 % of the GPU over 5 s, at most 180 s more (`msm-frame-stats
   quiet`; `settle_seconds` is the whole wait, `web_helpers_quiet` its result): after the client starts,
   its library home zooms its art for a minute or two and redraws its blur filters every frame, about
   4 ms of GPU per frame on the A650, and then draws nothing. Then `msm-frame-stats` records SECONDS
   (default 30) of flip, vblank and GPU job events.
3. It checks that `gamescope-session.target`, `steamvr.service` and `gamescope-session.service` are
   active, that the compositor started without an assertion and gamescope connected to it, that frames
   were recorded, and that SteamVR reports the headset and both controllers (`vrcmd --pollposes`).
4. It sets the standby timeout back to 5 s, restores the configured session and checks that
   `pico4-session.service` is active again.

It prints one JSON object (schema 1): status and errors, startup time, unit states, what the
compositor's log shows, the frame statistics, each device's position (m) and rotation (rad), and the
hottest zone and fan state (`pico4-fan state`, [cooling.md](cooling.md#checks)) before and after. Exit
status 0 only if `status` passed.

`performance` is a separate verdict from
[`session-performance`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-checks/session-performance) over the measured
window only:

| Measure | Limit |
| --- | --- |
| commits per second | at least 95 % of the panels' refresh rate, from their vblanks: 85.5 at 90 Hz, 68.4 at 72 Hz (the Frame's default per-app rate, which a fresh install has) |
| late commits (more than 1.5 refreshes after the one before) | at most 1 % |
| stalls (gaps between commits above 100 ms) | none |
| compositor's job margin before its vblank, p99 | at least 1 ms |
| hottest thermal zone at the end | at most 90 °C ([cooling.md](cooling.md)) |

It also reports the window's length, GPU time per job (`gpu_ms`), the web helpers' GPU share and the
longest gap. On the host, `validate_valve_session` in [tooling/checks/userspace.py](../../tooling/checks/userspace.py)
also requires frames from msm (`target` msm), at least 36 commits/s, vblanks within 1 % of 90 or 72 Hz, finite
poses for the three devices with a position for each controller, the fan record (a state or null), and a
passed performance verdict.

### Acceptance

`overpressure dev check` runs the stage-2 checks on the installed system
([hardware-testing.md](../develop/hardware-testing.md)). After the userspace check and the head IMU, when the
build's manifest lists `deckard-steamvr-rel`, it stops the session (until SteamVR and the client have
exited), waits until the hottest zone is below 70 °C (180 s at most), runs
`pico4-valve-session-check --seconds 30` (`VALVE_SESSION_*` in [tooling/checks/userspace.py](../../tooling/checks/userspace.py))
and keeps SteamVR's logs and the session user's journal with the results. The session runs again
afterwards, also after a failed check.

## Verified results

Current results are in [kernel.md](kernel.md#results).

| Check | Result |
| --- | --- |
| `vrcompositor` killed once in a running session | the session ends and a new one runs within about 25 s; the new gamescope imports Steam's panel without an error; a requested restart of `steamvr.service` keeps the session and restarts gamescope, without an error |
| The system layer without MSAA | in Steam's quiet library at 90 Hz the compositor takes 5.06 instead of 7.11 ms of GPU per refresh (MSAA 0 and 1 alike, 2 and 3 alike); behind Beat Saber's menu 2.68 ms either way; sharpening and FVTAA off change neither; worn, the two looked the same |

## Open work

See [the issues](https://github.com/overpressure/phoenix/issues).
