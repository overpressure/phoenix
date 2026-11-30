# The PICO 4's targets of the root Makefile (make DEVICE=phoenix ...; it is the default).
# tooling/__init__.py's FIRMWARE (pinned by tests/stock/test_firmware.py).
FIRMWARE ?= 5.13.7-global-seko
BUILD_ROOT ?= /var/tmp/pico4-userspace-build
USERSPACE ?= out/userspace
USERSPACE_FLAGS ?=
PHOENIX := devices/phoenix

.PHONY: image userspace qemu-recovery

image: ## PICO 4: recovery boot image for FIRMWARE in out/
	$(PYTHON) -m overpressure --device phoenix build --firmware $(FIRMWARE)

userspace: ## PICO 4: the userspace build in the build container, its manifest in USERSPACE/ (USERSPACE_FLAGS+=--refresh for new packages)
	$(PYTHON) -m overpressure container run -- bash overpressure/build/build-userspace.sh $(PHOENIX) $(BUILD_ROOT) $(USERSPACE) $(USERSPACE_FLAGS)

qemu-recovery: ## PICO 4, optional: the recovery on the QEMU test kernel, about 3 min
	tests/qemu/run-selftest.sh out/pico4-recovery-$(FIRMWARE)-initramfs.cpio.gz

