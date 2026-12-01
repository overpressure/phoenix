// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-recovery-ui's screens: the screen description overpressure's recovery menu writes (docs/runtime.md, "The
 * recovery menu") parsed, and laid out into a canvas, the same in both eyes. Black text on white in Inter, the
 * selected item inverted, a bar for a spinner or a progress under the text.
 *
 * Freestanding like pico4-recovery-ui.c, which includes it (and so does its host test): the splash's filler and
 * text (pico4-splash-draw.h) with a larger canvas and every printable ASCII character.
 */
#ifndef PICO4_RECOVERY_UI_DRAW_H
#define PICO4_RECOVERY_UI_DRAW_H

#define CANVAS_W 880
#define CANVAS_H 800
#define PICO4_FONT "../recovery-ui/pico4-recovery-ui-font.h"
/* The splash's logo, name, bar and battery come along unused. */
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
	char title[FIELD], text[MAX_TEXT][FIELD], selected[FIELD];
	int ntext, nitems, spinner, progress; /* progress: per cent, -1 none */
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
		else if (starts(s, "spinner") && (s[7] == '\n' || !s[7]))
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

#define C_PAPER 0xffffff
#define C_INK 0x000000
#define C_SOFT 0x404040    /* the text lines */
#define C_OFF 0xa8a8a8     /* an item that cannot be selected */
#define C_CHOSEN 0x101010  /* the selected item's box */
#define C_TRACK_LIGHT 0xdcdcdc
#define C_FILL 0x2a66ec

#define MARGIN 40
#define TITLE_SIZE 60.0f
#define TITLE_BASELINE 84.0f
#define TEXT_SIZE 38.0f
#define TEXT_LINE 54.0f
#define ITEM_SIZE 44.0f
#define ITEM_H 80
#define ITEM_GAP 8
#define LIST_GAP 44     /* between the text and the first item */
#define UI_BAR_W 440
#define UI_BAR_H 8
#define UI_BAR_GAP 48   /* between the text and the bar */
#define WRAP (CANVAS_W - 2 * MARGIN)

/* Where the last layout put the bar (its top in the canvas), -1 for none: the program animates it. */
static int bar_top = -1;

static void paper(void)
{
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			canvas[y][x] = C_PAPER;
}

static void centred(const char *s, float baseline, float size, unsigned rgb)
{
	text(s, (CANVAS_W - text_width(s, size)) / 2, baseline, size, rgb);
}

/* LINE wrapped at spaces to WRAP pixels at SIZE, each piece centred from BASELINE down; returns the next baseline. */
static float wrapped(const char *line, float baseline, float size, float step, unsigned rgb)
{
	char piece[FIELD];
	const char *s = line;
	while (*s) {
		int n = 0, cut = 0;
		/* As many words as fit; a word longer than the width is cut where it runs out. */
		for (int i = 0; s[i]; i++) {
			piece[i] = s[i];
			piece[i + 1] = 0;
			if (text_width(piece, size) > WRAP) {
				n = cut ? cut : (i ? i : 1);
				break;
			}
			if (s[i] == ' ')
				cut = i;
			n = i + 1;
		}
		piece[n] = 0;
		centred(piece, baseline, size, rgb);
		baseline += step;
		s += n;
		while (*s == ' ')
			s++;
	}
	return baseline;
}

/* The bar at TOP: its track, and the fill to PROGRESS per cent (-1: none, the spinner moves over it). */
static void bar_at(int top, int progress)
{
	scale = 1, ox = 0, oy = 0;
	float x = (CANVAS_W - UI_BAR_W) / 2.0f;
	rounded(x, top, UI_BAR_W, UI_BAR_H, UI_BAR_H / 2.0f);
	solid(C_TRACK_LIGHT);
	if (progress > 0) {
		float w = UI_BAR_W * progress / 100.0f;
		rounded(x, top, w < UI_BAR_H ? UI_BAR_H : w, UI_BAR_H, UI_BAR_H / 2.0f);
		solid(C_FILL);
	}
}

/* SCREEN laid out into the canvas: the title, the text, the bar, the items. */
static void layout(const struct screen *screen)
{
	paper();
	bar_top = -1;
	float baseline = TITLE_BASELINE;
	if (screen->title[0])
		baseline = wrapped(screen->title, baseline, TITLE_SIZE, TITLE_SIZE * 1.25f, C_INK);
	baseline += TEXT_LINE - TEXT_SIZE * 0.3f;
	for (int i = 0; i < screen->ntext; i++)
		baseline = wrapped(screen->text[i], baseline, TEXT_SIZE, TEXT_LINE, C_SOFT);
	float top = baseline - TEXT_LINE + TEXT_SIZE * 0.5f;
	if (screen->spinner || screen->progress >= 0) {
		bar_top = (int)(top + UI_BAR_GAP);
		bar_at(bar_top, screen->progress);
		top = bar_top + UI_BAR_H;
	}
	top += LIST_GAP;
	for (int i = 0; i < screen->nitems && top + ITEM_H <= CANVAS_H; i++) {
		const struct item *it = &screen->items[i];
		int chosen = !it->off && same(it->id, screen->selected);
		if (chosen) {
			scale = 1, ox = 0, oy = 0;
			rounded(MARGIN, top, CANVAS_W - 2 * MARGIN, ITEM_H, 14);
			solid(C_CHOSEN);
		}
		float base = top + ITEM_H / 2.0f + ITEM_SIZE * FONT_CAP_HEIGHT / FONT_UNITS / 2;
		centred(it->label, base, ITEM_SIZE, it->off ? C_OFF : chosen ? C_PAPER : C_INK);
		top += ITEM_H + ITEM_GAP;
	}
}

/* The spinner's row Y of the bar at time MS into ROW (UI_BAR_W pixels): a segment crossing the track. */
static void spinner_row(unsigned *row, int y, long ms)
{
	(void)y;
	float p = (float)(ms % BAR_CYCLE) / BAR_CYCLE, e = p * p * (3 - 2 * p);
	float seg = BAR_SEGMENT * UI_BAR_W, s0 = -seg + e * (UI_BAR_W + seg), s1 = s0 + seg;
	for (int x = 0; x < UI_BAR_W; x++) {
		float lo = x > s0 ? x : s0, hi = x + 1 < s1 ? x + 1 : s1;
		float f = hi > lo ? hi - lo : 0;
		unsigned a = C_TRACK_LIGHT, b = C_FILL, out = 0;
		for (int shift = 0; shift <= 16; shift += 8) {
			float v = channel(a, shift) * (1 - f) + channel(b, shift) * f;
			out |= (unsigned)(v + 0.5f) << shift;
		}
		row[x] = out;
	}
}

#endif
