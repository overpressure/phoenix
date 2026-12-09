# Onboarding and Overpressure Settings

**TL;DR.** From an empty data partition, a first-run setup panel replaces the Steam client's own setup, once,
before the first sign-in, in the order it can be done: the controllers, hands-free; the lens distance, by the
thumbstick; then language, time zone and Wi-Fi. Afterwards Overpressure Settings, a tab in SteamVR's dashboard, sets
the lens distance, pairs controllers, updates the system and shows every part's version. Both are part of Valve's VR
session ([session.md](session.md)) and look like the overpressure client
([the panels' look](#the-panels-look)).

## What a new owner meets

What a new owner meets, from an empty data partition:

| Part | Covers | Here |
| --- | --- | --- |
| Steam's OOBE ([the client](session.md#the-steam-client)) | welcome, language, time zone, network, update, sign-in; stage 2: Steam Controller, underscan, audio | does not run: only on Valve's factory image |
| [First-run setup](#first-run-setup) | controllers, lens distance, language, time zone, Wi-Fi | before the first sign-in, once |
| The Frame's guided tour | pairing, health, playspace, laser mouse, system button, PC pairing | does not run (device type 541) |
| SteamVR | playspace setup for a new room ([head-tracking.md](xr/head-tracking.md#room-setup)) | when a game starts in a new room, or from Space Setup |
| [Overpressure Settings](#overpressure-settings) | the lens distance, the controllers' pairing, the system's updates, the versions | SteamVR's dashboard; the pairing in front when no controller is connected |

The setup is [`pico4-onboarding`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-onboarding.cpp)
([`pico4-onboarding.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/pico4-onboarding.service), part of
`steamvr.service`), SteamVR's scene application: a panel 1.3 m in front of the wearer, level, over other
overlays. It comes back in front when the headset is put on and a second after it left the view (more
than 30 degrees aside, or 0.3 m above or below the eyes); while looked at it stays. Once the setup is
done, or someone signed in (`CompletedOOBE` in `~/.steam/registry.vdf`), it exits at once.

- **Controllers.** The setup opens on them: no laser can point before one is paired. The station listens as
  soon as the panel shows, for one controller after the other, 60 s each, through the driver's pairing socket
  ([controllers.md](xr/controllers.md#pairing)), never for a hand whose paired controller is away (battery out,
  asleep): a listening would make the station forget it, so it is waited for, as on PICO OS. While it listens, the
  panel shows which two buttons to hold (trigger and PICO button together for about 6 s, PICO OS's instruction)
  and how long it keeps listening. With one there, its laser
  may go on with one; with both, the lens distance follows by itself. A controller that reconnects by itself while
  the other hand is listened for shows at once: the driver tells the waiting pairing (`connected HAND`), and the
  next listening waits for a fresh status. With both paired already, the setup opens on
  the lens distance; with none left later in the setup, it returns to them. After the setup,
  [Overpressure Settings](#overpressure-settings) pairs hands-free in front of the wearer the same way.
- **Not covered:** the Frame tour's PC pairing; Steam Link is in the menu ([Steam Link](steam-link.md)).

## First-run setup

Before the first sign-in the panel replaces the client's own setup. The client unpacks itself first (the
panel shows its texts and fonts), then waits in
[`wait-first-run`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/wait-first-run) (`ExecStartPre` of
`steam.service`) until the setup is finished or skipped, someone signed in before, or the panel's service
failed for good. Until then `gamescope-session.target` stays in its start job, and the checks
(`pico4-userspace-check`, `pico4-valve-session-check`) take SteamVR, gamescope and the setup's panel for
the session (`wait-first-run --pending`). During the setup:

- **Scene application.** It submits a frame to both eyes at every SteamVR frame, an even dark room, which
  the room view covers.
- **No wait for Steam.** `/settings/dashboard/expectSteam` is off; with it on, the system UI shows a
  spinner until Steam's UI is up and after 120 s the error whose only button restarts the headset.
- **No Steam API.** Without the client, `vrserver` tries Steam's API every half second. Each try loads
  the client's `steamclient.so`, which takes a thread key and never gives it back; after about nine
  minutes all 1024 are gone, and the next program that connects to `vrserver` crashes it (at the setup's
  end SteamVR restarts). The API finds the library only through `~/.steam/sdkarm64`, which the client's
  `RUNSTEAM.sh` makes at each start, so on a new installation the tries fail before loading anything.
  When the setup runs again after the client has started once, `wait-first-run --before-steamvr`
  (`ExecStartPre` of `steamvr.service`) removes that link, unless the client runs already.
- **Dashboard closed.** The system UI opens its dashboard at start, over the panel; the setup closes it
  as the system button does (`hide_dashboard_requested` to the mailbox `vrwebui_dashboard`). The system
  button still opens it.
- **Keyboard started.** SteamVR's keyboard starts on the first message to the mailbox
  `keyboard_vrwebui/main`, which the system UI sends only while its dashboard is fully visible; without it
  "Rejecting ShowKeyboard call because no keyboard implementation exists". The setup sends that message
  itself. At its first showing the keyboard loads its layout and passes no key ("render layout==null"),
  so the setup shows it once, 2 s after starting it, for 2 s. SteamVR's English layout
  (`layout_english_overlay.json`) has no underscore on any of its three planes: its shift plane repeats
  the number row and its symbols plane has two tildes, so an underscore can be typed nowhere the keyboard
  is shown. The image build puts the underscore in the second tilde's place
  ([build-userspace.sh](https://github.com/overpressure/overpressure/blob/main/overpressure/build/build-userspace.sh)); a layout of Valve's that has an underscore
  stays as it is.
- **Room view on** (the compositor's `set_camera_roomview_enabled`, [room-view.md](xr/room-view.md)); the dark
  room shows only while the cameras have no image. The system UI sets the room view as it starts, so the
  setup waits for its overlay (`system.systemui`) and 5 s more for its mailboxes.

SteamVR refuses most settings and messages from a scene application, so a short background application,
[`pico4-steamvr-switch`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-steamvr-switch.cpp), throws these switches. Messages go through
vrclient's `IVRMailbox_002`: its `open` takes a third string after the name and the handle, which must be
`nullptr`; any other value crashes the caller. A settings file written before SteamVR starts does not
work: on a first start SteamVR writes its own copy back. Steam's own path property `/steam/oobe` is not
used: without the client the dashboard's contents it pins are SteamVR's own bar. When the setup ends the
room view goes off, `expectSteam` on, the setup leaves its mark and exits, and the client starts.

The client's own words come from its files at runtime (localization files and language-screen module in
`~/.local/share/Steam/steamui`): its welcome, language and zone names, the network page's texts and the
buttons. The panel's other texts are [pico4-onboarding.strings](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4-onboarding.strings), in
all 31 of the client's languages; English is the reference, the others are machine-assisted translations
awaiting a native speaker's review. Pango lays them out in the image's Noto fonts, which cover the scripts
of all 31 languages: Chinese, Japanese and Korean through `noto-fonts-cjk`. overpressure-base's fontconfig rules
give each language its own face, as PICO OS does: the SC, TC, JP or KR face for the text's language, Naskh
for Arabic, and the SC face and Naskh for CJK and Arabic text in another language's page.

| Step | Here |
| --- | --- |
| 1 Controllers | as above: hands-free, the two buttons as pictures, a countdown; no words to read before a language is chosen beyond a title and one line |
| 2 Lens distance | 58 to 72 mm in 0.5 mm steps through `pico4-lens`: the thumbstick (left and right) moves the lenses without aiming, the laser on large −/+ buttons and a slider; a black-and-white star that is sharp at the right distance, the distance in large type; closer than 62 mm once the warning's box is ticked, as on PICO OS ([lenses.md](xr/lenses.md)) |
| 3 Language | the client's 31 languages by their own names; a choice sets the client's language in `registry.vdf` ([`steam-language`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/steam-language); a running client restarts, as its own setting does) and the panel's |
| 4 Time zone | the client's 62 zones with its names and cities, set through `steamos-set-timezone` |
| 5 Wi-Fi | networks (`nmcli`), strongest first; Wi-Fi turned on if off. A password page as in the client's settings: a field, a show switch, and SteamVR's keyboard in minimal mode, which sends each key to the panel and keeps no text. The password goes to `nmcli --ask` on its input only. A hidden network's name comes first on the same kind of page. The attempt shows a spinner, then a tick, or a cross with the reason and the password page again; a refused password's profile is deleted. Proxy and captive portals are in the client's settings |
| 6 Ready | Done starts the client |

The lists scroll with the thumbstick (up and down), with a track at their edge. What the client's own setup has and
this one does not: an update page (the system updates from Overpressure Settings; the client updates itself at
every start), a screen reader on the panel (the client's own is Orca, as on the Frame, through `steamos-manager`
and speech-dispatcher with espeak-ng), the Steam Controller's pairing (no Valve radio; Bluetooth in the client's
settings), underscan (no television) and audio (the headset's speakers; others in the client's settings).

Done on the last page writes `~/.local/share/pico4/setup-done` and the client starts.

The pages' logic, zones, languages and the readers of the client's files and nmcli's output are in
[pico4_setup.h](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_setup.h), [pico4_onboarding.h](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_onboarding.h) and
[pico4_pairing.h](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_pairing.h), tested on the host; the pairing page, which
Overpressure Settings shows too, in [pico4_pair_ui.hpp](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_pair_ui.hpp).
`pico4-onboarding --render DIR [LANGUAGE]` draws every page as PNG without SteamVR.

| Check | Result |
| --- | --- |
| Worn, after an install with both controllers off | the panel listened for the left controller hands-free; the right one connected when switched on and its laser paired the left |
| Worn, on an installed system: room view, keyboard, Wi-Fi | the room view shows behind the panel; the password field opens the keyboard; after a refused password the retry joins |
| The setup's pages worn, from an empty data partition | open |
| Worn: the new order and look, the thumbstick's scrolling and lens control | the pages in order; the thumbstick moves the lenses and scrolls the lists; with both controllers connected the setup goes on to the lenses by itself |
| Worn: SteamVR after more than nine minutes in the setup, after the client had started before | `vrserver` loaded no client library in 12 minutes and took a new client; the setup's end kept the session |

## Overpressure Settings

Overpressure Settings ([`overpressure-settings`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/overpressure-settings.cpp),
[`overpressure-settings.service`](https://github.com/overpressure/packages/blob/main/phoenix/pico4-session/overpressure-settings.service), part of `steamvr.service`) is
a tab in SteamVR's dashboard for what the PICO 4 cannot do the Frame's way, in the client's language with the
texts of pico4-onboarding.strings. It opens on its home, as the overpressure client's headset page: the headset's
picture, its system and release and the lens distance, an update button while a newer release waits, a tile for
each page and the controllers' state. Each page has its way back in the top bar.

| Page | Why | What |
| --- | --- | --- |
| Lens distance | the lenses have no wheel, and SteamVR shows the IPD but has no control that sets it | a slider, ±0.5 mm buttons, the thumbstick (left and right) and four presets for people taking turns (a press moves to one, holding one stores the distance), 58 to 72 mm; closer than 62 mm after PICO OS's warning ([lenses.md](xr/lenses.md)) |
| Controllers | SteamVR cannot pair the PICO 4's controllers | each one's state, and Pair for a missing one through the driver's pairing socket ([controllers.md](xr/controllers.md#pairing)) |
| Updates | the system's updates come from overpressure's updater, not Valve's | the installed release; Check for updates; a newer release on its channel with its notes and Download; the download's bar (it goes on with the dashboard closed); Restart and install, which the recovery installs in up to 10 minutes, the data kept; a failure's reason with Try again ([overpressure's updates.md](https://github.com/overpressure/overpressure/blob/main/docs/internals/updates.md#the-updater)) |
| About | every version in one place | the system's release and commit, overpressure, the recovery that built the system, the packages release, the kernel (its tag and Linux's release), SteamVR, Mesa and the headset's driver: from the release record, the image's version file, the recovery's record, `uname` and pacman's database; the list scrolls with the thumbstick |

With no controller connected 20 s after the start or a wake (the controllers reconnect by themselves
meanwhile, and a listening would turn one away), and the first-run setup over (it pairs itself), the
setup's pairing page comes up 1.3 m in front of the wearer, and the station listens hands-free for one
controller after the other, 60 s each, for the hands without a paired controller; a paired controller that is
away is waited for, never listened for ([controllers.md](xr/controllers.md#pairing)), so with both paired and
away nothing comes up. SteamVR's dashboard (Steam's home) would hide the panel, and nothing
can point at it then: it is closed as the setup closes it (`pico4-steamvr-switch dashboard off`). With one connected, its laser closes the panel; with both connected
the panel goes after 3 s. The Updates page reads
`overpressure-update status` every second while it shows, and its button starts the updater's next step
(`overpressure-update@STEP.service`, which overpressure-base lets the session start). The layout and decisions
are in [pico4_settings.h](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_settings.h), tested on the host;
`overpressure-settings --render DIR [LANGUAGE]` draws the pages as PNG without SteamVR.

## The panels' look

Both panels follow the overpressure client
([pico4_ui.hpp](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_ui.hpp)): its dark colour tokens, its top bar
with the way back and the page's place, one column of grouped cards with uppercase labels, rows that name a thing
with its control on the right, tiles with an icon, pills for states, the headset's picture
(`/usr/share/pico4/headset.svg`, the client's art, drawn by librsvg), and the font Adwaita Sans (Inter's GNOME
fork, as the client's Inter). Its sizes are the client's, about 1.85 times, for a panel at arm's length; the
panels are a quarter larger than that needs (the setup 1250 by 750 px over 1.5 m, the Settings tab 1375 by 775 px
over 2.75 m), room for longer languages, with round corners (clear outside them). The line
icons are drawn for overpressure on a 24 px grid. Every control registers its box as it is drawn
([pico4_ui_hits.h](https://github.com/overpressure/packages/blob/main/phoenix/pico4-monado/pico4_ui_hits.h)), so the laser's hover, a blue ring,
and its press find exactly what is on the panel. SteamVR's smooth scroll events (the thumbstick over a panel,
through the project's controller bindings; gamescope's windows take the same) scroll lists and move the lenses,
1.0 a step; the discrete ones never reached the panels.

In Arabic, the client's one right-to-left language, each page is drawn mirrored and the laser's x is mirrored to
match, so the pages lay out once: rows, the top bar's way back, tick boxes, sliders, buttons and lists read from
the right. Texts, the headset's picture and the icons that show a thing keep their orientation; only the arrows
that point a way turn. Every line starts on the right, each paragraph in its own direction; a network's name and
password read left to right as typed, and the thumbstick moves the lens slider's knob the way it is pushed. Both
panels' `--render` fails when two texts of a page overlap; the package's build renders every page in all 31
languages with it.

| Check | Result |
| --- | --- |
| The pages rendered in English, German, Japanese and Arabic | as designed; GCC builds both panels without warnings |
| Every page rendered on the headset in all 31 languages with the client's fonts | no two texts overlap; Arabic mirrored; the other languages pixel for pixel as before |
| Worn: the panels in Arabic | open |
| Worn: the Updates page from a release feed | open |
| Worn: the dashboard's tabs | Overpressure Settings is the only one of the project's |
| Worn: lens distance | the slider and ±0.5 mm move the lenses; a held preset stores the distance, a pressed one moves to it |
| Worn: both controllers switched off, then on | the Controllers page came up in front within seconds; both reconnected and it went |
