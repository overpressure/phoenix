// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-recovery-ui's screens: the screen description overpressure's recovery menu writes (docs/runtime.md, "The
 * recovery menu") parsed, and laid out into a canvas, the same in both eyes. Dark, as the splash before it: the
 * logo's headset on top, the title, grey text, the items with line icons in a column, the selected one bright on a
 * faint panel, the key hint at the bottom; a screen without items centred, with a thin bar for a spinner or a
 * progress. The warning colour (the dial's) only where a screen warns.
 *
 * Freestanding like pico4-recovery-ui.c, which includes it (and so does its host test): the splash's filler, headset
 * and text (pico4-splash-draw.h) with a larger canvas and every printable ASCII character.
 */
#ifndef PICO4_RECOVERY_UI_DRAW_H
#define PICO4_RECOVERY_UI_DRAW_H

#define CANVAS_W 880
#define CANVAS_H 800
#define PICO4_FONT "../recovery-ui/pico4-recovery-ui-font.h"
/* The splash's name, bar and battery come along unused. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-variable"
#include "../splash/pico4-splash-draw.h"
#pragma GCC diagnostic pop

/* -- the screen description --------------------------------------------------------------- */

#define MAX_TEXT 6
#define MAX_ITEMS 8
#define FIELD 160 /* the longest title, line, id or label kept, with its end */

struct item {
	char id[FIELD], label[FIELD];
	int off; /* shown, not selectable */
};

struct screen {
	char title[FIELD], text[MAX_TEXT][FIELD], selected[FIELD], danger[FIELD], hint[FIELD];
	int ntext, nitems, spinner, progress, warning; /* progress: per cent, -1 none */
	struct item items[MAX_ITEMS];
};

static int starts(const char *s, const char *word)
{
	while (*word)
		if (*s++ != *word++)
			return 0;
	return 1;
}

static int same(const char *a, const char *b)
{
	while (*a && *a == *b)
		a++, b++;
	return *a == *b;
}

/* The field's value from S up to the line's end into OUT (FIELD bytes); a character the font lacks is '?'. */
static const char *take(const char *s, char *out)
{
	int n = 0;
	for (; *s && *s != '\n'; s++)
		if (n < FIELD - 1)
			out[n++] = *s >= 0x20 && *s < 0x7f ? *s : '?';
	out[n] = 0;
	return s;
}

/* The next word of S (up to a space or the line's end) into OUT (FIELD bytes); S after the space. */
static const char *word(const char *s, char *out)
{
	int n = 0;
	for (; *s && *s != ' ' && *s != '\n'; s++)
		if (n < FIELD - 1)
			out[n++] = *s;
	out[n] = 0;
	return *s == ' ' ? s + 1 : s;
}

/* Whether S starts with the field NAME alone on its line. */
static int alone(const char *s, const char *name)
{
	int n = 0;
	while (name[n])
		n++;
	return starts(s, name) && (s[n] == '\n' || !s[n]);
}

/* Parse the screen description TEXT (NUL-terminated) into SCREEN; unknown lines are skipped. */
static void parse(const char *text, struct screen *screen)
{
	memset(screen, 0, sizeof(*screen));
	screen->progress = -1;
	char scratch[FIELD];
	for (const char *s = text; *s;) {
		if (starts(s, "title "))
			s = take(s + 6, screen->title);
		else if (starts(s, "text ") && screen->ntext < MAX_TEXT)
			s = take(s + 5, screen->text[screen->ntext++]);
		else if ((starts(s, "item ") || starts(s, "off ")) && screen->nitems < MAX_ITEMS) {
			struct item *it = &screen->items[screen->nitems++];
			it->off = s[0] == 'o';
			s = take(word(s + (it->off ? 4 : 5), it->id), it->label);
		} else if (starts(s, "selected "))
			s = word(s + 9, screen->selected);
		else if (starts(s, "danger "))
			s = word(s + 7, screen->danger);
		else if (starts(s, "hint "))
			s = take(s + 5, screen->hint);
		else if (alone(s, "warning"))
			screen->warning = 1, s += 7;
		else if (alone(s, "spinner"))
			screen->spinner = 1, s += 7;
		else if (starts(s, "progress ")) {
			s = word(s + 9, scratch);
			int p = 0, any = 0;
			for (const char *d = scratch; *d >= '0' && *d <= '9'; d++)
				p = p * 10 + (*d - '0'), any = 1;
			screen->progress = any ? (p > 100 ? 100 : p) : -1;
		}
		while (*s && *s != '\n')
			s++;
		if (*s)
			s++;
	}
}

/* -- the layout, in canvas pixels -------------------------------------------------------- */

#define C_BACK 0x000000
#define C_BRIGHT 0xf2f3f5 /* the title, the selected item */
#define C_SOFT 0x7d8088   /* the text lines, the other items */
#define C_OFF 0x3a3c42    /* an item that cannot be selected */
#define C_PANEL 0x17181b  /* the selected item's panel */
#define C_HINT 0x55585f
#define C_TRACK_UI 0x1f1f1f
#define C_FILL C_SEGMENT /* the splash's bar */
#define C_WARN C_RED     /* the dial's */

#define COL_W 528 /* the column, centred: text wraps in it, the items fill it */
#define COL_X ((CANVAS_W - COL_W) / 2)
#define LOGO_W 132.0f /* the headset, half as high */
#define LOGO_TOP 72.0f
#define TITLE_SIZE 35.0f
#define TITLE_LINE 44.0f
#define TITLE_DROP 52.0f /* from the headset's foot to the title's baseline */
#define TEXT_SIZE 23.0f
#define TEXT_LINE 31.0f
#define TEXT_DROP 41.0f /* from the title's last baseline to the text's first */
#define LIST_GAP 46.0f  /* from the text's last baseline to the first item */
#define ITEM_SIZE 31.0f
#define ITEM_H 58
#define ITEM_GAP 5
#define ITEM_PAD 28   /* from the panel's edge to the icon */
#define ICON 31.0f    /* the icon's square */
#define ICON_GAP 19.0f
#define ITEM_R 11.0f
#define HINT_SIZE 21.0f
#define HINT_BASELINE 731.0f
#define GAP 24.0f /* a centred screen's gaps: headset, title, text */
#define UI_BAR_W 316
#define UI_BAR_H 6
#define UI_BAR_GAP 32.0f /* from the text's last baseline to the bar */

/* Where the last layout put the bar (its top in the canvas), -1 for none, and its colour: the program animates it. */
static int bar_top = -1;
static unsigned bar_rgb = C_FILL;

static void back(void)
{
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			canvas[y][x] = C_BACK;
}

/* LINE wrapped at spaces to the column at SIZE, each piece centred from BASELINE down, drawn when DRAW; returns the
 * next baseline. */
static float wrapped(const char *line, float baseline, float size, float step, unsigned rgb, int draw)
{
	char piece[FIELD];
	const char *s = line;
	while (*s) {
		int n = 0, cut = 0;
		/* As many words as fit; a word longer than the width is cut where it runs out. */
		for (int i = 0; s[i]; i++) {
			piece[i] = s[i];
			piece[i + 1] = 0;
			if (text_width(piece, size) > COL_W) {
				n = cut ? cut : (i ? i : 1);
				break;
			}
			if (s[i] == ' ')
				cut = i;
			n = i + 1;
		}
		piece[n] = 0;
		if (draw)
			text(piece, (CANVAS_W - text_width(piece, size)) / 2, baseline, size, rgb);
		baseline += step;
		s += n;
		while (*s == ' ')
			s++;
	}
	return baseline;
}

/* The logo's headset, LOGO_W wide, centred, its top at TOP. */
static void logo(float top)
{
	scale = LOGO_W / 416, ox = (CANVAS_W - LOGO_W) / 2 - 48 * scale, oy = top - 162 * scale;
	headset();
}

/* The bar at TOP: its track, and the fill to PROGRESS per cent (-1: none, the spinner moves over it). */
static void bar_at(int top, int progress)
{
	scale = 1, ox = 0, oy = 0;
	float x = (CANVAS_W - UI_BAR_W) / 2.0f;
	rounded(x, top, UI_BAR_W, UI_BAR_H, UI_BAR_H / 2.0f);
	solid(C_TRACK_UI);
	if (progress > 0) {
		float w = UI_BAR_W * progress / 100.0f;
		rounded(x, top, w < UI_BAR_H ? UI_BAR_H : w, UI_BAR_H, UI_BAR_H / 2.0f);
		solid(bar_rgb);
	}
}

/* -- the icons: lines 2 units wide in a square of 24, as icon fonts draw them ---------------- */

static float root(float v)
{
	if (v <= 0)
		return 0;
	float r = v > 1 ? v : 1;
	for (int i = 0; i < 24; i++)
		r = 0.5f * (r + v / r);
	return r;
}

/* A line from (X0, Y0) to (X1, Y1) with round ends, filled in RGB. */
static void stroke(float x0, float y0, float x1, float y1, unsigned rgb)
{
	const float h = 1;
	float dx = x1 - x0, dy = y1 - y0, len = root(dx * dx + dy * dy);
	if (len < 1e-3f)
		return;
	float ux = dx / len, uy = dy / len, nx = -uy * h, ny = ux * h;
	move(x0 + nx, y0 + ny);
	line(x1 + nx, y1 + ny);
	for (int t = 15; t <= 180; t += 15)
		line(x1 + nx * cosine(t) + ux * h * sine(t), y1 + ny * cosine(t) + uy * h * sine(t));
	line(x0 - nx, y0 - ny);
	for (int t = 15; t <= 180; t += 15)
		line(x0 - nx * cosine(t) - ux * h * sine(t), y0 - ny * cosine(t) - uy * h * sine(t));
	close_path();
	solid(rgb);
}

/* Lines through the N points XY (x, y pairs). */
static void polyline(const float *xy, int n, unsigned rgb)
{
	for (int i = 0; i + 1 < n; i++)
		stroke(xy[2 * i], xy[2 * i + 1], xy[2 * i + 2], xy[2 * i + 3], rgb);
}

/* The icon of the item ID, SIZE pixels square with its top left at (X, Y), in RGB over BACK. */
static void icon(const char *id, float x, float y, float size, unsigned rgb, unsigned under)
{
	scale = size / 24, ox = x, oy = y;
	if (same(id, "reboot") || same(id, "retry")) { /* two arcs round, each with its arrow */
		arc_stroke(12, 12, 8, 2, 202, 353);
		solid(rgb);
		arc_stroke(12, 12, 8, 2, 22, 173);
		solid(rgb);
		const float a[] = {4, 5, 4, 9, 8, 9}, b[] = {20, 19, 20, 15, 16, 15};
		polyline(a, 3, rgb);
		polyline(b, 3, rgb);
	} else if (same(id, "bootloader")) { /* a terminal: a frame, a prompt and a cursor */
		rounded(2, 3, 20, 18, 3);
		solid(rgb);
		rounded(4, 5, 16, 14, 1);
		solid(under);
		const float prompt[] = {8, 9, 11, 12, 8, 15};
		polyline(prompt, 3, rgb);
		stroke(13, 15, 16, 15, rgb);
	} else if (same(id, "apply")) { /* an arrow down into a tray */
		const float tray[] = {4, 17, 4, 20, 20, 20, 20, 17}, head[] = {7, 11, 12, 16, 17, 11};
		polyline(tray, 4, rgb);
		polyline(head, 3, rgb);
		stroke(12, 4, 12, 16, rgb);
	} else if (same(id, "wipe") || same(id, "yes")) { /* an eraser */
		const float body[] = {19, 20, 8.5f, 20, 4, 15.5f, 14.5f, 5, 20.5f, 11, 11.5f, 20};
		polyline(body, 6, rgb);
		stroke(18, 13.3f, 11.7f, 7, rgb);
	} else if (same(id, "poweroff")) { /* the power sign */
		arc_stroke(12, 12.5f, 7.75f, 2, 310, 590);
		solid(rgb);
		stroke(12, 4, 12, 12, rgb);
	} else if (same(id, "no")) { /* a cross */
		stroke(6, 6, 18, 18, rgb);
		stroke(18, 6, 6, 18, rgb);
	} else if (same(id, "menu")) { /* an arrow back */
		const float head[] = {11, 6, 5, 12, 11, 18};
		polyline(head, 3, rgb);
		stroke(5, 12, 19, 12, rgb);
	}
}

/* -- the screens -------------------------------------------------------------------------- */

/* The items from TOP down, as long as they end above the hint. */
static void items(const struct screen *screen, float top)
{
	for (int i = 0; i < screen->nitems && top + ITEM_H <= HINT_BASELINE - HINT_SIZE - 16; i++) {
		const struct item *it = &screen->items[i];
		int chosen = !it->off && same(it->id, screen->selected);
		unsigned rgb = it->off ? C_OFF : !chosen ? C_SOFT : same(it->id, screen->danger) ? C_WARN : C_BRIGHT;
		if (chosen) {
			scale = 1, ox = 0, oy = 0;
			rounded(COL_X, top, COL_W, ITEM_H, ITEM_R);
			solid(C_PANEL);
		}
		float x = COL_X + ITEM_PAD;
		icon(it->id, x, top + (ITEM_H - ICON) / 2, ICON, rgb, chosen ? C_PANEL : C_BACK);
		float base = top + ITEM_H / 2.0f + ITEM_SIZE * FONT_CAP_HEIGHT / FONT_UNITS / 2;
		text(it->label, x + ICON + ICON_GAP, base, ITEM_SIZE, rgb);
		top += ITEM_H + ITEM_GAP;
	}
}

/* The title and the text from BASELINE (the title's first), drawn when DRAW; returns the text's last baseline. */
static float words(const struct screen *screen, float baseline, int draw)
{
	unsigned title = screen->warning ? C_WARN : C_BRIGHT;
	float last = baseline - TITLE_LINE;
	if (screen->title[0])
		last = wrapped(screen->title, baseline, TITLE_SIZE, TITLE_LINE, title, draw) - TITLE_LINE;
	if (screen->ntext) {
		float next = last + TEXT_DROP;
		for (int i = 0; i < screen->ntext; i++)
			next = wrapped(screen->text[i], next, TEXT_SIZE, TEXT_LINE, C_SOFT, draw);
		last = next - TEXT_LINE;
	}
	return last;
}

/* SCREEN laid out into the canvas: with items, the headset and the words on top, the items under them and the hint
 * at the bottom; without, the headset, the words and the bar centred. */
static void layout(const struct screen *screen)
{
	back();
	bar_top = -1;
	bar_rgb = screen->warning ? C_WARN : C_FILL;
	int bar = screen->spinner || screen->progress >= 0;
	float top = LOGO_TOP;
	if (!screen->nitems) {
		/* The whole group's height, measured without drawing. */
		float h = LOGO_W / 2 + TITLE_DROP + words(screen, 0, 0) + (bar ? UI_BAR_GAP + UI_BAR_H : TEXT_SIZE * 0.3f);
		top = (CANVAS_H - h) / 2;
	}
	logo(top);
	float last = words(screen, top + LOGO_W / 2 + TITLE_DROP, 1);
	if (bar) {
		bar_top = (int)(last + UI_BAR_GAP);
		bar_at(bar_top, screen->progress);
		last = bar_top + UI_BAR_H;
	}
	if (screen->nitems)
		items(screen, last + LIST_GAP);
	if (screen->hint[0])
		text(screen->hint, (CANVAS_W - text_width(screen->hint, HINT_SIZE)) / 2, HINT_BASELINE, HINT_SIZE, C_HINT);
}

/* The spinner's row Y of the bar at time MS into ROW (UI_BAR_W pixels): a segment crossing the track, over the
 * track as the layout drew it, so that its round ends stay. */
static void spinner_row(unsigned *row, int y, long ms)
{
	float p = (float)(ms % BAR_CYCLE) / BAR_CYCLE, e = p * p * (3 - 2 * p);
	float seg = BAR_SEGMENT * UI_BAR_W, s0 = -seg + e * (UI_BAR_W + seg), s1 = s0 + seg;
	const unsigned *track = &canvas[bar_top + y][(CANVAS_W - UI_BAR_W) / 2];
	for (int x = 0; x < UI_BAR_W; x++) {
		float lo = x > s0 ? x : s0, hi = x + 1 < s1 ? x + 1 : s1;
		/* The segment's share of the pixel, as much as the track covers it. */
		float f = (hi > lo ? hi - lo : 0) * channel(track[x], 0) / channel(C_TRACK_UI, 0);
		f = f > 1 ? 1 : f;
		unsigned a = track[x], b = bar_rgb, out = 0;
		for (int shift = 0; shift <= 16; shift += 8) {
			float v = channel(a, shift) * (1 - f) + channel(b, shift) * f;
			out |= (unsigned)(v + 0.5f) << shift;
		}
		row[x] = out;
	}
}

#endif
