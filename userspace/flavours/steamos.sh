# shellcheck shell=bash
# SPDX-License-Identifier: Unlicense
# The PICO 4's part of overpressure's build/build-userspace.sh for SteamOS, sourced after userspace/build.sh: what
# SteamVR and Steam Link need of the PICO 4 (docs/internals/userspace.md#flavours).
# shellcheck disable=SC2154  # the hooks use build-userspace.sh's T

# headset_session: the controllers' remapping in SteamVR and Steam Link's compatibility layer for them.
headset_session() {
    # SteamVR reads its own remapping for pico_controller, whatever the profile names: the Frame
    # controller's layout (pico4-session's /usr/share/pico4/frame-controller-remapping.json) joins Valve's
    # layouts there.
    python3 - "$T/opt/steamvr/resources/input/default_pico_controller_remapping.json" \
        "$T/usr/share/pico4/frame-controller-remapping.json" <<'EOF'
import json, sys
path, ours = sys.argv[1], json.load(open(sys.argv[2]))
remapping = json.load(open(path))
remapping["layouts"] = [l for l in remapping["layouts"]
                        if l.get("from_controller_type") != ours["from_controller_type"]] + [ours]
with open(path, "w") as f:
    json.dump(remapping, f, indent=2)
EOF
    # Steam Link's client takes the PICO 4's controllers for the Frame's through pico4-vrlink's
    # compatibility layer (docs/internals/steam-link.md), preloaded by its launcher only.
    vrlink_run=$T/opt/steamvr/tools/vrlink/bin/linuxarm64/run_vrlink.sh
    grep -qx '\./vrlink "\$@" &' "$vrlink_run" ||
        { echo "$vrlink_run does not start vrlink as expected; check pico4-vrlink's preload" >&2; exit 1; }
    sed -i 's|^\./vrlink "\$@" &$|LD_PRELOAD=/usr/lib/libpico4-vrlink-compat.so${LD_PRELOAD:+:$LD_PRELOAD} ./vrlink "$@" \&|' "$vrlink_run"
}
