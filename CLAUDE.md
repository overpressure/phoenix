# CLAUDE.md: PICO 4 (phoenix)

Guidance for working on the PICO 4's headset module for overpressure, this repository, with its own releases
(overpressure's [CLAUDE.md](https://github.com/overpressure/overpressure/blob/main/CLAUDE.md) has the general
rules): Linux and a SteamOS-compatible userspace on the original PICO 4 (2022,
codename *phoenix*, Snapdragon XR2), on **Valve's kernel** (the Steam Frame's 7.2 with the project's
changes in [overpressure/linux](https://github.com/overpressure/linux), pinned by `kernel.json`,
[docs/internals/kernel.md](docs/internals/kernel.md)) with Valve's Mesa.
overpressure's recovery in `recovery` runs on Valve's kernel too. The stock Android kernel (4.19.81-perf+,
PICO OS 5.13.7/5.13.8) runs neither: it stays in the acceptance runner's boot image and on the way back to
PICO OS. The headset builds its own system (docs/internals/installed-system.md#built-on-the-headset); the installer needs no
build on the PC. This repository is dropped into `devices/phoenix/` of an overpressure checkout (for
development a clone: `git clone https://github.com/overpressure/phoenix devices/phoenix`). Paths are relative
to this repository; commands run from the overpressure checkout's root. Commits go to this repository by pull
request; a change overpressure's generic code needs lands there first (keeping the headset interface, `api` in
`headset.json`, backwards compatible), then here. The tooling and its tests import overpressure only through
`overpressure.api.v2`, and never its window or command line. CI runs this repository against overpressure's `main`.

## Where things stand

The status of each step is in [README.md](README.md); what comes next is this repository's GitHub issues.
Each step has its own document:

