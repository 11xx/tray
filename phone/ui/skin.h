/* The screen's skin: the colours, the named sizes and the type steps the
 * layout (tray.c) draws with. A size that one element alone uses, a
 * padding or a gap, stays at that element.
 *
 * BASE holds what every appearance shares: the geometry and the type
 * scale. Its fields are constants the compiler folds into the code that
 * reads them, so reading the skin costs a layout nothing. ROWS holds what
 * differs, one row per appearance: the palette, by kit_color. The state's
 * flags pick the row (skin_row), and the layout reads that row alone.
 *
 * Black is dark on a black page: its row is dark's with paper #000000, for
 * screens whose black pixels are off. Key, the keyline beside a canary
 * edge, is clear in dark and black, where canary holds its own on a slip,
 * so only light draws it. */

#ifndef SKIN_H
#define SKIN_H

#include "kit.h"

typedef struct type_step { uint16_t size, line; } type_step;

static const struct skin_base {
    uint16_t pad;          /* the page's side margin */
    uint16_t touch;        /* the least height of anything that takes a tap */
    uint16_t pill;         /* a control's drawn height, a full pill, centred in its touch-tall target */
    uint16_t bar;          /* the record bar's height */
    uint16_t note;         /* the note box's height while its text fits */
    uint16_t outline;      /* a control's and the note box's frame */
    uint16_t press_radius; /* the tint behind a pressed line or row */
    uint16_t dock_top;     /* the dock's padding above the destinations */
    uint16_t dock_gap;     /* between the destinations and the record bar */
    uint16_t dock_bottom;
    uint16_t bar_radius;
    uint16_t pitch;        /* a trace bar and the gap after it */
    uint16_t stroke;       /* a trace bar's width */
    uint16_t trace;        /* the trace's height */
    uint16_t edge;         /* a note's state edge, down its left side */
    uint16_t open_edge;    /* an opened note's state edge, down the screen's left */
    uint16_t edge_gap;     /* between an opened note's edge and its text */
    uint16_t slip_right;   /* an opened note's text from the screen's right */
    uint16_t open_head;    /* an opened note's head: its date and Close */
    uint16_t tool;         /* a tool's width; it is touch tall */
    uint16_t tool_gap;
    uint16_t tool_pill;    /* a tool's pill, which shows it on or pressed */
    uint16_t send_gap;     /* the least room between Undo and Send, besides the row's gap */
    uint16_t icon;         /* a control's icon */
    uint16_t small_icon;   /* an icon in a line of meta text */
    uint16_t tile;         /* the least side of a photo's tile in the composer */
    uint16_t tile_gap;
    uint16_t badge;        /* a photo's remove mark, in the corner of its touch-square control */
    uint16_t pill_pad;     /* a recording's pill's padding left of its icon */
    uint16_t fuse;         /* the hold to discard's line along the record bar's foot */
    uint16_t chip_pad;     /* a pill's padding either side of its name */
    uint16_t chip_gap;     /* between destinations, across and down */
    uint16_t for_gap;      /* between "For" and the first destination */
    uint16_t slip_margin;  /* a slip's inset from the page's sides */
    uint16_t slip_pad;     /* a slip's padding above, below and right of its text */
    uint16_t slip_gap;     /* between slips; flat rows lie with none */
    uint16_t day;          /* a heading over the pile's slips, a day's or the queue's */
    uint16_t day_gap;      /* more above such a heading where it follows a slip */
    uint16_t notice;       /* the notice above the dock, failed */
    uint16_t notice_gap;   /* between the notice and the dock */
    uint16_t band;         /* the instance's band atop the dock, and the offline notice */
    /* The type scale: meta, body, an opened note's reading text, heading
     * and the record label, which the timer shares. */
    type_step meta, body, read, head, label;
} BASE = {
    .pad = 20, .touch = 48, .pill = 40, .bar = 112, .note = 168, .outline = 1, .press_radius = 12, .dock_top = 14,
    .dock_gap = 12, .dock_bottom = 18, .bar_radius = 24, .pitch = 6, .stroke = 3, .trace = 64, .edge = 4,
    .open_edge = 6, .edge_gap = 14, .slip_right = 20, .open_head = 56, .tool = 56, .tool_gap = 8, .tool_pill = 44,
    .send_gap = 20, .icon = 24, .small_icon = 16, .tile = 80, .tile_gap = 10, .badge = 28, .pill_pad = 14, .fuse = 6,
    .chip_pad = 16, .chip_gap = 8, .for_gap = 12, .slip_margin = 8, .slip_pad = 12, .slip_gap = 2, .day = 28,
    .day_gap = 10, .notice = 64, .notice_gap = 9, .band = 40,
    .meta = {14, 20}, .body = {17, 24}, .read = {17, 26}, .head = {21, 28}, .label = {28, 34},
};

