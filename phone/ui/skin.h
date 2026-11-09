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
 * screens whose black pixels are off. */

#ifndef SKIN_H
#define SKIN_H

#include "kit.h"

typedef struct type_step { uint16_t size, line; } type_step;

static const struct skin_base {
    uint16_t pad;          /* the page's side margin */
    uint16_t touch;        /* the least height of anything that takes a tap */
    uint16_t bar;          /* the record bar's height */
    uint16_t note;         /* the note box's height while its text fits */
    uint16_t frame;        /* the note box's frame */
    uint16_t box_radius;   /* the note box's and a slip's corners */
    uint16_t control_radius; /* a framed button's corners, as Send's and Retry's */
    uint16_t press_radius; /* the tint behind a pressed line or row */
    uint16_t dock_top;     /* the dock's padding above the destinations */
    uint16_t dock_gap;     /* between the destinations and the record bar */
    uint16_t dock_bottom;
    uint16_t bar_radius;
    uint16_t pitch;        /* a trace bar and the gap after it */
    uint16_t stroke;       /* a trace bar's width */
    uint16_t trace;        /* the trace's height */
    uint16_t slip_left;    /* a slip's padding left of its rail */
    uint16_t rail;         /* a slip's colour rail */
    uint16_t rail_gap;     /* between the rail and the slip's content */
    uint16_t slip_right;
    uint16_t inset;        /* an opened row's content inside its slip */
    uint16_t tool;         /* a tool's width; it is touch tall */
    uint16_t tool_gap;
    uint16_t tool_pill;    /* a tool's pill, which shows it on or pressed, undo_pill tall */
    uint16_t send_gap;     /* the least room between Undo and Send, besides the row's gap */
    uint16_t icon;         /* a control's icon */
    uint16_t small_icon;   /* an icon in a line of meta text */
    uint16_t tile;         /* the least side of a photo's tile in the composer */
    uint16_t tile_gap;
    uint16_t badge;        /* a photo's remove mark, in the corner of its touch-square control */
    uint16_t pill_pad;     /* a recording's pill's padding left of its icon */
    uint16_t undo_pill;    /* Undo's pill, centred on the status line in its touch-tall control */
    uint16_t fuse;         /* the hold to discard's line along the record bar's foot */
    uint16_t chip_pad;     /* a destination's padding either side of its name */
    uint16_t chip_gap;     /* between destinations, across and down */
    uint16_t for_gap;      /* between "For" and the first destination */
    uint16_t edge;         /* a framed control's border */
    /* The type scale: meta, body, heading, the record label and the timer. */
    type_step meta, body, head, label, timer;
} BASE = {
    .pad = 20, .touch = 48, .bar = 112, .note = 168, .frame = 2, .box_radius = 16, .control_radius = 14,
    .press_radius = 12, .dock_top = 14, .dock_gap = 12, .dock_bottom = 18, .bar_radius = 24, .pitch = 6,
    .stroke = 3, .trace = 64, .slip_left = 12, .rail = 5, .rail_gap = 14, .slip_right = 16, .inset = 8,
    .tool = 56, .tool_gap = 8, .tool_pill = 44, .send_gap = 20, .icon = 24, .small_icon = 16, .tile = 80,
    .tile_gap = 10, .badge = 28, .pill_pad = 14, .undo_pill = 36, .fuse = 6, .chip_pad = 20, .chip_gap = 8,
    .for_gap = 12, .edge = 2,
    .meta = {14, 20}, .body = {17, 24}, .head = {21, 28}, .label = {28, 34}, .timer = {40, 46},
};

enum appearance { LIGHT, DARK, BLACK, APPEARANCES };

static const uint32_t ROWS[APPEARANCES][KIT_COLORS] = {
    [LIGHT] = {
        [KIT_PAPER] = 0xf0f3efff, [KIT_SLIP] = 0xffffffff,  [KIT_INK] = 0x15241dff,    [KIT_QUIET] = 0x51625aff,
        [KIT_STEEL] = 0x1d6a51ff, [KIT_ON_STEEL] = 0xffffffff, [KIT_TALLY] = 0xc3301fff, [KIT_ON_TALLY] = 0xffffffff,
        [KIT_AMBER] = 0x8a5300ff, [KIT_CANARY] = 0xe9c62eff, [KIT_RULE] = 0xcdd7d1ff,   [KIT_FOCUS] = 0x15241dff,
        [KIT_SELECTION] = 0x1d6a5138,
    },
    [DARK] = {
        [KIT_PAPER] = 0x13201bff, [KIT_SLIP] = 0x1c2c25ff,  [KIT_INK] = 0xe4eee8ff,    [KIT_QUIET] = 0xa1b5abff,
        [KIT_STEEL] = 0x7ccba8ff, [KIT_ON_STEEL] = 0x0e1f18ff, [KIT_TALLY] = 0xff7a68ff, [KIT_ON_TALLY] = 0x2a0b06ff,
        [KIT_AMBER] = 0xedb85aff, [KIT_CANARY] = 0xe2c447ff, [KIT_RULE] = 0x31443bff,   [KIT_FOCUS] = 0xf2d34aff,
        [KIT_SELECTION] = 0x7ccba82e,
    },
    [BLACK] = {
        [KIT_PAPER] = 0x000000ff, [KIT_SLIP] = 0x1c2c25ff,  [KIT_INK] = 0xe4eee8ff,    [KIT_QUIET] = 0xa1b5abff,
        [KIT_STEEL] = 0x7ccba8ff, [KIT_ON_STEEL] = 0x0e1f18ff, [KIT_TALLY] = 0xff7a68ff, [KIT_ON_TALLY] = 0x2a0b06ff,
        [KIT_AMBER] = 0xedb85aff, [KIT_CANARY] = 0xe2c447ff, [KIT_RULE] = 0x31443bff,   [KIT_FOCUS] = 0xf2d34aff,
        [KIT_SELECTION] = 0x7ccba82e,
    },
};

/* The row FLAGS (kit_flags) pick: dark with KIT_DARK, black with KIT_BLACK
 * too, else light. */
static inline const uint32_t *skin_row(uint32_t flags) {
    return ROWS[!(flags & KIT_DARK) ? LIGHT : flags & KIT_BLACK ? BLACK : DARK];
}

#endif
