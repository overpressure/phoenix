# Releasing

**TL;DR.** A pushed, annotated tag that is `headset.json`'s calendar version (`2026.12.0`, a beta `2026.12.0b0`)
makes the plugin release overpressure downloads (`overpressure headset add phoenix`, the app's *+*): the
source zip and its SHA-256, nothing uploaded by hand. Its image is checked against the
[release checklist](#release-checklist) first. overpressure's own release is
[overpressure's releasing page](https://github.com/overpressure/overpressure/blob/main/docs/develop/releasing.md).

## Versions

Calendar versions, as overpressure's
([versions across the project](https://github.com/overpressure/overpressure/blob/main/docs/develop/releasing.md#versions-across-the-project)):
a release is `YYYY.M.PATCH` (the month without a leading zero, that month's releases counted from 0), a beta the
coming release with `bN` from `b0`, and `main` between releases the next one as a development version
(`2026.12.0.dev0`); a download of `main` and an image built from it are named by the commit's time
(`2026.12.0.dev202612031154`). The tag is the version itself, the same as `version` in
[headset.json](../../headset.json). The releases before the switch (`v1.0-beta` to `v1.0-beta.5`) keep their tags and sort
before every calendar version. A beta is a pre-release: `headset add phoenix` takes it while there is no stable
release, later only with `--channel beta` or `--version`. `api` in `headset.json` names the plugin API the release
needs (`MAJOR.MINOR`): every overpressure that runs it installs the release, also later ones,
so a release that needs a new minor or major comes after the overpressure release that brings it, and its notes name
that release. The image reports this version and commit, overpressure's version, the kernel's tag and the packages'
release in `/usr/share/pico4/version`; a release build's commit carries no `-dirty`.

## A release

1. **Ready.** Everything is on `main`, CI is green (it runs against overpressure's `main`), and no issue the
   release depends on is open.
2. **The version.** From overpressure's checkout root,
   `python scripts/release.py bump beta --version-file devices/phoenix/headset.json` (or `stable`) writes the
   release's version and prints it: a new beta series takes this month and its first free patch, a running one its
   next `bN`. That change, with the README's *Newest release* row and
   [overpressure.json](../../overpressure.json) pinning the overpressure release its update is made with (`tag`,
   `commit`), goes to `main` by pull request like every change.
3. **The image.** Build from clean checkouts of this repository and overpressure, the whole path of the
   [README](../../README.md#install), with the package lock on, in a new build root: a second such build gives the
   same image root and file system ([userspace.md](../internals/userspace.md#reproducible-builds)). Run the
   [checklist](#release-checklist) on that image.
4. **The tag.** An annotated tag on that commit of `main`, named exactly as the version: its first line the
   release's title (`PICO 4 plugin 2026.12.0 beta 1`), the rest the release's own words, the checklist's results
   and what is known not to work. Then push it.

   ```sh
   git tag -a 2026.12.0b0 -F tag-message.md
   git push origin 2026.12.0b0
   ```

5. **CI** ([release.yml](../../.github/workflows/release.yml), on GitHub, through overpressure's
   [headset-release.yml](https://github.com/overpressure/overpressure/blob/main/.github/workflows/headset-release.yml)):
   - runs every check of [ci.yml](../../.github/workflows/ci.yml) on the tagged commit, unless the same tree passed
     already (on its pull request or on `main`);
   - refuses a tag that is not annotated, not on `main`, not a calendar release, or another version than
     `headset.json`'s;
   - writes the notes and the zip's `CHANGELOG.md` with overpressure's `scripts/release.py notes`, from the
     conventional commits (git-cliff, [cliff.toml](../../cliff.toml)): the changelog starts at the first release,
     whose notes are its tag's own words; a beta's notes list what changed since the release before it, a stable
     release's what changed since the stable release before it (or the first release), its betas included. Both
     name the contributors: each feature and fix the account that opened its pull request, each release everyone
     whose pull requests it brings (from GitHub, with the workflow's token). The
     notes open with the oldest overpressure release that runs `api` (`notes --api`), and the release stops while
     none does: overpressure is released first. Both are scanned for private data before anything is published;
   - makes the zip with `git archive`: the tagged tree under `phoenix-VERSION/`, with `CHANGELOG.md`, and
     `headset.json`'s commit and date filled in (`export-subst`, [.gitattributes](../../.gitattributes)); and its
     SHA-256;
   - creates the GitHub release titled by the tag's first line, with the notes, the zip and its checksum, as a
     pre-release for a beta;
   - attaches the release's signed update (`phoenix-VERSION.update.tar`): the overpressure release that
     `overpressure.json` pins makes it from the tagged files and signs it with the repository's `UPDATE_KEY` secret,
     whose public half is `initramfs/etc/overpressure/update.pub`
     ([updates](https://github.com/overpressure/overpressure/blob/main/docs/internals/updates.md)). A failure there
     leaves the release published, without an update;
   - then closes the issues the release brings: every open issue whose Stage is Awaiting release gets a comment
     linking the release and is closed as completed (`python scripts/release.py close TAG --repo OWNER/NAME`,
     `--dry-run` lists them; [overpressure's conventions](https://github.com/overpressure/overpressure/blob/main/docs/develop/conventions.md#issues)). A failure there leaves the release published.

   No image, package or vendor file is attached ([distribution.md](../internals/distribution.md)): everything is built on the
   owner's computer or the headset.

6. **The next version.** Right after the release,
   `python scripts/release.py bump next --version-file devices/phoenix/headset.json` writes the next development
   version (after `2026.12.0b0`, `2026.12.0b1.dev0`), by pull request: a preview of `main` then says so, with its
   commit's time, in the app and in `/usr/share/pico4/version`, and is never taken for the release.

A failed check stops the release before anything is published. Fix it on `main`, then delete the tag
(`git push origin :refs/tags/2026.12.0b0` and `git tag -d 2026.12.0b0`) and tag the fixed commit. Only a tag that
never got a release is deleted: a published version never moves.

## Release checklist

Every release image goes through all of this (step 3 of [a release](#a-release)), on the
release's own image, from a fresh boot. `overpressure dev release-check` runs the automated part and
writes `out/release/<time>/result.json`; `--attended` adds what needs someone near. The worn part is a person's.
Put the results in the tag's message.

### Automated

| Check | Passes when | Time |
| --- | --- | --- |
| `python -m unittest`, `make test`, CI | all pass | minutes |
| Acceptance (`dev check`) | userspace, IMU and Valve session checks pass, with no failed unit | 2 min |
| Access | sshd keys only, no account has a password, no unexpected listener (part of acceptance) | seconds |
| Boot time | `systemd-analyze time`: the graphical target at most 13 s after the kernel's start | seconds |
| Still headset | `pico4-still-gate 60` on the table: no worse than the previous release, tracked throughout | 1 min, after a session has been up for 2 |
| Suspend and sound (`--attended`, plays tones) | `pico4-suspend-check`: PipeWire lives through the suspend, sound comes back | 2 min |

### On the bench

| Check | Passes when | Time |
| --- | --- | --- |
| A login without a key | refused from another machine, on USB and on Wi-Fi, for root and `steamos` | 2 min |
| Boot without the PC | power button, no cable: session starts, tracked | 1 min |
| Charger mode | power off with the cable in: the battery in both lenses for about 4 s at the start and on a short press, then dark; held 2 s, it starts the system. Power off without a cable, plug a USB-C charger in 10 s later: the status LED comes on and charger mode starts, no key pressed | 2 min |
| EDL restart | `dev edl` from the installed system: exactly one EDL device; edl-ng's reset starts the system again | 1 min |
| Unfinished boots | `systemctl set-default multi-user.target`, two reboots: the third boot starts overpressure's recovery; `dev normal`, `systemctl set-default graphical.target`, a reboot: the system starts | 3 min |
| A hang | PID 1 stopped with ptrace (no watchdog pings): the headset restarts within 40 s, and the system starts again | 2 min |
| The buttons' way out | from the powered-off headset, both volume buttons while connecting USB: EDL answers | 1 min |
| Replug during a suspend | from a fresh boot, status `Attached`, 4 minutes asleep: replug, it wakes with USB and sound | 6 min |
| Suspend with the microphone capturing | PipeWire survives, Steam's interface still sounds | 1 min |
| Wake loop | 40 screen-off and screen-on cycles: no lens fault, none in the kernel log | 10 min |
| A power press after over an hour asleep | wakes and stays awake | over 1 h |

### Worn

| Check | Passes when | Time |
| --- | --- | --- |
| First-run setup | from a wiped data partition: the setup comes up alone in the room view (no dashboard); the language, the time zone and a Wi-Fi network with a password take effect; Done turns the room view off and Steam starts in the chosen language | 5 min |
| First picture | both lenses right, no corruption, the logo, the name and the moving bar at boot | 1 min |
| Room view and IPD | colour room view lines up; the IPD wheel moves the lenses | 2 min |
| Room setup, floor height | floor at the real floor; boundary kept across a restart | 3 min |
| Controllers | found by themselves, tracked, buttons, vibration, battery shown | 2 min |
| A native game | a Linux or Proton game, for example Beat Saber: tracked and in time, with sound | 5 min |
| A PC game over Steam Link | streams, tracks and has sound, controllers work, closing returns to the session | 5 min |
| An Android app through Lepton | starts, controllers work, exits | 3 min |
| 72 and 90 Hz | switching in the settings works, picture right at both | 2 min |
| Standby | off the head: dark; on the head: back in seconds | 1 min |
| Volume and microphone | volume keys and the sound for it, a recording | 1 min |
| Steam's sounds | hover and click sounds in the Steam interface after a suspend | 1 min |
| A long session | an hour or more unplugged in a game: no crash, tracking and frame rate as at the start | over 1 h |

### Before the release

| Check | Passes when |
| --- | --- |
| Clean install | from PICO OS on a wiped data partition, following only the README (the installer's *Install*) |
| Upgrade | the installer's *Upgrade* (`overpressure upgrade`) of the previous release's installed system: its data, Wi-Fi, room and Steam sign-in kept, the package database the new image's |
| The way back | the installer's *Restore to stock* (`overpressure restore`; by hand `dev restore`, `cycle --restore-only`): PICO OS boots, tracks and plays |
| `scripts/check-private.py --repo devices/phoenix --history` (and without `--repo` in overpressure) | no finding |
| Package lock | a clean build passes the lock; the image reports the release's version and a commit without `-dirty` |

## Moving to new upstream versions

Valve's packages, the kernel and Steam's client hold still between releases
([userspace.md](../internals/userspace.md#package-lock)). The weekly upgrade check says what Valve has moved and whether the
image still builds on it ([building.md](building.md#upgrade-check)). To move:

| What | Change | Then |
| --- | --- | --- |
| Holo and Frame packages, SteamVR, Mesa | `build-userspace.sh --refresh --update-lock`, review `OUTPUT_DIR/packages.lock`, copy it to overpressure/packages' `headsets/phoenix/steamos/packages.lock`, release it there (*Run workflow*) and pin it in `userspace/packages.json` | the whole checklist: `driver_monado`, the patches and masks depend on SteamVR's behaviour |
| PipeWire | in overpressure/packages: `pkgver` of `overpressure-spa-alsa` to the new version, its patch rebased (the build stops otherwise), a release (*Run workflow*); then `userspace/packages.json` pinned to it | suspend with the microphone capturing |
| A project package | in overpressure/packages: the change, CI green, a release started by hand (*Actions*, *Packages*, *Run workflow* on `main`), which tags `main` with the next date and takes the packages CI built for the pull request; then `userspace/packages.json` pinned to its tag and commit | the parts of the checklist the package touches |
| Valve's kernel | in overpressure/linux: the Valve workflow's weekly pull request reviewed and merged, and those up the layers after it, a new tag `phoenix/7.2-N` released; then `kernel.json` pinned to it (CI downloads it against the pin, and the contracts check the names both sides share) | the whole checklist |
| PICO OS firmware | a new entry in `VERIFIED_FIRMWARES`, only after the whole path has run on it (`SAME_CODE_FIRMWARES` by `overpressure bootchain`, `CHINA_FIRMWARES` for a China build), each pinned in `firmware.json` (`rescue pin`, `known-good`) | the whole checklist |
