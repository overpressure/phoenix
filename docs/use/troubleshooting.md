# Troubleshooting

**TL;DR.** The app says what state the headset is in and what to do next; starting it again goes on where it
stopped. A headset that does not answer comes back when you hold its power button for about 10 seconds. Most
install problems are the cable or the USB port. To report a problem, click **Save logs** on the PICO 4's page in
the app and attach the file to [an issue](https://github.com/overpressure/phoenix/issues/new/choose).

## Start with the app

The app looks at the headset whenever you open it, without changing anything, and says what it found and what it
offers. A task that stopped (a pulled cable, a closed window, a computer that went to sleep) goes on from where it
stopped the next time: the app opens at *Continue where you left off*. *Start over from…* repeats a stage; from
*Prepare your headset* or *Install* it repeats the backup and the writes.

What the app may find instead of a headset it can work with:

| The app finds | What to do |
| --- | --- |
| PICO OS, without USB debugging allowed for this computer | allow this computer in the prompt in the headset |
| PICO OS with USB debugging off, for example after a restore | switch developer mode and USB debugging on, as the app shows |
| PICO OS's own recovery menu | choose *Reboot system now* |
| A PICO 4 Pro or Enterprise, or a PICO OS build that is not supported | nothing can be installed; the app says why ([supported builds](install.md#what-you-need)) |
| Something on USB that does not answer yet | wait a little while it starts, or restart the headset |
| The headset's own system, installed from another computer | Restore to stock with the backup imported from that computer, through overpressure's recovery: with your own private SSH key or started by hand ([another computer](install.md#back-to-pico-os)) |

## The headset does not answer

Hold the power button for about 10 seconds, until PICO OS or the system starts, then start the app again. Held that
long, the headset's power chip resets it whatever runs.

- **The system does not start.** Hold volume up while you switch the headset on: overpressure's recovery menu
  can start the system again, install a downloaded update or reset your data
  ([the recovery menu](using.md#the-recovery-menu)).
- **During an install or an upgrade.** A headset that switched off half way, or whose cable came out, starts
  overpressure's recovery again on its own. Run *Install* or *Upgrade* again: it writes the system anew, and your
  data stays. This follows from the order the install writes in; it has not been tried with a pulled cable.
- **During a restore to stock.** Start *Restore to stock* again: it finds the headset where the restore left it
  and goes on from the part that failed. When nothing starts at all, put the headset into download mode by hand (switch
  it off, then hold both volume buttons while you plug in the cable): *Restore to stock* then writes the whole backup
  back over that mode, which the chip always answers.
- **In charger mode.** A headset that was switched off with the cable in starts in charger mode: the lenses
  show the battery for a few seconds, then stay dark. Hold the power button for 2 seconds to start the system.

## The app does not find the headset

- **The cable and the port.** Use a cable that carries data and a USB port directly on the computer, not a hub, a
  dock or a front panel.
- **A wait that runs out.** When the headset restarts into another mode, the app waits for it (3 minutes for its
  bootloader, 2 minutes for overpressure's recovery). If it does not show up, the app asks you to plug the cable in
  again: click *Done* to wait anew, or *Cancel* to stop; the next start goes on from that task. On Linux the task's
  log says what the USB bus holds, which tells a headset that is not there from one that is there but not answering
  yet.
- **A running system that does not answer.** Before it restarts the headset, the app waits up to a minute for the
  system on it to answer. If it does not, the task stops and says what to check.

### Windows drivers

The app's check of your computer names both drivers when they are missing, and the install checks them again before
it takes the headset out of PICO OS.

- **Download mode (EDL).** In Device Manager the headset must show as a healthy Qualcomm HS-USB QDLoader 9008, not
  as an unknown `QUSB_BULK` device with error 28. A signed driver for `USB\VID_05C6&PID_9008` is in the
  [Microsoft Update Catalog](https://www.catalog.update.microsoft.com/ScopedViewInline.aspx?updateid=bcdb99c1-fd4a-4ded-a97f-5bcf6e57fb58):
  check its signature and hardware ID, then install only its serial driver (`qcser.inf`).
- **The bootloader (fastboot).** It needs Google's USB driver (`android_winusb.inf`, from
  [developer.android.com](https://developer.android.com/studio/run/win-usb)). Without it Device Manager shows an
  `Android` device with error 28.
- **The headset's network.** The headset's own systems show up as *PICO 4 Linux*, with a network adapter that
  Windows 11's own driver serves. If no adapter appears: Device Manager, *Update driver → Browse my computer → Let me
  pick → Network adapters → Microsoft → UsbNcm Host Device*. Windows 10 has no driver for it: use Windows 11, Linux,
  or a Linux virtual machine with the USB device passed through.

### Linux: the headset's network link

The headset hands your computer one address, `172.16.42.2`, on its USB network (the headset is `172.16.42.1`).
NetworkManager can put another profile on that link instead (a wired profile with a fixed address, bound to no
network port, takes every new one): the link is up, but your computer gets no address there. The app sees this and
shows the fix, the commands for a profile of the headset's link alone, with your headset's address filled in. It
leaves your computer's own routes and DNS alone, and the app changes nothing on your computer itself:

```sh
nmcli connection add type ethernet con-name overpressure-phoenix ethernet.mac-address MAC connection.autoconnect-priority 100 ipv4.method auto ipv4.never-default yes ipv4.ignore-auto-dns yes ipv6.method disabled
nmcli connection up overpressure-phoenix
```

Without NetworkManager it shows `sudo ip address add 172.16.42.2/24 dev IFACE`, which holds until the headset is
unplugged.

A headset in its bootloader that your user may not open yet is waited for while udev grants access; one it never
grants stops the task with the udev fix.

## The backup stopped

A backup that stops is almost always the USB port or the cable. The app says so: plug the headset into another USB
port directly on the computer (no hub, dock or front panel), or use another cable, and start again. The next try
frees the headset by itself and goes on from where the backup stopped. Only a headset that is still busy after 5 minutes, or
that does not take that restart, needs a restart by hand: hold the power button for about 10 seconds.

## Batteries and charging

- **Your computer.** On its battery below 30 %, the app refuses to start a task that touches the headset, and
  checks again before each task that writes. Plug it in.
- **The headset.** Below 20 %, the install and the restore start only while it charges.
- **Charging while plugged in.** A computer's standard USB port gives the headset about 2.3 W: the battery drains
  during a session. A charging USB port, a USB-C port or a USB-C charger keeps up
  ([measured](../develop/development.md#power-while-tethered)).

## After going back to PICO OS

- **Keep it on the cable and awake.** PICO OS's first start may update the controller of the lenses and the fan;
  the app waits for that before it goes on. An update cut short (for example because the headset went to sleep)
  leaves that controller without its program: the app stays in PICO OS and asks for a restart, kept awake, and
  the next start updates it again.
- **No fan control and no lens distance.** On one headset, after a restore and PICO OS's setup, that controller
  answered nothing useful. Only PICO OS's update repairs it: restore to stock, keep the first start awake until the
  setup is through, then install again from the running PICO OS. The headset's check names this case
  ([details](../internals/cooling.md#an-mcu-that-answers-f1)).
- **USB debugging off.** Switch developer mode and USB debugging on in PICO OS to install again.

## While it runs

- **The headset switched itself off.** It does so when the fan has stopped or its controller is silent and the
  headset stays hot (a hottest mean of 95.1 °C for 2 minutes), when the battery is above 59 °C, and when the battery
  is below 1 %, as PICO OS does ([the limits](../internals/cooling.md#hardware-limits)). Plugged in while off, it
  starts in charger mode and charges.
- **Wi-Fi.** The install writes the network you gave it as a WPA2 or open network. A network that takes only WPA3
  has not been tried.
- **Using the headset**, its settings and its buttons: [using.md](using.md).

## Reporting a problem

Click **Save logs** on the PICO 4's page in the app. It writes one zip: the app's logs of the install, upgrade or
restore, what your computer is, and, when the installed system answers over the cable, the headset's own report:
its version, the logs of this start and the one before, failed services, Steam's and SteamVR's logs, the installed
packages, power, temperatures and network state. Serial numbers (also the headset's unlock code and chip ID), network
addresses, Steam IDs, account names and network names are masked; Steam's configuration and login data and the saved networks
are not read. The files are plain text: read them before you send them.

Attach the zip to [an issue](https://github.com/overpressure/phoenix/issues/new/choose). Questions and quick help:
the [PICO 4 room](https://matrix.to/#/#overpressure-phoenix:matrix.org) and the
[Help room](https://matrix.to/#/#overpressure-help:matrix.org) of the project's Matrix space.
