// SPDX-License-Identifier: BSL-1.0
/*
 * pico4-recovery-ui's screens on the host: the menu's screen descriptions parse, and lay out with the title on
 * top, the selected item inverted, an item that cannot be selected grey, a long failure wrapped inside the canvas,
 * the bar where a spinner or a progress asks for it. With a file name it also writes each screen as a PPM picture,
 * to look at (NAME-menu.ppm, ...).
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

static int dark(unsigned rgb)
{
	return ((rgb >> 16 & 0xff) + (rgb >> 8 & 0xff) + (rgb & 0xff)) < 3 * 64;
}

/* How many pixels of the rows TOP..BOTTOM-1 are not paper, and how many are dark. */
static void ink(int top, int bottom, int *any, int *black)
{
	*any = *black = 0;
	for (int y = top < 0 ? 0 : top; y < bottom && y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			if (canvas[y][x] != C_PAPER) {
				(*any)++;
				*black += dark(canvas[y][x]);
			}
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

int main(int argc, char **argv)
{
	out_name = argc > 1 ? argv[1] : 0;
	struct screen s;
	int any, black;

	/* The menu: title, a line, five items, Apply update off, the first selected. */
	parse("title PICO 4 recovery\ntext Volume up and down move. Power selects.\nitem reboot Reboot system now\n"
	      "item bootloader Reboot to bootloader\noff apply Apply update\nitem wipe Wipe data (factory reset)\n"
	      "item poweroff Power off\nselected reboot\n",
	      &s);
	check(strcmp(s.title, "PICO 4 recovery") == 0, "the title parses");
	check(s.ntext == 1 && s.nitems == 5, "one line and five items parse");
	check(s.items[2].off && strcmp(s.items[2].id, "apply") == 0, "Apply update is off");
	check(strcmp(s.items[3].label, "Wipe data (factory reset)") == 0, "a label keeps its spaces and brackets");
	check(strcmp(s.selected, "reboot") == 0 && !s.spinner && s.progress == -1, "the selection, no bar");
	layout(&s);
	save("menu");
	check(bar_top == -1, "no bar on the menu");
	ink(0, 110, &any, &black);
	check(black > 500, "the title is black at the top");
	/* The selected item's box: a wide run of dark pixels across one row, and white label pixels inside it. */
	int box_rows = 0, white_inside = 0;
	for (int y = 0; y < CANVAS_H; y++) {
		int run = 0;
		for (int x = MARGIN + 20; x < CANVAS_W - MARGIN - 20; x++)
			run += canvas[y][x] == C_CHOSEN;
		if (run > (CANVAS_W - 2 * MARGIN) / 2) {
			box_rows++;
			for (int x = MARGIN; x < CANVAS_W - MARGIN; x++)
				white_inside += canvas[y][x] == C_PAPER;
		}
	}
	check(box_rows > ITEM_H / 2 && box_rows <= ITEM_H, "one item's box is dark: the selected one");
	check(white_inside > 100, "the selected item's label is white in its box");
	int grey = 0;
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			grey += canvas[y][x] == C_OFF;
	check(grey > 50, "Apply update is grey");
	ink(CANVAS_H - 4, CANVAS_H, &any, &black);
	check(any == 0, "the menu fits the canvas");

	/* The selection moves: another item's box, none for an item that cannot be selected. */
	parse("title T\nitem a First\noff b Second\nselected b\n", &s);
	layout(&s);
	int chosen = 0;
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < CANVAS_W; x++)
			chosen += canvas[y][x] == C_CHOSEN;
	check(chosen == 0, "an item that cannot be selected is never drawn selected");

	/* Connected to a computer: a spinner's bar, no items. */
	parse("title Connected to a computer\ntext The computer is working on the headset.\nspinner\n", &s);
	check(s.spinner && s.nitems == 0, "the spinner parses");
	layout(&s);
	save("connected");
	check(bar_top > 100 && bar_top < CANVAS_H - UI_BAR_H, "the spinner's bar lies under the text");
	unsigned row[UI_BAR_W];
	spinner_row(row, 0, BAR_CYCLE / 2);
	int moving = 0;
	for (int x = 0; x < UI_BAR_W; x++)
		moving += row[x] != C_TRACK_LIGHT;
	check(moving > 50, "the spinner's segment shows half way through its cycle");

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

	/* Failed: a long reason wraps inside the canvas, a character the font lacks shows as '?'. */
	parse("title Failed\ntext resetting the data on userdata failed (rm: can't remove 'var/lib/something/very/long/"
	      "path/name': Read-only file system)\ntext caf\xc3\xa9\nitem menu Back to menu\nselected menu\n",
	      &s);
	check(strchr(s.text[1], '?') != 0, "a byte outside ASCII is '?'");
	layout(&s);
	save("failed");
	int left = 0, right = 0;
	for (int y = 0; y < CANVAS_H; y++)
		for (int x = 0; x < MARGIN / 2; x++)
			left += canvas[y][x] != C_PAPER, right += canvas[y][CANVAS_W - 1 - x] != C_PAPER;
	check(left == 0 && right == 0, "the wrapped reason stays inside the margins");
	ink(CANVAS_H - 4, CANVAS_H, &any, &black);
	check(any == 0, "the failure fits the canvas");

	/* Unknown lines and an empty description draw a blank page without failing. */
	parse("colour red\n\n", &s);
	layout(&s);
	ink(0, CANVAS_H, &any, &black);
	check(any == 0, "an empty screen is paper");

	if (failures)
		return 1;
	printf("test_pico4_recovery_ui: passed\n");
	return 0;
}
