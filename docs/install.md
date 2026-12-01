# Installed system

| | |
| --- | --- |
| What | Linux installed on the headset, in PICO OS's layout: Valve's kernel in `boot`, a read-only system in `super`, data in `userdata`, overpressure's recovery (Valve's kernel too) in `recovery`. It starts without the PC and keeps its data across reboots and updates |
| Install, upgrade, back to stock | `overpressure install`, `upgrade` or `restore`, or the app's installer ([the installer](#the-installer)) |
| By hand | `dev recovery`, then `dev install` ([install and update](#install-and-update)); back with `dev restore` ([back to stock](#back-to-stock)) |
| Code | [`tooling/installer/install.py`](../tooling/installer/install.py), [`tooling/development/devloop.py`](../tooling/development/devloop.py) on overpressure's [`roles.py`](https://github.com/overpressure/overpressure/blob/main/overpressure/roles.py) and [`recovery.py`](https://github.com/overpressure/overpressure/blob/main/overpressure/recovery.py), [overpressure's `build/build-system-image.sh`](https://github.com/overpressure/overpressure/blob/main/overpressure/build/build-system-image.sh), [`preinit`](https://github.com/overpressure/packages/blob/main/common/overpressure-base/preinit), [`pico4-install`](../initramfs/usr/bin/pico4-install) |

Installing replaces PICO OS's system and data. The way back writes them from the EDL backup; PICO OS then
starts with fresh data, as after a factory reset, because the backup does not hold its userdata. The
installed system runs on Valve's kernel ([kernel.md](kernel.md)).

## Layout

| Partition | Size | PICO OS | Linux |
| --- | --- | --- | --- |
| `boot` | 96 MiB | kernel and first-stage ramdisk | Valve's kernel, its device tree and the command line that starts the system image; no ramdisk ([the boot image](#install-and-update)) |
| `recovery` | 100 MiB | recovery | overpressure's recovery on Valve's kernel: development, installs and the headset's own build, rescue |
| `super` | 8 GiB | the read-only system (system, vendor, product, odm) | the system: read-only ext4 with a journal, about 4.6 GiB, made by the headset's own build; writable after `steamos-readonly disable` until the next upgrade |
| `userdata` | 106 GiB | apps and data (f2fs, file-based encryption) | the data: ext4 `pico4-data`, mounted at `/data` |
| `misc` | 1 MiB | the bootloader message | the same: it selects overpressure's recovery |
| `metadata` | 16 MiB | userdata's encryption metadata | unused; wiped on the way back |

Every other partition stays read-only; the calibration and firmware the system needs come from the image
([recovery.md](recovery.md), [xr.md](xr.md)).

## The installed system

- **The system.** `build-system-image.sh` makes ext4 straight on `super` from the build's image root, as root in
  the build host on the headset ([built on the headset](#built-on-the-headset)): no image file and no archive.
  `mke2fs -d` reads a read-only overlay of the image root's two layers, so only what the system holds is written;
  a 64 MiB journal (`steamos-readonly disable` makes it writable), without `orphan_file` and `metadata_csum_seed`,
  file capabilities kept (gamescope's `cap_sys_nice`). Its size is the content plus 10 %, 128 MiB and the journal.
  The image names its build in `/usr/share/pico4/userspace-build.sha256`: its manifest's SHA-256, which also gives
  the file system's UUID and hash seed. `e2fsck` checks it from the partition after the caches are dropped, and
  `dev check` finds the build by that manifest, which the install copies to `out/headset`.
- **Data.** preinit mounts `userdata` at `/data` and lays the changing parts onto the read-only image: `/etc`
  as an overlay (upper: `/data/etc/upper`, without the inodes index), `/var`, `/home` and `/root` as binds of
  `/data/var`, `/data/home` and `/data/root`, copied from the image on the first boot. SteamOS's offload units
  bind `/srv`, `/var/log`, `/var/tmp`, the pacman cache, flatpak and container storage from
  `/home/.steamos/offload`, so they land on the data partition too.
- **PICO OS's files.** The image holds none of them, only links ([below](#pico-oss-files)).
- **Updates.** A new build replaces `super` whole; the data stays. pacman's database is part of the
  image ([userspace.md](userspace.md#pacmans-database)), so it always lists the running image's packages; preinit
  removes the copy on the data partition that systems before it kept (`/var/lib/pacman`).
- **Boot indication.** [`pico4-splash`](../src/splash/pico4-splash.c) draws the logo's headset
  ([docs/logo](https://github.com/overpressure/overpressure/blob/main/docs/logo/README.md)), 320 pixels wide (about a seventh of a lens), the name in
  Inter and a moving bar in the middle of both lenses while the system starts
  ([pico4-splash-draw.h](../src/splash/pico4-splash-draw.h)). Text is Inter's own outlines
  ([pico4-splash-font.h](../src/splash/pico4-splash-font.h), written by [font.py](../src/splash/font.py) from the pinned
  font file), filled by the splash's anti-aliased filler. preinit starts it once the data
  and PICO OS's files are there; `pico4-splash.service` takes the display over and the bar carries on (its place follows the
  clock). It sets the panels' 90 Hz mode on msm's primary plane and gives up DRM master, so the next compositor
  (Monado, SteamVR's) becomes master; that compositor's commit ends the indication, four minutes at the latest.
- **SSH.** `dev install` writes the enrolled keys to the data partition ([security.md](security.md#logins)).
  The installed system makes its host keys on the first boot (`sshdgenkeys.service`) and keeps them in the
  `/etc` overlay; overpressure's recovery makes new ones on every boot, so the two answer with different keys.

### PICO OS's files

The system needs about 85 MB of PICO OS's files (GPU firmware, sensor and audio configuration, the
camera's table, controller data and models, the head tracker's bionic root) and the firmware of
its DSPs, video codec and wireless chip. The image holds none of them, only links
([`userspace/stock-links.txt`](../userspace/stock-links.txt)) to where they are on the headset:

| Where | What | Written by |
| --- | --- | --- |
| PICO OS's `modem`, `dsp` and `bluetooth` partitions, mounted read-only by preinit under `/run/pico4/firmware` | the DSPs', the video codec's and the wireless chip's firmware; the kernel's firmware path is `modem`'s `/image` | nothing: PICO OS's own, as they came |
| `/var/lib/pico4-stock` on the data partition | what lived in `super` (system and vendor), which the install overwrites | `dev install`, from the headset's own EDL backup |
| `/run/pico4/audio-calibration.bin` | the audio calibration, from PICO OS's databases | `pico4-adsp.service`, before the audio DSP starts |
| `persist`, mounted read-only | the headset's own calibration and addresses | nothing: read at boot |

- **The copy.** [`tooling/stock/stockfiles.py`](../tooling/stock/stockfiles.py) reads `super`'s logical partitions
  out of the backup ([overpressure/lp.py](https://github.com/overpressure/overpressure/blob/main/overpressure/lp.py)) with the project's ext4 reader, takes
  the same files as from PICO's OTA of that firmware ([`assets.py`](../tooling/stock/assets.py)) and writes them,
  laid out as the system expects them, into a gzip-compressed tar with a manifest and `SHA256SUMS`; the same
  backup gives the same archive. `dev install` makes it before it builds or writes anything, so a backup it
  cannot be read from (a PICO OS build whose controller libraries are not known) leaves the headset as it was,
  and sends it to overpressure's recovery after the keys
  (`pico4-install stock`), which checks the archive's size and hash and every file, and replaces the old copy
  only when the new one is complete; a headset that holds the same manifest is skipped (`stock-hash`).
  `overpressure stock-files OUTPUT` writes the archive alone (`--assets DIR` from assets folders).
- **At boot.** preinit mounts the three partitions read-only (vfat, ext4 without journal replay), sets the
  kernel's firmware path and binds the copy's tracker root (`system`, `vendor`) and the `dsp` partition's
  process shells into `/usr/lib/pico4-stock-slam`, read-only, so that it looks the same to every process.
  The drivers that probe while the kernel starts (Wi-Fi, Bluetooth, the video codec) are probed again later
  by their units, and the DSPs start from `remoteproc-boot`; the GPU loads its firmware at the
  first open of its node, which the splash makes after the copy is there.
- **The tracker.** `pico4-slamd` links against stand-ins of bionic's `libc.so`, `libm.so` and `libdl.so`
  ([`bionic-stubs.c`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-slamd/bionic-stubs.c)): the build needs no file of PICO's.
- **Without a copy** (an image installed by hand, a formatted data partition) the system starts, and the
  acceptance check names what is missing; `dev install` writes it.

### How it starts

`boot` holds Valve's kernel, its device tree and a command line, no ramdisk. The command line adds
`root=PARTLABEL=super rootfstype=ext4 rootwait=20 ro init=/usr/libexec/overpressure/preinit overpressure.root=installed
overpressure.autoreboot=0 msm.dpu_use_planar_cac=0` to the kernel's own words (`clk_ignore_unused`, `pd_ignore_unused`,
`regulator_ignore_unused`, `panic=5`); the last leaves the display pipes to a monitor on the USB-C port
([kernel.md](kernel.md#display)). The kernel mounts `super` read-only as the root, mounts devtmpfs on
`/dev` and starts preinit, a bash script in the image: overpressure's
([runtime.md](https://github.com/overpressure/overpressure/blob/main/docs/runtime.md#how-it-starts)), with the PICO 4's hooks from `pico4-base`:

1. It mounts proc, sysfs and `/run`. The PICO 4's early hook picks charger mode. It sets every CPU's
   governor to `schedutil`, as PICO OS runs (Valve's kernel starts with `performance`; `overpressure.cpugov=keep`
   leaves it).
2. `devnode sweep` switches every disk and partition read-only and makes the `/dev/block/by-name` links before
   anything is mounted writable: one `blockdev` call, 0.03 s for about 120 devices (`overpressure-storage-ro.service`
   runs it again before `local-fs-pre.target`). While `steamos-readonly disable` holds (`/.overpressure-writable` in the
   image), it leaves `super` writable, and preinit remounts the root writable
   ([userspace.md](userspace.md#a-writable-system)).
3. It makes `userdata` writable, and its disk too (a mainline kernel counts a disk's read-only flag for its
   partitions; the other partitions keep their own flags), and mounts it at `/data`. Outside charger mode it
   counts the boot ([boot attempts](#boot-attempts)).
4. On the first boot it copies `/var`, `/root` and `/home` from the image (`cp -a -n`). It removes the copy of
   pacman's database that systems before kept on the data partition: the database is the image's.
5. It mounts the `/etc` overlay, binds `/var`, `/home` and `/root`, and writes `/etc/machine-id` from the
   headset serial, so that journals of different boots belong together.
6. The PICO 4's mounted hook mounts PICO OS's firmware partitions read-only ([PICO OS's files](#pico-oss-files)),
   completes the head tracker's root and starts the boot indication (not in charger mode).
7. It executes systemd, in charger mode with `--unit=pico4-charger.target` ([charger mode](#charger-mode)).

Any failure on the way reboots into `recovery` (`pico4-reboot recovery`, the PICO 4's `OP_REBOOT`). If `super` cannot be mounted at
all, the kernel waits 20 s, panics and reboots from `boot` again; the way out is fastboot and `dev recovery`,
or EDL by hand (both volume buttons held while connecting USB to the powered-off headset,
[device preparation](device-preparation.md)). Only `pico4-install` writes `super`, and it reads it back.

### Boot attempts

A boot that started systemd can still fail: a kernel panic reboots after 5 s (`panic=5`), and the kernel
panics on soft lockups and hung tasks (120 s). systemd arms the SoC's watchdog (`qcom_wdt`,
`RuntimeWatchdogSec=30s` in `system.conf.d/50-overpressure.conf`). Its bite alone does not reset the headset on this
firmware (it locks one CPU up), so the bark, 1 s before it, panics (pretimeout governor `panic` in
the kernel's `pico4.config`):

| A stopped PID 1 (ptrace, no pings) | After |
| --- | --- |
| the bark: `Kernel panic - not syncing: watchdog pretimeout event` | 28.3 s |
| `panic=5`'s reset | 33 s |
| SSH answers again; the graphical target reached, the count cleared | 55 s |

A suspend does not count against the watchdog (90 s asleep with it armed woke into the same boot). A system
that only crawls (every CPU busy at real-time priority) keeps pinging: the fair server leaves normal tasks 5 %
of each CPU, and the hung-task panic restarted it after about 7 minutes.

[`boot-attempts`](https://github.com/overpressure/packages/blob/main/common/overpressure-base/boot-attempts) counts boots in
`/data/.overpressure-boot-attempts`:

| When | What happens |
| --- | --- |
| preinit, before systemd (not in charger mode) | the count goes up by one |
| the graphical target is reached (`overpressure-boot-ok.service`) | the count is cleared |
| preinit finds 2 unfinished boots | it clears the count and reboots into `recovery`; a boot from there has two tries again |

A failed unit does not hold the graphical target back; a system that never reaches it still answers SSH.

Under systemd:

- **USB link.** `overpressure-usb-link.service` runs [`usb-link`](https://github.com/overpressure/packages/blob/main/common/overpressure-base/usb-link)
  before `sysinit.target`: overpressure's recovery's composite gadget ([recovery.md](recovery.md)), recorded in
  `/run/overpressure/usb-link.env`. systemd-networkd gives `usb0` `172.16.42.1/24` and one DHCP lease, `172.16.42.2`,
  without router, DNS or NTP, so the PC keeps its own internet route
  ([`50-overpressure-usb.network`](https://github.com/overpressure/packages/blob/main/common/overpressure-base/50-overpressure-usb.network)). The Frame's own
  gadget units stay masked. Windows 11's in-box NCM driver works as it is, as with overpressure's recovery: only
  the acceptance runner's the recovery on the stock kernel needs the
  [NCM initialization](hardware-testing.md#windows-ncm-initialization).
- **Wi-Fi.** ath11k probes the QCA6390 before the system image is mounted and fails without its firmware;
  `sm8250-wlan-probe.service` binds it again once `/usr/lib/firmware` holds it, before NetworkManager, and waits
  up to 15 s for `wlan0`.
- **Display and GPU.** They bind without a ramdisk; the GPU loads its firmware from the image at first use.

## Boot modes

The ABL starts `recovery` instead of `boot` while `misc` holds the bootloader message `boot-recovery`:

| Mode | Starts | Entered by | Left by |
| --- | --- | --- | --- |
| Installed | `boot`: the kernel mounts `super`, preinit mounts `userdata` and executes systemd, with or without a PC; a failure reboots into recovery | a boot with an empty bootloader message | `dev recovery` |
| Recovery | `recovery`: the dev image's the recovery on Valve's kernel with its deadlines; `dev install` writes from here | `fastboot reboot recovery` (the ABL writes `boot-recovery`), or a reboot with reason `recovery` (once) | `pico4-install bootmode normal` (`dev normal`) |
| EDL | the boot ROM's emergency download mode, for edl-ng | `dev edl`: a restart with the argument `edl` from the installed system or overpressure's recovery ([kernel.md](kernel.md)); `adb reboot edl` from PICO OS; both volume buttons while plugging in USB | edl-ng's reset (`reset --mode Reset`), or a long press of the power key |

overpressure's recovery's deadlines return the headset to fastboot; with `boot-recovery` in `misc`, every boot
from there starts overpressure's recovery again.

overpressure's recovery arms the same watchdog (its `watchdog` service,
[runtime.md](https://github.com/overpressure/overpressure/blob/main/docs/runtime.md#the-recovery-deadline)): with its
pings stopped (SIGSTOP), the bark panicked 20 s after the stop (within 30 s of the last ping), and it was back in the
overpressure's recovery, answering SSH, 40 s after the stop.

### Charger mode

A powered-off headset starts with `androidboot.mode=charger` when USB power comes: at the power-off with the cable
attached, or when a charger or a computer is plugged in later. The shutdown ends a PD contract by detaching the
source and then leaves the Type-C port on, so that a USB-C source sees a sink and turns its power on, as on PICO OS.
PICO OS then runs AOSP's `charger`; preinit starts systemd with `pico4-charger.target`: `basic.target`,
`pico4-charger.service` ([`charger`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-base/charger)), the USB link,
systemd-networkd and sshd. The boot indication does not run. As AOSP's charger shows the battery when it starts
and on a press of the power key, the lenses show the battery for 4 s then: its level, red at 15 % and below, a bolt
while it charges, and the level in per cent (`pico4-splash --battery PERCENT CHARGING SECONDS`, which then switches
the panels off); otherwise they stay dark. Holding the power key 2 s
starts the system (a plain reboot); 10 s without USB power turn the headset off, as AOSP's charger does.
[test_charger.sh](https://github.com/overpressure/packages/blob/main/phoenix/pico4-base/test_charger.sh) tests these decisions in `pico4-base`'s build.

### Power key

[`pico4-powerkey.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-power/pico4-powerkey.service) (overpressure/packages' `pico4-power`) does what PICO
OS's window manager does with the PMIC's key (`pm8941_pwrkey`): a press released within 2 s runs
`systemctl suspend` (s2idle, the only sleep state this kernel offers; the key wakes the headset, and the waking
press is ignored); held 2 s, `systemctl poweroff`, off in about 7 s. logind ignores the key. Held 8.7 s, the PMIC
resets the headset.

After a resume Valve's session goes on with 6DoF, both controllers, the cameras, USB and sound. PICO OS
suspends a headset taken off (screen off after 10 s, suspend after 15 s); here SteamVR's standby follows the
wear sensor ([session.md](session.md)). Steam can suspend again seconds after a wake.

Across a suspend the QTimer, which stamps IMU samples and camera frames, runs on while CLOCK_MONOTONIC stands.
The driver sees that the system slept (CLOCK_BOOTTIME less CLOCK_MONOTONIC grew), maps both clocks anew, drops
IMU samples that do not move forward, and restarts the camera capture.

## Boot images

`overpressure dev image` writes two images from the recovery ramdisk image to `out/dev/` (private: the recovery
image carries stock recovery's overlay and vbmeta, from the headset's own `recovery` partition in its EDL backup,
checked against the backup's manifest):

- `dev-boot.img`: the dev image for `boot`, on the stock kernel (the acceptance runner's).
- `dev-recovery.img`: the same the recovery for `recovery` on Valve's kernel from `out/kernel`
  ([recovery.md](recovery.md#in-recovery-valves-kernel)), marked `overpressure.part=recovery` on its command line, as a
  whole-partition image:
  - the ABL loads the device-tree overlay from the image itself (`recovery_dtbo`), taken from stock recovery;
  - `recovery` is a chained AVB partition: stock's own signed vbmeta (RSA-4096) follows the image, with a
    footer in the partition's last 64 bytes. The ABL checks that chain on every boot; an image that overwrites
    the vbmeta leaves every boot in fastboot, while a hash mismatch alone is tolerated on the unlocked headset.
    The image therefore carries stock's vbmeta unchanged and a footer pointing to it
    ([`overpressure/avb.py`](https://github.com/overpressure/overpressure/blob/main/overpressure/avb.py)).

The installed system's boot image comes from `dev boot-image` ([below](#install-and-update)).

Large raw downloads crash the ABL's fastboot (the 100 MiB stock recovery left it in crash-dump mode), so
whole-partition images go sparse ([`overpressure/sparse.py`](https://github.com/overpressure/overpressure/blob/main/overpressure/sparse.py)), zero runs as fill
chunks.

## Built on the headset

The headset builds its own system: no build on the owner's computer, and no Docker or Podman there. This
repository's build part (its sources, the userspace definition and pin with its build hooks, the `overpressure` package, the recovery
files the image shares; about 1 MB) goes over SSH, and
[overpressure's `build/build-on-headset.sh`](https://github.com/overpressure/overpressure/blob/main/overpressure/build/build-on-headset.sh) runs on the data partition, in
`/data/var/tmp/pico4-build`:

- **The build host.** Holo Core aarch64's rootfs, the one the pinned overpressure/packages builds in (its hash in
  that commit's `build/packages.sh`), unpacked once per snapshot with python added. `build-userspace.sh` and
  `build-system-image.sh` run in it; `build-userspace.sh` runs in the build container the same way, from the same
  commit and pin, and the image holds no file that a base root's history or a random key could change.
- **The downloads.** The headset downloads them itself, through the PC's connection, unless the owner chose
  *Download on this computer first and keep it*: then the PC downloads everything first and sends it along
  ([downloads first](#downloads-first)). What follows is the way for whatever the PC did not send.
- **The network.** Everything comes through the PC's connection: `ssh -R` gives the headset a SOCKS proxy on
  `127.0.0.1:1080`, names resolved on the PC (`socks5h`), 18 to 29 MB/s. The build's chroots pass `ALL_PROXY`
  on. Every download goes through overpressure's [`build/fetch.sh`](https://github.com/overpressure/overpressure/blob/main/overpressure/build/fetch.sh), which rides out a short outage of
  GitHub's downloads: server errors (408, 429, 5xx) and failed or dropped connections are tried again for three
  minutes, 5 s apart at first and up to 30 s; any other answer fails at once, with the URL and the error in the
  log. pacman's downloads from Valve's package server, its only one, go through the same file's `fetch_pacman`: a
  pacman that failed on a download (a package or database cut short or answered with an error) runs again on
  the same schedule, fetching only what its cache still lacks; any other failure of pacman fails at once. What a
  stopped build downloaded stays, checked by its hash, so a new start fetches only the rest. Before
  anything is written, the PC checks that it reaches GitHub and Valve's package servers; a host it doesn't reach
  is named with why (TLS, the name, a timeout, the connection). This check and the kernel's download verify TLS
  with the PC's own verifier, as overpressure's downloads do
  ([tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md#downloads)).
- **Where it runs.** `dev install` (the installer's install and upgrade) builds in overpressure's recovery, which it
  enters from a running installed system: `super` is not written while a system runs from it. The recovery formats the
  data partition first when it holds no data (or with `--format-data`) and builds there through `pico4-install build
  --system-size`, which takes the PC's clock and renews its deadline while it runs, then makes the system's file
  system on `super` from the build's image root, sets `super` read-only again and checks it.
- **Its two tasks.** The installer runs `dev install` in two halves, a task each: *Build the system on the
  headset* (`--only build`: sending the build, with the PC's downloads when the owner chose them, then the build and
  its end, the file system made on `super`; the build tells no fraction) and *Install it and start it* (`--only
  start`: `boot` with a meter, the keys, PICO OS's files, the start). A failure in the second goes on from the
  build.
- **A package change.** `dev install --packages DIR` sends a checkout of overpressure/packages along
  (without its `.git`), and the headset's build takes its recipes that differ from the pinned commit's
  (`build-userspace.sh --packages`), as in the build container: a package change is tried on the headset without
  a container on the PC.
- **Its own mount namespace.** The build's binds of `/sys` and `/dev` live in a private mount namespace
  (`unshare --propagation private`): on the installed system `/` is a shared mount, and the lazy unmount of a
  recursive bind of `/sys` once took the system's own cgroup and configfs mounts with it.
- **The fan.** Where no fan service runs (the recovery), the build runs the installed system's `pico4-fan`, from the
  pinned overpressure/packages, in the build host for as long as it runs. Its last-resort power-off for a stalled
  fan or a silent MCU ([cooling.md](cooling.md#pico4-fan)) signals PID 1 there: the recovery's `overpressure-init` stops
  the build, syncs and powers the headset off.
- **Nothing left behind.** A build takes the build host (1.4 GB), the build root (7.6 GB), the compressed image
  (1.7 GB) and the downloads (3 GB) on the data partition. Once the installed system runs, the install removes the
  whole build folder (`rm -rf --one-file-system`, never while anything is mounted below it, which it then names): the
  install and the upgrade leave nothing of the build on the headset. With the downloads on the PC, what a later
  upgrade needs is kept there ([downloads first](#downloads-first)), so it builds from an empty folder and downloads
  only what changed; without, it downloads everything again. A build that
  stopped keeps its folder until the next install finishes, which goes on from it.

| Run | Time | Hottest zone |
| --- | --- | --- |
| From an empty build folder, installed system (fan service) | 507 s, 2.2 GB downloaded | 74 °C |
| From an empty build folder, overpressure's recovery (Valve's kernel, the build's fan): the first install | 504 s, 2.2 GB downloaded | 73.6 °C |
| From an empty build folder, installed system, with the PC's downloads ([downloads first](#downloads-first)) | 912 s with sending the 3 GB (about 18 MB/s); nothing downloaded | |
| Again, after a stopped build (its folder kept), overpressure's recovery | 174 to 256 s | 76 °C |

The build's image root is the same, byte for byte, from all three and from the build container (one commit, one
pin; compared as its archive); the file system made from it on `super` is still to compare. An
installed system built this way passes `dev check` (90.03 commits/s) with the tracker from its package.

## Downloads first

A choice before the install and the upgrade, a checkbox left unticked by default: *Download on this computer first
and keep it*. Unticked, `dev install --download-on-headset` sends none of the PC's downloads and the headset fetches
everything through the PC's connection, as fast from an empty build folder (504 s, against 912 s with the PC's
downloads sent over the cable, below). Ticked, the headset's build downloads nothing the PC fetched before: `dev prefetch`
(overpressure's [prefetch](https://github.com/overpressure/overpressure/blob/main/overpressure/prefetch.py) with [tooling/prefetch.py](../tooling/prefetch.py)'s pins), the installer's last task in *Check this computer*, downloads all of
it before the install writes the headset, so a connection that drops then changes nothing on it, and an install started
again fetches only what is missing. It works on every host: Python reads Valve's package databases (tar with xz).

| What | From | Checked by |
| --- | --- | --- |
| overpressure/packages at the pinned commit (GitHub's archive), its `build/packages.sh` and `pico4-fan` | GitHub | the pinned commit in the URL |
| The release's packages and layer databases | GitHub | its `SHA256SUMS`, pinned in `userspace/packages.json` |
| Holo Core's rootfs for the build host | Valve | `packages.sh`'s pin |
| The build host's `python` with everything it depends on, and its repository's databases | Valve | the databases' SHA-256; [userspace/build-host.json](../userspace/build-host.json) pins that repository for the rootfs it comes with |
| The image's package databases and the 704 upstream packages `packages.lock` names, and `protobuf` 25 (adb's libraries) | Valve | the lock's SHA-256 (the databases' for protobuf) |

About 3 GB, kept in `cache/headset/phoenix` for the next upgrade, laid out as the build folder holds them; files of
an earlier pin go. A package whose version has an epoch (`1:1.6.8`) lies there with `%3A` for the colon, which Windows
allows in no file name; the headset gets the name pacman gives it. The install sends the files in the tree's stream
(`src/prefetch`), all of them to an empty build folder, only those it lacks to one a stopped build left, and
[build-on-headset.sh](https://github.com/overpressure/overpressure/blob/main/overpressure/build/build-on-headset.sh) moves each into place before the build starts. The upstream
packages lie beside the build environment (`root/downloads/packages`), whose package cache a new environment empties:
`build-userspace.sh` links them into it. The build then
starts a new base root with the PC's databases (`build-userspace.sh --databases`) and installs the build host's python
without `-y`; whatever the PC did not send is downloaded through its connection as before.

## The installer

Once the PICO 4 is chosen, the window asks what to do: *Install*, *Upgrade* or *Restore to stock*
([below](#the-upgrade-and-the-way-back)); its start page also exports and imports the backup
([below](#the-backup-as-one-file)). On the command line these are `overpressure install`, `upgrade`
and `restore` ([`tooling/installer/install.py`](../tooling/installer/install.py): `Plan.stages`, `upgrade_stages`,
`restore_stages`, `check_stages`, `rescue_stages`, on overpressure's [roles](https://github.com/overpressure/overpressure/blob/main/overpressure/roles.py); the engine: [docs/tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md#the-installer); the owner's steps:
[README](../README.md#install)).

### The look at the headset

The app asks for the headset first and looks at it without changing it (`Headset.assess`;
[`tooling/installer/look.py`](../tooling/installer/look.py) on overpressure's [look](https://github.com/overpressure/overpressure/blob/main/overpressure/look.py)), within one and a half seconds. In this order: the USB bus for EDL
mode (enumeration only, no loader session; without pyusb Windows' device list, ioreg or sysfs); fastboot when the bus holds the headset in fastboot mode
(`oem device-info`: the engineering bootloader and its lock, or PICO's stock one); `adb devices` and, for a
headset listed ready, its properties (build, `ro.oem.state`, `ro.boot.flash.locked`, model, memory) and battery;
the headset's own system on its USB network (SSH's port, then its first process and where it started, over this
computer's key). Where the bus cannot be read, fastboot is asked last. On Linux adb's server is stopped before
fastboot looks, as everywhere else.

| Found | Offered |
| --- | --- |
| PICO OS, a supported PICO 4 and build | Install |
| PICO OS, a PICO 4 Pro or Enterprise, or a build not supported | nothing: why |
| PICO OS without USB debugging allowed for this computer | nothing: allow it |
| PICO OS's recovery | nothing: *Reboot system now* |
| PICO OS with USB debugging off (its setup, after a restore or a rescue) | Install: how to turn USB debugging on |
| The installed system | Upgrade, Check the headset, Restore to stock |
| overpressure's recovery | Install, Restore to stock |
| The installed system another computer installed, which your own private key (Settings) reaches | Check the headset, Restore to stock |
| The headset's own system without this computer's key | Restore to stock: with your own private key, or over EDL mode by hand |
| Fastboot | Install, Restore to stock |
| EDL mode | Restore to stock |
| On the bus, answering nothing | nothing: wait, or restart it |

Verified on the headset: PICO OS 5.13.7, fastboot with PICO's stock bootloader and with the engineering one, EDL
mode, overpressure's recovery and the installed system after an install from this computer, the installed system without
this computer's key, and the moments between them (nothing on USB, then on the bus but not answering yet while
PICO OS starts). PICO OS's recovery is covered by host tests.

Every command that touches the headset first asks the disclaimer (y/n); `--accept-disclaimer` or
`OVERPRESSURE_ACCEPT_DISCLAIMER=1` accepts it for unattended runs
([overpressure/disclaimer.py](https://github.com/overpressure/overpressure/blob/main/overpressure/disclaimer.py)). A computer on its battery below 30 % is
refused, and the installer checks again before each task that writes
([overpressure/power.py](https://github.com/overpressure/overpressure/blob/main/overpressure/power.py)).

A started workflow goes on where it stopped; after an earlier run the window opens at *Continue where you left
off* and *Start over from…* a stage (starting over at Prepare your headset or Install repeats the backup and the
writes). A stop (*Stop*, closing the window, Ctrl-C) ends any wait at once, such as the up to ten minutes
Connect your headset waits for USB; a task that writes (`dev stage-abl`, the unlock, `dev flash`, `dev install`,
the Wi-Fi profile) finishes its write first. A headset in overpressure's recovery from this computer was found, backed up,
unlocked and flashed already: an install whose progress is gone (another release of this tooling starts it over)
skips Connect your headset and Prepare your headset and goes on with the install, without asking to connect it.

The install takes a headset from PICO OS to the installed system in four stages, with the commands of this
document and of [device-preparation.md](device-preparation.md):

| Stage | Tasks | Headset |
| --- | --- | --- |
| Check this computer | the system the owner chose before the start (SteamOS by default; [flavours](userspace.md#flavours)), recorded for `dev prefetch --flavour` and `dev install --flavour`; `tools`, `device fetch-unlock-files`, then the doctor's owner's checks (`overpressure doctor`): a failure stops it with the fixes; what the installer downloads or records itself (the tools, the serials, the identity, the backup) and the build container's checks do not count (the headset builds the system). Then `dev prefetch`, when the owner chose the downloads on this computer (a checkbox before the start, unticked by default): every package the system is built from ([downloads first](#downloads-first)) | not needed |
| Connect your headset | an action ask, answered before the start, or not asked at all when the look finds PICO OS answering adb (developer mode, USB debugging, the cable, the prompt in the headset); exactly one `adb devices` entry in state `device`, written to `PICO4_ADB_SERIAL`; `device probe` unless `PICO4_IDENTITY` already holds this headset on the build PICO OS runs now (another headset's record stops it: records are never overwritten; a build changed since, after a PICO OS update, gets a new record `backup/phoenix/device-TIME.json` in `PICO4_IDENTITY`, and with it a new backup, the old ones staying); the firmware (`check_firmware`) and panel (`check_panel` on `/proc/cmdline` over adb). An unverified one ends the run | PICO OS |
| Prepare your headset | one consent (it erases the headset; the backup is the way back); `adb reboot edl`, `edl-ng printgpt` for the LUNs (LUN 0 last) and the serial (`PICO4_EDL_SERIAL`), `device backup --execute` without userdata, `cache` and the crash dumps ([device-preparation.md](device-preparation.md#2-backup)), `device verify-backup` (a new backup goes to `backup/phoenix/stock-TIME`, written to `PICO4_BACKUP`; this headset's unfinished one goes on from where it stopped, `--resume`, [device-preparation.md](device-preparation.md#a-stopped-backup), and any other stays); `dev stage-abl` (PICO OS on a headset unlocked before, fastboot on a locked one: [device-preparation.md](device-preparation.md#3-engineering-abl); the engineering ABL already in fastboot, locked, counts as staged, and a headset in fastboot with PICO's stock ABL goes into EDL by hand first, as the restore's stock bootloader does); `adb reboot bootloader` unless the headset is in fastboot already, exactly one fastboot device (`PICO4_FASTBOOT_SERIAL`), `device unlock --execute --accept-data-loss`; then, each skipped while its output is there and not older than its input, the images from the backup's own `boot` and `recovery`: recovery ramdisk image, Valve's kernel, dev image (the recovery on that kernel), boot image; `dev flash` and `dev connect`, one task (*Start overpressure's recovery*). The consent has no row: it is answered before the start | EDL, fastboot, overpressure's recovery |
| Install | a form for Wi-Fi, answered before the start (both fields optional, filled in from the app's Settings; the engine keeps them in memory only; a skip is recorded, so a later run does not ask again); a form for the owner's own SSH public key, answered before the start too (optional, checked to be one public key, saved as `out/dev/owner-key.pub` and kept as the owner's `ssh_public_key`; not asked when Settings names one); neither form has a row of its own; `dev install --only build` (the recovery formats `userdata`, builds the system there and makes it on `super`, [above](#built-on-the-headset)), `dev install --only start` (boot, keys, PICO OS's files; it starts the system and waits for it); the Wi-Fi profile as a NetworkManager keyfile (WPA-PSK, or open) through SSH's stdin: `install -D -m 600 /dev/stdin /etc/NetworkManager/system-connections/overpressure-wifi.nmconnection && nmcli connection reload`, so neither name nor password is in a command line, a log or `.env`; the finished page says what comes next and offers *Check the headset* ([below](#the-upgrade-and-the-way-back)) | on the cable |

After the backup the installer suggests exporting it. It goes from the unlock straight to fastboot and
`dev flash`, without PICO OS's factory reset of
[device-preparation.md](device-preparation.md#5-factory-reset-and-recovery-work): the install formats `userdata`
anyway. `Plan(factory_reset=True)` adds the reset after the unlock, an instruction the run waits out by itself: it goes on once PICO OS answers adb with USB debugging again.

A headset that waits in fastboot with PICO's own bootloader when the engineering bootloader is due cannot be
taken to EDL mode from there: that bootloader's EDL command needs the unlock token's authority. The install starts
PICO OS from it instead (`fastboot reboot`), which is still there before the install writes, and goes on through
adb once PICO OS answers within 3 minutes. Only when it does not (the bootloader comes back, or PICO OS waits in
its setup without USB debugging for this computer) does it ask for EDL by hand. Both halves run on the headset
(`fastboot reboot` from PICO's bootloader into PICO OS, `adb reboot edl` from there); the install's own run of it
from PICO's bootloader is covered by host tests.

### The upgrade and the way back

*Upgrade* has the headset build this version of the system and installs it over the one this computer installed,
keeping the data; it is offered only when `out/dev/installed.json` exists. *Check the headset* runs the acceptance
runner's stage-2 checks on the installed system, one task each, so the window's list ticks them off one by one; it
changes nothing, needs `out/dev/installed.json` too, and the install's and the upgrade's finished pages offer it
(`overpressure install --workflow check` on the command line). A failed check ends it there; the system
stays installed. Each run starts afresh and leaves the install's record (`Workflow.changes`). *Restore to stock*
brings back PICO OS and its bootloader; it needs a backup on this computer, made by the install or imported. A finished workflow forgets
the others' recorded progress (the install starts afresh after a restore).

| Workflow | Stage | Tasks | Headset |
| --- | --- | --- | --- |
| Upgrade | Check this computer | `tools`, the doctor's checks, `dev prefetch` (what changed) when the owner chose the downloads on this computer (the checkbox before the start) | not needed |
| Upgrade | Prepare the upgrade | the install's images from the backup; Valve's kernel and the boot image are made every time | not needed |
| Upgrade | Install the upgrade | an action ask without a row, answered before the start unless the look finds the headset there (switched on, on the cable); `dev flash` and `dev connect` as one task (this version's overpressure's recovery into `recovery`, whose tools the build and the write need), `dev install --only build` (the recovery builds on the data partition; data kept) and `--only start` (the build folder removed at the end); its page offers *Check the headset* too | installed system, fastboot, overpressure's recovery |
| Check | Check the headset | an action ask without a row, answered before the start: the headset on a stable table, its front cameras facing the room, the controllers on beside it if wanted, untouched until the last check; `dev installed`; `dev check --installer --part system`, `--part imu` and `--part session`, each its own task (controllers SteamVR does not see, missed performance limits, and a headset that moved during each of three IMU measurements 10 s apart are a warning in the window, not a failure; everything else counts as in `dev check`); the finished page says when they are done | installed system, on the cable |
| Restore | Check the backup | `tools`; `device verify-backup` of `PICO4_BACKUP`, which must be the headset `PICO4_IDENTITY` describes, and of the build PICO OS runs when it answers (another build's backup would put its system next to this build's firmware) | not needed |
| Restore | Restore PICO OS | one consent (it erases the system and its data), the choice *Keep USB debugging on in PICO OS* (a checkbox, off by default) and an action ask, all answered before the start, without a row of their own (the action not asked when the look finds the headset there); a headset that answers `adb devices` with its serial runs PICO OS already and is left alone, any other is taken into overpressure's recovery by the installer itself (`dev recovery`'s steps), then one task per part, `dev restore --installed --only system --debug-start`, `data` and `recovery` ([back to stock](#back-to-stock), [the debug start](#the-debug-start)): a retry goes on from the part that failed. A headset found in EDL mode gets *Your backup over EDL* instead, `cycle --restore-all` ([below](#the-whole-backup-over-edl)), which also writes its stock bootloader, and so does one another computer installed ([below](#a-headset-another-computer-installed)) | overpressure's recovery, fastboot, EDL |
| Restore | Back to PICO OS | *Wait for PICO OS's first start*, with nothing for the owner to do and no instruction shown (its progress says what it waits for): the debug start answers adb with nobody at the headset, also after *Your backup over EDL*, which writes it too (only where PICO OS's boot has no debug start does the owner turn developer mode and USB debugging on); exactly one `adb devices` entry, written to `PICO4_ADB_SERIAL`; then the wait for PICO OS's MCU check ([cooling.md](cooling.md#an-mcu-that-answers-f1)), shown as the task's progress; with the choice ticked, once PICO OS has finished starting (`sys.boot_completed`), USB debugging stored through the vendor's USB property, with no restart of adb. Then *Write the stock bootloader*, `cycle --restore-only`: boot read back whole and the backup's written back where it differs (the debug start's), stock ABL written back, then PICO OS waited for with or without USB debugging; *Finish the restore* switches USB debugging off as its own switch does, or, with the choice ticked, checks that it stayed on; it notes only what went otherwise than chosen, and the finished page says the end. The bootloader stays unlocked | PICO OS |

### A headset another computer installed

Its recovery takes the installing computer's key alone; its installed system that key and the owner's own, which
the install enrolled. When the headset's own system answers but refuses this computer's key, the restore writes the
whole backup over EDL ([below](#the-whole-backup-over-edl)) and gets the headset into EDL mode first:

- with the owner's own private key, which Settings names (*Your private SSH key*), or which the restore's question
  *How should the restore reach the headset?* takes before the start and keeps in Settings by its location: the
  installed system restarts into EDL mode by itself;
- without one, or when the key does not get in either, by hand: powered off, both volume buttons while plugging in
  USB.

The look shows such a headset with *Installed by: Another computer* when the owner's key reaches it (Check the
headset and Restore to stock), and with *This computer did not install the system on it* otherwise (Restore to
stock). Importing the backup from the computer that installed it ([the backup as one file](#the-backup-as-one-file))
makes this computer the one that installed it.

**After an install that stopped early.** When this computer's install record shows a stop before overpressure's
recovery was written, and no install ever finished, PICO OS's own system, boot and recovery are still on the headset:
the restore skips their writes and starts the headset from fastboot (learning its fastboot serial when `.env` has none).
A headset that comes back to fastboot within two minutes instead of starting PICO OS, or one already in EDL, gets
its stock bootloader first: *Stock bootloader first* asks the owner into EDL by hand (powered off, both volume
buttons while plugging in USB) and runs `cycle --restore-only` from there, which checks the headset and its boot
partition against the backup, writes the stock ABL and waits for PICO OS. The last stage then has nothing left to write.

**A headset in EDL mode.** Any other headset that is the one EDL device when the restore looks for it (after an
EDL accident no bootloader starts it any more) gets its whole backup written back over EDL instead of the other
writes: *Your backup over EDL* runs `cycle --restore-all` ([below](#the-whole-backup-over-edl)), the boot chain and
the stock bootloader with it. PICO OS's setup follows, and the last stage has nothing left to write.

### A headset that does not show up

The installer waits for the headset in a new USB mode itself (fastboot, overpressure's recovery), not in a child
program: in the install's and the upgrade's flash of overpressure's recovery it brings the headset into fastboot
before `dev flash` runs (which then only writes), the login to overpressure's recovery (`dev connect`'s) runs in it,
and so do the restore's waits. A wait that runs out (180 s for fastboot, 120 s for overpressure's recovery) does not fail the task: it asks
the owner to plug the cable in again and waits anew after *Done*; *Cancel* stops, and the next start goes on from
that task. On Linux the task's log says what the USB bus holds of each of the headset's modes, which tells a
headset that is not on the bus from one that is but which adb or fastboot does not list yet.

From a running system the way into fastboot is a restart over SSH. The installer first waits up to 60 s for the
headset to answer there; one that does not is not restarted, and the task stops with what to check (on Linux
also `overpressure doctor`). A headset already in fastboot that fastboot does not list, while the USB
bus holds it and this user may not open it yet, is waited for while udev grants it; one it never grants stops the
task with the udev fix, as a "no permissions" listing does, instead of asking for a replug.

### The USB link on Linux

The headset's own systems are one composite gadget on USB (`1d6b:0104`, product `PICO 4 Linux`), whose network
function hands the PC one DHCP lease, `172.16.42.2` (the headset is `172.16.42.1`). NetworkManager can put another
profile on that interface instead: a wired profile with a fixed address that is bound to no network port takes every
new one. The link is then up, but the PC has no address in `172.16.42.0/24`, and SSH finds no route.
overpressure's [`usblink`](https://github.com/overpressure/overpressure/blob/main/overpressure/usblink.py), with the
PICO 4's gadget (`GADGET` in [`tooling/__init__.py`](../tooling/__init__.py)), finds the headset's interface in
`/sys/class/net` by the gadget's IDs and product, reads its addresses (`ip -j`) and the profile on it (`nmcli`). A
wait for the headset's own system that runs out with such a link shows its fix instead of a replug, and waits on, `dev connect` and `dev installed` name it in their error,
and `overpressure doctor` checks it while the headset is plugged in. The fix is a profile for the headset's
interface alone, matched by its MAC (the headset's serial gives it), which takes the lease and leaves the PC's own
routes and DNS alone; overpressure changes nothing on the PC itself, it names the commands:

```sh
nmcli connection add type ethernet con-name overpressure-phoenix ethernet.mac-address MAC connection.autoconnect-priority 100 ipv4.method auto ipv4.never-default yes ipv4.ignore-auto-dns yes ipv6.method disabled
nmcli connection up overpressure-phoenix
```

Without NetworkManager it names `sudo ip address add 172.16.42.2/24 dev IFACE`, which holds until the headset is
unplugged.

### The backup as one file

`overpressure backup export FILE` (*Export backup…*) writes one checked file
([docs/tool.md](https://github.com/overpressure/overpressure/blob/main/docs/tool.md#the-installer)): the EDL backup `PICO4_BACKUP` names, the identity, this
computer's SSH key for overpressure's recovery (`out/dev/id_ed25519`, the only key the dev image in `recovery`
trusts), `out/dev/installed.json` once the system is installed, and the headset's serials. The partition images
are sparse members, without their zero runs: about 6.9 GiB for the PICO 4's backup. `backup import FILE`
(*Import backup…*) puts the backup beside the others in `backup/phoenix/` (it becomes the way back when there is none yet), the key and the record into `out/dev` where it has none, and
fills the backup, identity and serials `.env` lacks, so another computer can restore the headset. It refuses
another headset's backup and a key different from this computer's own. The file is as private as the backup: it
reaches overpressure's recovery on the headset.

## Install and update

```sh
# Valve's kernel: the pinned release of overpressure/linux into out/kernel, checked by hash (the window's
# "Valve's kernel" step); kernel build builds the same commit here instead
overpressure --device phoenix kernel fetch
overpressure dev image              # the recovery on that kernel, for recovery
overpressure dev boot-image         # out/kernel/valve-boot.img
overpressure dev flash              # a new dev image: overpressure's recovery; starts it
overpressure dev recovery           # or, with the dev image in recovery already: into it
overpressure dev install            # the headset builds the system into super; boot, userdata (if new)
overpressure dev check              # the acceptance checks, on the installed system (both controllers on)
overpressure dev installed          # after a later reboot: connect to it again
```

`dev install` writes through [`pico4-install`](../initramfs/usr/bin/pico4-install) in overpressure's recovery (overpressure's
[`overpressure-install`](https://github.com/overpressure/overpressure/blob/main/overpressure/runtime/usr/bin/overpressure-install)
under the PICO 4's name, by its values in `etc/overpressure/headset`; the PC's side is overpressure's recovery client),
which writes only these:

| Command | Writes | Checks |
| --- | --- | --- |
| `pico4-install build --size [--system-size] --epoch --commit [--proxy] [--now]` (stdin: the build part, tar.gz) | the build in `var/tmp/pico4-build` on the data partition ([built on the headset](#built-on-the-headset)); with `--system-size`, then the system's ext4 on `super` from the build's image root | the backup's sizes, the `pico4-data` label; the clock set to the PC's; `e2fsck` of `super` from the partition |
| `pico4-install build-file --size out/pico4-userspace.manifest.json` | nothing | the build's manifest, from the data partition mounted read-only |
| `pico4-install write boot\|super --size --bytes --sha256` | the image to the start of the partition, through `dd` in 4 MiB blocks | the partition's size equals the backup's, the image fits, a readback against the image's SHA-256 |
| `pico4-install hash NAME BYTES` | nothing | the SHA-256 of the partition's first BYTES (whether it holds its image already) |
| `pico4-install stock --size --bytes --sha256` (stdin: the archive of [PICO OS's files](#pico-oss-files)) | `var/lib/pico4-stock` on the data partition, replacing the old copy only when complete | the backup's size, the `pico4-data` label, the archive's size and hash, every file against its `SHA256SUMS` |
| `pico4-install stock-hash --size` | nothing | the SHA-256 of that copy's manifest (whether it holds this backup's files already) |
| `pico4-install format-data --size` | ext4 `pico4-data` on `userdata` | the backup's size; the label afterwards |
| `pico4-install keys --size --id` (stdin: `authorized_keys`) | `/root/.ssh/authorized_keys` and `/etc/overpressure/install-id` in the `/etc` overlay's upper layer on the data partition | the backup's size, the `pico4-data` label, at least one public key |
| `pico4-install wipe userdata\|metadata --size` | zeros over the first 64 MiB | the backup's size; a readback |
| `pico4-install bootmode recovery\|normal` | the 2 KiB bootloader message in `misc` | a readback |

Each partition is writable for its write only, with its disk on Valve's kernel, which counts the disk's read-only flag for its partitions (the disk's other partitions keep their own); a data mount that BusyBox falls back to read-only is a failure. `dev install` skips a partition that holds its image already (by
readback hash), formats `userdata` only when it holds no `pico4-data` file system (or with `--format-data`), and
writes the keys and install ID ([security.md](security.md#logins)). An update is the same command: the headset
builds again, `super` gets the new build, `boot` is written only when it differs, the keys again; the data stays.

Before the first write `dev install` and `dev restore` read the headset's battery: below 20 % they start only
while it charges (`Charging` or `Full`); an unreadable battery gets a warning. A headset that switches off
halfway, or whose cable is pulled, starts overpressure's recovery again (`misc` requests it until the install
ends); the write is lost, and `dev install` again (or the installer's Upgrade) writes `boot` and `super` anew
while `userdata` keeps its data. This follows from the order and `misc`; it was not tried with a pulled cable.

**The boot image.** `dev install` writes `out/kernel/valve-boot.img` to `boot`: Valve's kernel and tree
([kernel.md](kernel.md)). `dev boot-image` makes it with `tooling/development/boot_images.py --direct --boot KERNEL_OUT
STOCK_RECOVERY DEV_RECOVERY OUT`, the header from the dev recovery image: no ramdisk, the command line of
[how it starts](#how-it-starts), no AVB footer (the bootloader applies the `dtbo` partition's overlay, as on every
normal boot), no keys and no firmware. A new boot image alone goes through `dev recovery`, then
`dev install --boot PATH`.

| Command | Purpose |
| --- | --- |
| `overpressure dev recovery` | into overpressure's recovery (through fastboot), which stays until `dev normal` |
| `overpressure dev normal` | from overpressure's recovery into the installed system |
| `overpressure dev installed` | connect to the running installed system (after a reboot) |
| `overpressure dev restore-partition misc\|recovery\|boot` | one partition back from the backup through fastboot (sparse, size- and hash-checked) |

## Back to stock

`overpressure dev restore` knows from `out/dev/installed.json` (written by `dev install`) that the
system is installed, or from `--installed` where another computer installed it (the installer's restore passes
it unless PICO OS runs). From overpressure's recovery it writes the backup's `super` and `boot` (checked against
the manifest, read back), wipes the start of `userdata` and `metadata` (both `formattable` in PICO OS's fstab,
so PICO OS makes new file systems and keys), clears `misc`, then writes stock `recovery` through fastboot and
starts PICO OS. `--only system|data|recovery` runs one of those parts from where the headset is (the first two in
overpressure's recovery, recovery from it or from fastboot). PICO OS's first-time setup follows; ADB stays off until developer mode is on again, so
`cycle --restore-only` (stock ABL) and `dev stage-abl` (development mode again) wait for that, unless `--debug-start` wrote the debug start's boot image ([below](#the-debug-start)). That first start may
update the lens and fan MCU: keep the headset worn and on the cable through the setup. Every way out of PICO OS
(EDL or fastboot) first waits until PICO OS is through with the MCU, and stays in PICO OS after a failed update
([cooling.md](cooling.md#an-mcu-that-answers-f1)).

### The debug start

The installer's restore runs to its end with nobody at the headset: PICO OS's first start after the restore has USB
debugging on, so `cycle --restore-only` reaches it over adb (EDL mode by `adb reboot edl`). PICO OS 5.13.7's init
carries Android 10's debug ramdisk (its first-stage and second-stage init know `force_debuggable`, `adb_debug.prop`
and `userdebug_plat_sepolicy.cil`; its ramdisk has the `debug_ramdisk` mount point), which an unlocked headset takes
for that start. The restore checks the backup's boot image first: one without `debug_ramdisk` (a PICO OS build not
verified for it) is written back as it is, the window says so, and PICO OS's first start waits for the owner to turn
USB debugging on, as after the whole backup over EDL. `dev restore --installed --only system --debug-start` writes the
backup's own boot image with three files added to its ramdisk
([`tooling/stock/debugstart.py`](../tooling/stock/debugstart.py)):

| File | Holds |
| --- | --- |
| `force_debuggable` | nothing: the mark |
| `adb_debug.prop` | `ro.adb.secure=0`, the USB functions `mtp,adb` (`persist.sys.usb.config`, and `persist.vendor.usb.config`, which the vendor's init copies over it) and the mark `ro.force.debuggable=1`; loaded above every other property file |
| `userdebug_plat_sepolicy.cil` | PICO OS's own platform policy from the backup's system, unchanged: the start keeps the stock rules (no `adb root`) |

Kernel, device tree, command line and header stay the stock image's. `cycle --restore-only` reads `boot` back whole
and writes the backup's image back where it differs (`device restore-abl --partition boot`, read back), then reads out what the loader still
sent after that readback (it broke the ABL's session on the headset) before the stock ABL. The properties count for that one start only; PICO OS's framework stores USB debugging only when its
setting changes. So at the end the installer switches it off as PICO OS's own switch does
(`settings put global adb_enabled 0`), or, when the owner ticked *Keep USB debugging on in PICO OS*, stores
USB debugging for every later start in the debug start and checks at the end that adb still answers. It switches
developer mode on and sets the vendor's USB property again (`setprop persist.vendor.usb.config mtp,adb`, then
`sync`): the vendor's init copies it to `persist.sys.usb.config`, the USB functions the framework starts with, and
init stores what it sets in `persist.` once the stored properties are loaded, which the debug start's own values
were not. PICO OS's switch in Developer settings cannot do this over adb: its off stops adbd, and with it every
process adb started (they share adbd's cgroup), before its on comes; sent together, the framework sees only the
last value and stores nothing. The first start waits for `sys.boot_completed` first, so that nothing of PICO
OS's start sets the USB functions after it. The debug start's own properties show `mtp,adb` either way. With USB debugging on,
PICO OS asks no computer to allow it: `ro.pvr.adb_noauth` lets `adbd` skip the authorization although
`ro.adb.secure` is 1. PICO OS without USB debugging
shows as its own USB functions (`2d40:00b6`), which the final wait takes once they stayed 60 s without adb.

Read from PICO OS's own code: on its first start with fresh data, `PvrManagerService` turns USB debugging on by
itself where the country code (persist's `picoconfig/countryCode`) is not CN and `ro.pvr.adb_noauth` is 1, which the
vendor's properties set; `adbd` reads `ro.pvr.adb_noauth` too.

### An interrupted restore

A restore that stops part way (cable pulled, battery empty, host gone) leaves the headset where its order put
it. This follows from the order and the boot rules; it was not tried with a pulled cable.

| Stopped while | Where the headset is then | Way out |
| --- | --- | --- |
| `super` or `boot` is written | every boot starts overpressure's recovery (`misc` keeps the request) | `dev restore` again: it writes everything again |
| `userdata` and `metadata` are wiped, or `misc` is cleared | overpressure's recovery, or, once `misc` is clear, PICO OS on stock `super` and `boot`, making its data anew | `dev restore` again from overpressure's recovery; from PICO OS: `adb reboot bootloader`, then `dev restore-partition recovery` |
| stock `recovery` is written through fastboot | every boot ends in fastboot: the ABL checks recovery's chain on every boot | `dev restore-partition recovery` |
| any of these, and nothing answers | — | EDL by hand, which the chip's ROM always answers ([device-preparation.md](device-preparation.md#entering-and-leaving-edl)), then `cycle --restore-all` ([below](#the-whole-backup-over-edl)), or *Restore to stock*, which finds the headset there |

### The whole backup over EDL

`overpressure cycle --restore-all` writes every partition of the backup back over EDL, LUN by LUN in the
backup's order (LUN 0 last), the boot chain (`xbl`, `abl`, ...) and both GPTs too; for a headset that is the one EDL
device and that no bootloader starts any more. It runs `device restore-all --execute --confirm-device
PICO4_ADB_SERIAL --edl-serial PICO4_EDL_SERIAL` as the first session after EDL was entered by hand, then resets the
headset into PICO OS's first setup. Only that session's handshake names the serial: once a loader runs, later sessions
name none, and the loader leaves a restart into a fresh EDL session undone after a session that read the partition
tables. A headset whose loader runs already is refused; it goes off (power key held 10 s) and into EDL by hand again.
`device restore-all` without `--execute` lists its writes and writes nothing. Before its first write it checks:

- the backup against its manifest, and that it is the headset `PICO4_IDENTITY` describes;
- the EDL serial against `PICO4_EDL_SERIAL`, in its first session's handshake;
- each LUN's own size (the loader's storage information) against the backup's GPT, which a broken partition
  table on the headset does not change, and the LUNs' number.

`userdata` and `metadata` get zeros over their first 64 MiB (PICO OS makes new file systems and keys); `cache` and the
crash dumps, which a backup never holds, stay as they are. Each write is read back and compared: a difference stops
there, with the partitions before it written and the headset in EDL mode, and the same command goes on afresh. The
bootable LUN stays LU A (`bBootLunEn` 1, `xbl` on LUN 1): partition writes do not change it
([device-preparation.md](device-preparation.md#the-bootable-lun)). About 9.8 GiB go over USB. After the final reset
the headset on the cable may start in PICO OS's charger mode; holding the power key starts PICO OS and its setup.

The installer's restore runs it as `cycle --restore-all --debug-start` where PICO OS's boot image has a debug start
([the debug start](#the-debug-start)): `boot` gets the debug start's image instead of the backup's (`device restore-all
--image boot=FILE`, padded to the partition and read back as every other write), so PICO OS's first start answers adb
with USB debugging on, the owner's choice of USB debugging is stored then, and *Write the stock bootloader* writes the
backup's boot back, as after the restore through overpressure's recovery.

### Without a backup: the rescue

*Rescue PICO OS* (`install --workflow rescue`; by hand `overpressure rescue look`, `prepare`, `write
--execute`, [`tooling/installer/rescue.py`](../tooling/installer/rescue.py)) brings PICO OS back to a headset whose owner has no backup,
from PICO's own full package, over EDL mode. The look offers it for a headset in EDL mode when this computer has no
backup of it (with one, *Restore to stock*).

1. **EDL mode**: by itself from PICO OS or our systems when one answers (`dev edl`), else by hand.
2. **The look**, read-only, in the first session after EDL mode was entered: the serial (against `PICO4_EDL_SERIAL`
   when `.env` has one), the partition table, then `xbl`, `xbl_config`, `tz`, `aop` and `hyp`. The install never
   writes these, and each build's are its own (every member differs between builds, signed anew), so their SHA-256
   against `firmware.json`'s pins names the build: version, region and track, without a download. The DDR4 XBL is
   the original PICO 4's (PICO's own updater picks the DDR5 one by `/sys/hwinfo/lpddr_device_type`); the DDR5 one
   (PICO 4 Pro and Enterprise) is refused, and so is a boot chain that is no pinned build's.
3. **That build's package** (about 3.7 GB, resumed after a break; `ota.extract`) from the fastest of PICO's hosts
   that have it (`firmware.json`'s `mirrors`, `ota.fastest`): `abl.elf`, `boot.img`,
   `recovery.img`, `dtbo.img`, both `vbmeta`s and the dynamic partitions rebuilt from their block images. Every
   member must match its pin in `firmware.json` (its size and SHA-256, under each build's `rescue`) before anything
   is rebuilt: what goes on the headset is what the pins name, whatever the download served. A build without pins
   is refused before its download. `overpressure rescue pin [BUILD...]` makes the pins from PICO's packages
   (`--small` leaves out the dynamic partitions' block images, gigabytes each); hashes are not PICO's files, so they
   are published. The same build goes back, so the system fits the firmware it starts on. `super` is laid out anew from the package's
   `dynamic_partitions_op_list` (`lp.build`): one group, each partition one read-only extent on the disk's 512 KiB
   boundaries, as PICO OS's own metadata has them.
4. **The consent**, then **the writes**, each read back (`qualcomm.write_back`), after a check that the EDL device
   still has the looked-at partition table and XBL: super's metadata and its logical partitions at their extents,
   the six images, zeros over the first 64 MiB of `userdata` and `metadata`, `misc` cleared. The boot chain and the
   headset's own partitions (`persist`, the modem's, `devinfo`, keys) are never written: no package has the latter.
5. **A restart**: PICO OS starts its first-time setup.

Checked against the user's headset's backup, without the headset: its boot chain named 5.13.7-global-seko (all five
partitions, the DDR4 XBL) and no other build; that build's package, from PICO's US host and checked against its
pins, rebuilt every image the rescue writes byte for byte as the backup holds it, the four logical partitions whole
(`system` with dm-verity's FEC and the AVB footer in its last blocks); the plan is 14 writes, 6.76 GiB. Against
`super`'s stock metadata the new layout has the same geometry, group, block device and partition entries; only the
extents differ (one each instead of the stock layout's fragments from earlier updates). `firmware.json` pins every
build's boot chain and images, and 5.13.7-global-seko's block images too: the others need `rescue pin BUILD` (3.6
GB each) before their rescue.

On the headset, from the installed system and without its backup in use: EDL mode by itself, the look named
5.13.7-global-seko, and 14 writes (6.76 GiB) were each read back in about 6.5 minutes; PICO OS then started its
first-time setup. On Windows edl-ng sometimes meets bytes an earlier session left, or two reads of one session
arriving as one chunk: the rescue reads the boot chain by sector, one read a session, reads the port empty before
each session, and frees a loader its first session finds used (drain, restart, EDL mode again from what starts).

## Verified results

| Check | Result |
| --- | --- |
| Recovery boot | the ABL starts overpressure's recovery from `recovery` (`fastboot reboot recovery`), readback identical; `boot-recovery` stays in `misc` until cleared |
| `misc` and `recovery` written back from the backup | identical to the backup by readback; `boot` starts again |
| Install | `boot` (24 MiB) and `super` (4,706 MiB) written and read back, `userdata` formatted (104 GiB for data); keys and install ID written, and `dev installed` logs in with them |
| Built on the headset | `dev install` from overpressure's recovery on Valve's kernel: the build from an empty folder in 504 s (hottest zone 73.6 °C, the build's fan), one going on from a stopped build in 3 to 4 minutes, the build folder removed at the end; `dev check` passes ([above](#built-on-the-headset)). Measured with the system written as an image from the data partition. The file system made straight on `super` (installer's install from the command line, from PICO OS): the build again from its kept folder in 48 s, the same build as before; the send, the build and `super` 345 s in all; `e2fsck` clean from the partition; the installed system `running` with no failed units from it, read-only, labelled `pico4-system`, its UUID the build's and its creation time the commit's; Wi-Fi joined, both keys in |
| Restore, install and upgrade through the installer | on Windows, on the command line, with overpressure's recovery on Valve's kernel: the restore wrote PICO OS's system, boot and recovery back in 7 min 45 s and its bootloader in 45 s; the install from PICO OS took a new backup in 4 min 27 s (9.77 GiB, 6.78 GiB on disk, cache and the crash dumps left out), then the engineering bootloader, the unlock, the images from that backup and overpressure's recovery in under 2 minutes; the upgrade ran in 7 min 7 s, its build and install 4 min 51 s; `dev check` passed at 72 Hz, the default a fresh install gets (72.04 commits/s, hottest 57 °C) |
| Restore with the debug start | the installer's restore with *Keep USB debugging on in PICO OS*, from the installed system, nobody at the headset: `super` and the debug start's boot image written and read back; PICO OS's first start answered adb as an authorized device about 2 minutes after its reset; its MCU check, then USB debugging stored through the vendor's USB property (adb stays); the backup's boot written back over EDL and read back, the stock ABL, PICO OS 5.13.7's stock start over adb with nobody at the headset. Afterwards `persist.sys.usb.config=mtp,adb`, `adb_enabled` and `development_settings_enabled` 1, no debug properties (`ro.force.debuggable` empty), boot state orange |
| Direct boot | the ABL boots a boot image without a ramdisk; `root=PARTLABEL=super` mounts the system image (`sda7`) read-only 1.43 s after the kernel starts; the display and the GPU bind |
| Windows NCM on Valve's kernel | after a reboot the installed system answers SSH without the NCM initialization; no `Wrong NDP SIGN` |
| Start without the recovery | preinit at 1.4 s, systemd at 1.9 s (storage sweep 0.03 s); USB link at about 4 s, `wlan0` (re-probed) at about 9 s; systemd `running`, no failed units; `/` read-only from `sda7`, `/data` writable, `/etc` an overlay; governor `schedutil` |
| Boot time | the graphical target 9.7 s and 11.0 s after the kernel starts, `pico4-session.service` started at 5.3 to 5.7 s; the audio DSP's chain (`pico4-lpass-macros`, 5 to 6 s) ends it |
| Charger mode | a power-off with the cable in starts `pico4-charger.target` (10.7 s): charger service, `sshd` and USB link run, boot indication and session do not; a plain reboot from it starts the system |
| Charger mode from a plug-in | powered off from Steam's menu without a cable, then a USB-C PD charger or a computer's USB-C port plugged in 10 s later: the status LED comes on and charger mode starts; on the PD charger with the same contract as the running system (3 A at 5 V at 97 %) |
| Charger mode's battery, looked at | shown in both lenses when charger mode starts and on a short press of the power key, then dark again; holding the key 2 s starts the system |
| Persistence | files in `/home`, `/var`, `/etc` and `/root` survive a reboot and a system update (new image in `super`, its package database taken over) |
| `dev check` on the installed system | userspace check passes (USB link, storage, systemd, no unexpected listener); head IMU passes; Valve's session: 90.03 commits/s, 0.0 % late, 0 stalls, hottest zone 67.1 °C after 30 s; SteamVR saw the headset (the controllers were not connected) |
| Development loop | `dev recovery`, `dev reboot` (stays in overpressure's recovery), `dev normal` (installed system again); from fastboot without the recovery request, `dev reboot` connects to the installed system |
| EDL restart | `dev edl` from the installed system: one EDL device after about 17 s; edl-ng's reset starts the system again after about 10 s, without returning to EDL. A plain restart stays a hard reset |
| Boot indication | Monado and SteamVR's compositor take the display from `pico4-splash.service` (it exits within 0.5 s) |
| Power-off | stays off without the cable until USB power comes; with the cable attached it starts again with `androidboot.mode=charger` |
| Installer | host tests with fakes: the stages, done checks, serials written to `.env`, refusals before any write, the Wi-Fi password on stdin only. On the headset, on Windows, from PICO OS: the headset's half in about 11 minutes, from finding it through the panel check over adb, the engineering ABL, the unlock (also of a headset unlocked before) and overpressure's recovery without a factory reset, to the install and `dev check` (backup, identity and builds there already, no Wi-Fi given) |
| The whole backup over EDL | `cycle --restore-all` on Windows, from EDL entered by hand on a headset with the installed system: 102 writes (9.83 GiB) each read back identical in 9 min 30 s, 10 min 17 s with the backup's check; the reset ended in PICO OS's charger mode on the cable, and the power key started PICO OS on its stock bootloader into its first setup |
| Restore to stock in the window | on the headset, on Windows: from the installed system through all four stages to PICO OS with its stock bootloader; the install's recorded progress and `out/dev/installed.json` gone afterwards |
| The backup as one file | a 12.5 GiB backup: exported with the readback in 57 s, imported elsewhere and verified in 81 s, with the SSH key and the serials. Without its zero runs: 6.9 GiB on this computer after `backup compact` (verified against its manifest), and a 6.86 GiB export in 39 s with its readback |

## Open work

1. **The way back.** Not run on the headset: a restore interrupted part way ([above](#an-interrupted-restore)),
   a restore from an imported backup on another computer, and the whole backup over EDL from the window or on
   Linux and macOS.
2. **Integrity.** The system is checked when made (`e2fsck` from `super`), not at boot (no dm-verity).
   Still to run on the file system made straight on `super`: `dev check`, and the time of the write itself.
3. **The direct boot.** Still to run: a boot without the PC, and `dev check` with both controllers connected.
4. **The installer.** The Wi-Fi keyfile on the installed system (WPA2; a WPA3-only network may need
   `key-mgmt=sae`).
5. **The boot indication in the lenses.** Tested on the host (the drawing also on aarch64 under QEMU); still to
   see: the picture in both lenses and the bar carrying on when `pico4-splash.service` takes over.
6. **The restore's debug start.** Still to run: the restore without *Keep USB debugging on* (USB debugging
   switched off at the end).
