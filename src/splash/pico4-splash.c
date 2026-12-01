// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-splash: a sign of life in the lenses while the headset starts (docs/internals/installed-system.md).
 *
 * Shows the logo's headset, the name and a moving bar in the middle of both eyes
 * (pico4-splash-draw.h) until a compositor takes the display. It sets the panels' native 90 Hz
 * mode on msm's primary plane over the whole mode, which the display controller splits between
 * the two links. As the first master it is also what makes the kernel probe the panels'
 * connector, so that a compositor that starts later finds their mode (mainline probes a connector
 * only for its master). Then it gives up DRM master at once: whoever starts next (Monado,
 * SteamVR's compositor) must become master, and the kernel has no way to take master from a
 * running program. Without master there are no more commits, so the bar moves by drawing into
 * the framebuffer the panels scan out; its place follows the monotonic clock, so it carries on
 * where it was when the next instance takes over. When a compositor's commit replaces that
 * framebuffer, pico4-splash exits.
 *
 * A freestanding aarch64 program without libc, like pico4-reboot, so that recovery runs it
 * without a C library and stage 2 runs the same file:
 *
 *   aarch64-linux-gnu-gcc -Os -static -nostdlib -ffreestanding -fno-stack-protector \
 *       -fno-asynchronous-unwind-tables -fno-builtin -Wall -Wextra -Werror \
 *       -Wl,--build-id=none,-z,max-page-size=4096 -s \
 *       -o prebuilt/aarch64/pico4-splash src/splash/pico4-splash.c
 *
 * usage: pico4-splash [SECONDS]   give up after SECONDS (default 300) even if nobody took over
 *        pico4-splash --battery PERCENT CHARGING SECONDS
 *                                 charger mode's picture: the battery at PERCENT, with a bolt while
 *                                 CHARGING (1), for SECONDS; then it switches the panels off
 *
 * SIGTERM ends it; the kernel then removes its framebuffer and the panels go dark, unless a
 * compositor already shows its own frames.
 */
#define PROGRAM "pico4-splash"
#include "pico4-display.h"

#include "pico4-splash-draw.h"

#define FRAME_MS 33                     /* the bar moves about 30 times a second */
#define GROUP_TOP (EYE / 2 - GROUP_H / 2) /* the picture's top, centred in each eye */

static unsigned *pixel(struct buffer *b, int x, int y)
{
	return (unsigned *)(b->map + (unsigned long)y * b->pitch) + x;
}

/* The bar in both eyes, as it stands at MS on the monotonic clock. */
static void draw_bar(struct buffer *b, long ms)
{
	for (int eye = 0; eye < 2; eye++)
		for (int y = 0; y < BAR_H; y++)
			bar_row(pixel(b, eye * EYE + EYE / 2 - BAR_W / 2, GROUP_TOP + CANVAS_H + BAR_GAP + y), y, ms);
}

/* The headset and the name (drawn once into the canvas), then the bar, in the middle of each eye. */
static void draw(struct buffer *b, long ms)
{
	for (int eye = 0; eye < 2; eye++)
		for (int y = 0; y < CANVAS_H; y++)
			memcpy(pixel(b, eye * EYE + EYE / 2 - CANVAS_W / 2, GROUP_TOP + y), canvas[y], sizeof(canvas[y]));
	draw_bar(b, ms);
}

/*
 * Charger mode's picture (charger in overpressure/packages' pico4-base): the battery at PERCENT,
 * with the bolt while CHARGING, for SECONDS, then the panels off. It keeps the display for that time:
 * nothing else draws in charger mode.
 */
static long battery(long percent, long charging, long seconds)
{
	open_display(60000);
	struct drm_set_client_cap universal = {DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1};
	struct drm_set_client_cap atomic = {DRM_CLIENT_CAP_ATOMIC, 1};
	if (ioc(DRM_IOCTL_SET_CLIENT_CAP, &universal) || ioc(DRM_IOCTL_SET_CLIENT_CAP, &atomic))
		quit("no atomic modesetting", 1);
	if (ioc(DRM_IOCTL_SET_MASTER, 0))
		quit("another program drives the display", 0);
	find_output();
	find_primary();
	allocate(&buffer);
	draw_battery((int)percent, (int)charging);
	for (int eye = 0; eye < 2; eye++)
		for (int y = 0; y < CANVAS_H; y++)
			memcpy(pixel(&buffer, eye * EYE + EYE / 2 - CANVAS_W / 2, EYE / 2 - CANVAS_H / 2 + y), canvas[y],
			       sizeof(canvas[y]));
	if (show())
		quit("the panels refused the mode", 1);
	say("showing the battery");
	sleep_ms(seconds * 1000);
	dark();
	quit(0, 0);
}

long pico4_main(long argc, char **argv)
{
	if (argc == 5 && eq(argv[1], "--battery")) {
		long percent = number(argv[2]), charging = number(argv[3]), seconds = number(argv[4]);
		if (percent >= 0 && percent <= 100 && (charging == 0 || charging == 1) && seconds > 0)
			return battery(percent, charging, seconds);
	}
	long seconds = argc == 2 ? number(argv[1]) : argc == 1 ? 300 : -1;
	if (seconds <= 0) {
		say("usage: pico4-splash [SECONDS] | pico4-splash --battery PERCENT CHARGING(0|1) SECONDS");
		return argc > 1 && (eq(argv[1], "-h") || eq(argv[1], "--help")) ? 0 : 2;
	}
	long end = now_ms() + seconds * 1000;

	open_display(60000);
	struct drm_set_client_cap universal = {DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1};
	struct drm_set_client_cap atomic = {DRM_CLIENT_CAP_ATOMIC, 1};
	if (ioc(DRM_IOCTL_SET_CLIENT_CAP, &universal) || ioc(DRM_IOCTL_SET_CLIENT_CAP, &atomic))
		quit("no atomic modesetting", 1);
	/* Opening the device made us master unless someone else already is: then they show
	 * something and the splash is not needed. */
	if (ioc(DRM_IOCTL_SET_MASTER, 0))
		quit("another program drives the display", 0);
	find_output();
	find_primary();
	allocate(&buffer);
	draw_canvas();
	draw_track();
	draw(&buffer, now_ms());

	if (show())
		quit("the panels refused the mode", 1);
	ioc(DRM_IOCTL_DROP_MASTER, 0);
	say("showing the boot indication");

	while (now_ms() < end) {
		sleep_ms(FRAME_MS);
		if (!still_ours())
			quit("a compositor took the display", 0);
		draw_bar(&buffer, now_ms());
	}
	quit("time is up", 0);
}

/* Entry point: argc at [sp], argv at sp+8. */
__asm__(".text\n"
	".global _start\n"
	"_start:\n"
	"	ldr x0, [sp]\n"
	"	add x1, sp, #8\n"
	"	bl pico4_main\n"
	"	mov x8, #94\n"
	"	svc #0\n");
