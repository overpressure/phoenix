# Development

| | |
| --- | --- |
| What | how the PICO 4's part is laid out, built and tested, and the fastest way from a change to the headset |
| Build | the headset builds its system itself at the install; the userspace build also runs in the build container (`overpressure container run -- ...`) for its package check; PICO OS's files come from the headset's backup at the install |
| Test | `python -m unittest` on the host; the installed system (`dev install`, `dev check`) is the integration test |
| Code | this repository, in `devices/phoenix/` of an overpressure checkout ([layout](#repository-layout)); the generic package `overpressure/` ([docs/tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md)) |

The headset-side workflows (acceptance runner, acceptance cycle, development loop) are in
[hardware-testing.md](hardware-testing.md). Paths are relative to this repository; commands run from the
root of the overpressure checkout it is cloned into:

```sh
git clone https://github.com/overpressure/overpressure
cd overpressure
git clone https://github.com/overpressure/phoenix devices/phoenix   # never replaced by "headset add"
```

## Repository layout

```text
headset.json      codename, name, version, the overpressure headset interface (api); commit and date in a release
env.example       its keys in overpressure's .env (PICO4_), added to a new .env
tooling/          the PICO 4's host tooling (Python): overpressure COMMAND
  __init__.py       HEADSET, the index: its commands, the window's steps, the installer's workflows and questions,
                    its backup
  localconfig.py    the headset's settings from .env (PICO4_ keys)
  doctor.py         the PICO 4's checks for overpressure doctor
  prefetch.py       the pins of the downloads made on this computer before the install
  kernel.py         the pinned release of overpressure/linux: fetch, build, check, contracts
  installer/        the installer, on overpressure's roles and look
    install.py        its plans: install, upgrade, restore to stock, check, rescue (stages, timings, parts)
    texts.py          its words: where the headset is when a task stops, the asks, the notes
    look.py           the look at the headset on USB (PICO OS, its bootloader, EDL)
    rescue.py         PICO OS back without a backup, from PICO's own downloads over EDL
  development/      the development loop and the acceptance runs, on overpressure's executor
    devloop.py        the dev loop on overpressure's recovery client: its profile and hooks, dev check, the
                      release check, the support bundle
    device.py         the device commands' PICO 4 words: identity checks, engineering ABL, unlock token and unlock;
                      unlockfiles.py: their downloads
    cycle.py          the unattended acceptance cycle that ends on stock boot and ABL (on overpressure's edl.py)
    hardware_test.py  the PICO 4's acceptance runner: its words, its checks of the installed system
  stock/            what the system takes from PICO OS
    assets.py         every file, from the backup (overpressure/assets.py)
    stockfiles.py     PICO OS's files for the data partition, from the backup
    bootchain.py      each PICO OS build's boot chain against the verified build's, from PICO's OTAs
    image.py          the recovery boot image (build, inspect, match) on overpressure/recovery_ramdisk.py
    firmware.json     PICO's OTA builds (the recovery ramdisk image's firmware, bootchain)
  controllers/      controller data from PICO OS's libraries: ledmodel.py, aimgrip.py, leverarm.py,
                    controllermodel.py
  checks/           validators of the on-headset checks: userspace.py, graphics.py
initramfs/        the recovery: the PICO 4's values for overpressure's runtime (etc/overpressure/headset) and pico4-install
userspace/        stage 2: the SteamOS-compatible userspace
  packages.json     the release of overpressure/packages the image is built from: its definition, the
                    project's packages and the adaptation layer (its pico4-* packages)
  stock-links.txt   the image's links to PICO OS's files on the data partition and its partitions
kernel.json       the pinned release of overpressure/linux and the values its kernel is built with
src/              C sources outside the packages: reboot/ (pico4-reboot), splash/ (pico4-splash)
prebuilt/         static aarch64 pico4-reboot and pico4-splash, so the recovery builds without a compiler
scripts/          c-tests.sh (the C tests of src/), preflight-hook.sh (the PICO 4's part of overpressure's
                  preflight under PICO OS)
userspace/build.sh  this headset's part of the userspace build: its prefix, masks and adaptation hooks;
                  build-on-headset-hook.sh its part of the build on the headset (the fan). The builds themselves
                  are overpressure's build/ scripts, run with this folder
.github/          CI (against overpressure's main), the release, the weekly upgrade check
tests/            host tests (unittest), in the tooling's folders (installer/, development/, stock/,
                  controllers/, checks/), qemu/
docs/             documentation
```

What every headset shares is overpressure's, and this repository reaches it only through its headset
interface, `overpressure.api.v2` ([the interface](https://github.com/overpressure/overpressure/blob/main/docs/adding-a-headset.md#the-headset-interface)): `.env` settings, the doctor, the recovery
builder, OTA handling, adb and fastboot, Qualcomm EDL, verified backups and their words in the window, the
installer's stages and asks, processes and waits, SSH, recorded runs, the read-only storage policy, the
formats (with the ext4 and FAT readers) and the Windows USB link. So is the executor this repository describes
its steps for: the plans' building blocks (`roles`), the recovery's client (`recovery`, the
Qualcomm one `QualcommRecovery`), the adb and EDL steps (`edl`), the device and dev command lines
(`devicecli`, `devcli`), the acceptance runner (`acceptance`), the look (`look`) and the on-headset writer
(`overpressure-install`, which `pico4-install` names). The window, the command line, the
disclaimer, the power check and the build container are overpressure's own: this repository declares, they
run it. overpressure's `scripts/stock-lib.sh` serves the kernel build (a file out of the stock vendor image,
through its ext4 reader).

Private and generated, out of Git, at the overpressure checkout's root: `backup/phoenix/` (identity and EDL backups), `assets/phoenix/` (Firehose loader and
engineering ABL), `assets/` (GPU firmware, sensor data), `cache/` (downloads), `out/` (build output and test evidence;
`out/dev/` for the development loop) and `.env` (the headset's settings, see [env.example](../env.example)).

## Build host

`overpressure doctor --development` (*Check dependencies* in the app's Advanced mode) checks this computer for
development and says how to fix what is missing (without the flag only what an owner must have: the installer
records the serials, the identity and the backup and downloads the tools and the unlock files itself);
`overpressure tools` fetches adb, fastboot and edl-ng
([tooling/doctor.py](../tooling/doctor.py), [docs/tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md#dependencies)).

| Task | Needs |
| --- | --- |
| Recovery ramdisk image, assets, host tests, headset commands | Python 3.12+ on Windows, Linux or macOS: the app's own, or a checkout's through `uv run` (`uv sync` adds the pinned pyusb and libusb-package); platform-tools and OpenSSH for the headset |
| The userspace build on the PC, Valve's kernel, the QEMU test kernel | the build container ([docs/tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md#linux-root-steps)): Docker or Podman on any host. Its image has every tool, LLVM 20 and qemu-user-static, and registers the aarch64 binfmt handler (F flag) on an x86-64 engine that has none |
| Windows NCM initialization (a recovery on the stock kernel: the acceptance runner's) | UsbDk; pyusb and libusb-package |

On an arm64 engine (Apple silicon, an arm64 Linux host) the build environment runs natively.

### Native compilers instead of an arm64 build machine

The build environment is an arm64 root file system. On x86-64 its programs run under QEMU user emulation,
roughly ten times slower than natively, except the compilers: the host's x86-64 clang and lld run directly and
compile for `aarch64-unknown-linux-gnu` with the environment as sysroot (its glibc, GCC 15 runtime and
libraries). makepkg, CMake and Meson configuration, code generators, pacman and its hooks still run emulated.
Packages built by clang use lld and no LTO (LTO's bitcode objects would need LLVM's archiver in every build
system). overpressure/packages' releases are built natively on arm64 with the environment's GCC, so a local
build on x86-64 is for trying a change, not the release's bytes.

Clean package builds with the host's clang on a 12-core i7-12700KF (20 threads) under WSL2:

| Package | Build time |
| --- | --- |
| pico4-basalt | 2.9 min |
| pico4-monado | 2.8 min |
| sm8250-hexagonrpc | 1.0 min |
| overpressure-gtk2 (GTK 2.24.33, libraries and modules; Autotools under QEMU) | 14 min |

A Raspberry Pi 5 compiles at about the speed of this host's emulation. Faster arm64 hosts: Apple silicon,
Snapdragon X, Ampere and Graviton cloud instances. Mind the private data rules before building on someone else's
machine.

## Stock firmware

The system needs PICO OS's firmware and data files (DSP images, the head tracker, configuration). They are the
same on every PICO 4 with that firmware. The image holds none of them: the install takes them from the
headset's own backup ([install.md](install.md#pico-oss-files)). For development, `assets` writes the same files
as folders, from the same backup and with no download:

```sh
# Any system, no root and no Linux: every asset out of the backup (default: the one .env names)
# into assets/*-5.13.7
overpressure assets [--backup DIR] [--assets DIR] [KIND...]
```

`assets` ([tooling/stock/assets.py](../tooling/stock/assets.py)) reads the backup's `super` (its `system` and `vendor`
logical partitions), `modem`, `dsp` and `bluetooth`, checked against the backup's hashes, and writes each kind
into a fresh `assets/KIND-VERSION.new` that replaces the old folder only when complete; VERSION is the backup's
firmware number. It is Python only: the images are read by overpressure's read-only ext4 and FAT readers
([overpressure/ext4.py](https://github.com/overpressure/overpressure/blob/main/overpressure/ext4.py), [overpressure/fat.py](https://github.com/overpressure/overpressure/blob/main/overpressure/fat.py)), no
e2fsprogs, mtools or Linux. `stock-files` packs the same kinds for the install. The results are proprietary:
keep `assets/` private.

| Kind (`assets/KIND-VERSION`) | Content | From |
| --- | --- | --- |
| `graphics-firmware` | GPU firmware `a650_*`, the video codec's `venus.*` | vendor `/firmware`, modem `/image` |
| `sensor-data` | SLPI image, sensor configuration, lens configuration, controller models and data | modem, vendor, system |
| `wlan` | Wi-Fi chip firmware and board data | modem |
| `audio` | ADSP image, audio process files and DSP libraries, calibration database | vendor, modem |
| `stock-slam` | Compute DSP image, the tracker's bionic root, DSP modules and process shells | modem, system, vendor, dsp |

Each folder has a `manifest.json` (schema 2: the firmware, the sources by path prefix, every file's SHA-256),
which `stock-files --assets` reads. Files keep the image's permissions and modification times where the host's
file system has them, not its ownership. On Windows they carry no POSIX modes (the bind mount shows 0777 or
0755), so the userspace build installs them as 0644 files and 0755 directories, programs as 0755 explicitly.

| Measured on PICO OS 5.13.7 (Windows 11, i7-12700KF, NVMe) | Result |
| --- | --- |
| Assets compared with an extraction by debugfs and mtools | every file byte-identical, every manifest identical |
| The ext4 reader on system, vendor, dsp and persist | every file, link target, mode, owner and modification time as debugfs reads them |
| The FAT reader on `modem.bin` | every file and its time as mtools reads them |
| Time and disk | the five kinds from the backup in about 10 s, 128 MB of assets |

For 5.13.7 every asset file from a backup is byte-identical to the same file from PICO's public full OTA of that
firmware.
The headset's own factory data (sensor registry and calibration, camera, IMU and lens calibration, the serial
the fan's table follows, the Wi-Fi MAC addresses) stays in its `persist` partition, mounted read-only at boot
([userspace.md](userspace.md#the-headsets-own-data)). The recovery ramdisk image takes its stock boot image and the dev
image its stock recovery (device-tree overlay and AVB footer) from the headset's EDL backup too. The
user's backup remains the way back to stock and the reference of the write checks ([install.md](install.md)).

## The userspace build

```sh
# In the build container, as root (make userspace does the same with these defaults):
overpressure container run -- bash overpressure/build/build-userspace.sh devices/phoenix \
    /var/tmp/pico4-userspace-build out/userspace
```

The image holds no file of PICO OS's, only links to where they are on the headset
([install.md](install.md#pico-oss-files)); the tracker's host `pico4-slamd` is one of the release's packages. The
same build runs on the headset itself, which is how the installer builds ([install.md](install.md#built-on-the-headset)),
and gives the same image root.

| Option | Effect |
| --- | --- |
| `--refresh` | download current package databases and reinstall the base root; builds the project's packages here against them |
| `--update-lock` | write `OUTPUT_DIR/packages.lock` for review instead of checking the build against the pinned lock ([userspace.md](userspace.md#package-lock)) |
| `--packages DIR` | a checkout of [overpressure/packages](https://github.com/overpressure/packages) instead of the commit `userspace/packages.json` pins: its recipes that differ from the pinned commit's are built here, the others come from the pinned release; a change to a package, tried in the image |
| `--build-packages` | build every recipe here instead of taking the release's packages |

Each step is skipped when its inputs did not change:

1. **Snapshot.** The inputs (`overpressure/`, `src/`, `userspace/`, the shared recovery scripts, `prebuilt/`) and
   overpressure/packages at the pinned commit (fetched once with git into `cache/packages/COMMIT`, or the
   `--packages` checkout) are copied into the build root first, so the trees can be edited during a build.
2. **Build environment and project packages.** overpressure/packages' `build/packages.sh`: Valve's Holo Core
   aarch64 preview root file system, pinned by SHA-256, unpacked once, with the packages the recipes build
   against, each pinned by the lock or the Holo snapshot. Package databases are downloaded by the first build
   and with `--refresh` only. The project's packages are the pinned release's, built on arm64 in that
   repository's CI, downloaded once into `cache/packages-release/TAG` and each checked against the release's
   `SHA256SUMS`, whose hash the pin holds; a `--packages` checkout's recipes that differ from the pinned
   commit's are built here in their place. With `--build-packages` or `--refresh` makepkg builds every recipe of
   the PICO 4's layers here, when its folder or the compiler changes. Each layer becomes a local pacman
   repository `overpressure-LAYER`.
3. **Base root.** The definition's `packages.txt` installed by pacman from the project's layers, the Steam Frame
   hotfix repository and the Holo Core preview; reinstalled when the package list or `pacman.conf` changes, and
   with `--refresh`.
4. **Image root.** An overlay on the base root: the project packages that differ from the base root's, the
   files the recovery shares (overpressure's runtime library and recovery policy, the PICO 4's values in
   `/etc/overpressure/headset`, `pico4-reboot`, `pico4-splash`), the session user and the SteamVR files from
   `pico4-session` in the user's home. The adaptation layer is the project's packages (`overpressure-base`,
   `sm8250-base`, `pico4-base`, `-power`, `-audio`, `-xr`, `-session`, `-checks`); their units are enabled as their
   presets (`usr/lib/systemd/system-preset/50-*.preset`) name them, the Frame's units the image does not use are
   masked.
   [overpressure/elfdeps.py](https://github.com/overpressure/overpressure/blob/main/overpressure/elfdeps.py) checks natively that the programs and libraries of
   the Frame's and the project's packages, and of those depending on them, find their libraries and symbol
   versions and that the programs' symbols are all defined; the script excludes a few optional programs by name.
5. **Manifest.** The upstream packages are checked against the definition's `packages.lock`, then
   `pico4-userspace.manifest.json` with the sources, hashes, the installed size and package versions; the image
   root stays in the build root, where the headset's build makes `super`'s file system from it.

Times on the same host (Docker on WSL2), with the pinned release; the image is 4.0 GiB installed:

| Change | Build time |
| --- | --- |
| nothing | 2 min |
| everything: a new build root, the project's packages from the release and 1.9 GB of Valve's packages downloaded | 8 min |

Both still include writing an archive, about 1.5 min, which the build no longer does. A package built here (`--packages`, `--build-packages`) rebuilds
in full; makepkg's stripping, debug packages and compression run emulated: about a minute for Monado.

## Upgrade check

The image pins every package, which move only with a release
([releasing.md](releasing.md#moving-to-new-upstream-versions)). Whether the image would still build on what
Valve publishes meanwhile is checked weekly in CI on GitHub's ARM64 runner
([upgrade.yml](../.github/workflows/upgrade.yml), on overpressure's `main`,
Mondays, or by hand), and on any computer with the build container:

```sh
overpressure container run -- bash overpressure/build/upgrade-check.sh devices/phoenix \
    /var/tmp/pico4-upgrade-check out/upgrade-check
```

[overpressure's `upgrade-check.sh`](https://github.com/overpressure/overpressure/blob/main/overpressure/build/upgrade-check.sh) needs none of PICO OS's files:

| Part | What it does | Fails when |
| --- | --- | --- |
| Userspace | `build-userspace.sh --refresh --update-lock` in its own build root; [`upstream.py lock-diff`](https://github.com/overpressure/overpressure/blob/main/overpressure/build/upstream.py) lists every package that moved since the pinned `packages.lock`, the session's packages first | a project package does not build, a patch does not apply, or a dependency stays unresolved |

`out/upgrade-check/upgrade-check.md` is the summary; the CI run's page shows it. A moved package that still
builds fails nothing: whether the session runs on it is the headset's check before a release.

## Tests

| Level | Command | Takes |
| --- | --- | --- |
| Host tests: the PICO 4's protocols, validators, plans, hooks and words against fakes (overpressure's own tests cover the executor they run on) | `python -m unittest discover -t . -s devices/phoenix/tests` (`python -m unittest`: with the generic tests) | seconds |
| Formatting, lint and types (CI runs them; `make lint` runs them here and in every headset in `devices/`) | `uv run ruff format --check devices/phoenix`, `uv run ruff check devices/phoenix`, `uv run ty check devices/phoenix` | seconds |
| The host tests and every shell test above | `make test` (on Linux) | seconds |
| The same on any host, in the build container, as root | `overpressure container run -- make test` (`make container-test`) | as `make test`, once the image is built |
| C tests of this repository's own sources (CI runs them) | `bash devices/phoenix/scripts/c-tests.sh` (a C compiler) | seconds |
| Shellcheck over every tracked shell script, down to warnings (CI runs it) | `overpressure container run -- python3 scripts/run-shellcheck.py --repo devices/phoenix` | seconds |
| Links, private data (CI runs them) | `python scripts/check-docs.py --repo devices/phoenix`, `python scripts/check-private.py --repo devices/phoenix --history` | seconds |
| On the headset: the integration test | `overpressure dev install` and `dev check`, on the installed system | minutes; [hardware-testing.md](hardware-testing.md) |
| Optional: the recovery on a QEMU test kernel (from overpressure's `tests/qemu/build-test-kernel.sh`) | `tests/qemu/run-selftest.sh` (`make qemu-recovery`) | about 3 min |

CI ([ci.yml](../.github/workflows/ci.yml)) runs overpressure's checks of a headset repository
([headset-ci.yml](https://github.com/overpressure/overpressure/blob/main/.github/workflows/headset-ci.yml)), with the
pinned kernel release and its contracts: it also loads the headset as overpressure's own CI does
(`overpressure devices`), parses the PowerShell scripts on Windows and checks the workflows with a
pinned actionlint. Its job `ci` is the one required check: it passes when every check passed, or was
skipped because the same tree passed before against the same tree of overpressure's `main`.

New behaviour gets host tests with fakes for hardware and golden data for protocols, in the repository whose code it
is: a test of overpressure's code (its roles, recovery client, adb and EDL steps, command lines, runner, look)
goes to overpressure's tests, on generic fakes; this repository's check the PICO 4's own. The packages' tests (the
driver's C protocol tests, the controller tracker's C++ tests) run inside their builds in overpressure/packages.

## From a change to the headset

The headset stays in development mode: the engineering ABL, the dev image in `recovery` and the installed system,
both on Valve's kernel ([hardware-testing.md](hardware-testing.md#development-mode),
[install.md](install.md)). Commands that touch the headset ask the disclaimer first; `--accept-disclaimer` (or
`OVERPRESSURE_ACCEPT_DISCLAIMER=1`) accepts it for an unattended run.

1. Change the code. A change to a package is made in a checkout of overpressure/packages and tried with
   `dev install --packages DIR`; once it is released there, `userspace/packages.json` pins the new tag.
   `make userspace` (or the script above) checks the build on the PC first, incremental.
2. `overpressure dev recovery` (it stays until `dev normal`), then `overpressure dev install`: the headset
   builds the system into `super` ([install.md](install.md#install-and-update)) and starts it.
3. `overpressure dev check`; `dev installed` reconnects after a reboot.

A changed recovery ramdisk image is built with `overpressure build` and written with `dev image` and
`dev flash`; the installed system's boot image holds no recovery. A new kernel goes through `dev boot-image`,
`dev recovery` and `dev install --boot PATH` ([install.md](install.md#install-and-update)). A task ends in
development mode; returning to stock is a separate step, for when PICO OS is needed
([hardware-testing.md](hardware-testing.md#back-to-stock)).

### Power while tethered

Tethered work needs a charging USB port (CDP), a USB-C port or a wall charger. Through a USB-C to USB-A adapter
the headset's charger sets its input by BC1.2 detection; Type-C's "high current" there is the adapter's pull-up
resistor, which the charger rightly ignores. On a USB-C port the port's own current counts: the input limit
follows it, and the charger's AICL finds what the port gives. A USB PD charger negotiates a contract.

| Port | Charger input | Battery |
| --- | --- | --- |
| Standard port (`real_type` `USB`) | 0.49 A at 4.74 V, about 2.3 W | drains during a session, 0.29–0.78 A |
| Charging downstream port (`USB_CDP`) | settles at 1.5 A and draws 1.49 A at 4.49 V, about 6.7 W | session stopped: +1.13 A; Valve's session in standby: +0.78 A; rendering: drains, about 0.37 A |
| USB-C port advertising 3 A | limit 3 A, AICL settles at 1.4–1.95 A at 4.1–4.4 V | Valve's session running: charges |
| USB PD charger (5/9 V, 3 A) | 5 V, then 9 V once the input is current-limited: 14.2 W on average on the table, 18.6 W while playing | on the table 26 to 37 % in 15 minutes; while playing 38 to 47 % in 17 minutes |

On a CDP the input is the limit (`input_current_limited` 1, `input_current_settled` 1.5 A): 6.7 W is about what
Valve's session draws while it renders. The charger reports "Charging" also while the battery drains; the
battery's `current_now` (positive while charging) tells. `pico4-userspace-check` reports port type, input limit,
input current, VBUS and the battery's state (`power`); `dev check` warns on a standard port, when the battery
drains while tethered, and when it charges at less than 200 mA below 95 % (`power_warnings` in
[tooling/checks/userspace.py](../tooling/checks/userspace.py)).

## Windows host

- From Git Bash, set `MSYS_NO_PATHCONV=1`; otherwise `/abs/paths` in arguments and environment values become
  `C:/Program Files/Git/...`.
- Run project PowerShell scripts with `pwsh` (7); Windows PowerShell 5.1 aborts on native stderr.
- `overpressure tools` fetches `adb` and `fastboot` into `cache/tools`; `PICO4_PLATFORM_TOOLS` can name
  an Android SDK's own (`%LOCALAPPDATA%\Android\Sdk\platform-tools`) instead.
- Line endings: `.gitattributes` checks out `userspace/`, `initramfs/`, scripts and sources with LF; PKGBUILD
  checksums depend on it. Python on Windows writes CRLF unless told `newline="\n"`.
- Windows' real-time scan reads every freshly written boot image once, about a quarter of a second each; the
  host tests share one image for that reason.
- The build roots live in the build container's volume (`/var/tmp`, a Linux file system); the repository's bind
  mount from Windows is much slower, so build trees do not go under `/work`.

## Conventions

overpressure's [CLAUDE.md](https://github.com/overpressure/overpressure/blob/main/CLAUDE.md) has them: Python on the standard library and the packages
overpressure's `pyproject.toml` pins, each with a fallback; `set -euo pipefail` in shell scripts; SPDX headers in C (BSL-1.0
for Monado code); external sources pinned by commit or hash, patches as `.patch` files next to their PKGBUILD
with regenerated `sha256sums`; the project's own sources in `src/`, `SKIP` in the recipes; documents state facts;
conventional commits.
