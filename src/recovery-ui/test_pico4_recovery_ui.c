// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-recovery-ui's screens on the host: the menu's screen descriptions parse, and lay out dark with the headset on
 * top, the selected item on its panel, an item that cannot be selected dim, the hint at the bottom clear of the
 * items, the warning colour only where a screen warns, a long failure wrapped inside the column, the bar where a
 * spinner or a progress asks for it, and an icon for every item the menu names. With a file name it also writes each
 * screen as a PPM picture, to look at (NAME-menu.ppm, ...).
 *
 *   cc -std=gnu11 -O1 -Wall -Wextra -Werror -o test_pico4_recovery_ui test_pico4_recovery_ui.c
 *   ./test_pico4_recovery_ui [NAME]
 */
#include <stdio.h>
#include <string.h>

#include "pico4-recovery-ui-draw.h"

static int failures;

static void check(int ok, const char *what)
{
	if (!ok) {
		printf("FAIL %s\n", what);
		failures++;
	}
}

static int r_of(unsigned c)
{
	return c >> 16 & 0xff;
}
static int g_of(unsigned c)
{
	return c >> 8 & 0xff;
}
static int b_of(unsigned c)
{
	return c & 0xff;
}

/* Pixels of the rows TOP..BOTTOM-1 that are drawn (not black), bright (near white), blue (the headset's) or warm
 * (the warning colour). */
struct counts {
	int any, bright, blue, warm;
};

static struct counts count(int top, int bottom, int left, int right)
{
	struct counts n = {0, 0, 0, 0};
	for (int y = top < 0 ? 0 : top; y < bottom && y < CANVAS_H; y++)
		for (int x = left < 0 ? 0 : left; x < right && x < CANVAS_W; x++) {
			unsigned c = canvas[y][x];
			if (c == C_BACK)
				continue;
			n.any++;
			n.bright += r_of(c) > 200 && g_of(c) > 200 && b_of(c) > 200;
			n.blue += b_of(c) > 150 && r_of(c) < 120;
			n.warm += r_of(c) > 200 && b_of(c) < 120;
		}
	return n;
}

static const char *out_name;

static void save(const char *what)
{
	if (!out_name)
		return;
	char path[256];
	snprintf(path, sizeof(path), "%s-%s.ppm", out_name, what);
	FILE *f = fopen(path, "wb");
	if (!f)
		return;
	fprintf(f, "P6\n%d %d\n255\n", CANVAS_W, CANVAS_H);
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++) {
			unsigned c = canvas[y][x];
			fputc(c >> 16 & 0xff, f), fputc(c >> 8 & 0xff, f), fputc(c & 0xff, f);
		}
	fclose(f);
}

static const char MENU[] = "title overpressure recovery\ntext PICO 4\nitem reboot Reboot system\n"
			   "item bootloader Reboot to bootloader\noff apply Apply update\nitem wipe Factory reset\n"
			   "item poweroff Power off\nselected reboot\nhint Volume to move, power to select\n";

