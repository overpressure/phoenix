# What is distributed

The project publishes source (its own code, recipes, patches and pins) and binaries built from open source,
each with its source:

| Binary | Where | Its source |
| --- | --- | --- |
| Valve's kernel with the project's changes (GPL-2.0) | [overpressure/linux](https://github.com/overpressure/linux)'s releases: `Image.gz`, the device tree, the configuration | the release's tag in the same repository |
| The project's packages: Monado, Basalt, gamescope, GTK 2, MangoHud, hexagonrpc, PipeWire's ALSA plugin and others, and the adaptation layer | [overpressure/packages](https://github.com/overpressure/packages)' releases, one pacman repository per layer | the recipes, pins and patches at the release's tag; the copyleft ones (GPL, LGPL: GTK 2, hexagonrpc, PipeWire's ALSA plugin) also as their complete sources in the release itself (`NAME-VERSION.src.tar.gz`, `makepkg --allsource`) |
| The build container (`overpressure/builder`): Ubuntu 24.04's packages and the project's scripts | the GitHub container registry | the scripts in [overpressure/builder](https://github.com/overpressure/builder); Ubuntu's packages, unmodified, have their sources at Ubuntu (every source version on Launchpad), and the builder's README says how to find each one |
| `prebuilt/aarch64/pico4-reboot`, `pico4-splash` (this project's, freestanding) | this repository | `src/` |

It publishes no image, no vendor file and no binary of PICO's or Valve's. Each owner's system is built on
their own headset during the install, from files downloaded from where the vendors publish them; PICO OS's own
files come from the owner's own headset. This is a description of how the project works, not legal advice.

| Input | Publisher | In this repository | How an owner gets it | Used for |
| --- | --- | --- | --- | --- |
| PICO OS's boot and recovery images of the headset's firmware | PICO, on the owner's headset | no (`tooling/stock/firmware.json` lists the verified builds) | their own headset's `boot` and `recovery` partitions, in its EDL backup on their PC | the recovery ramdisk image's header and device trees (and the acceptance runner's stock kernel), the recovery image's overlay and signature block |
| PICO OS's files: GPU, Wi-Fi, Bluetooth, audio and DSP firmware, sensor data, the head tracker (`libSlam` and its libraries) | PICO, on the owner's headset | no | their own headset: its `modem`, `dsp` and `bluetooth` partitions at boot, the rest from its EDL backup to its data partition (`dev install`) | the system's hardware, 6DoF head tracking |
| Panel commands, the ABL overlay's labels | PICO, in that OTA's board overlay (part of its kernel's device tree) | no: in overpressure/linux's device tree, as GPL source | the kernel release | both panels, the ABL's overlay |
| Camera sensor settings | PICO, on the owner's headset (its camera module) | no: written from it at the install (`tooling/stock/imx471_mode.py`) | their own headset's backup, to its data partition; the kernel loads them | the RGB camera |
| Engineering ABL | PICO, in a public PICO Neo 3 OTA | its sources and hash (`tooling/development/unlockfiles.py`): the OTA on two of PICO's hosts, the file in a public PICO tools repository | `overpressure device fetch-unlock-files` | unlocking, development mode |
| Firehose loader | PICO, in a public PICO Neo 3 package | its sources and hash (`tooling/development/unlockfiles.py`): the package on PICO's host (over HTTPS and plain HTTP) and on a driver site | the same command; `--memory DDR5` for a headset with LPDDR5, whose loader is another file of the same package, also in the public PICO tools repository | EDL backups and restores |
| The headset's calibration | the owner's headset | no | read from `persist`, on the headset, at run time | tracking, displays |
| Holo Core and the Frame's packages, Steam's client, SteamVR | Valve, public package repositories without signatures | names and hashes (overpressure/packages' `headsets/phoenix/steamos/packages.lock`) | the system build, on their headset | the userspace, Valve's session |
| Valve's kernel | Valve, its public GPL source package; the project's changes in [overpressure/linux](https://github.com/overpressure/linux) | the pinned release (`kernel.json`) | the release's `Image.gz` and device tree, checked by hash, or built from its commit (`kernel build`) | the kernel |
| The Steam client's updates, games | Valve, with the owner's own Steam account | no | Steam, on the headset | Steam |
| Open source projects | their upstreams | recipes, pins and patches ([overpressure/packages](https://github.com/overpressure/packages)) | the packages release the system build downloads, or built from the recipes | Monado, gamescope and others |
| `prebuilt/aarch64/pico4-reboot`, `pico4-splash` | this project | yes, with their sources in `src/` | the repository | the recovery and the userspace build without a cross compiler for them |

## What this means for an owner

- The install needs no file from anyone's private collection: everything comes from public downloads or the
  owner's own headset.
- The built images (`out/`) hold PICO's and Valve's files, and are the owner's own copies. They stay private:
  an owner who publishes one redistributes those files.
- The backup (`backup/`) and its exported file (`overpressure backup export`) hold the headset's own
  partitions and the key to overpressure's recovery: they stay private too.
- A PICO account or a purchase isn't involved; a Steam account is, on the headset, as for any Steam machine.
- The engineering ABL is PICO's own file for another headset, the Neo 3. It boots PICO OS on the tested PICO 4,
  as [device-preparation.md](device-preparation.md) describes.

## What this means for the project

- Every binary it publishes is open source and comes with its source: the kernel's and the packages' at their
  release's tag, and the copyleft packages' complete sources in their release. A package's files are its recipe's
  build; none holds a file of PICO's or Valve's.
- overpressure's `.gitignore` keeps `backup/`, `assets/`, `cache/`, `out/` and `.env` out of its checkout, where
  they live, and its `scripts/check-private.py` (`--repo devices/phoenix` for this repository) stops private
  data, vendor register tables and binaries in every commit of both.
- PICO's and Valve's terms for these files were not reviewed by a lawyer.

## Stock components

What the PICO 4's images take unchanged from PICO OS's stock image, where each comes from, what uses it and
what could replace it. The recovery and recovery images take the headset's own `boot` and `recovery` from its EDL
backup; the system links the rest to the headset's own copies ([installed-system.md](installed-system.md#pico-oss-files)). For
development the same files come out of the backup as folders (`overpressure assets`,
[building.md](../develop/building.md#stock-firmware)); none is in the repository. What loads was measured on one headset (camera module vendor 9):
the kernel log for the WLAN files, the files a tracker start opens for the rest. Device-specific data
(calibration, OTP, persist) is not listed: the image links it from the headset's own `persist` partition at
boot ([userspace.md](userspace.md#the-headsets-own-data)).

Classes: **signed** (firmware or images that TrustZone, a DSP or the ABL verifies: they stay),
**free** (free software can replace it), **data** (configuration or models that could be
generated or shipped differently), **reimplementation** (a program whose behaviour would have to
be reimplemented).

| Component | Stock files (partition: path) | Extracted by | Used by | Class |
| --- | --- | --- | --- | --- |
| Kernel, device tree, boot header | the backup's `boot` | `build` (the recovery) | the acceptance runner's the recovery and the way back to PICO OS; the system and overpressure's recovery run Valve's kernel | signed |
| Recovery device-tree overlay, vbmeta | the backup's `recovery` | `dev image`, `dev boot-image` (its header) | overpressure's recovery in `recovery` | signed (the ABL checks the AVB chain) |
| GPU firmware | vendor `/firmware`: a650_gmu.bin, a650_sqe.fw, a650_zap.mdt and .b00–.b02 | `assets graphics-firmware` | msm | zap signed; GMU and SQE in linux-firmware (same files unverified) |
| Video codec firmware | modem `/image`: venus.mdt, venus.b00–.b10, venus.b19 | `assets graphics-firmware` | Venus (Steam Link's decoder) | signed |
| SLPI image and PD maps | modem `/image`: slpi.mdt, slpi.b00–.b20, slpir.jsn, slpius.jsn | `assets sensor-data` | the SLPI (IMU, wear sensor) | signed |
| Sensor driver configuration and registry layout | vendor `/etc/sensors/config` (44 json), sns_reg_config | `assets sensor-data` | the SLPI's registry | data; the whole directory ships, which files load is not measured |
| ADSP image and PD maps | modem `/image`: adsp.mdt, adsp.b00–.b18, adspr.jsn, adspua.jsn | `assets audio` | the ADSP | signed |
| Audio PD libraries | vendor `/etc/acdbdata/adsp_avs_config.acdb`; `/lib/rfsa/adsp`: capi_v2_ailab_ecns, two aptX codecs, capi_v2_effectcpp, libapps_mem_heap, libc++.so.1, libc++abi.so.1, sami_audio_config.json | `assets audio` | the ADSP's audio PD | signed DSP code; which modules load is not measured |
| Audio calibration | vendor `acdbdata/wsa8810/base/MTP`: Global, Handset, Speaker `_cal.acdb` | `assets audio` | `pico4-audiocal` | data |
| WLAN firmware, board data | modem `/image/qca6390`: amss20.bin, m3.bin, bdwlanq.elf | `assets wlan` | the QCA6390, ath11k | firmware signed; the board file data: this headset loads bdwlanq.elf as ath11k's `board.bin` |
| CDSP image and PD map | modem `/image`: cdsp.mdt, cdsp.b00–.b11, cdspr.jsn | `assets stock-slam` | the CDSP | signed |
| CDSP process shells and libraries | dsp `/cdsp` (30 files: fastrpc_shell_3, fastrpc_shell_unsigned_3, libc++.so.1, libc++abi.so.1, sysmon, vpp, nn, dsp_streamer, hta, hcp, ubwcdma skels, map_SHARED_LIBS) | `assets stock-slam` | the CDSP's user PDs | signed; a tracker start opens only fastrpc_shell_3 |
| CDSP root listener | vendor `/bin/cdsprpcd`, `/lib64/libcdsp_default_listener.so`, libcdsprpc.so | `assets stock-slam` | `pico4-cdsprpcd.service` | reimplementation (a FastRPC listener) |
| Bionic runtime | system `/system/bin/bootstrap/linker64`, `/system/lib64/bootstrap`: libc, libm, libdl; `/system/lib64`: ld-android, libc++, liblog, libcutils, libbase, libion | `assets stock-slam` | `pico4-slamd`'s root | free (another bionic: an NDK or AOSP build) |
| Head tracker | system `/system/lib64`: libSlam, libslamDSP, libceres, libminiglog, libcdsprpc; vendor `/lib/rfsa/adsp`: libslamDSP_skel, libpico_cv_dsp_skel, libfastcvadsp, libdspCV_skel, libc++.so.1, libc++abi.so.1 | `assets stock-slam` | `pico4-slamd` | reimplementation (Basalt, deprecated, is the free alternative) |
| Auto exposure | system `/system/lib64`: libExposureImageProcess, libtianti_shm_dynamic, libc++_shared | `assets stock-slam` | `pico4-slamd` | reimplementation (ExposurePredict) |
| See-through depth mesh | system `/system/lib64`: libphotoid, libSNPE, libhexagon_runtime, libcvp2, libcvp2_hfi, libcvp_common; `/system/etc/pxr`: vst_releaseA/B.json.cpt, the `vst` networks (FLNet_lite_v2); vendor `/lib/rfsa/adsp`: libcvpdsp_skel, libhexagon_nn_skel, libsnpe_dsp_v66_domains_v2_skel, libsnpe_dsp_domains_v2 | `assets stock-slam` | `pico4-slamd` (the room view's 3D mesh) | reimplementation; the networks data; a tracker start opens vst_releaseA and the FLNet_lite_v2 networks, not vst_releaseB |
| Tracker configuration | system `/system/etc/pvr/config`: config_3dof.yaml, config_exposure, config_gamma, config_gma8, config_gma10, config_head, config_lscLH/SY/neo3, config_marker.yaml, config_pico.yaml, config_reloc, selfcali.yaml, mask/cam0–3/mask.yaml | `assets stock-slam` | libSlam, `pico4-slamd` (lens shading, gamma), the auto exposure | data; a tracker start opens config_3dof, exposure, gma10, head, lscLH (the lens shading of camera vendor 9; lscSY and lscneo3 are the other vendors'), marker, pico, reloc, selfcali and the four masks |
| Lens configuration | system `/system/etc/pxrconfig/config/SDK_Lens_ConfigFile.txt` | `assets sensor-data` | the driver (chromatic aberration, the generic lens profile) | data |
| Table of lens batches | system `/system/etc/pxrconfig/rule/SDK_Lens_Distortion_MatchConfigFile.txt` | `assets sensor-data` | the driver (the lens profile of an eye whose factory file has no polynomial) | data |
| Controller render models | system `/system/pre_resource/data/misc/user/controller/Neo3Phx` (left/right .obj, .mtl, .png, .json) | `assets sensor-data` | SteamVR | data |
| Controller LED models, aim-to-grip pose, lever arm | values read from libpico_controller_tracking.pxr.so, libpvrtrackingservice.so, libpico_controller_tracking.client.so | `assets sensor-data` (`tooling/controllers/ledmodel.py`, `aimgrip.py`, `leverarm.py`) | controller tracking, aim and grip poses | data (values, not files) |

Not taken from the stock image: the station, the IMU's SSC client, the fan, the IPD motor, the
lens distortion, the wear sensor, the camera OTP reader, the power key, the VR CPU limits, the
audio calibration loader, the image processing (`isp.h`), `pico4-slamd` and the Steam Link
controller library (`pico4-vrlink`) are this project's own implementations; hexagonrpcd comes
from linux-msm; the engineering ABL and the Firehose loader come
from public Neo3 packages; Valve's packages are not from the stock image.
