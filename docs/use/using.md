# Using the headset

**TL;DR.** The PICO 4 starts straight into Valve's VR session, as the Steam Frame does: SteamVR with the Steam
client's library, store and games, without a PC. The first start pairs the controllers and asks for the lens
distance, the language, the time zone and Wi-Fi; then you sign in to Steam. Overpressure Settings, a tab in SteamVR's
dashboard, sets the lens distance, pairs controllers and updates the system; overpressure's recovery has a small
menu on the headset itself ([below](#the-recovery-menu)). How each part works is in
[the internals](../internals/README.md).

## Starting and standby

- **Switching it on.** The system starts by itself; the start picture shows about 5 seconds into the start, and the
  VR session is there when you pick the headset up, with nothing to press.
- **Taking it off.** The lenses go dark when you take the headset off and come back at once, without flicker, when
  you put it on again. The microphone is muted while the headset is off your head.
- **A session that stops** starts again by itself after a few seconds. Quitting a game keeps the session.
- **Plugged in while off,** the headset starts in charger mode: the lenses show the battery while it charges.

## The first start

Before the first sign-in a panel in front of you sets the headset up, in the Steam client's 31 languages
([how it works](../internals/onboarding.md)):

1. **Controllers**: the headset listens for them by itself; see [pairing](#pairing-a-controller). Controllers that
   are connected already skip this step.
2. **Lens distance**: the thumbstick moves the lenses until the star looks sharp; see
   [the lens distance](#the-lens-distance).
3. **Language**: the Steam client's languages, by their own names.
4. **Time zone**: the Steam client's zones.
5. **Wi-Fi**: the networks, strongest first. A password page with SteamVR's keyboard; a refused password shows the
   reason and the password page again. A hidden network's name comes first.
6. **Ready.**

The lists scroll with the thumbstick while the laser points at them. **Done** on the last page starts the Steam
client. Its first start unpacks it on the headset, then it downloads its
current version (about 650 MB), installs it and restarts, once per release. Then you sign in with your Steam account.
The Steam Frame's own guided tour does not run on the PICO 4.

## Controllers

The controllers are PICO's own, tracked in 6DoF by their light rings. Buttons, sticks, triggers, touch and vibration
work; their battery shows in SteamVR in steps of 20 %.

| Button | What it does |
| --- | --- |
| PICO button (right), menu button (left) | opens or closes the dashboard |
| the same, pressed twice | turns the room view on or off |
| PICO button, held | recentres the view |
| Capture button (right) | takes a screenshot, as on PICO OS |

The controller's beam is a mouse in the dashboard and on the desktop; one controller is enough:

| Input | Beam |
| --- | --- |
| Trigger | left click |
| Joystick click | right click |
| Grip | middle click |
| A or X | home (no effect, as on the Steam Frame) |
| B or Y | back |
| Joystick | scroll |

In games the controllers are SteamVR's PICO 4 controllers: a game gets its own bindings for them, or those of the
Touch, Index or Vive controllers remapped.

Without a controller the headset itself controls, as on PICO OS (**headset control**): as soon as no controller is
connected, you point with your head (a dot shows where you point), **Volume Up** clicks and **Volume Down**
opens or closes the dashboard; the volume keys change the volume again once a controller connects. A short notice
in front of you says when a controller disconnects (with one paired), when the controllers are unpaired, and when a
controller's battery gets low (20 %).

### Pairing a controller

Controllers paired under PICO OS connect as they are. A new controller, one paired to another headset, or one you
unpaired with its own buttons (Home and Trigger for 4 seconds) needs pairing:

- **In the first-run setup**, its first step: the headset listens for the left controller, then the right, a minute
  each: hold the **Trigger** and the **PICO button** together for about 6 seconds, until it vibrates. With one
  connected you can go on with one; with both, the setup goes on by itself.
- **Later**, in **Overpressure Settings → Controllers**: each controller's state, and **Pair** for a hand without a
  paired controller, which listens for 3 minutes, as on PICO OS (a paired one that is off only says to press a
  button on it: pairing would make the headset forget it); with no controller, point at it with your head and press Volume Up. With
  no controller connected 20 seconds after the start or after the headset wakes up, the pairing comes up in front of you by itself and listens for
  one controller after the other; it goes once both are connected. A controller that was paired already is never
  listened for: put in a fresh battery or press a button and it comes back by itself. **Unpair** on a paired
  controller's row makes the headset forget it, after asking once; it connects again only through **Pair**.

After a short sleep of the headset the controllers reconnect by themselves; after hours asleep or off, press a
button on each. A controller lying still for about 3 minutes switches itself off to save its battery, as on PICO OS:
press its trigger to wake it.

## The lens distance

The lenses have no wheel: a motor moves them. **Overpressure Settings → Lens distance** moves them with the
thumbstick (left and right), a slider and ±0.5 mm buttons, from 58 to 72 mm, as on PICO OS; the picture follows.
Four presets keep your distances: press one to move to it, hold it for a second to store the current distance.
Closer than 62 mm goes only once you tick the box of the warning that the lenses can press on your nose; the PICO 4
is made for 62 to 72 mm. The first-run setup's second step works the same way, with a pattern that looks sharp at
the right distance ([how it works](../internals/xr/lenses.md)).

**Brightness.** SteamVR's Display Brightness slider (Quick Settings and VR Settings) sets the lenses' backlight, from 30
to 100 % ([how it works](../internals/xr/lenses.md#the-backlight)).

**Overpressure Settings → About** shows every version in one place: the system's release, overpressure, the recovery,
the packages, the kernel, SteamVR, Mesa and the headset's driver.

## The room, the play area and the room view

- **Tracking** is PICO OS's own head tracker: it needs light and a room with something to see.
- **Rooms.** The headset keeps each room it has seen, with your play area, on the headset itself. It recognises a
  known room about a second after it starts; a room it does not recognise within 10 seconds is a new room, until it
  recognises the saved one. Rooms stay through restarts and upgrades.
- **The play area.** When a game starts in a new room, SteamVR asks you to set up the play area, and finds the floor
  by itself; SteamVR's **Space Setup** does it at any time.
- **Recentring** (PICO button held) turns only the seated view; the play area stays.
- **The room view** shows the room in colour around you (the dashboard's camera button, or the system button pressed
  twice). It is SteamVR's own room view, fed from the headset's cameras ([how it works](../internals/xr/room-view.md)).

## Steam and games

- **The library and the store** are the Steam client's, as on the Steam Frame. Updates of the client come by
  themselves at every start.
- **Windows games** run through Proton and FEX. Heavy games are limited by the headset's GPU; SteamVR's reprojection
  keeps the picture at the display's rate when a game runs slower. Beat Saber is playable. For games where Valve
  recommends Proton Experimental, which crashes on this GPU, the headset picks Proton's stable version; your own
  choice of Proton for a game stays.
- **Android games** (games with an Android build, such as Cubism) start like any other game, through Valve's Lepton,
  as on the Steam Frame.
- **Refresh rate.** Apps start at 72 Hz, the Steam Frame's default; SteamVR's settings and a game can switch to
  90 Hz. A switch shows a short black fade.
- **Large games** use compressed memory when the headset's 8 GB run out. A game that needs more than the headset has
  runs slowly or is closed; PC games that large are better streamed from a PC.
- **Steam's performance overlay** shows over games in the lenses, not over Steam's own panel and not in screenshots.

## Steam Link

PC VR streams to the headset through Steam Link, from SteamVR's menu, as on the Steam Frame. The PC sees PICO 4
controllers. The picture comes about 12 seconds after the start; ending Steam Link returns to the headset's own
session. Tested over Wi-Fi from a PC with an NVIDIA graphics card: picture, sound, head tracking and controllers,
about 22 minutes at 90 frames per second in one run ([how it works](../internals/steam-link.md)).

## The desktop

Steam's **+ → Launch Program → Desktop** opens KDE Plasma in a window in VR, as on the Steam Frame; one controller is
the whole mouse. **Return to Gaming Mode** on the desktop closes it. Start it only once at a time: a second Desktop
while one runs leaves Plasma black. Apps from Flathub install through Discover and stay through upgrades
([how it works](../internals/desktop.md)).

## Wi-Fi, Bluetooth and the USB cable

- **Wi-Fi** is set up in the first-run setup, later in the Steam client's settings, which also have proxies and
  captive portals. A saved network reconnects by itself within a minute after a restart.
- **Bluetooth** devices pair in the Steam client's settings: a Steam Controller pairs there, and a Nintendo Switch
  Pro controller pairs; headphones are not tested yet.
- **Internet over the USB cable.** A computer can share its internet connection with the headset over the cable
  ([how](../internals/network.md#internet-over-usb)).
- **Docks.** A USB-C dock with a charger charges the headset; its USB devices and Ethernet work. A monitor on it is
  detected, but nothing shows on it yet.

## Sound

The speakers play as loud as on PICO OS, with the volume keys; as on PICO OS there is no volume cap. The microphone
records at PICO OS's level and is muted while the headset is off your head. Steam's own screen reader can be turned
on in its settings ([how it works](../internals/audio.md)).

## Sleep and battery

- **Sleep.** Steam puts the headset to sleep; the power key wakes it, and the session goes on where it was. The fan
  stops while the headset sleeps and runs again as soon as it wakes, as on PICO OS.
- **Battery.** SteamVR shows the headset's battery level and whether it charges.
- **Charging.** USB-C PD chargers charge at up to 9 V. A computer's standard USB port gives too little: the battery
  drains during a session even with the cable in.
- **Low battery.** The headset switches itself off below 1 %, also while it charges, and at 4 % or less when it is
  not charging and the lenses have been dark for a minute, as PICO OS does. Plugged in while off, it starts in
  charger mode and charges.
- **How long a charge lasts** is not measured yet.

## The fan and heat

The fan runs as on PICO OS: at 30 % up to 70 °C, then at 45, 60 and 75 % from 70, 85 and 90 °C, and at full speed
when any sensor reaches 95 °C. About 10 minutes of a demanding game stay below 80 °C; much longer sessions are not measured
yet. The headset switches itself off when the fan has stopped or does not answer and it stays very hot, and when the
battery is above 59 °C, as PICO OS does ([the limits](../internals/cooling.md#hardware-limits)).

## Passwords and your data

- **No password** is set at the start. Steam's **Developer → Set user password**, or a terminal on the desktop, sets
  one for the `steamos` user; administrator tasks then ask for it. The system itself stays read-only, as on SteamOS
  ([security](../internals/security.md)).
- **Your data** (the Steam login, games, Wi-Fi passwords) is on the headset unencrypted. Before you sell or return
  it, go back to PICO OS ([installing](install.md#back-to-pico-os)).

## Updates

The headset updates its system itself, over Wi-Fi or the USB cable's shared internet, without a computer. It looks
for a newer release once a day; **Overpressure Settings → Updates** shows what it found:

1. **Check for updates** looks now. A newer release on your system's channel shows with what's new and its size; a
   beta system gets betas, a stable one only stable releases.
2. **Download** fetches it. The download goes on with the dashboard closed, and goes on where it stopped after a
   lost connection.
3. **Restart and install** restarts the headset into overpressure's recovery, which installs the update in up to 10
   minutes and starts the new system. Keep the headset switched on meanwhile. It needs 40 % battery, or the cable.
   Your data, Wi-Fi, rooms, games and Steam sign-in stay.

If an install fails, the recovery shows the reason and **Try again**. Until the new system is written, the old one
still starts; after that, **Try again** or an **Upgrade** from the app installs it. A downloaded update also shows as
**Apply update** in the recovery's menu.

The overpressure app on a computer can still update the headset (**Upgrade**). Steam's own system update says the
system is up to date. The Steam client, its games, Proton and the Android runtime update through Steam; SteamVR
updates only with a new system.

## The recovery menu

overpressure's recovery has a small menu of its own, for when the system doesn't start or you want to start over.
Switch the headset off, then hold **volume up** while you switch it on, until *overpressure recovery* shows. The
volume keys move, a short press of the power button selects:

| Item | What it does |
| --- | --- |
| **Reboot system** | starts the system |
| **Reboot to bootloader** | the bootloader, for a computer's commands |
| **Apply update** | installs an update the headset has downloaded; dim when there is none |
| **Factory reset** | asks *Erase your data?* first, on *Cancel*. **Erase data** erases your games, accounts and Wi-Fi; the system and PICO OS's files stay, and the system starts as after a fresh install, without a computer |
| **Power off** | switches the headset off |

When the app works on the headset, the menu says *Connected to a computer*. Left alone on battery, the headset
switches itself off after 10 minutes; on the cable it waits.