int main(int argc, char **argv)
{
	out_name = argc > 1 ? argv[1] : 0;
	struct screen s;
	struct counts n;

	/* The menu: the title, the headset's name, five items, Apply update off, the first selected, the hint. */
	parse(MENU, &s);
	check(strcmp(s.title, "overpressure recovery") == 0, "the title parses");
	check(s.ntext == 1 && s.nitems == 5, "one line and five items parse");
	check(s.items[2].off && strcmp(s.items[2].id, "apply") == 0, "Apply update is off");
	check(strcmp(s.items[3].label, "Factory reset") == 0, "a label keeps its spaces");
	check(strcmp(s.hint, "Volume to move, power to select") == 0, "the hint parses");
	check(strcmp(s.selected, "reboot") == 0 && !s.spinner && s.progress == -1 && !s.warning, "the selection, no bar");
	layout(&s);
	save("menu");
	check(bar_top == -1, "no bar on the menu");
	n = count((int)LOGO_TOP, (int)(LOGO_TOP + LOGO_W / 2), 0, CANVAS_W);
	check(n.blue > 1500, "the headset is on top, in its blue");
	n = count((int)(LOGO_TOP + LOGO_W / 2) + 8, (int)(LOGO_TOP + LOGO_W / 2 + TITLE_DROP) + 10, 0, CANVAS_W);
	check(n.bright > 300, "the title is bright under the headset");
	n = count(0, CANVAS_H, 0, CANVAS_W);
	check(n.warm < 400, "no warning colour on the menu beyond the headset's dials");
	/* The selected item's panel: a wide run across about one item's rows, with bright label pixels in it. */
	int panel_rows = 0, bright_inside = 0, first_panel = -1;
	for (int y = 0; y < CANVAS_H; y++) {
		int run = 0;
		for (int x = COL_X; x < COL_X + COL_W; x++)
			run += canvas[y][x] == C_PANEL;
		if (run > COL_W / 2) {
			panel_rows++;
			first_panel = first_panel < 0 ? y : first_panel;
			bright_inside += count(y, y + 1, COL_X, COL_X + COL_W).bright;
		}
	}
	check(panel_rows > ITEM_H / 2 && panel_rows <= ITEM_H, "one item has a panel: the selected one");
	check(bright_inside > 100, "the selected item is bright on its panel");
	int dim = 0;
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			dim += canvas[y][x] == C_OFF;
	check(dim > 50, "Apply update is dim");
	/* The hint at the bottom, the items' last row well above it. */
	n = count((int)(HINT_BASELINE - HINT_SIZE), (int)HINT_BASELINE + 6, 0, CANVAS_W);
	check(n.any > 200 && n.bright == 0, "the hint is at the bottom, quiet");
	n = count((int)(HINT_BASELINE - HINT_SIZE) - 40, (int)(HINT_BASELINE - HINT_SIZE) - 2, 0, CANVAS_W);
	check(n.any == 0, "the items end clear of the hint");
	n = count(CANVAS_H - 4, CANVAS_H, 0, CANVAS_W);
	check(n.any == 0, "the menu fits the canvas");

	/* The selection moves: another item's panel, none for an item that cannot be selected. */
	parse("title T\nitem a First\noff b Second\nselected b\n", &s);
	layout(&s);
	int panel = 0;
	for (int y = 0; y < CANVAS_H; y++) {
		int run = 0;
		for (int x = COL_X; x < COL_X + COL_W; x++)
			run += canvas[y][x] == C_PANEL;
		panel += run > COL_W / 2;
	}
	check(panel == 0, "an item that cannot be selected is never drawn selected");

	/* The factory reset's question warns: its title and its selected Erase data in the warning colour. */
	parse("title Erase your data?\ntext Games, accounts and Wi-Fi are erased.\n"
	      "text The system and PICO OS's files stay.\nwarning\ndanger yes\nitem no Cancel\n"
	      "item yes Erase data\nselected no\nhint Volume to move, power to select\n",
	      &s);
	check(s.warning && strcmp(s.danger, "yes") == 0, "the warning and the dangerous item parse");
	layout(&s);
	save("confirm");
	int title_top = (int)(LOGO_TOP + LOGO_W / 2) + 8, title_bottom = (int)(LOGO_TOP + LOGO_W / 2 + TITLE_DROP) + 10;
	check(count(title_top, title_bottom, 0, CANVAS_W).warm > 300, "the warning's title is in the warning colour");
	int warm_cancel = count(title_bottom, CANVAS_H, 0, CANVAS_W).warm;
	check(warm_cancel == 0, "Cancel selected: nothing below the title warns");
	parse("title Erase your data?\nwarning\ndanger yes\nitem no Cancel\nitem yes Erase data\nselected yes\n", &s);
	layout(&s);
	check(count(title_bottom, CANVAS_H, COL_X, COL_X + COL_W).warm > 200, "Erase data selected is in the warning colour");

	/* Connected to a computer: centred, a spinner's bar, no items, no hint. */
	parse("title Connected to a computer\ntext The computer is working on the headset.\nspinner\n", &s);
	check(s.spinner && s.nitems == 0, "the spinner parses");
	layout(&s);
	save("connected");
	check(bar_top > CANVAS_H / 2 && bar_top < CANVAS_H * 3 / 4, "the spinner's bar lies under the text, centred");
	n = count(0, (int)LOGO_TOP + 20, 0, CANVAS_W);
	check(n.any == 0, "the centred group leaves the top free");
	unsigned row[UI_BAR_W];
	spinner_row(row, UI_BAR_H / 2, BAR_CYCLE / 2);
	int moving = 0;
	for (int x = 0; x < UI_BAR_W; x++)
		moving += row[x] == C_FILL;
	check(moving > 50, "the spinner's segment shows half way through its cycle");
	check(row[0] != C_FILL && row[UI_BAR_W - 1] != C_FILL, "the spinner keeps the track's round ends");

	/* Erasing: the warning's bar moves in the warning colour. */
	parse("title Erasing data\ntext Keep the headset on.\nwarning\nspinner\n", &s);
	layout(&s);
	save("wiping");
	spinner_row(row, UI_BAR_H / 2, BAR_CYCLE / 2);
	moving = 0;
	for (int x = 0; x < UI_BAR_W; x++)
		moving += row[x] == C_WARN;
	check(moving > 50, "the warning's spinner is in the warning colour");

	/* Installing at 40 %: the bar filled to 40 %. */
	parse("title Installing update\nspinner\nprogress 40\n", &s);
	check(s.progress == 40, "the progress parses");
	layout(&s);
	save("installing");
	int filled = 0, mid = bar_top + UI_BAR_H / 2;
	for (int x = 0; x < CANVAS_W; x++)
		filled += canvas[mid][x] == C_FILL;
	check(filled > UI_BAR_W * 35 / 100 && filled < UI_BAR_W * 45 / 100, "the bar is filled to 40 %");
	parse("progress 250\n", &s);
	check(s.progress == 100, "a progress over 100 is 100");

	/* Failed: a long reason wraps inside the column, a character the font lacks shows as '?'. */
	parse("title Failed\ntext resetting the data on userdata failed (rm: can't remove 'var/lib/something/very/long/"
	      "path/name': Read-only file system)\ntext caf\xc3\xa9\nitem menu Back to menu\nselected menu\n"
	      "hint Volume to move, power to select\n",
	      &s);
	check(strchr(s.text[1], '?') != 0, "a byte outside ASCII is '?'");
	layout(&s);
	save("failed");
	int outside = count(0, CANVAS_H, 0, COL_X - 1).any + count(0, CANVAS_H, COL_X + COL_W + 1, CANVAS_W).any;
	check(outside == 0, "the wrapped reason stays inside the column");
	n = count(CANVAS_H - 4, CANVAS_H, 0, CANVAS_W);
	check(n.any == 0, "the failure fits the canvas");

	/* Every item the menu names has its icon. */
	static const char *ids[] = {"reboot", "bootloader", "apply", "wipe", "poweroff", "no", "yes", "retry", "menu"};
	for (unsigned i = 0; i < sizeof(ids) / sizeof(ids[0]); i++) {
		back();
		icon(ids[i], 100, 100, 96, C_BRIGHT, C_BACK);
		n = count(100, 196, 100, 196);
		char what[64];
		snprintf(what, sizeof(what), "the icon of %s is drawn in its square", ids[i]);
		check(n.bright > 400 && count(0, CANVAS_H, 0, CANVAS_W).any == n.any, what);
	}

	/* Unknown lines and an empty description draw only the headset, centred, without failing. */
	parse("colour red\n\n", &s);
	layout(&s);
	n = count(0, CANVAS_H / 2 - (int)LOGO_W, 0, CANVAS_W);
	check(n.any == 0 && count(0, CANVAS_H, 0, CANVAS_W).blue > 1500, "an empty screen shows only the headset");

	if (failures)
		return 1;
	printf("test_pico4_recovery_ui: passed\n");
	return 0;
}