| Step | Status | Document |
| --- | --- | --- |
| 1 Recoverable device (EDL backups, engineering ABL, unlock, restore) | done | [docs/internals/device-preparation.md](docs/internals/device-preparation.md) |
| 2 Linux shell (Alpine initramfs, USB NCM/SSH, read-only storage) | verified on hardware | [docs/internals/recovery.md](docs/internals/recovery.md), [docs/develop/hardware-testing.md](docs/develop/hardware-testing.md) |
| 3 Native graphics (Valve's Mesa on msm, compressed scanout on both panels) | verified | [docs/internals/graphics.md](docs/internals/graphics.md) |
| 4 SteamOS-compatible userspace (Holo Core aarch64 + Steam Frame systemd 257.7) | verified | [docs/internals/userspace.md](docs/internals/userspace.md) |
| 5 XR hardware: IMU, Monado driver, lenses and IPD, cameras, controllers (inputs, vibration, positions), 6DoF (PICO OS's libSlam on the CDSP; Basalt selectable), colour room view | verified worn | [docs/internals/xr/](docs/internals/xr/README.md) |
| 6 Valve's VR session: gamescope + SteamVR with `driver_monado` in direct mode through Turnip's display WSI | verified worn; 90 fps on the Frame's compositor path; the Steam client signs in, its library runs games through Proton and FEX, Android apps through Lepton, Steam Link from a PC; heavy games run at what the GPU allows | [docs/internals/session.md](docs/internals/session.md) |

Installed system ([docs/internals/installed-system.md](docs/internals/installed-system.md)): Valve's kernel in `boot` (no ramdisk), the
system image read-only in `super`, data in `userdata`, overpressure's recovery in `recovery`. The
kernel mounts `super` and starts its `preinit`, which mounts the data and executes systemd; a failure
reboots into `recovery`. Powered off on the cable it starts in charger mode. The installer installs,
upgrades and restores to stock ([docs/use/install.md](docs/use/install.md), [docs/internals/installer.md](docs/internals/installer.md)). Cooling: [docs/internals/cooling.md](docs/internals/cooling.md).
Build system, the build container, tests and the Windows environment: [docs/develop/](docs/develop/README.md).

## Backlog

This repository's GitHub issues; the rules are in overpressure's CLAUDE.md.

## Documentation

The PICO 4's documents are in `docs/` here, its overview in `README.md` here; overpressure's
CLAUDE.md has the rules (facts only, no work logs). `python scripts/check-docs.py --repo devices/phoenix`
checks the links; a link may not leave this repository, so links to overpressure are GitHub URLs. Releasing:
[docs/develop/releasing.md](docs/develop/releasing.md). Keep the status in README.md current.

## Layout

- `tooling/`: the PICO 4's host tooling, reached as `overpressure
  build|inspect|match|assets|stock-files|bootchain|device|hwtest|dev|cycle|kernel|rescue`, in folders by role.
  `__init__.py` holds `HEADSET` (its commands, the window's steps, the installer's workflows and questions, its
  backup), beside `localconfig.py`, `doctor.py`, `prefetch.py` and `kernel.py`. `installer/`: `install.py` the
  installer's plans (install, upgrade, restore, check, rescue), `texts.py` their words, `look.py` the look at the
  headset, `rescue.py` PICO OS without a backup. `development/`: `devloop.py` the development loop, `device.py`
  the PICO 4's device commands (identity checks, the verified firmware and panels, the engineering ABL, the
  unlock), `cycle.py` and `hardware_test.py` the acceptance runs. `stock/`: `image.py` the recovery ramdisk image,
  `stockfiles.py` PICO OS's files for the data partition from the headset's own backup (through `assets.py`,
  which also writes them as folders for development), `bootchain.py`. `controllers/` the controller data from PICO
  OS's libraries, `checks/` the validators of the on-headset checks; `tests/` follows the same folders. A
  command's module is named within the package, dotted in a folder (`stock.image`). These describe what to run;
  overpressure executes it. What every headset shares comes from overpressure's
  headset interface, `overpressure.api.v2`
  ([the interface](https://github.com/overpressure/overpressure/blob/main/docs/develop/adding-a-headset.md#the-headset-interface)):
  the plans' building blocks (`roles`), overpressure's recovery's client (`recovery.QualcommRecovery`, which
  `devloop.Dev` derives from), the adb and EDL steps (`edl`), the device and dev command lines (`devicecli`,
  `devcli`), the acceptance runner (`acceptance`) and the look (`look`). Their tests are overpressure's; this
  repository's tests check only the PICO 4's own code.
- `initramfs/`: the PICO 4's overlay on overpressure's headset runtime
  ([runtime.md](https://github.com/overpressure/overpressure/blob/main/docs/internals/runtime.md)) in overpressure's recovery (in
  `recovery`) and the base of test images: its values in `etc/overpressure/headset`
  (which the image takes too, and the tooling reads: `VALUES`, `GADGET`, `HOST`), `etc/overpressure/update.pub` (the
  public key a release's signed update is checked with; its private half is the repository's `UPDATE_KEY` secret)
  and `pico4-install` (the
  installer's only writer: overpressure's `overpressure-install` under the PICO 4's name, which earlier
  recoveries' restores call). The status page, `overpressure-info`, `overpressure-probe`, the login
  profile and the QEMU self-test (overpressure's `tests/qemu/`) are the runtime's. The runtime's `overpressure-init`
  is PID 1, not busybox init: busybox's `kill(-1)` also reaches kernel threads that accept signals.
- `boot.json`: the installed system's boot image's recipe (its command line words, the stock words dropped, the
  ABL's limit), which `boot_images.py` and the headset's own update read alike.
- `kernel.json`: Valve's kernel: the pinned release of overpressure/linux (tag, commit, build image, file
  hashes) and, under `build`, what overpressure's `build/build-kernel.sh` builds it with (the device tree, the
  config fragment, the host name), as overpressure/linux's CI and `kernel build` run it. `tooling/kernel.py`:
  `kernel fetch|build|check|contracts`; `tooling/stock/imx471_mode.py` the RGB camera's table for the assets,
  `tooling/development/boot_images.py` the boot images with Valve's kernel (`--direct --boot`: the installed
  system's, from `dev boot-image`).
  The kernel's source, its drivers, device tree, `pico4.config` and driver tests are in overpressure/linux.
- `userspace/`: stage 2. `packages.json` pins the release of
  [overpressure/packages](https://github.com/overpressure/packages) the image is built from: its
  `headsets/phoenix/steamos/` is the image's definition for SteamOS (`packages.txt`, `pacman.conf` with the Holo preview
  first and Frame packages named explicitly from `deckard-arch-hotfixes-release-0.3`, `packages.lock`),
  its layers the project's packages (Monado with the PICO 4 driver and its tools, Basalt, gamescope,
  hexagonrpc, the swapchain layer, GTK 2, MangoHud and others), each with its code and patches, and
  the adaptation layer as packages with their tests: `overpressure-base` (overpressure's headset runtime in the
  installed system: `preinit`, the storage and recovery policy, the USB link), `sm8250-base` (the DSPs' start,
  persist, the Wi-Fi and video codec probes), `pico4-base` (preinit's PICO 4 hooks, charger mode, addresses,
  clock, panels), `pico4-power`,
  `pico4-audio`, `pico4-xr`, `pico4-session` (with the SteamVR configuration) and `pico4-checks`; each
  package's preset enables its units. A change to a package goes to overpressure/packages, then a new
  tag there and the pin here.
- `src/`: the project's C sources outside the packages (`reboot/`, `splash/`). `pico4-slamd`, which
  runs PICO OS's head tracker (libSlam) in a bionic root, is a package of overpressure/packages.
- The builds are overpressure's `overpressure/build/` scripts, run with this folder (the headset's own build,
  `kernel build`, the weekly `upgrade-check.sh`); this headset's parts of them are
  `userspace/build.sh` (its prefix, masks, ELF exceptions and adaptation hooks, every flavour's),
  `userspace/flavours/steamos.sh` (SteamOS's: SteamVR's controller remapping, Steam Link's layer) and
  `userspace/build-on-headset-hook.sh` (the fan during the headset's own build). `scripts/`: `c-tests.sh` (the C
  tests of `src/`) and `preflight-hook.sh` (the PICO 4's checks in overpressure's preflight under PICO OS).
  Sharing a Windows PC's internet over USB is overpressure's `windows-share-internet.ps1`. The image holds no file
  of PICO OS's, only links
  (`userspace/stock-links.txt`) to the data partition's copy, which `dev install` writes from the headset's backup,
  and to PICO OS's modem, dsp and bluetooth partitions, mounted read-only at boot (docs/internals/installed-system.md#pico-oss-files).
  The headset's own factory data is not extracted: the image links to persist, mounted read-only at boot
  (`sm8250-persist`). `tests/`: unittest suites (the adaptation packages' tests run in their builds). `device.mk`: its Makefile targets.
- `headset.json` (codename, name, version, the headset interface it was made for; a release zip carries
  its commit and date), `overpressure.json` (the overpressure release a release's signed update is made with:
  `tag`, `commit`), `env.example` (its `.env` keys, added to a new `.env`).
- Private and generated, ignored, at the overpressure checkout's root: `backup/phoenix/` (identity
  `backup/phoenix/device.json`, EDL backups), `assets/phoenix/` (the loader, the engineering ABL), `assets/`, `cache/`, `out/` (`out/dev/` for the dev loop,
  `out/cycle-*/` evidence), `.env`.

## Commands

From the overpressure checkout's root, through `uv run` (the app's Advanced mode runs the same steps; the
installed app's executable is the same command line, `overpressure dev check`):

```sh
python -m unittest discover -t . -s devices/phoenix/tests   # host tests, seconds, no hardware
uv run ruff format --check devices/phoenix && uv run ruff check devices/phoenix && uv run ty check devices/phoenix
                                                         # formatting, lint and types (make lint: also overpressure's)
bash devices/phoenix/scripts/c-tests.sh                  # the C tests of src/
overpressure build --firmware 5.13.7-global-seko   # recovery ramdisk image -> out/, from the backup's boot
# The userspace build in the build container, as root, for its package check and manifest only: the
# headset builds the system itself (incremental; the project's packages from the pinned release of
# overpressure/packages; --refresh for new Valve packages; --packages DIR takes a checkout of it and
# builds the recipes that differ from the pinned commit's). The image holds no file of PICO OS's: dev
# install writes them to the data partition from the headset's own backup (docs/internals/installed-system.md#pico-oss-files):
overpressure container run -- bash overpressure/build/build-userspace.sh devices/phoenix \
    /var/tmp/pico4-userspace-build out/userspace
# The headset stays in development mode (settings from .env). The installed system is the integration
# test (docs/internals/installed-system.md). Commands that touch the headset ask the disclaimer first; unattended (an
# agent, a script): overpressure --accept-disclaimer dev ..., or OVERPRESSURE_ACCEPT_DISCLAIMER=1.
overpressure dev recovery && overpressure dev install   # the headset builds the system into super; boot, data; starts it
overpressure dev installed && overpressure dev check    # reconnect after a reboot; check
# Back to stock only when the user asks: the installer's restore (overpressure restore, or
# the app's Restore to stock), or by hand overpressure dev restore, then after PICO OS's setup
overpressure cycle --restore-only              # verified stock boot and ABL, PICO OS
```

- The userspace build snapshots its inputs at the start: the tree can be edited during a build.
- Project packages come from the pinned release; built here, they rebuild only when their recipe folder
  changes. Package databases change only with `--refresh`. Details and timings: docs/develop/building.md.
- Test on the headset. overpressure's `tests/qemu/` covers the recovery only; don't run it unless the user asks.

## Hard rules

- **Access.** SSH takes keys only, on USB and Wi-Fi; no account has a password until its owner sets one for
  `steamos` (sudo then takes it), and an empty one authenticates nothing; keys are per PC, written
  by `dev install` to the data partition (`pico4-install keys`), never into the system image or a boot image
  ([docs/internals/security.md](docs/internals/security.md)).
- **Verified hardware.** The tools refuse firmware, headsets and panels the whole path hasn't run on
  (`tooling/development/device.py`); extend that list only after a run.
- **Private data.** Never commit or redistribute device data or vendor files: `backup/`,
  `assets/` (engineering ABL, firehose, GPU firmware, sensor data), `out/`, `cache/` and `.env`
  are ignored on purpose. Valve's packages and the built userspace are private too.
  Docs and code must not contain device serials or similar identifiers; they belong in `.env`.
- **Valve's kernel.** The kernel and device tree are ours to change, as commits on overpressure/linux's
  layer branches (`common/7.2`, `sm8250/7.2`, `phoenix/7.2`), by pull request merged with a merge commit
  (no rebase, no force-push; changes move up the layers by pull request), following the stock kernel's behaviour
  where it is the reference. Its tags never move; this repository pins one in `kernel.json`,
  and `kernel contracts` checks the names both sides share. A new boot image goes through
  `dev boot-image` and `dev install`.
- **systemd 257.x.** systemd stays at the Frame's version, pinned with `IgnorePkg` on the device.
- **Storage stays read-only, except the installed system's data.** Every physical block device
  is switched read-only in both stages; only the installed system's data partition (userdata,
  ext4 `pico4-data`) is mounted writable. Partitions are written only through the explicit,
  backup-validated paths: `dev flash` (recovery), `pico4-install` in overpressure's
  recovery (boot, super, formatting userdata, wiping userdata and metadata, misc's bootloader
  message), `dev restore`/`dev restore-partition` and the EDL tools. `recovery` and `misc`
  must never be written by anything else: the ABL checks recovery's AVB chain on every boot. The one
  exception is the owner's: `steamos-readonly disable` makes `super` and the root writable until `enable` or
  the next upgrade, as on SteamOS; every other partition stays read-only in both states.
- **Hardware actions need a recoverable path.** Boot flashing goes through
  `overpressure hwtest flash-run`, `overpressure cycle`, `overpressure dev flash` or the
  documented fastboot sequence. Check every write against the backup hash and verify it by
  readback. The way back to stock (`dev restore`, `cycle --restore-only`) must keep working,
  but tasks do not end on stock: the headset stays in development mode. Ask the user before the
  first flash or EDL action in a new conversation.
- **DSP recovery.** `remoteproc-boot` refuses to start a DSP with remoteproc's crash recovery off: a
  crash would leave it down.
- **Never send controller/station OTA commands** when working on the controller SPI protocol.
  The station and GD32 (IPD, fan) modules build frames only from allowlists; keep it that way.
- **Cameras need the station.** The OV7251s only stream while the station pulses FSIN, so each
  capture resets it first. Only one process may own the cameras and the station at a time
  (stop Monado clients before `pico4-cam`).

## Hardware workflow (keep it fast)

The user wants no unnecessary flashes, reboots or waits, and no re-running of checks that just
passed.

- **Development mode.** The headset stays in development mode between tasks and
  conversations: the engineering ABL in `abl`, the dev image as overpressure's recovery in
  `recovery`, and the installed system (Valve's kernel in `boot`, system in `super`, data
  in `userdata`). `dev recovery` keeps every boot in overpressure's recovery until `dev normal`
  (misc's bootloader message). Tasks do not restore stock boot, stock ABL or PICO OS, and do not
  run the cycle to prove the restoration. `hwtest flash-run` and `cycle` leave stock boot in
  `boot`, so they end development mode; with the system installed they cannot start PICO OS
  (its system is gone): use `dev restore` first.
- **Recovery and AVB.** `recovery` is a chained AVB partition that the ABL checks on every boot:
  write it only as the whole-partition image `dev image` builds (stock vbmeta kept), never a
  plain boot image, or every boot ends in fastboot. Large raw fastboot downloads crash the ABL;
  `dev flash`/`dev restore-partition` send big images sparse.
- **Entering development mode** (from PICO OS): `dev stage-abl`, `dev image`, `dev flash`,
  `dev connect`. It runs unattended: `adb reboot edl` works from PICO OS, `dev edl` from our systems, and EDL
  needs no buttons. `.env` holds the headset's serials and the paths of its backup, loader and
  engineering ABL (see `env.example`).
- **Engineering ABL.** Flashing the recovery needs the engineering ABL (`overpressure dev
  stage-abl`). The stock ABL reports `DeviceUnlocked=true`, and the runner refuses it. Writing
  boot also needs the per-session `fastboot oem <token> unlock` authorization, which the tools
  derive from the identity.
- **Iterate on the installed system.** `dev install` sends the tree's build part, builds the system on
  the data partition in overpressure's recovery (which it enters by itself from a running installed system)
  and makes its file system straight in `super`, then writes the boot image (`out/kernel/valve-boot.img`, or
  `--boot PATH`); overpressure's build/build-on-headset.sh comes with the tree, `pico4-install` with the recovery. A new
  kernel comes from `kernel fetch` (or `kernel build`) and `dev boot-image`;
  `dev installed` reconnects after a reboot, `dev check` runs the acceptance runner's stage-2 checks,
  `dev ssh CMD` a command. The session runs only on Valve's kernel, not in overpressure's recovery. A
  changed recovery ramdisk image needs `overpressure build`, `dev image` and `dev flash` (dev image takes
  the recovery ramdisk image as it is); the installed system's boot image holds no recovery.
- **Deadlines.** Device-side deadlines return the headset to fastboot; `dev reboot` starts
  the recovery from there without a flash. The dev image's maximum runtime (an hour) counts from the
  last `overpressure dev` command, which renews it; plain `ssh` does not. A kernel panic reboots after 5 s (`panic=5`, the
  tree's PS_HOLD reset).
- **Heat.** `pico4-fan.service` drives the fan with PICO OS's policy: the 30 s Valve session check
  peaks at about 65 °C. Qualcomm's `thermal-engine` does not run (it is off on PICO OS too), and
  the kernel's `step_wise` zones throttle. Keep GPU-heavy runs short (`pico4-valve-session-check`
  runs 30 s), stop them as soon as the evidence is in, and read
  `/sys/class/thermal/thermal_zone*/temp` when in doubt.
- **Back to stock, only when the user asks**: the installer's restore, which runs to its end unattended
  (PICO OS's first start is a debug start with USB debugging on, docs/internals/installer.md#the-debug-start), or by hand
  `dev restore --installed --debug-start`, then `cycle --restore-only`. The headset can stay off after the final
  EDL reset with stock boot and ABL verified; a hard reset brings PICO OS back. If PICO OS does not
  appear, ask the user to look at the headset rather than retrying anything.
- **Venus.** A firmware exception can end the driver's recovery in an interrupt storm that starves storage or
  in a panic; both reboot the headset by themselves. Run decoder experiments that may crash it with the user near.
- **Windows NCM.** Valve's kernel takes Windows 11's NCM driver as it is: neither the installed system nor
  overpressure's recovery needs an initialization, and running it on a working link disturbs it. Only the
  acceptance runner's the recovery on the stock kernel needs `overpressure/windows_ncm.py` (UsbDk) after each boot; the
  runner sends it only there.
- Binary files from the device: use `ssh` directly; `dev ssh` decodes output as text.

## Environment quirks

overpressure's CLAUDE.md lists the Windows ones. For the PICO 4: `adb`, `fastboot`
and edl-ng come from `overpressure tools` (cache/tools) unless `.env` names other
copies (`PICO4_PLATFORM_TOOLS`, `PICO4_EDL`); the Windows NCM initialization runs on the
project's own Python (pyusb, libusb-package) unless `PICO4_NCM_PYTHON` names another.
