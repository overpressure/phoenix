#!/usr/bin/env bash
# SPDX-License-Identifier: Unlicense
# The C tests of the PICO 4's own C sources (src/), with the host's compiler. The packages' tests (Monado's
# PICO 4 driver, its tools, the controller tracker) run in their builds in overpressure/packages.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$(dirname "$0")/../src"
strict=(-O1 -Wall -Wextra -Werror)

test_c() { # NAME FLAGS... : compile into the work folder and run
	local name=$1
	shift
	echo ">> $name"
	"${CC:-cc}" "${strict[@]}" -o "$work/$name" "$@"
	"$work/$name"
}

# The boot indication's picture (pico4-splash's drawing, without the display).
cd splash
test_c test_pico4_splash -std=gnu11 test_pico4_splash.c
# The recovery menu's screens (pico4-recovery-ui's layout, without the display).
cd ../recovery-ui
test_c test_pico4_recovery_ui -std=gnu11 test_pico4_recovery_ui.c

# The programs themselves (prebuilt/aarch64/), compiled from their sources with the flags their build uses
# (docs/internals/recovery.md), so a source that no longer builds fails here, not at the next rebuild. Their
# bytes aren't compared: they're built with gcc or clang, which differ.
cd ..
cross=${CROSS_CC:-aarch64-linux-gnu-gcc}
if command -v "$cross" >/dev/null; then
	base=(-Os -static -nostdlib -ffreestanding -fno-stack-protector -fno-asynchronous-unwind-tables -fno-builtin)
	base+=(-Wall -Wextra -Werror "-Wl,--build-id=none,-z,max-page-size=4096" -s)
	for program in reboot/pico4-reboot splash/pico4-splash recovery-ui/pico4-recovery-ui; do
		echo ">> ${program#*/}"
		"$cross" "${base[@]}" -o "$work/${program#*/}" "$program.c"
	done
else
	echo "no $cross: the aarch64 programs are not compiled"
fi
echo "c tests: passed"