enum appearance { LIGHT, DARK, BLACK, APPEARANCES };

static const uint32_t ROWS[APPEARANCES][KIT_COLORS] = {
    [LIGHT] = {
        [KIT_PAPER] = 0xe7ece8ff, [KIT_SLIP] = 0xffffffff,  [KIT_INK] = 0x15241dff,    [KIT_QUIET] = 0x51625aff,
        [KIT_STEEL] = 0x1d6a51ff, [KIT_ON_STEEL] = 0xffffffff, [KIT_TALLY] = 0xc3301fff, [KIT_ON_TALLY] = 0xffffffff,
        [KIT_AMBER] = 0x8a5300ff, [KIT_CANARY] = 0xe9c62eff, [KIT_RULE] = 0xcdd7d1ff,   [KIT_FOCUS] = 0x15241dff,
        [KIT_SELECTION] = 0x1d6a5138, [KIT_ON_AMBER] = 0xffffffff, [KIT_KEY] = 0x15241dff,
    },
    [DARK] = {
        [KIT_PAPER] = 0x0f1a16ff, [KIT_SLIP] = 0x1c2c25ff,  [KIT_INK] = 0xe4eee8ff,    [KIT_QUIET] = 0xa1b5abff,
        [KIT_STEEL] = 0x7ccba8ff, [KIT_ON_STEEL] = 0x0e1f18ff, [KIT_TALLY] = 0xff7a68ff, [KIT_ON_TALLY] = 0x2a0b06ff,
        [KIT_AMBER] = 0xedb85aff, [KIT_CANARY] = 0xe2c447ff, [KIT_RULE] = 0x31443bff,   [KIT_FOCUS] = 0xf2d34aff,
        [KIT_SELECTION] = 0x7ccba82e, [KIT_ON_AMBER] = 0x241600ff,
    },
    [BLACK] = {
        [KIT_PAPER] = 0x000000ff, [KIT_SLIP] = 0x1c2c25ff,  [KIT_INK] = 0xe4eee8ff,    [KIT_QUIET] = 0xa1b5abff,
        [KIT_STEEL] = 0x7ccba8ff, [KIT_ON_STEEL] = 0x0e1f18ff, [KIT_TALLY] = 0xff7a68ff, [KIT_ON_TALLY] = 0x2a0b06ff,
        [KIT_AMBER] = 0xedb85aff, [KIT_CANARY] = 0xe2c447ff, [KIT_RULE] = 0x31443bff,   [KIT_FOCUS] = 0xf2d34aff,
        [KIT_SELECTION] = 0x7ccba82e, [KIT_ON_AMBER] = 0x241600ff,
    },
};

/* The row FLAGS (kit_flags) pick: dark with KIT_DARK, black with KIT_BLACK
 * too, else light. */
static inline const uint32_t *skin_row(uint32_t flags) {
    return ROWS[!(flags & KIT_DARK) ? LIGHT : flags & KIT_BLACK ? BLACK : DARK];
}

#endif
