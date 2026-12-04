# AGENTS.md

**phoenix** is the PICO 4 plugin for [overpressure](https://github.com/overpressure/overpressure): Linux
and a SteamOS-compatible system on the original PICO 4 (2022, Snapdragon XR2), on Valve's Steam Frame kernel
(pinned by `kernel.json` from [overpressure/linux](https://github.com/overpressure/linux)) and Valve's Mesa;
overpressure's recovery in `recovery` runs on it too. The headset builds its own system. This repository is cloned
into `devices/phoenix/` of an overpressure checkout: paths are relative to it, commands run from the overpressure
checkout's root. Its tooling and tests import overpressure only through `overpressure.api.v2` (the plugin API),
never its window or command line. Status: the [README](README.md); open work: the GitHub issues; the project's
rules for issues, documents, code and changes: [conventions](https://github.com/overpressure/overpressure/blob/main/docs/develop/conventions.md).

## Setup and commands

From the overpressure checkout's root ([development.md](docs/develop/development.md)):

```sh
git clone https://github.com/overpressure/phoenix devices/phoenix   # never replaced by "headset add"
uv run python -m unittest discover -t . -s devices/phoenix/tests  # host tests, seconds, no hardware
uv run ruff format --check devices/phoenix && uv run ruff check devices/phoenix && uv run ty check devices/phoenix
bash devices/phoenix/scripts/c-tests.sh                          # the C tests of src/
python scripts/check-docs.py --repo devices/phoenix              # links, anchors, AGENTS.md
python scripts/check-private.py --repo devices/phoenix --history # identifiers and vendor data
uv run overpressure build --firmware 5.13.7-global-seko          # the recovery ramdisk image into out/
uv run overpressure container run -- bash overpressure/build/build-userspace.sh devices/phoenix \
    /var/tmp/pico4-userspace-build out/userspace                 # the userspace build's package check
uv run overpressure dev recovery && uv run overpressure dev install   # the headset builds and starts the system
uv run overpressure dev installed && uv run overpressure dev check    # reconnect after a reboot; check
```

Commands that touch the headset ask to accept a disclaimer: unattended, pass `--accept-disclaimer` or set
`OVERPRESSURE_ACCEPT_DISCLAIMER=1`. Tests: [tests.md](docs/develop/tests.md) (the installed system is the
integration test; overpressure's `tests/qemu/` covers only the recovery: run it only when asked); building:
[building.md](docs/develop/building.md); the development loop: [hardware-testing.md](docs/develop/hardware-testing.md).

## Layout

`tooling/` the host tooling (`HEADSET` in `__init__.py`), `initramfs/` this plugin's part of overpressure's
recovery, `kernel.json` and `boot.json` the kernel's pin and the boot image's recipe, `userspace/` the system image
(`packages.json` pins [overpressure/packages](https://github.com/overpressure/packages), where the packages live),
`src/` C sources, `tests/` host tests, `docs/` ([use](docs/use/README.md), [internals](docs/internals/README.md),
[develop](docs/develop/README.md), [reference](docs/reference/README.md)). Every file:
[the layout](docs/develop/development.md#repository-layout). Private, ignored, at the overpressure checkout's root:
`backup/phoenix/`, `assets/`, `cache/`, `out/`, `.env`.

## Hard rules

- **Private data.** Never commit or pass on device data or vendor files (`backup/`, `assets/`, `out/`, `cache/`,
  `.env`), Valve's packages or the built userspace. Serials and similar identifiers belong in `.env` only.
- **Ask first, keep a way back.** Ask before the first flash or EDL action of a session. Writes are checked against
  the backup's hash and read back; boot writes go only through `hwtest flash-run`, `cycle`, `dev flash` or the
  documented fastboot sequence. `dev restore` and `cycle --restore-only` must keep working.
- **Storage stays read-only** in both stages except `userdata` (ext4 `pico4-data`). Partitions are written only by
  `dev flash`, `pico4-install` in overpressure's recovery, `dev restore`/`restore-partition` and the EDL tools;
  nothing else writes `recovery` or `misc`. `recovery` (AVB-chained, checked on every boot) takes only the
  whole-partition image `dev image` builds. The owner's `steamos-readonly disable` is the one exception.
- **Access.** SSH takes enrolled keys only; no account has a password until its owner sets one. Keys are per PC,
  written by `dev install` to the data partition, never into an image ([security](docs/internals/security.md)).
- **Verified hardware.** The tools refuse firmware, headsets and panels the whole path has not run on
  (`tooling/development/device.py`); extend that list only after a run.
- **Valve's kernel** changes on overpressure/linux's layer branches (`common/7.2`, `sm8250/7.2`, `phoenix/7.2`),
  merged with a merge commit, never rebased or force-pushed, following the stock kernel where it is the reference.
  Tags never move; `kernel contracts` checks the names both sides share. A new boot image goes through
  `dev boot-image` and `dev install`. systemd stays at the Frame's 257.x (`IgnorePkg`).
- **Hardware that bites.** `remoteproc-boot` starts a DSP only with crash recovery on. Never send controller or
  station firmware (OTA) commands: the station and GD32 modules build frames only from allowlists. One process
  owns the cameras and the station (stop `pico4-monado.service` before `pico4-cam`). Never read registers through
  `/dev/mem` or the qfprom fuses: the SoC resets at once.
- **The headset stays in development mode** between tasks: no restoring stock or cycle unless asked, no unneeded
  flashes, reboots, waits or reruns of passed checks; GPU-heavy runs short. If PICO OS does not come back, ask
  someone to look at the headset; never retry blindly
  ([working on the headset](docs/develop/hardware-testing.md#working-on-the-headset)).

## Testing policy

Tests are a maintenance liability unless they provide meaningful regression protection.

- Write the minimum number of tests necessary to verify meaningful behavior.
- Test behavior and contracts, not implementation details.
- Do not test static text, labels, constants, styling, or hardcoded configuration unless explicitly required by a
  specification.
- Do not write tests asserting the absence of intentionally removed features, files, functions, or fields unless
  their absence is an active security or compatibility requirement.
- Remove obsolete tests when their corresponding functionality is intentionally removed.
- Do not test private helpers, trivial getters, or framework functionality without a concrete reason.
- Do not duplicate coverage already provided by existing tests.
- Do not reproduce production logic inside test assertions.
- Do not add tests solely to increase coverage metrics.
- Prefer extending or consolidating existing tests over creating new ones.
- Never remove or weaken tests merely to make a failing build pass.

Before adding a test, answer:

1. What concrete regression would this test detect?
2. Would this regression matter to a user or system consumer?
3. Is this behavior already covered?
4. Would the test survive a behavior-preserving refactor?

If a test cannot be justified, do not write it. Adding zero tests is an acceptable outcome. Before completing a task,
review all new and modified tests and remove unnecessary, redundant, brittle, or obsolete assertions.

## Changes

A branch and a pull request against `main`, titled as a conventional commit; merged by rebase or squash once `ci`
passes and the code owners approved
([conventions](https://github.com/overpressure/overpressure/blob/main/docs/develop/conventions.md#changes)). A
change overpressure's generic code needs lands there first, keeping the plugin API (`api` in
`headset.json`) backwards compatible; CI runs this repository against overpressure's `main`. A package change goes
to overpressure/packages, then a new tag there and the pin here. Releasing: [releasing.md](docs/develop/releasing.md).
