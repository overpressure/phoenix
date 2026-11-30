# SPDX-License-Identifier: Unlicense
# shellcheck shell=sh
# The PICO 4's part of overpressure's preflight (overpressure/preflight-device.sh, which sources it on the headset
# under PICO OS): the recovery root's own tools (tooling/stock/image.py's PACKAGES) and the Qualcomm facts its the recovery
# relies on. t, alp, LD, R and D are the preflight's.
# shellcheck disable=SC2154  # LD, R, D: the preflight's, which sources this

headset_checks() {
	t "mtools mformat" env MTOOLS_SKIP_CHECK=1 "$LD" --library-path "$R/lib:$R/usr/lib" "$R/usr/bin/mformat" -i "$D/disk.img" -v PREFLIGHT ::
	t "mtools mcopy" env MTOOLS_SKIP_CHECK=1 "$LD" --library-path "$R/lib:$R/usr/lib" "$R/usr/bin/mcopy" -i "$D/disk.img" "$R/etc/hostname" ::/test.txt
	t "mtools mdir" env MTOOLS_SKIP_CHECK=1 "$LD" --library-path "$R/lib:$R/usr/lib" "$R/usr/bin/mdir" -i "$D/disk.img" ::
	t "kmod" alp "$R/bin/kmod" --version
	t "lsblk" alp "$R/bin/lsblk" --version
	t "dtc" alp "$R/usr/bin/dtc" --version
	t "htop" alp "$R/usr/bin/htop" --version
	t "strace" alp "$R/usr/bin/strace" -V
}

headset_facts() {
	echo "lpm sleep_disabled: $(cat /sys/module/lpm_levels/parameters/sleep_disabled 2>&1)"
}
