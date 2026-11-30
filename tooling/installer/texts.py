# SPDX-License-Identifier: Unlicense
"""The PICO 4's installer in the owner's words: where the headset is when a task stops, the asks and the notes.

tooling/installer/install.py strings the tasks together; these are what the window shows on the way.
"""

from __future__ import annotations

from overpressure.api.v2.install import Ask, Field

#: Where the headset is when it does not answer in EDL mode: nothing written, the way to a fresh session.
STALE_EDL_WHERE = (
    "Nothing was written to your headset. Hold the power button for about 10 s until it restarts into PICO OS, "
    "keep the cable in, then start the installer again: it puts the headset into EDL mode afresh."
)
#: Where the headset is when the USB link broke in the middle of the backup: what it read stays. The port or the
#: cable is almost always the cause, so the hint starts with them. The next try frees the headset's EDL mode itself
#: (Plan.backup: qualcomm.unstick); only when that fails does it ask for the power button.
LINK_LOST_WHERE = (
    "Nothing was written to your headset. Plug the cable into another USB port, one directly on this computer "
    "(not a hub, a dock or the front panel), or use another USB-C data cable. Then start the installer again: it "
    "frees the headset's EDL mode, and the backup goes on from where it stopped."
)
#: Where the headset is when this computer may not use it in EDL or fastboot mode.
EDL_WHERE = (
    "Your headset is in EDL mode (its lenses stay dark); nothing was written to it. Run the command above, keep "
    "the cable in and start the installer again: it goes on from there."
)
FASTBOOT_WHERE = (
    "Your headset is in fastboot mode; nothing was written to it. Run the command above, keep the cable in and "
    "start the installer again: it goes on from there."
)
NOTHING_CHANGED = "Nothing was changed on your headset."
AGAIN = "Start the installer again to go on where it stopped."
#: A task that changes nothing on the headset: what a failure there says, unless it says more itself.
UNCHANGED = NOTHING_CHANGED + " " + AGAIN
#: The install stage's questions: the headset already waits in overpressure's recovery.
IN_RECOVERY = "The headset waits in overpressure's recovery; nothing of the new system is written yet. " + AGAIN
#: Where the headset is when PICO OS is not through with its MCU: the installer did not take it out of PICO OS.
STILL_PICO_OS = "PICO OS runs on the headset; the installer has not taken it out of PICO OS. " + AGAIN
PLUG_IN = Ask(
    "plug-in",
    "action",
    "Connect your headset",
    "In PICO OS, tap Settings, General, About, Software version seven times, then turn on Developer, USB "
    "debugging. Plug the headset in with a USB-C data cable, put it on and allow USB debugging.",
)
CONSENT = Ask(
    "consent",
    "confirm",
    "Erase your headset?",
    "PICO OS, its apps, games and data are replaced, and the warranty ends. A backup goes to this computer "
    "first: it is your way back to PICO OS, so keep it safe.",
    accept="Erase and continue",
    consent="I agree to have my headset and all its data erased.",
)
FACTORY_RESET = Ask(
    "factory-reset",
    "action",
    "Reset PICO OS",
    "PICO OS needs a factory reset after the unlock. Unplug the cable and hold the power button until the "
    "headset restarts; in PICO OS's recovery, Volume +/- (on the top edge of the right strap) moves and a "
    "short power press selects: select the factory reset, confirm it, then Reboot system now. Plug the "
    "headset in again and set PICO OS up wearing it, without letting it fall asleep: its first start may update "
    "the headset's lens and fan controller. Then turn on developer mode and USB debugging again and accept the "
    "prompt: the installer goes on by itself once it sees the headset.",
)
#: What the restore says before it writes the whole backup over EDL.
EDL_RESTORE = (
    "Your headset is in EDL mode. Every partition of its backup goes back over EDL, its boot chain and stock "
    "bootloader too, each one read back and compared; its data starts fresh. That takes about 15 minutes; keep the "
    "cable in."
)
STUCK = (
    "The headset does not start PICO OS: it comes back to its bootloader. Its stock bootloader goes back from your "
    "backup first, through EDL mode; then PICO OS starts."
)
EDL_BY_HAND = Ask(
    "edl",
    "action",
    "Put the headset into EDL mode",
    "Choose Power off in the menu on the headset (the volume buttons move, the power button chooses). Unplug the "
    "USB cable, then hold both volume buttons and plug the cable back in. The lenses stay dark: the installer "
    "goes on by itself once it sees the headset in EDL mode.",
)
#: The rescue's consent and its end (Plan.rescue_stages).
RESCUE_CONSENT = Ask(
    "consent",
    "confirm",
    "Rescue PICO OS?",
    "PICO OS is written back over whatever is on the headset. Its calibration stays.",
    consent="I agree to have my headset and all its data erased.",
)
RESCUED = (
    "PICO OS starts its first-time setup; the first start takes a few minutes. Turn on developer mode and USB "
    "debugging again in its settings to install from here."
)
#: The install's engineering bootloader from PICO's stock bootloader in fastboot (Plan.stage_abl).
STOCK_FASTBOOT = (
    "The headset waits in its bootloader (fastboot) with PICO's own bootloader, which cannot be replaced from "
    "there, and PICO OS did not start from it. It goes into EDL mode by hand instead; then the engineering "
    "bootloader is written."
)
#: A restore after an install that stopped before overpressure's recovery (Plan.install_stopped_early).
STOPPED_EARLY = (
    "The install stopped before it replaced anything of PICO OS: its system is still on the headset. Only the "
    "bootloader goes back. If the headset waits in its bootloader, it starts PICO OS now."
)
READY = (
    "Unplug the headset and put it on. Sign in to Steam, pair the controllers and set up your room in the "
    "headset. If you skipped Wi-Fi, join a network in its settings first. The installer can check that everything "
    "works (Check the headset; overpressure install --workflow check), upgrade the system later, take the headset "
    "back to PICO OS, or collect the logs for a bug report."
)
#: The check workflow: a few minutes with the headset left alone, a checklist of what runs.
PUT_DOWN = Ask(
    "put-down",
    "action",
    "Put the headset on a table",
    "Cable in, front cameras facing the room, controllers on beside it if you like. Don't touch it for about "
    "5 minutes. Nothing on it changes.",
    accept="Start the checks",
    decline="Not now",
)
CHECK_WHERE = (
    "Nothing was changed: the system stays installed. Save logs has what the checks found; you can run them "
    "again any time."
)
CHECKED = "The checks are done: you can pick the headset up, unplug it and put it on."
UPGRADE_PLUG_IN = Ask(
    "plug-in",
    "action",
    "Connect your headset",
    "Switch the headset on and plug it in with a USB-C data cable.",
)
UPGRADED = "Upgraded. Unplug the headset and put it on: your account, games, settings and Wi-Fi are as you left them."
RESTORE_CONSENT = Ask(
    "consent",
    "confirm",
    "Erase the system?",
    "Your Steam account, games, settings and Wi-Fi on the headset go. PICO OS comes back from your backup.",
    accept="Erase and restore",
    consent="I agree to have the system on my headset and all its data erased.",
)
RESTORE_PLUG_IN = Ask(
    "plug-in",
    "action",
    "Connect your headset",
    "Switch the headset on and plug it in with a USB-C data cable.",
)
#: The restore's choice, asked before it starts: USB debugging kept on in PICO OS, or off as a fresh PICO OS has it.
USB_DEBUGGING = Ask(
    "usb-debugging",
    "form",
    "USB debugging in PICO OS",
    "The restore turns USB debugging on for PICO OS's first start, so that it finishes by itself, and off again at "
    "the end. Keep it on to reach PICO OS over USB right away, to install the system again later, say: as its own "
    "switch in Developer settings does. PICO OS then lets any computer on the cable use it without asking. You can "
    "turn it off there whenever you like.",
    fields=(Field("keep", "Keep USB debugging on in PICO OS", choice=True),),
)
#: Where the build's downloads come from, asked before the install and the upgrade start.
DOWNLOADS = Ask(
    "downloads",
    "form",
    "Downloads",
    "The headset downloads what its build needs, about 3 GB, through this computer's internet connection. Or this "
    "computer downloads it all first, before anything on the headset changes, and keeps it: an upgrade then "
    "downloads only what changed, at the cost of the disk space and of sending it over the cable.",
    fields=(Field("here", "Download on this computer first and keep it", choice=True),),
)
DOWNLOADS_ON_HEADSET = "The headset downloads its packages itself, through this computer's connection."
#: PICO OS's first start after the restore wrote its system: the debug start, which the installer goes on from.
PICO_OS_FIRST_START = Ask(
    "pico-os-first-start",
    "action",
    "PICO OS starts",
    "PICO OS has started on the headset. Keep the cable in and leave the headset as it is: this first start may "
    "update the headset's lens and fan controller, and the installer goes on by itself to put PICO OS's own "
    "bootloader back, which restarts it. Its setup comes once the restore has finished.",
)
PICO_OS_SETUP = Ask(
    "pico-os",
    "action",
    "Set PICO OS up",
    "PICO OS has started with a fresh setup on the headset. Keep the cable in and go through the setup wearing "
    "the headset, without letting it fall asleep: this first start may update the headset's lens and fan "
    "controller. Then turn on developer mode and USB debugging again (Settings, General, About: tap the software "
    "version seven times; then Developer, USB debugging) and accept the USB debugging prompt: the installer goes "
    "on by itself once it sees the headset.",
)
#: How long the install takes, as its consent says.
INSTALL_TIME = "About 20 minutes."
RESTORED = (
    "Your headset runs PICO OS again, with the system and the bootloader from your backup. Put it on and go through "
    "PICO OS's setup now: it starts fresh. If the headset has switched itself off, hold its power button to start it. "
    "Its bootloader stays unlocked, as the install left it. Keep your backup: the installer can install the system "
    "again from here."
)
#: The end of the restore, by the owner's choice of USB debugging.
DEBUGGING_KEPT = "USB debugging stays on in PICO OS: turn it off in Developer settings when you no longer need it."
DEBUGGING_OFF = "USB debugging is off in PICO OS, as a fresh setup has it."
DEBUGGING_UNSWITCHED = (
    "PICO OS did not store USB debugging: it is likely off after the restore. Turn it on in Developer settings then."
)
NO_DEBUG_START = (
    "This PICO OS cannot start with USB debugging on by itself: once it has started, go through its setup and turn "
    "on USB debugging (Settings, General, About: tap the software version seven times; then Developer, USB "
    "debugging). The restore goes on as soon as it answers."
)
DEBUGGING_LOST = (
    "USB debugging did not stay on in PICO OS. Turn it on in Developer settings (Settings, General, About: tap the "
    "software version seven times; then Developer, USB debugging)."
)
