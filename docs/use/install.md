# Installing

**TL;DR.** The overpressure app installs the PICO 4's new system: it backs the headset up, unlocks it, and the
headset then builds its system itself, over your computer's internet connection. It takes about half an hour.
*Upgrade* installs a newer release and keeps your data. *Restore to stock* brings PICO OS back from the backup the
install made; *Rescue PICO OS* brings it back without one. When something stops on the way:
[troubleshooting.md](troubleshooting.md).

## What you need

- **The headset.** The original PICO 4 (2022), not the PICO 4 Pro, Enterprise or Ultra, and not a Neo 3. It runs
  PICO OS 5.13.3, 5.13.7 or 5.13.8 as a global build, or 5.13.7 as a China build. The whole way has run on 5.13.7
  global; 5.13.3 and 5.13.8 run the same code before the system starts and are accepted for that reason, and the
  system has run on a headset with the China build ([why](../internals/device-preparation.md#other-pico-os-builds)). Charge it: below 20 % the install starts only
  while it charges.
- **A USB-C cable that carries data**, not only power.
- **A computer** with Windows, Linux or macOS, an internet connection and about 10 GB free. On its battery it
  needs at least 30 %; plugged in, any level. On Windows the app checks that two USB drivers are there (the
  headset's download mode and its bootloader) and says how to get them ([Windows drivers](troubleshooting.md#windows-drivers)).
- **About half an hour.**

> [!WARNING]
> Installing erases PICO OS's apps and data, and what is left of the warranty. The backup the install makes is
> your way back: keep it safe, and export it as one file when the app suggests it.

## Install

1. Download [the overpressure app](https://github.com/overpressure/overpressure#quick-start) for your computer
   and start it.
2. Accept the disclaimer, add the PICO 4 with **+** and open it. The app looks at the headset without changing
   anything and offers what fits: *Install* for a PICO OS it supports.
3. Click **Install**. Before it starts, the app asks what it needs, so that it can then run without you:
   - **The system.** SteamOS. overpressure OS, a Steam-free system with open-source VR, is listed but not available
     yet.
   - **Download on this computer first and keep it**, a checkbox, unticked by default. Unticked, the headset
     downloads what it builds from (about 2.2 GB) itself, through your computer's connection. Ticked, your computer
     downloads everything first (about 3 GB) and sends it over the cable: a connection that drops then changes
     nothing on the headset, and the next upgrade downloads only what changed. Unticked is faster: about 8 and a
     half minutes for the build, against about 15 with the downloads sent over the cable.
   - **Your consent**: the install erases the headset.
   - **Wi-Fi**, optional: the network and its password, filled in from the app's Settings. The app keeps them in
     memory only and writes them nowhere but on the headset. Skipped once, it is not asked again.
   - **Your own SSH public key**, optional, for logging in to the headset from your computer later. Not asked when
     the app's Settings name one.
4. Switch on developer mode and USB debugging in PICO OS, connect the cable and allow this computer in the prompt
   in the headset. The app shows how and waits for it.
5. The app runs four stages, each a list of tasks it ticks off:

   | Stage | What happens | The headset |
   | --- | --- | --- |
   | Check this computer | the tools, the drivers and your computer's checks; with the checkbox ticked, the downloads | not needed |
   | Connect your headset | the app finds the headset in PICO OS and checks that it is a supported PICO 4, build and display | in PICO OS |
   | Prepare your headset | the backup (about 4 and a half minutes, about 10 GB read, 7 GB on disk), then the engineering bootloader, the unlock and overpressure's recovery (under 2 minutes) | restarts several times on its own |
   | Install | the headset builds its system (about 8 and a half minutes from scratch), installs it and starts it | on the cable |

   Leave the headset on the cable until the app says it is done. After the backup the app suggests exporting it
   ([your backup](#your-backup)).
6. When the app says so, unplug the headset and put it on. The first start asks for the language, the time zone and
   Wi-Fi ([using the headset](using.md)).

*Stop* or closing the window ends a wait at once; a write that is running finishes first. Starting the app again
goes on where it stopped (*Continue where you left off*), or from a stage you pick (*Start over from…*; from Prepare
your headset or Install it repeats the backup and the writes).

## Check the headset

The finished install and upgrade offer **Check the headset**, which runs the acceptance checks on the installed system,
one task each: the system, the motion sensor and the VR session. Put the headset on a stable table with its
front cameras facing the room, the controllers switched on beside it if you want them checked, and leave it
untouched until the last check. It changes nothing. Controllers SteamVR does not see, missed performance limits and
a headset that moved during the sensor's measurements are warnings, not failures.

## Upgrade

**Upgrade** installs a newer release over the system the headset runs: the headset builds the new version
of the system and installs it. Your data, Wi-Fi, room and Steam sign-in stay. Switch the headset on and connect it
first. The same download checkbox as at the install applies; with the downloads kept on this computer, only what
changed is downloaded again. An upgrade took about 7 minutes. Any computer the headset lets in upgrades it, with
the headset's backup: one that did not install it needs your own private SSH key in Settings and the backup
imported. Each upgrade adds its computer's key to those before, so every computer that reached it still does.

## Your backup

The install backs the whole headset up to your computer, except PICO OS's apps and data (which the install erases)
and the parts no install or restore ever writes back. It holds the headset's own calibration, which cannot be
downloaded again, and it is the way back to PICO OS. After a PICO OS update a new install makes a new backup; the old ones stay.

- **Export backup…** on the PICO 4's start page writes it as one checked file, about 7 GB.
- **Import backup…** on another computer puts it there, so that this computer can upgrade, check and restore the
  headset. The app refuses another headset's backup.

Keep the file as private as the backup itself: it also holds the key that reaches the headset's system.

## Back to PICO OS

**Restore to stock** writes PICO OS and its bootloader back from the backup. It needs the backup on this computer,
made by the install or imported. Before it starts it asks for your consent (it erases the system and its data)
and offers **Keep USB debugging on in PICO OS**, off by default: tick it to reach PICO OS over USB right away.

Then it runs to its end by itself, with nobody at the headset: PICO OS's system back in about 8 minutes, its
bootloader in about one more. Keep the headset on the cable: PICO OS's first start may update the controller of
the lenses and the fan, and that update must not be cut short. The app waits for it.

PICO OS then starts as after a factory reset: you set it up again and download your apps again. The bootloader stays
unlocked. On a PICO OS build the restore cannot start with USB debugging on, the app says so and asks you to switch
developer mode and USB debugging on yourself.

- **A headset in download mode** (EDL; for example after an accident that left no bootloader starting) gets the whole
  backup written back over that mode, about 10 GB in about 10 minutes. Afterwards it may wait in charger mode on
  the cable: hold the power button to start PICO OS.
- **A headset another computer installed** may refuse this computer's key, but overpressure's recovery takes any
  computer on the cable. Import the backup from that computer, then restore: give the app your own private SSH key
  (in Settings, or when the restore asks *How should the restore reach the headset?*) and the headset restarts into
  the recovery by itself. Without one, start the recovery by hand when the app asks: hold the power button until
  the lenses go dark, then hold volume up while you switch the headset on, until the recovery's menu shows. Leave
  the cable in.

## Without a backup

**Rescue PICO OS** brings PICO OS back to a headset that has no backup on this computer, from PICO's own downloads.
The app offers it for a headset in download mode (EDL); it gets the headset there by itself when PICO OS or the
installed system runs, else by hand as above.

1. It reads which PICO OS build the headset's firmware has, without changing anything. A PICO 4 Pro or Enterprise,
   or a build it does not know, is refused.
2. It downloads PICO's full package of that build (about 3.7 GB, resumed after a break) and checks every part against
   the checksums the app carries.
3. After your consent it writes PICO OS back, about 7 GB in about 6 and a half minutes, each part read back. It never
   writes the headset's own calibration and keys: no package has them.
4. The headset restarts into PICO OS's first-time setup.

It has run on a headset with PICO OS 5.13.7 (global), on Windows. For the other builds the checksums of their
packages' system images still have to be added before the rescue can use them
([details](../internals/installer.md#without-a-backup-the-rescue)).

## On the command line

The app's command line does the same: `overpressure install`, `overpressure upgrade` and `overpressure restore`.
Every command that touches the headset shows the disclaimer first and asks yes or no.
