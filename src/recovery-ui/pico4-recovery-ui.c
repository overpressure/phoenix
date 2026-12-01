// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-recovery-ui: the PICO 4's screen program for overpressure's recovery menu (OP_UI, docs/runtime.md's "The
 * recovery menu"). It draws the screen description DIR/screen in both eyes every time the menu replaces it, writes
 * the keys to the FIFO DIR/keys (volume up "up", volume down "down", a short press of power "select"; a long press
 * stays the PMIC's), and touches DIR/shown after its first frame. The menu decides; this program only draws and
 * listens. It keeps the display: nothing else draws in the recovery.
 *
 * With --held KEY it reports whether KEY (volume-up, volume-down, power) is held at that moment: exit status 0 held,
 * 1 not, 2 no key device. The installed system's early hook asks it at power-on, the way into the recovery.
 *
 * A freestanding aarch64 program without libc, like pico4-splash, with whose display code and text it draws:
 *
 *   aarch64-linux-gnu-gcc -Os -static -nostdlib -ffreestanding -fno-stack-protector \
 *       -fno-asynchronous-unwind-tables -fno-builtin -Wall -Wextra -Werror \
 *       -Wl,--build-id=none,-z,max-page-size=4096 -s \
 *       -o prebuilt/aarch64/pico4-recovery-ui src/recovery-ui/pico4-recovery-ui.c
 *
 * usage: pico4-recovery-ui DIR
 *        pico4-recovery-ui --held volume-up|volume-down|power
 */
#define PROGRAM "pico4-recovery-ui"
#include "../splash/pico4-display.h"
#include "pico4-recovery-ui-draw.h"

#define NR_close 57
#define NR_read 63
#define NR_ppoll 73
#define NR_newfstatat 79

#define O_RDONLY 00
#define O_WRONLY 01
#define O_CREAT 0100
#define O_NONBLOCK 04000

#define EV_KEY 1
#define KEY_VOLUMEDOWN 114
#define KEY_VOLUMEUP 115
#define KEY_POWER 116
#define KEY_BYTES 96 /* KEY_MAX 0x2ff, in bits */
#define IOC_READ 2u
#define EVIOC(nr, size) ((IOC_READ << 30) | ((unsigned)(size) << 16) | ('E' << 8) | (nr))
#define EVIOCGKEY(size) EVIOC(0x18, size)
#define EVIOCGBIT(ev, size) EVIOC(0x20 + (ev), size)
#define POLLIN 1

#define MAX_INPUTS 8
#define SELECT_MS 1000 /* a press of power released sooner selects */
#define LOOK_MS 200    /* how often the screen file is looked at */
#define FRAME_MS_UI 33 /* the spinner moves about 30 times a second */

struct input_event_k {
	long sec, usec;
	unsigned short type, code;
	int value;
};

struct pollfd_k {
	int fd;
	short events, revents;
};

/* struct stat on aarch64 (asm-generic): what tells a replaced file from the last one. */
struct stat_k {
	unsigned long dev, ino;
	unsigned int mode, nlink, uid, gid;
	unsigned long rdev, pad1;
	long size;
	int blksize, pad2;
	long blocks, atime, atime_ns, mtime, mtime_ns, ctime, ctime_ns;
	unsigned int unused[2];
};

static int open_at(const char *path, long flags)
{
	return (int)sys6(NR_openat, AT_FDCWD, (long)path, flags | O_CLOEXEC, 0644, 0, 0);
}

static int ioctl_on(int f, unsigned long request, void *arg)
{
	return (int)sys(NR_ioctl, f, request, arg);
}

static int has_key(const unsigned char *bits, int code)
{
	return bits[code / 8] >> (code % 8) & 1;
}

/* -- keys ---------------------------------------------------------------------------------- */

static int inputs[MAX_INPUTS], ninputs;

/* The event devices that carry volume up, volume down or power (in the recovery: pwrkey, resin, gpio-keys). */
static void open_inputs(void)
{
	char path[24] = "/dev/input/event0";
	for (int n = 0; n < 16 && ninputs < MAX_INPUTS; n++) {
		if (n < 10)
			path[16] = (char)('0' + n), path[17] = 0;
		else
			path[16] = '1', path[17] = (char)('0' + n - 10), path[18] = 0;
		int f = open_at(path, O_RDONLY | O_NONBLOCK);
		if (f < 0)
			continue;
		unsigned char bits[KEY_BYTES] = {0};
		if (ioctl_on(f, EVIOCGBIT(EV_KEY, sizeof(bits)), bits) >= 0 &&
		    (has_key(bits, KEY_VOLUMEUP) || has_key(bits, KEY_VOLUMEDOWN) || has_key(bits, KEY_POWER)))
			inputs[ninputs++] = f;
		else
			sys(NR_close, f, 0, 0);
	}
}

/* Whether CODE is held now on any key device: 0 held, 1 not, 2 no device. */
static int held(int code)
{
	open_inputs();
	if (!ninputs)
		return 2;
	for (int i = 0; i < ninputs; i++) {
		unsigned char state[KEY_BYTES] = {0};
		if (ioctl_on(inputs[i], EVIOCGKEY(sizeof(state)), state) >= 0 && has_key(state, code))
			return 0;
	}
	return 1;
}

static const char *dir;

/* DIR/NAME into OUT (128 bytes). */
static void in_dir(const char *name, char *out)
{
	int n = 0;
	for (const char *s = dir; *s && n < 100; s++)
		out[n++] = *s;
	out[n++] = '/';
	for (const char *s = name; *s && n < 127; s++)
		out[n++] = *s;
	out[n] = 0;
}

/* WORD and a line's end to the menu's FIFO; dropped when the menu is not there. */
static void report(const char *key)
{
	char path[128], line[16];
	in_dir("keys", path);
	int n = 0;
	while (key[n] && n < 14)
		line[n] = key[n], n++;
	line[n++] = '\n';
	int f = open_at(path, O_WRONLY | O_NONBLOCK);
	if (f < 0)
		return;
	sys(NR_write, f, line, n);
	sys(NR_close, f, 0, 0);
}

static long power_down = -1; /* when power went down, -1 while it is up */

static void key_event(const struct input_event_k *e)
{
	if (e->type != EV_KEY)
		return;
	if (e->code == KEY_VOLUMEUP && e->value == 1)
		report("up");
	else if (e->code == KEY_VOLUMEDOWN && e->value == 1)
		report("down");
	else if (e->code == KEY_POWER && e->value == 1)
		power_down = now_ms();
	else if (e->code == KEY_POWER && e->value == 0) {
		if (power_down >= 0 && now_ms() - power_down < SELECT_MS)
			report("select");
		power_down = -1;
	}
}

/* -- the screen ------------------------------------------------------------------------------ */

static char description[4096];
static struct screen screen;
static struct stat_k last;

/* Whether the screen file was replaced since it was last read; then its text is read again. */
static int screen_changed(void)
{
	char path[128];
	struct stat_k now = {0};
	in_dir("screen", path);
	if (sys6(NR_newfstatat, AT_FDCWD, (long)path, (long)&now, 0, 0, 0))
		return 0;
	if (now.ino == last.ino && now.mtime == last.mtime && now.mtime_ns == last.mtime_ns && now.size == last.size)
		return 0;
	int f = open_at(path, O_RDONLY);
	if (f < 0)
		return 0;
	long n = sys(NR_read, f, description, sizeof(description) - 1);
	sys(NR_close, f, 0, 0);
	if (n < 0)
		return 0;
	description[n] = 0;
	last = now;
	return 1;
}

static unsigned *pixel(struct buffer *b, int x, int y)
{
	return (unsigned *)(b->map + (unsigned long)y * b->pitch) + x;
}

#define LEFT (EYE / 2 - CANVAS_W / 2)
#define TOP (EYE / 2 - CANVAS_H / 2)

/* The whole of both eyes white, once: the canvas covers their middle. */
static void blank(struct buffer *b)
{
	for (int y = 0; y < EYE; y++)
		for (int x = 0; x < 2 * EYE; x++)
			*pixel(b, x, y) = C_PAPER;
}

static void blit(struct buffer *b)
{
	for (int eye = 0; eye < 2; eye++)
		for (int y = 0; y < CANVAS_H; y++)
			memcpy(pixel(b, eye * EYE + LEFT, TOP + y), canvas[y], sizeof(canvas[y]));
}

static void spin(struct buffer *b, long ms)
{
	for (int eye = 0; eye < 2; eye++)
		for (int y = 0; y < UI_BAR_H; y++)
			spinner_row(pixel(b, eye * EYE + EYE / 2 - UI_BAR_W / 2, TOP + bar_top + y), y, ms);
}

static void touch(const char *name)
{
	char path[128];
	in_dir(name, path);
	int f = open_at(path, O_WRONLY | O_CREAT);
	if (f >= 0)
		sys(NR_close, f, 0, 0);
}

static int ui(void)
{
	open_inputs();
	if (!ninputs)
		say("no key device: the screen shows, the keys do nothing");
	open_display(60000);
	struct drm_set_client_cap universal = {DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1};
	struct drm_set_client_cap atomic = {DRM_CLIENT_CAP_ATOMIC, 1};
	if (ioc(DRM_IOCTL_SET_CLIENT_CAP, &universal) || ioc(DRM_IOCTL_SET_CLIENT_CAP, &atomic))
		quit("no atomic modesetting", 1);
	if (ioc(DRM_IOCTL_SET_MASTER, 0))
		quit("another program drives the display", 1);
	find_output();
	find_primary();
	allocate(&buffer);
	blank(&buffer);
	if (screen_changed())
		parse(description, &screen);
	layout(&screen);
	blit(&buffer);
	if (show())
		quit("the panels refused the mode", 1);
	touch("shown");
	say("showing the recovery menu");

	long next_look = 0;
	for (;;) {
		struct pollfd_k fds[MAX_INPUTS];
		for (int i = 0; i < ninputs; i++)
			fds[i].fd = inputs[i], fds[i].events = POLLIN, fds[i].revents = 0;
		struct timespec_k wait = {0, (screen.spinner ? FRAME_MS_UI : LOOK_MS) * 1000000L};
		sys6(NR_ppoll, (long)fds, ninputs, (long)&wait, 0, 0, 0);
		for (int i = 0; i < ninputs; i++) {
			if (!(fds[i].revents & POLLIN))
				continue;
			struct input_event_k events[16];
			long n = sys(NR_read, inputs[i], events, sizeof(events));
			for (long k = 0; n > 0 && k < n / (long)sizeof(events[0]); k++)
				key_event(&events[k]);
		}
		long now = now_ms();
		if (now >= next_look) {
			next_look = now + LOOK_MS;
			if (screen_changed()) {
				parse(description, &screen);
				layout(&screen);
				blit(&buffer);
			}
		}
		if (screen.spinner && screen.progress < 0 && bar_top >= 0)
			spin(&buffer, now);
	}
}

long pico4_main(long argc, char **argv)
{
	if (argc == 3 && eq(argv[1], "--held")) {
		int code = eq(argv[2], "volume-up") ? KEY_VOLUMEUP
			   : eq(argv[2], "volume-down") ? KEY_VOLUMEDOWN
			   : eq(argv[2], "power") ? KEY_POWER : 0;
		if (code)
			return held(code);
	}
	if (argc == 2 && argv[1][0] && argv[1][0] != '-') {
		dir = argv[1];
		return ui();
	}
	say("usage: pico4-recovery-ui DIR | pico4-recovery-ui --held volume-up|volume-down|power");
	return 2;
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
