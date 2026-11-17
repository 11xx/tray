/* The phone app's one screen.
 *
 * The content, top to bottom: the pile and the settings. The pile is
 * Recent's head, the captures waiting to upload, as slips under their
 * heading, and the recent notes by day: an open note a slip, a handled one
 * lying flat. The dock is laid out apart: the host holds it at the bottom
 * of the viewport where a thumb rests, over the content as it scrolls, and
 * on the keyboard while it is up. It holds everything that makes a note:
 * the note box, which grows upward with its text, holding the parts the
 * note has over the note field and its tools along its foot, Link, Photo
 * and Camera, then Discard draft while it holds anything, with Send at the
 * foot's end; under it the hint labels and the record bar. Above it lies
 * the notice slot, and a test copy's band is its top edge. */

#include "skin.h"

enum {
    BUCKET_MS = 80,    /* the trace keeps the loudest level of each bucket */
    HISTORY = 256,     /* buckets kept */
    LONG_WORD = 16,    /* bytes a word needs before it can outgrow a line */
};

static const tray_state *S;
static const uint32_t *P;
static float width_now; /* the viewport's width this frame */

/* The input level by time ------------------------------------------------ */

static struct {
    double started; /* the recording the buckets belong to */
    int64_t last;   /* the newest bucket written, or -1 */
    float peak[HISTORY];
} trace;

static int64_t bucket_at(double elapsed) { return elapsed < 0 ? -1 : (int64_t)(elapsed / BUCKET_MS); }

KIT_EXPORT(kit_level) void kit_level(float level) {
    const tray_state *s = kit_state();
    if (!(s->flags & KIT_RECORDING)) {
        return;
    }
    if (trace.started != s->started) {
        trace.started = s->started;
        trace.last = -1;
    }
    int64_t now = bucket_at(now_ms() - s->started);
    if (now < 0) {
        return;
    }
    for (int64_t b = now - trace.last > HISTORY ? now - HISTORY + 1 : trace.last + 1; b <= now; b++) {
        trace.peak[b % HISTORY] = 0;
    }
    trace.last = now;
    level = level < 0 ? 0 : level > 1 ? 1 : level;
    if (level > trace.peak[now % HISTORY]) {
        trace.peak[now % HISTORY] = level;
    }
}

static float peak_at(int64_t b) {
    if (trace.started != S->started || b < 0 || b > trace.last || b <= trace.last - HISTORY) {
        return 0;
    }
    return trace.peak[b % HISTORY];
}

/* Helpers ------------------------------------------------------------------
 *
 * The small ones that most of the screen calls are kept out of line: inlined
 * at every call, they would cost the module kilobytes, and a layout nothing
 * it can measure. */
#define SHARED __attribute__((noinline))

static Clay_Color color(uint32_t c) {
    return (Clay_Color){(float)(c >> 24), (float)(c >> 16 & 0xff), (float)(c >> 8 & 0xff), (float)(c & 0xff)};
}

SHARED static Clay_Color tone(uint32_t role) { return color(P[role]); }

static Clay_Color faded(uint32_t role, float alpha) {
    Clay_Color c = tone(role);
    c.a = 255 * alpha;
    return c;
}

/* ROLE pressed: moved a fifth of the way towards the ink. */
static Clay_Color pressed_tone(uint32_t role, bool pressed) {
    Clay_Color a = tone(role), b = tone(KIT_INK);
    float t = pressed ? 0.2f : 0;
    return (Clay_Color){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a};
}

static Clay_String text_of(kit_text t) {
    if (t.at > KIT_POOL || t.length > KIT_POOL - t.at) {
        return scene_string("", 0);
    }
    return scene_string(S->pool + t.at, t.length);
}

SHARED static Clay_TextElementConfig *words(type_step t, uint16_t font, Clay_Color c) {
    return CLAY_TEXT_CONFIG({.textColor = c, .fontId = font, .fontSize = t.size, .lineHeight = t.line});
}

static Clay_TextElementConfig line(type_step t, uint16_t font, Clay_Color c) {
    return (Clay_TextElementConfig){.textColor = c, .fontId = font, .fontSize = t.size, .lineHeight = t.line};
}

static void one_line(Clay_String s, Clay_TextElementConfig config, bool grow) { scene_line(s, config, grow, 1); }

static void clock_text(uint32_t seconds) {
    scene_append_uint(seconds / 60);
    scene_append(":", 1);
    if (seconds % 60 < 10) {
        scene_append("0", 1);
    }
    scene_append_uint(seconds % 60);
}

SHARED static bool has(uint32_t flag) { return (S->flags & flag) != 0; }

SHARED static bool mode(uint32_t flag) { return (S->modes & flag) != 0; }

SHARED static void icon(uint32_t which, float size, uint32_t role) { scene_icon(which, size, tone(role)); }

/* A control: its target, BASE.touch tall and WIDTH wide, which carries the
 * node ID and so the tap, and in it the control's pill, BASE.pill tall and
 * as wide, FILL filled and ringed in RING, with LABEL in BASE.body's FONT
 * and INK. */
static void framed(Clay_ElementId id, Clay_SizingAxis width, Clay_Color fill, uint32_t ring, Clay_String label,
                   uint16_t font, uint32_t ink) {
    CLAY({.id = id, .layout = {.sizing = {width, CLAY_SIZING_FIXED(BASE.touch)}, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.pill)},
                         .padding = {BASE.chip_pad, BASE.chip_pad, 0, 0},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = fill, .cornerRadius = CLAY_CORNER_RADIUS(BASE.pill / 2),
              .border = {.color = tone(ring), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
            CLAY_TEXT(label, words(BASE.body, font, tone(ink)));
        }
    }
}

/* A note's state edge, WIDTH wide in ROLE's colour, down the whole left of
 * the element it lies in. A canary edge has a keyline in KEY's colour on
 * its inner side, where canary alone is too faint: the key, or the focus
 * colour beside a focused field. */
static void edge(uint32_t role, uint16_t width, uint32_t key) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width + 1), CLAY_SIZING_GROW(0)}},
          .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_GROW(0)}}, .backgroundColor = tone(role)}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)}},
              .backgroundColor = role == KIT_CANARY ? tone(key) : (Clay_Color){0}}) {}
    }
}

/* The " 0:42" or " 2 photos" style counts, appended: N then the word, its
 * plural when N is not one. */
static void append_count(uint32_t n, Clay_String one, Clay_String many) {
    scene_append_uint(n);
    scene_append(" ", 1);
    scene_append_text(n == 1 ? one : many);
}

/* What names recent row I's elements: its item, wherever the row is. */
static uint32_t item_of(uint32_t i) { return S->recent[i].item != 0 ? S->recent[i].item : i; }

/* Capture ----------------------------------------------------------------- */

/* One of the note box's tools: an icon button BASE.touch square, unframed
 * on the box's fill. A steel disc behind the icon shows it on, and a disc
 * of the ink's tint shows it pressed. */
static void tool(uint32_t control, uint32_t which, Clay_String name, bool toggle, bool on, int32_t box,
                 Clay_ElementId id) {
    uint32_t action = KIT_ACTION(control, 0);
    bool pressed = scene_pressed() == action;
    scene_node(toggle ? KIT_ROLE_TOGGLE : KIT_ROLE_BUTTON, on ? KIT_PRESSED : 0, box, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(BASE.touch), CLAY_SIZING_FIXED(BASE.touch)},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.pill), CLAY_SIZING_FIXED(BASE.pill)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = on || pressed ? pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed) : (Clay_Color){0},
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.pill / 2)}) {
            icon(which, BASE.icon, on ? KIT_ON_STEEL : KIT_INK);
        }
    }
}

/* The composer's parts ---------------------------------------------------- */

static uint32_t attachment_count(void) {
    return S->attachment_count < KIT_ATTACHMENTS ? S->attachment_count : KIT_ATTACHMENTS;
}

/* Part I's length in whole seconds, a photo's 0. */
static uint32_t part_seconds(uint32_t i) {
    int32_t d = S->attachments[i].duration;
    return d > 0 ? (uint32_t)d : 0;
}

/* What part I of the composer says: "Recording" and its length, for a
 * recording; nothing for a photo, which shows itself. */
static Clay_String part_said(uint32_t i) {
    if (S->attachments[i].kind != KIT_PART_AUDIO) {
        return (Clay_String){0};
    }
    scene_begin_string();
    scene_append_text(CLAY_STRING("Recording "));
    clock_text(part_seconds(i));
    return scene_end_string();
}

/* Part I's width: a photo's thumbnail, or a recording's mark and what it
 * says, then the control that takes it out. */
static float part_width(uint32_t i, Clay_String said) {
    return BASE.touch + (said.length ? BASE.slip_pad + BASE.small_icon + 7 + scene_width(said, BASE.meta.size, KIT_REGULAR)
                                     : BASE.touch);
}

/* Part I of the composer, N of its kind, in GROUP: a square of paper
 * BASE.touch tall holding a photo's thumbnail, or a recording's mark and
 * length, and at its end the control that takes it out. */
static void part(uint32_t i, uint32_t n, Clay_String said, int32_t group) {
    uint32_t action = KIT_ACTION(KIT_DO_REMOVE, i);
    Clay_ElementId id = CLAY_IDI("remove", i);
    scene_begin_string();
    scene_append_text(said.length ? CLAY_STRING("Remove recording ") : CLAY_STRING("Remove photo "));
    scene_append_uint(n);
    if (said.length) {
        scene_append_text(CLAY_STRING(", "));
        clock_text(part_seconds(i));
    }
    scene_node(KIT_ROLE_BUTTON, 0, group, action, scene_end_string(), id);
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIT(0), CLAY_SIZING_FIXED(BASE.touch)},
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = tone(KIT_PAPER)}) {
        if (said.length) {
            CLAY({.layout = {.padding = {BASE.slip_pad, 0, 0, 0}, .childGap = 7,
                             .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
                icon(KIT_ICON_WAVE, BASE.small_icon, KIT_INK);
                CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_INK)));
            }
        } else {
            scene_image(S->attachments[i].image, BASE.touch, BASE.touch, 0, tone(KIT_RULE));
        }
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(BASE.touch), CLAY_SIZING_FIXED(BASE.touch)},
                                   .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = scene_pressed() == action ? tone(KIT_RULE) : (Clay_Color){0}}) {
            icon(KIT_ICON_REMOVE, BASE.icon, KIT_INK);
        }
    }
}

/* The parts the note holds, above its text, ROOM wide, in GROUP: in the
 * composer's order, in rows that wrap, BASE.chip_gap apart. */
static void parts(float room, int32_t group) {
    uint32_t count = attachment_count();
    if (count == 0) {
        return;
    }
    CLAY({.id = CLAY_ID("attachments"),
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.box_pad, BASE.box_pad, 10, 0}, .childGap = BASE.chip_gap,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        uint32_t at = 0, n[2] = {0, 0};
        while (at < count) {
            float x = 0;
            CLAY({.layout = {.childGap = BASE.chip_gap}}) {
                for (; at < count; at++) {
                    Clay_String said = part_said(at);
                    float w = part_width(at, said);
                    if (x > 0 && x + w > room) {
                        break;
                    }
                    x += w + BASE.chip_gap;
                    part(at, ++n[said.length == 0], said, group);
                }
            }
        }
    }
}

/* A control that is a choice, LABEL: framed in quiet on the paper, or
 * filled with ink while ON. Its node, named NAME, has ROLE, a toggle or a
 * radio, in GROUP. WIDTH is its label's with padding, or GROW(0) for an
 * even share of its row. */
SHARED static void pill(Clay_String name, Clay_String label, bool on, uint32_t role, uint32_t action, int32_t group,
                 Clay_ElementId id, Clay_SizingAxis width) {
    bool pressed = scene_pressed() == action;
    scene_node(role, on ? KIT_PRESSED : 0, group, action, name, id);
    framed(id, width, on ? faded(KIT_INK, pressed ? 0.8f : 1) : pressed_tone(KIT_PAPER, pressed), on ? KIT_INK : KIT_QUIET,
           label, on ? KIT_BOLD : KIT_REGULAR, on ? KIT_PAPER : KIT_INK);
}

/* Hint label I in GROUP: a pill a tap picks or unpicks, and that a pointer
 * held on it past a tap removes; and, for keys and screen readers, Remove
 * as a control of its own over it, out of a pointer's way. */
static void chip(uint32_t i, int32_t group) {
    Clay_String name = text_of(S->destinations[i]);
    Clay_ElementId id = CLAY_IDI("destination", i);
    pill(name, name, S->picked == (int32_t)i, KIT_ROLE_TOGGLE, KIT_ACTION(KIT_DO_DESTINATION, i), group, id,
         CLAY_SIZING_FIT(BASE.touch));
    scene_begin_string();
    scene_append_text(CLAY_STRING("Remove label "));
    scene_append_text(name);
    scene_node(KIT_ROLE_BUTTON, KIT_UNTOUCHED, group, KIT_ACTION(KIT_DO_REMOVE_HINT, i), scene_end_string(), id);
}

static uint32_t destination_count(void) {
    return S->destination_count < KIT_DESTINATIONS ? S->destination_count : KIT_DESTINATIONS;
}

/* Add, at the row's start, in GROUP: a round pill framed in quiet, as an
 * unpicked label is, holding a plus; or, while a label is being added, in
 * its place, the field that takes it (KIT_FIELD_HINT), a pill of the slip
 * ringed by the focus edge, as the note box is while typing. */
static void add_hint(int32_t group) {
    bool adding = has(KIT_ADDING);
    uint32_t action = adding ? 0 : KIT_ACTION(KIT_DO_ADD_HINT, 0);
    Clay_ElementId id = adding ? CLAY_ID("hint-field") : CLAY_ID("add-hint");
    if (adding) {
        scene_field(KIT_FIELD_HINT, group, CLAY_STRING("New label"), id);
    } else {
        scene_node(KIT_ROLE_BUTTON, 0, group, action, CLAY_STRING("Add a label"), id);
    }
    /* Add's target is BASE.touch square, its pill at the target's start. */
    CLAY({.id = adding ? CLAY_ID("hint-box") : id,
          .layout = {.sizing = {CLAY_SIZING_FIT(BASE.touch), CLAY_SIZING_FIXED(BASE.touch)},
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.id = adding ? id : CLAY_ID("add-pill"),
              .layout = {.sizing = {CLAY_SIZING_FIXED(adding ? BASE.hint_field : BASE.pill), CLAY_SIZING_FIXED(BASE.pill)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = adding ? tone(KIT_SLIP) : pressed_tone(KIT_PAPER, scene_pressed() == action),
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.pill / 2),
              .border = {.color = tone(adding ? KIT_FOCUS : KIT_QUIET),
                         .width = CLAY_BORDER_OUTSIDE(adding ? BASE.focus_edge : BASE.outline)}}) {
            if (!adding) {
                icon(KIT_ICON_ADD, BASE.icon, KIT_INK);
            }
        }
    }
}

/* The hint labels, Add and a pill each in their order, on one row that
 * never wraps, from the dock's padding to the screen's edge, so a pill the
 * edge cuts shows there are more. The row scrolls sideways as the mirror
 * scrolls its group (KIT_SCROLLS), drawn moved by the host. */
static void destinations(int32_t parent) {
    Clay_ElementId id = CLAY_ID("destinations");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_SCROLLS, parent, 0, CLAY_STRING("Labels"), id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(width_now - BASE.dock_top), CLAY_SIZING_FIXED(BASE.touch)}},
          .clip = {.horizontal = true}, .userData = (void *)1}) {
        CLAY({.layout = {.padding = {BASE.pad - BASE.dock_top, BASE.pad, 0, 0}, .childGap = BASE.chip_gap,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            add_hint(group);
            for (uint32_t i = 0; i < destination_count(); i++) {
                chip(i, group);
            }
        }
    }
}

/* What the record bar says a recording goes into while Link is on, and on
 * a test copy of the service. */
static const Clay_String INTO = CLAY_STRING_CONST("into the note");
static const Clay_String INTO_COPY = CLAY_STRING_CONST("into the test copy");

/* What the record bar says under the timer while recording: what a tap
 * and a hold do, a tap sending the recording or adding it to the note. */
static const Clay_String SEND_HINT = CLAY_STRING_CONST("Tap to send, hold to discard");
static const Clay_String ADD_HINT = CLAY_STRING_CONST("Tap to add, hold to discard");

/* What the record bar says while Record is held to discard: what holding
 * on and letting go do. */
static const Clay_String HOLDING = CLAY_STRING_CONST("Keep holding to discard");
static const Clay_String LET_GO = CLAY_STRING_CONST("Let go to keep recording");

/* A progress line ID, INNER long and TALL high along the foot of the
 * element it lies in, INSET from its left and ABOVE its foot: a run in FG
 * from its left end, over a faint track in FG, or with TRACK clear none.
 * The run's share goes from FROM at the clock's AT to TO SPAN ms later;
 * under reduced motion it stands still at STILL. The host draws the line
 * and runs it (kit_line), so the dock is not laid out to move it. */
static void foot_line(Clay_ElementId id, float inner, float inset, float above, uint16_t tall, Clay_Color fg,
                      bool track, float from, float to, double at, uint32_t span, float still) {
    Clay_Color faint = fg;
    faint.a = track ? 255 * 0.35f : 0;
    bool runs = !has(KIT_REDUCED_MOTION) && span > 0;
    scene_progress(id, fg, faint, runs ? from : still, runs ? to : still, at, runs ? (float)span : 0);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(inner), CLAY_SIZING_FIXED(tall)}},
          .floating = {.attachTo = CLAY_ATTACH_TO_PARENT, .offset = {inset, -above},
                       .attachPoints = {.element = CLAY_ATTACH_POINT_LEFT_BOTTOM,
                                        .parent = CLAY_ATTACH_POINT_LEFT_BOTTOM}}}) {}
}

/* The record bar's mark, BASE.mark square, in FG: a dot, or squared off
 * into Stop while recording. */
static void mark(Clay_Color fg, bool stop) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.mark), CLAY_SIZING_FIXED(BASE.mark)}}, .backgroundColor = fg,
          .cornerRadius = CLAY_CORNER_RADIUS(stop ? BASE.stop_radius : BASE.mark / 2.0f)}) {}
}

/* FIRST in TOP's step and FONT over SECOND, if any, in META, in FG: a
 * column that takes the record bar's room left, or with FIT no more than
 * its texts need. With PULL, the second line rides that much up into the
 * first's line, as the record bar's lines do. */
static void two_lines(Clay_String first, type_step top, uint16_t font, Clay_String second, Clay_Color fg, bool fit,
                      uint16_t pull) {
    float wide = 0;
    if (fit) {
        float under = second.length > 0 ? scene_width(second, BASE.meta.size, KIT_REGULAR) : 0;
        wide = scene_width(first, top.size, font);
        wide = under > wide ? under : wide;
    }
    CLAY({.layout = {.sizing = {fit ? CLAY_SIZING_FIXED(wide) : CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        scene_line(first, line(top, font, fg), !fit, 1);
        if (second.length > 0) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.meta.line - pull)},
                             .childAlignment = {.y = CLAY_ALIGN_Y_BOTTOM}}}) {
                scene_line(second, line(BASE.meta, KIT_REGULAR, fg), !fit, 1);
            }
        }
    }
}

static void level_meter(double elapsed);

/* How far the record bar's second line rides up into its first. */
enum { BAR_PULL = 4 };

/* The record bar while recording, INNER wide: Stop, the timer over what a
 * tap and a hold do, and the input level at the right end. While Record is
 * held to discard, the timer, then what holding on and letting go do, both
 * lifted clear of the hold's line along the bar's foot. */
static void recording_face(float inner) {
    double elapsed = now_ms() - S->started;
    uint32_t seconds = elapsed > 0 ? (uint32_t)(elapsed / 1000) : 0;
    Clay_Color fg = tone(KIT_ON_TALLY);
    scene_begin_string();
    clock_text(seconds);
    Clay_String timer = scene_end_string();
    if (has(KIT_HOLDING)) {
        CLAY({.layout = {.padding = {0, 0, 0, 12}}}) {
            two_lines(timer, BASE.label, KIT_BOLD, (Clay_String){0}, fg, true, 0);
        }
        CLAY({.id = CLAY_ID("holding"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                                                  .padding = {0, 0, 0, 14}}}) {
            two_lines(HOLDING, BASE.body, KIT_BOLD, LET_GO, fg, false, BAR_PULL);
        }
        /* It fills from the hold's showing to its end; under reduced
         * motion the track stands empty. */
        foot_line(CLAY_ID("hold-line"), inner - 2 * BASE.bar_pad, BASE.bar_pad, BASE.hold_above, BASE.fuse, fg,
                  true, 0, 1, S->started + S->hold_at, S->hold_for, 0);
        return;
    }
    mark(fg, true);
    two_lines(timer, BASE.label, KIT_BOLD, mode(KIT_INTO) ? ADD_HINT : SEND_HINT, fg, false, BAR_PULL);
    /* The level, in a box at least BASE.touch tall for Discard recording's node. */
    CLAY({.id = CLAY_ID("level"), .layout = {.sizing = {CLAY_SIZING_FIXED(BASE.meter), CLAY_SIZING_FIT(BASE.touch)},
                                            .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        level_meter(elapsed);
    }
}

/* The input level, BASE.meter wide, ELAPSED into the recording. */
static void level_meter(double elapsed) {
    Clay_Color fg = tone(KIT_ON_TALLY);
    float room = BASE.meter;
    if (has(KIT_REDUCED_MOTION)) {
        /* One bar for the level now, which changes in place. */
        float level = peak_at(trace.last);
        CLAY({.id = CLAY_ID("meter"), .layout = {.sizing = {CLAY_SIZING_FIXED(room), CLAY_SIZING_FIXED(12)}},
              .backgroundColor = faded(KIT_ON_TALLY, 0.3f), .cornerRadius = CLAY_CORNER_RADIUS(6)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(room * level), CLAY_SIZING_GROW(0)}},
                  .backgroundColor = fg, .cornerRadius = CLAY_CORNER_RADIUS(6)}) {}
        }
    } else {
        /* The trace: a bar per bucket, the newest at the right, sliding
         * left as time passes. */
        uint32_t bars = (uint32_t)(room / BASE.pitch);
        int64_t now = bucket_at(elapsed);
        double into = elapsed - (double)now * BUCKET_MS;
        float slide = (float)(into / BUCKET_MS) * BASE.pitch;
        CLAY({.id = CLAY_ID("meter"),
              .layout = {.sizing = {CLAY_SIZING_FIXED(room), CLAY_SIZING_FIXED(BASE.trace)}, .childGap = BASE.pitch - BASE.stroke,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
              .clip = {.horizontal = true, .childOffset = {BASE.pitch - slide, 0}}}) {
            for (uint32_t i = 0; i <= bars; i++) {
                int64_t b = now - (int64_t)(bars - i);
                float h = b < 0 ? 0 : 4 + peak_at(b) * (BASE.trace - 4);
                CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.stroke), CLAY_SIZING_FIXED(h)}},
                      .backgroundColor = b < 0 ? faded(KIT_ON_TALLY, 0) : fg,
                      .cornerRadius = CLAY_CORNER_RADIUS(BASE.stroke / 2.0f)}) {}
            }
        }
    }
}

/* Record, INNER wide, in PARENT: a BASE.bar tall pill in the same place and
 * of the same size whatever it shows. At rest, steel, its dot and "Record",
 * over where a recording goes when it joins the note or a test copy;
 * recording, tally (recording_face); while a recording is stored, quiet. */
static void record_bar(float inner, int32_t parent) {
    bool recording = has(KIT_RECORDING), saving = has(KIT_SAVING) && !recording;
    uint32_t action = KIT_ACTION(KIT_DO_RECORD, 0);
    bool pressed = scene_pressed() == action;
    uint32_t back = recording ? KIT_TALLY : saving ? KIT_QUIET : KIT_STEEL;
    bool linked = mode(recording || saving ? KIT_INTO : KIT_LINKED), copy = S->label.length > 0;
    Clay_ElementId id = CLAY_ID("record");
    Clay_String name = recording ? (linked ? CLAY_STRING("Stop recording into the note") : CLAY_STRING("Stop recording"))
                       : saving  ? CLAY_STRING("Saving the recording")
                       : linked  ? CLAY_STRING("Start recording into the note")
                       : copy    ? CLAY_STRING("Start recording into the test copy")
                                 : CLAY_STRING("Start recording");
    scene_node(KIT_ROLE_BUTTON, saving ? KIT_DISABLED : 0, parent, saving ? 0 : action, name, id);
    if (recording && !has(KIT_HOLDING)) {
        /* Holding Record's equivalent for keys and screen readers: a
         * control of its own, named for what it does, over the level and
         * out of a pointer's way, so a tap there still reaches Record. */
        scene_node(KIT_ROLE_BUTTON, KIT_UNTOUCHED, parent, KIT_ACTION(KIT_DO_DROP, 0),
                   CLAY_STRING("Discard recording"), CLAY_ID("level"));
    }
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.bar)},
                     .padding = {BASE.bar_pad, BASE.bar_pad, 0, 0}, .childGap = BASE.mark_gap,
                     .childAlignment = {recording ? CLAY_ALIGN_X_LEFT : CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(back, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.bar / 2)}) {
        if (recording) {
            recording_face(inner);
        } else {
            Clay_Color fg = tone(saving ? KIT_PAPER : KIT_ON_STEEL);
            mark(fg, false);
            /* The hint label picked is its chip's to show. */
            two_lines(saving ? CLAY_STRING("Saving") : CLAY_STRING("Record"), BASE.label, KIT_BOLD,
                      saving ? (Clay_String){0} : linked ? INTO : copy ? INTO_COPY : (Clay_String){0}, fg, true,
                      BAR_PULL);
        }
    }
}

/* Send, at the end of the note box's foot, in GROUP: ringed in rule while
 * the composer is empty, and filled with steel once it holds anything. */
static void send(int32_t group) {
    uint32_t action = KIT_ACTION(KIT_DO_SEND, 0);
    bool ready = has(KIT_HAS_NOTE);
    Clay_ElementId id = CLAY_ID("send");
    scene_node(KIT_ROLE_BUTTON, 0, group, action, CLAY_STRING("Send"), id);
    framed(id, CLAY_SIZING_FIT(BASE.touch), pressed_tone(ready ? KIT_STEEL : KIT_SLIP, scene_pressed() == action),
           ready ? KIT_STEEL : KIT_RULE, CLAY_STRING("Send"), KIT_BOLD, ready ? KIT_ON_STEEL : KIT_QUIET);
}

/* The note box, WIDTH wide, in PARENT: a square slip framed in quiet, or by
 * the focus edge while the note field has the focus, holding the parts the
 * note has, the note field, and its foot, the tools and Send. Once it holds
 * anything it has the open edge. The field follows its text a line at a
 * time, from one line to six, past which the text scrolls inside it; as the
 * dock stands on its foot, the box grows upward. */
static void note_box(float width, int32_t parent) {
    Clay_ElementId box = CLAY_ID("note-box"), note = CLAY_ID("note");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, parent, 0, CLAY_STRING("Note"), box);
    bool focused = has(KIT_TYPING);
    CLAY({.id = box,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.outline, BASE.outline, BASE.outline, BASE.outline + 2},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_SLIP),
          .border = {.color = tone(focused ? KIT_FOCUS : KIT_QUIET),
                     .width = CLAY_BORDER_OUTSIDE(focused ? BASE.focus_edge : BASE.outline)}}) {
        if (has(KIT_HAS_NOTE)) {
            edge(KIT_CANARY, BASE.edge, focused ? KIT_FOCUS : KIT_KEY);
        }
        parts(width - 2 * (BASE.outline + BASE.box_pad), group);
        float field = scene_fit(KIT_FIELD_NOTE, BASE.note, BASE.note_most);
        scene_field(KIT_FIELD_NOTE, group, CLAY_STRING("Note"), note);
        CLAY({.id = note, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(field)}}}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {0, 5, 0, 0},
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            tool(KIT_DO_LINK, KIT_ICON_LINK, CLAY_STRING("Link recordings to this note"), true, mode(KIT_LINKED),
                 group, CLAY_ID("tool-link"));
            tool(KIT_DO_PHOTO, KIT_ICON_PHOTO, CLAY_STRING("Add photos"), false, false, group, CLAY_ID("tool-photo"));
            tool(KIT_DO_CAMERA, KIT_ICON_CAMERA, CLAY_STRING("Take a photo"), false, false, group,
                 CLAY_ID("tool-camera"));
            /* Discard draft, half a target apart from the tools that add
             * and far from Send, which every note taps: offered while the
             * composer holds something and no recording runs or is saved. */
            if (has(KIT_HAS_NOTE) && !has(KIT_RECORDING | KIT_SAVING)) {
                CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.touch / 2)}}}) {}
                tool(KIT_DO_EMPTY, KIT_ICON_BIN, CLAY_STRING("Discard draft"), false, false, group,
                     CLAY_ID("tool-empty"));
            }
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0)}}}) {}
            send(group);
        }
    }
}

static uint32_t queue_count(void) { return S->queue_count < KIT_QUEUE ? S->queue_count : KIT_QUEUE; }

/* A queue entry failed: it is sent again only by Retry, and only while the
 * service may yet take it (KIT_QUEUE_FAILED). */
static bool failed(uint32_t st) { return st == KIT_QUEUE_FAILED || st == KIT_QUEUE_REFUSED; }

/* How many queue entries are in state ST. */
static uint32_t count_of(uint32_t st) {
    uint32_t n = 0;
    for (uint32_t i = 0; i < queue_count(); i++) {
        n += S->queue[i].state == st;
    }
    return n;
}

static uint32_t failed_count(void) { return count_of(KIT_QUEUE_FAILED) + count_of(KIT_QUEUE_REFUSED); }

/* What the notice slot holds: the receipt while Undo is offered, else,
 * while the service refuses this version of the app, that it needs an
 * update, else what the app has just said, else the failed captures'
 * notice while any capture has failed, else what the app said earlier,
 * else, while an update is ready and no recording runs or is saved, the
 * update's notice, else, while the service cannot be reached, the offline
 * notice; or none. What the app says is what the screen does not show
 * otherwise, an error or work under way. The refusal comes after the
 * receipt, which lasts only the Undo window and answers what was just
 * done, and before the rest: the update it asks for is what lets the list,
 * the labels and Discard work again, and captures failed or queued stay
 * through it. A failed capture waits until Retry or Discard, which may be
 * days, so what was just said comes before it, to be seen at all, and
 * gives way to it once it is no longer just said (KIT_JUST_SAID): however
 * much the app says, the failed notice is back a few seconds after the
 * last of it. */
enum { NO_NOTICE, RECEIPT, REFUSED, FAILED, SAID, UPDATE, OFFLINE };

static uint32_t notice_kind(void) {
    bool said = S->status.length > 0;
    return has(KIT_UNDO) ? RECEIPT : has(KIT_REFUSED) ? REFUSED : said && has(KIT_JUST_SAID) ? SAID
           : failed_count() > 0 ? FAILED : said ? SAID
           : has(KIT_UPDATE) && !has(KIT_RECORDING | KIT_SAVING) ? UPDATE
           : has(KIT_OFFLINE) ? OFFLINE : NO_NOTICE;
}

/* The notice of KIND's button, on its BACK fill in INK: Undo, over the
 * receipt's line, Retry or Update. */
static void buttons(uint32_t kind, uint32_t back, uint32_t ink, float width, int32_t group) {
    bool update = kind == UPDATE || kind == REFUSED;
    uint32_t action = KIT_ACTION(kind == RECEIPT ? KIT_DO_UNDO : update ? KIT_DO_UPDATE : KIT_DO_RETRY, 0);
    Clay_String label = kind == RECEIPT ? CLAY_STRING("Undo") : update ? CLAY_STRING("Update") : CLAY_STRING("Retry");
    Clay_ElementId button = kind == RECEIPT ? CLAY_ID("undo") : update ? CLAY_ID("update") : CLAY_ID("retry");
    scene_node(KIT_ROLE_BUTTON, 0, group, action, label, button);
    framed(button, CLAY_SIZING_FIT(0), faded(back, scene_pressed() == action ? 0.8f : 1), ink, label, KIT_BOLD, ink);
    if (kind == RECEIPT) {
        /* As long as the Undo window has left; whole under reduced motion,
         * until the receipt leaves. */
        foot_line(CLAY_ID("receipt-line"), width - 2 * BASE.slip_margin, 0, 0, BASE.receipt_line, tone(ink), false,
                  1, 0, S->undo_at, S->undo_for, 1);
    }
}

/* The notice slot, WIDTH wide, just above the dock, inset as slips are,
 * holding one notice: BASE.notice tall, saying what happened, in ink, or
 * in tally for failed captures and errors; or the offline notice, a thin
 * ink one. The receipt names what was sent in bold over what it held and
 * where it went, with Undo, and a line along its foot in paper that
 * shortens as the Undo window runs out; the failed captures' notice has
 * one Retry for every failed capture, while any may yet go, and else says
 * they cannot be sent and where to discard them; the update's says it is
 * ready and loads by itself at a pause, with Update, which loads it now.
 * The refusal says an update is needed: while a recording runs or is
 * saved, that it loads when the recording stops; while the update is
 * looked for or applied, that it is under way; else that this version is
 * out of date, with Update, which looks for it and loads it as soon as it
 * is ready. Each is text in GROUP for a screen reader. */
static void notice(float width, int32_t group) {
    uint32_t kind = notice_kind(), n = failed_count();
    bool retry = kind == FAILED && count_of(KIT_QUEUE_FAILED) > 0;
    bool waits = has(KIT_RECORDING | KIT_SAVING);
    if (kind == NO_NOTICE) {
        return;
    }
    Clay_String title = kind == OFFLINE ? CLAY_STRING("Offline. Notes wait on this phone.")
                        : kind == UPDATE ? CLAY_STRING("Update ready")
                        : kind == REFUSED ? CLAY_STRING("Update needed")
                        : kind == RECEIPT ? text_of(S->receipt) : text_of(S->status);
    Clay_String then = kind == RECEIPT ? text_of(S->receipt_meta)
                       : kind == UPDATE ? CLAY_STRING("Loads when you pause") : (Clay_String){0};
    if (kind == REFUSED) {
        then = waits ? CLAY_STRING("Loads when you stop recording")
               : has(KIT_UPDATING) ? CLAY_STRING("Updating now") : CLAY_STRING("This version is out of date");
    }
    bool offered = kind == RECEIPT || kind == UPDATE || retry || (kind == REFUSED && !waits && !has(KIT_UPDATING));
    if (kind == FAILED) {
        scene_begin_string();
        append_count(n, retry ? CLAY_STRING("note not sent") : CLAY_STRING("note cannot be sent"),
                     retry ? CLAY_STRING("notes not sent") : CLAY_STRING("notes cannot be sent"));
        title = scene_end_string();
        then = retry ? (n == 1 ? CLAY_STRING("Tap Retry to send it") : CLAY_STRING("Tap Retry to send them"))
                     : (n == 1 ? CLAY_STRING("Open it to discard it") : CLAY_STRING("Open them to discard them"));
    }
    scene_begin_string();
    scene_append_text(title);
    if (then.length > 0) {
        scene_append_text(CLAY_STRING(". "));
        scene_append_text(then);
    }
    Clay_ElementId id = CLAY_ID("notice");
    scene_node(KIT_ROLE_TEXT, 0, group, 0, scene_end_string(), id);
    uint32_t back = kind == FAILED || (kind == SAID && S->status_error) ? KIT_TALLY : KIT_INK;
    uint32_t ink = back == KIT_TALLY ? KIT_ON_TALLY : KIT_PAPER;
    Clay_Color fg = tone(ink);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.slip_margin, BASE.slip_margin, 0, BASE.notice_gap}}}) {
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(kind == OFFLINE ? BASE.band : BASE.notice)},
                                   .padding = {BASE.slip_pad, BASE.slip_pad, 0, 0}, .childGap = BASE.slip_pad,
                                   .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = tone(back)}) {
            if (kind == SAID || kind == OFFLINE) {
                scene_line(title, line(BASE.meta, KIT_REGULAR, fg), true, kind == SAID ? 2 : 1);
            } else {
                two_lines(title, BASE.body, KIT_BOLD, then, fg, false, 0);
                if (offered) {
                    buttons(kind, back, ink, width, group);
                }
            }
        }
    }
}

/* The dock, WIDTH wide, as tall as what it holds: the notice slot, its top
 * edge, a test copy's band or a rule, then within the dock's padding the
 * note box, the hint labels and the record bar; held at the bottom of the
 * viewport, within reach of a thumb, whatever the scroll, and on the
 * keyboard while it is up, where the system bar leaves its foot less
 * padding. */
static void dock(float width) {
    Clay_ElementId id = CLAY_ID("dock");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_OVER, -1, 0, CLAY_STRING("Capture"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIT(0)}, .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_PAPER)}) {
        notice(width, group);
        if (S->label.length > 0) {
            Clay_ElementId band = CLAY_ID("band");
            Clay_String label = text_of(S->label);
            scene_node(KIT_ROLE_TEXT, 0, group, 0, label, band);
            CLAY({.id = band, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.band)},
                                         .padding = {BASE.pad, BASE.pad, 0, 0},
                                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = tone(KIT_AMBER)}) {
                one_line(label, line(BASE.body, KIT_BOLD, tone(KIT_ON_AMBER)), true);
            }
        } else {
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(1)}}, .backgroundColor = tone(KIT_RULE)}) {}
        }
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIT(0)},
                         .padding = {BASE.dock_top, BASE.dock_top, BASE.dock_top,
                                     has(KIT_KEYBOARD) ? BASE.dock_raised : BASE.dock_bottom},
                         .childGap = BASE.dock_gap, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            note_box(width - 2 * BASE.dock_top, group);
            destinations(group);
            record_bar(width - 2 * BASE.dock_top, group);
        }
    }
}

/* The lists ------------------------------------------------------------ */

static void heading(Clay_String title, Clay_ElementId id) {
    scene_node(KIT_ROLE_HEADING, 0, -1, 0, title, id);
    CLAY({.id = id}) {
        CLAY_TEXT(title, words(BASE.head, KIT_BOLD, tone(KIT_INK)));
    }
}

/* A heading over a run of the pile's slips, a day's or the queue's, TITLE in
 * bold quiet META, GAP more below what it follows; a heading in the mirror,
 * in PARENT. */
static void pile_heading(Clay_String title, uint16_t gap, int32_t parent, Clay_ElementId id) {
    scene_node(KIT_ROLE_HEADING, 0, parent, 0, title, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.day + gap)},
                               .padding = {BASE.pad - BASE.slip_margin, 0, 2 + gap, 0}}}) {
        CLAY_TEXT(title, words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
    }
}

/* The frame of a row of the pile, ID: a slip, filled, or a row lying flat on
 * the page; tinted while PRESSED. Its text starts on the page's margin,
 * after the edge its content draws. */
SHARED static Clay_ElementDeclaration slip_frame(Clay_ElementId id, bool slip, bool pressed) {
    return (Clay_ElementDeclaration){
        .id = id,
        .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                   .padding = {BASE.pad - BASE.slip_margin, BASE.slip_pad, BASE.slip_pad, BASE.slip_pad},
                   .childGap = 4, .layoutDirection = CLAY_TOP_TO_BOTTOM},
        .backgroundColor = slip ? pressed_tone(KIT_SLIP, pressed) : faded(KIT_RULE, pressed ? 0.6f : 0)};
}

/* A row's text, in ink or QUIET: on one line when it fits the row, else on
 * two, cut with an ellipsis; with WAVE, on one line after a recording's
 * mark. */
static void slip_text(Clay_String text, bool quiet, bool wave) {
    Clay_TextElementConfig config = line(BASE.body, KIT_REGULAR, tone(quiet ? KIT_QUIET : KIT_INK));
    if (wave) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 7,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            icon(KIT_ICON_WAVE, BASE.small_icon, quiet ? KIT_QUIET : KIT_INK);
            one_line(text, config, true);
        }
        return;
    }
    scene_line(text, config, true, scene_width(text, BASE.body.size, KIT_REGULAR) > width_now - 2 * BASE.pad ? 2 : 1);
}

/* On a meta line: SAID after the mark WHICH, such as a recording's length
 * or a count of photos. */
static void marked(uint32_t which, Clay_String said) {
    CLAY({.layout = {.childGap = 5, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        icon(which, BASE.small_icon, KIT_QUIET);
        CLAY_TEXT(said, CLAY_TEXT_CONFIG({.textColor = tone(KIT_QUIET), .fontSize = BASE.meta.size,
                                          .lineHeight = BASE.meta.line, .wrapMode = CLAY_TEXT_WRAP_NONE}));
    }
}

static void marked_count(uint32_t which, uint32_t n) {
    scene_begin_string();
    scene_append_uint(n);
    marked(which, scene_end_string());
}

/* On a meta line in META's type: "for" the HINT, if any. */
static void for_hint(Clay_String hint, Clay_TextElementConfig meta) {
    if (hint.length > 0) {
        scene_begin_string();
        scene_append_text(CLAY_STRING("for "));
        scene_append_text(hint);
        one_line(scene_end_string(), meta, false);
    }
}

/* A meta line: its items, each cut to what room is left, 16 apart. */
SHARED static Clay_ElementDeclaration meta_row(void) {
    return (Clay_ElementDeclaration){.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 16,
                                                .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}};
}

/* At a meta line's end, a state's WORD in bold ROLE. */
static void state_word(Clay_String word, uint32_t role) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childAlignment = {.x = CLAY_ALIGN_X_RIGHT}}}) {
        CLAY_TEXT(word, words(BASE.meta, KIT_BOLD, tone(role)));
    }
}

/* What a queue entry without text is: "Recording" and its length for one
 * recording, else what it holds. */
static Clay_String queue_what(const kit_queue_row *q) {
    scene_begin_string();
    if (q->recordings == 1 && q->photos == 0) {
        scene_append_text(CLAY_STRING("Recording"));
        if (q->duration >= 0) {
            scene_append(" ", 1);
            clock_text((uint32_t)q->duration);
        }
    } else {
        if (q->recordings > 0) {
            append_count(q->recordings, CLAY_STRING("recording"), CLAY_STRING("recordings"));
        }
        if (q->recordings > 0 && q->photos > 0) {
            scene_append_text(CLAY_STRING(" and "));
        }
        if (q->photos > 0) {
            append_count(q->photos, CLAY_STRING("photo"), CLAY_STRING("photos"));
        }
    }
    return scene_end_string();
}

static const Clay_String FAILED_WORD = CLAY_STRING_CONST("failed");

/* What queue entry Q's first line says: its text's, or what it holds. */
static Clay_String queue_first(const kit_queue_row *q) { return q->what.length > 0 ? text_of(q->what) : queue_what(q); }

/* Queue entry Q as one sentence, for its list item: WHAT, its time, its
 * hint and its state's WORD. */
static Clay_String queue_said(const kit_queue_row *q, Clay_String what, Clay_String word) {
    Clay_String hint = text_of(q->hint);
    scene_begin_string();
    scene_append_text(what);
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(text_of(q->when));
    if (hint.length > 0) {
        scene_append_text(CLAY_STRING(", for "));
        scene_append_text(hint);
    }
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(word);
    return scene_end_string();
}

/* Queue entry Q's meta line: on its slip, WHEN, then what it holds that
 * its first line does not say, "text", its recordings' length and its
 * photos; opened, what it holds, "text" or its recordings and photos
 * counted; then its hint, and its state's WORD in bold ROLE. */
static void queue_meta(const kit_queue_row *q, Clay_String when, Clay_String word, uint32_t role) {
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    bool slip = when.length > 0;
    CLAY(meta_row()) {
        if (slip) {
            one_line(when, meta, false);
        }
        if (!slip || q->what.length > 0) {
            if (q->recordings == 0 && (slip || q->photos == 0)) {
                one_line(CLAY_STRING("text"), meta, false);
            }
            if (q->recordings > 0) {
                if (slip && q->duration >= 0) {
                    scene_begin_string();
                    clock_text((uint32_t)q->duration);
                    marked(KIT_ICON_WAVE, scene_end_string());
                } else {
                    marked_count(KIT_ICON_WAVE, q->recordings);
                }
            }
            if (q->photos > 0) {
                marked_count(KIT_ICON_PHOTO, q->photos);
            }
        }
        for_hint(text_of(q->hint), meta);
        state_word(word, role);
    }
}

SHARED static void open_row(uint32_t i, int32_t list, bool queued);

/* Queue entry I as a slip of LIST: amber edged, and its word, while it waits
 * or is sent; tally edged once it failed, when the whole slip is the
 * control that opens it, and why it failed shows opened. Its text, or what
 * it holds, then its time, what else it holds and its hint. */
static void queue_slip(uint32_t i, int32_t list) {
    if (S->entry == (int32_t)i) {
        open_row(i, list, true);
        return;
    }
    const kit_queue_row *q = &S->queue[i];
    bool fail = failed(q->state);
    uint32_t role = fail ? KIT_TALLY : KIT_AMBER, action = KIT_ACTION(KIT_DO_ENTRY, i);
    Clay_String what = queue_first(q);
    Clay_String word = fail ? FAILED_WORD : q->state == KIT_QUEUE_SENDING ? CLAY_STRING("sending")
                                                                          : CLAY_STRING("waiting");
    Clay_ElementId id = CLAY_IDI("queue-entry", i);
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, queue_said(q, what, word), id);
    if (fail) {
        scene_node(KIT_ROLE_BUTTON, KIT_COLLAPSED, item, action, what, id);
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.slip_margin, BASE.slip_margin, 0, BASE.slip_gap}}}) {
        CLAY(slip_frame(id, true, fail && scene_pressed() == action)) {
            edge(role, BASE.edge, KIT_KEY);
            slip_text(what, false, q->what.length == 0 && q->recordings == 1 && q->photos == 0);
            queue_meta(q, text_of(q->when), word, role);
        }
    }
}

/* The captures not yet received, at the top of the pile under their
 * heading, each a slip, or the failed one opened across the screen; a day's
 * heading after them lies as far from their last as from a row. */
static void waiting(void) {
    Clay_String title = CLAY_STRING("Waiting to upload");
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {0, 0, 0, BASE.day_gap - BASE.slip_gap}, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.slip_margin, 0, 0, 0}}}) {
            pile_heading(title, 0, -1, CLAY_ID("waiting"));
        }
        Clay_ElementId id = CLAY_ID("queue");
        int32_t list = scene_node(KIT_ROLE_LIST, 0, -1, 0, title, id);
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                                   .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            for (uint32_t i = 0; i < queue_count(); i++) {
                queue_slip(i, list);
            }
        }
    }
}

/* A state's edge: canary while open, copper while archived, set aside,
 * quiet once discarded and steel once filed or done. */
static uint32_t state_mark(Clay_String st) {
    if (st.length == 4 && __builtin_memcmp(st.chars, "open", 4) == 0) {
        return KIT_CANARY;
    }
    if (st.length == 8 && __builtin_memcmp(st.chars, "archived", 8) == 0) {
        return KIT_COPPER;
    }
    if (st.length == 9 && __builtin_memcmp(st.chars, "discarded", 9) == 0) {
        return KIT_QUIET;
    }
    return KIT_STEEL;
}

/* What a recent row says first: its first line, or what stands in for it. */
static Clay_String first_of(const kit_recent_row *r, bool *placeholder) {
    Clay_String first = text_of(r->text);
    *placeholder = first.length == 0;
    if (*placeholder) {
        first = r->transcript == KIT_TRANSCRIPT_PENDING  ? CLAY_STRING("Transcribing")
                : r->transcript == KIT_TRANSCRIPT_FAILED ? CLAY_STRING("Recording, not transcribed")
                : r->photos == 1                         ? CLAY_STRING("(photo)")
                : r->photos > 1                          ? (Clay_String){0}
                : r->recordings > 0                      ? CLAY_STRING("(no speech)")
                                                         : CLAY_STRING("(empty)");
    }
    if (first.length == 0) {
        scene_begin_string();
        scene_append("(", 1);
        append_count(r->photos, CLAY_STRING("photo"), CLAY_STRING("photos"));
        scene_append(")", 1);
        first = scene_end_string();
    }
    return first;
}

/* A row's details as one sentence, for its list item: WHEN, then its
 * source, what it holds, hint, state, targets and note. */
static Clay_String details_said(const kit_recent_row *r, Clay_String when) {
    Clay_String parts[] = {when, text_of(r->source), text_of(r->duration), text_of(r->hint), text_of(r->state)};
    Clay_String targets = text_of(r->targets), note = text_of(r->note);
    scene_begin_string();
    bool any = false;
    for (uint32_t p = 0; p < sizeof parts / sizeof parts[0]; p++) {
        if (p == 2 && r->recordings > 0) {
            scene_append_text(any ? CLAY_STRING(", ") : CLAY_STRING(""));
            append_count(r->recordings, CLAY_STRING("recording"), CLAY_STRING("recordings"));
            any = true;
            if (parts[p].length > 0) {
                scene_append(" ", 1);
                scene_append_text(parts[p]);
            }
            continue;
        }
        if (p == 3 && r->photos > 0) {
            scene_append_text(any ? CLAY_STRING(", ") : CLAY_STRING(""));
            append_count(r->photos, CLAY_STRING("photo"), CLAY_STRING("photos"));
            any = true;
        }
        if (parts[p].length > 0) {
            if (any) {
                scene_append_text(CLAY_STRING(", "));
            }
            if (p == 3) {
                scene_append_text(CLAY_STRING("for "));
            }
            scene_append_text(parts[p]);
            any = true;
        }
    }
    if (targets.length > 0) {
        scene_append_text(CLAY_STRING(", to "));
        scene_append_text(targets);
    }
    if (note.length > 0) {
        scene_append_text(CLAY_STRING(". "));
        scene_append_text(note);
    }
    return scene_end_string();
}

static Clay_String targets_said(const kit_recent_row *r);

/* The meta line: the time when WHEN is given, a folded row's, then what the
 * note holds, its source, or its recordings, their lengths on a folded row
 * and their count opened, and its photos' count, and its hint, and
 * its state at the end, but for a folded row's open while open notes alone
 * are listed, which its slip says. */
static void meta_line(const kit_recent_row *r, Clay_String when) {
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    Clay_String source = text_of(r->source), duration = text_of(r->duration), st = text_of(r->state);
    CLAY(meta_row()) {
        if (when.length > 0) {
            one_line(when, meta, false);
        }
        if (r->recordings == 0 && r->photos == 0) {
            scene_begin_string();
            scene_append_text(source);
            if (duration.length > 0) {
                scene_append(" ", 1);
                scene_append_text(duration);
            }
            one_line(scene_end_string(), meta, false);
        } else {
            if (source.length > 0) {
                one_line(source, meta, false);
            }
            if (r->recordings > 0) {
                if (duration.length > 0 && when.length > 0) {
                    marked(KIT_ICON_WAVE, duration);
                } else {
                    marked_count(KIT_ICON_WAVE, r->recordings);
                }
            }
            if (r->photos > 0) {
                marked_count(KIT_ICON_PHOTO, r->photos);
            }
        }
        for_hint(text_of(r->hint), meta);
        if (when.length == 0 || state_mark(st) != KIT_CANARY || has(KIT_SHOW_HANDLED)) {
            state_word(st, KIT_INK);
        }
    }
}

static Clay_String targets_said(const kit_recent_row *r) {
    scene_begin_string();
    scene_append_text(CLAY_STRING("to "));
    scene_append_text(text_of(r->targets));
    return scene_end_string();
}

/* A row folded: an open note a slip with the open edge, a handled one lying
 * flat with its state's edge and a rule along its foot. Its text on one
 * line or two, its meta line, and on a handled row where it went, or its
 * triage note, on a line of its own. The whole row is the control that
 * opens it. */
static void folded_row(uint32_t i, int32_t list) {
    const kit_recent_row *r = &S->recent[i];
    bool placeholder;
    Clay_String first = first_of(r, &placeholder), when = text_of(r->when), note = text_of(r->note);
    uint32_t mark = state_mark(text_of(r->state));
    bool open = mark == KIT_CANARY;
    Clay_ElementId id = CLAY_IDI("recent-item", item_of(i));
    scene_begin_string();
    if (r->day.length > 0) {
        scene_append_text(text_of(r->day));
        scene_append_text(CLAY_STRING(", "));
    }
    scene_append_text(when);
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, details_said(r, scene_end_string()), id);
    scene_position(item, S->recent_first + i + 1);
    uint32_t action = KIT_ACTION(KIT_DO_EXPAND, i);
    scene_node(KIT_ROLE_BUTTON, KIT_COLLAPSED, item, action, first, id);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 0, open ? BASE.slip_gap : 0}}}) {
        CLAY(slip_frame(id, open, scene_pressed() == action)) {
            edge(mark, BASE.edge, KIT_KEY);
            slip_text(first, placeholder, placeholder && r->transcript == KIT_TRANSCRIPT_FAILED);
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 2,
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                meta_line(r, when);
                if (!open && (r->targets.length > 0 || note.length > 0)) {
                    Clay_String targets = r->targets.length > 0 ? targets_said(r) : (Clay_String){0};
                    scene_begin_string();
                    scene_append_text(targets);
                    if (targets.length > 0 && note.length > 0) {
                        scene_append_text(CLAY_STRING(". "));
                    }
                    scene_append_text(note);
                    one_line(scene_end_string(), line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)), true);
                }
            }
            if (!open) {
                CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width_now - 2 * BASE.slip_margin - BASE.edge),
                                            CLAY_SIZING_FIXED(1)}},
                      .backgroundColor = tone(KIT_RULE),
                      .floating = {.attachTo = CLAY_ATTACH_TO_PARENT, .offset = {BASE.edge, 0},
                                   .attachPoints = {.element = CLAY_ATTACH_POINT_LEFT_BOTTOM,
                                                    .parent = CLAY_ATTACH_POINT_LEFT_BOTTOM}}}) {}
            }
        }
    }
}

static bool blank(char c) { return c == ' ' || c == '\n' || c == '\r' || c == '\t'; }

/* LENGTH bytes of a paragraph at CHARS, wrapped to ROOM in CONFIG's type.
 * Layout breaks lines only at spaces, so a word wider than ROOM, such as a
 * link, would widen every line of its paragraph: it takes a line of its
 * own, cut to fit, and the words around it wrap as usual. */
static void paragraph(const char *chars, uint32_t length, Clay_TextElementConfig config, float room) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        uint32_t from = 0, at = 0;
        while (at < length) {
            uint32_t end = at;
            while (end < length && !blank(chars[end])) {
                end++;
            }
            /* Under LONG_WORD bytes no word of the type scale outgrows a line. */
            if (end - at >= LONG_WORD && scene_width(scene_string(chars + at, end - at), config.fontSize,
                                                     config.fontId) > room) {
                uint32_t before = at;
                while (before > from && blank(chars[before - 1])) {
                    before--;
                }
                if (before > from) {
                    CLAY_TEXT(scene_string(chars + from, before - from), Clay__StoreTextElementConfig(config));
                }
                one_line(scene_string(chars + at, end - at), config, true);
                while (end < length && blank(chars[end])) {
                    end++;
                }
                from = end;
            }
            at = end < length ? end + 1 : end;
        }
        if (from < length) {
            CLAY_TEXT(scene_string(chars + from, length - from), Clay__StoreTextElementConfig(config));
        }
    }
}

/* The opened row's texts wrapped so far, which number their nodes. */
static uint32_t texts_wrapped;

/* TEXT wrapped to ROOM in CONFIG's type, in paragraphs split at blank
 * lines, GAP apart; a single line break stays inside its paragraph. It is
 * a node of ITEM, which a reader can select, named NAME. */
static void wrapped(Clay_String text, Clay_TextElementConfig config, float room, uint16_t gap, int32_t item,
                    Clay_String name) {
    const char *at = text.chars, *end = text.chars + text.length;
    Clay_ElementId id = CLAY_IDI("wrapped", texts_wrapped++);
    scene_node(KIT_ROLE_TEXT, KIT_SELECTABLE, item, 0, name, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = gap,
                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        while (at < end) {
            while (at < end && blank(*at)) {
                at++;
            }
            const char *stop = at;
            while (stop < end && !(stop[0] == '\n' && stop + 1 < end && (stop[1] == '\n' || stop[1] == '\r'))) {
                stop++;
            }
            const char *last = stop;
            while (last > at && blank(last[-1])) {
                last--;
            }
            if (last > at) {
                paragraph(at, (uint32_t)(last - at), config, room);
            }
            at = stop;
        }
    }
}

/* What an opened note's recording says when the service could not
 * transcribe it. */
static const Clay_String NOT_TRANSCRIBED = CLAY_STRING_CONST("Not transcribed. The recording is kept.");

/* Recording K of the opened note's COUNT: its label, numbered when there
 * are several, "Recording 2 of 3, 0:42", over its transcript whole, or
 * what stands in for it; or, UNSENT, as the service never had it to
 * transcribe, its label alone. */
static void transcript(uint32_t k, uint32_t count, int32_t item, float room, bool unsent) {
    const kit_recording *r = &S->recordings[k];
    Clay_String text = text_of(r->transcript);
    scene_begin_string();
    scene_append_text(CLAY_STRING("Recording"));
    if (count > 1) {
        scene_append(" ", 1);
        scene_append_uint(k + 1);
        scene_append_text(CLAY_STRING(" of "));
        scene_append_uint(count);
    }
    if (r->duration >= 0) {
        scene_append_text(CLAY_STRING(", "));
        clock_text((uint32_t)r->duration);
    }
    Clay_String head = scene_end_string();
    bool failed = text.length == 0 && r->state == KIT_TRANSCRIPT_FAILED;
    Clay_String stand_in = text.length > 0 || unsent               ? (Clay_String){0}
                           : failed                               ? NOT_TRANSCRIBED
                           : r->state == KIT_TRANSCRIPT_PENDING ? CLAY_STRING("(transcribing)")
                                                                : CLAY_STRING("(no transcript)");
    Clay_ElementId head_id = CLAY_IDI("recording-head", k), text_id = CLAY_IDI("recording-text", k);
    scene_node(KIT_ROLE_TEXT, 0, item, 0, head, head_id);
    if (stand_in.length > 0) {
        scene_node(KIT_ROLE_TEXT, 0, item, 0, stand_in, text_id);
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 4,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.id = head_id, .layout = {.childGap = 7, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            icon(KIT_ICON_WAVE, BASE.small_icon, KIT_QUIET);
            CLAY_TEXT(head, words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
        }
        CLAY({.id = text_id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
            if (stand_in.length > 0) {
                CLAY_TEXT(stand_in, words(failed ? BASE.meta : BASE.body, failed ? KIT_BOLD : KIT_REGULAR, tone(failed ? KIT_TALLY : KIT_QUIET)));
            } else if (text.length > 0) {
                wrapped(text, line(BASE.read, KIT_REGULAR, tone(KIT_INK)), room, 12, item, text);
            }
        }
    }
}

enum { PHOTO_GAP = 4 };

/* The opened row I's COUNT photos, square-cornered and uncropped, each the
 * control that shows it full screen: one as wide as ROOM, more in two
 * columns PHOTO_GAP apart, each photo under the shorter column. */

static void photo_columns(uint32_t i, uint32_t count, int32_t item, float room) {
    uint32_t columns = count > 1 ? 2 : 1;
    float side = (room - (columns - 1) * PHOTO_GAP) / columns, tall[2] = {0, 0}, h[KIT_PHOTOS];
    uint8_t column[KIT_PHOTOS];
    for (uint32_t k = 0; k < count; k++) {
        h[k] = side * (S->photo_shapes[k] ? S->photo_shapes[k] / 1024.0f : 1);
        column[k] = tall[1] < tall[0];
        tall[column[k]] += h[k] + PHOTO_GAP;
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = PHOTO_GAP,
                     .padding = {0, 0, 2, 2}}}) {
        for (uint32_t c = 0; c < columns; c++) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIT(0)}, .childGap = PHOTO_GAP,
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                for (uint32_t k = 0; k < count; k++) {
                    if (column[k] != c) {
                        continue;
                    }
                    uint32_t action = KIT_ACTION_AT(KIT_DO_VIEW, i, k);
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("Photo "));
                    scene_append_uint(k + 1);
                    scene_append_text(CLAY_STRING(" of "));
                    scene_append_uint(count);
                    Clay_ElementId id = CLAY_IDI("recent-photo", k);
                    scene_node(KIT_ROLE_BUTTON, 0, item, action, scene_end_string(), id);
                    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIXED(h[k])}}}) {
                        scene_image(S->photos[k], side, h[k], 0, tone(KIT_RULE));
                        if (scene_pressed() == action) {
                            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIXED(h[k])}},
                                  .border = {.color = tone(KIT_INK), .width = CLAY_BORDER_OUTSIDE(3)},
                                  .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {}
                        }
                    }
                }
            }
        }
    }
}

/* An outlined pill of the foot row GROUP, named NAME and saying LABEL,
 * that does ACTION. */
SHARED static void foot_pill(int32_t group, uint32_t action, Clay_String name, Clay_String label, Clay_ElementId id) {
    scene_node(KIT_ROLE_BUTTON, 0, group, action, name, id);
    framed(id, CLAY_SIZING_FIT(BASE.touch), pressed_tone(KIT_SLIP, scene_pressed() == action), KIT_QUIET, label,
           KIT_BOLD, KIT_INK);
}

/* The opened row I's foot row, BASE.touch tall under 8 more above it:
 * what it offers to change, at the left, Archive for any open note, or
 * Unarchive for an archived one, then Discard for this device's open note
 * or a failed QUEUED one, Restore for one this device discarded, or for a
 * note sent from elsewhere why it offers neither; and Close, filled with
 * ink, at the right. */
static void note_actions(uint32_t i, int32_t item, bool queued) {
    Clay_ElementId row = CLAY_ID("note-actions");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, item, 0, CLAY_STRING("Actions"), row);
    uint32_t offer = queued ? KIT_OFFER_DISCARD : S->offer;
    CLAY({.id = row, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 8, 0},
                                .childGap = BASE.chip_gap, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        bool back = offer == KIT_OFFER_UNARCHIVE;
        if (back || (!queued && (offer == KIT_OFFER_DISCARD || offer == KIT_OFFER_ELSEWHERE))) {
            foot_pill(group, KIT_ACTION(back ? KIT_DO_UNARCHIVE_NOTE : KIT_DO_ARCHIVE_NOTE, i),
                      back ? CLAY_STRING("Unarchive this note") : CLAY_STRING("Archive this note"),
                      back ? CLAY_STRING("Unarchive") : CLAY_STRING("Archive"), CLAY_IDI("archive-note", back));
        }
        if (offer == KIT_OFFER_DISCARD || offer == KIT_OFFER_RESTORE) {
            bool restore = offer == KIT_OFFER_RESTORE;
            foot_pill(group,
                      KIT_ACTION(restore ? KIT_DO_RESTORE_NOTE : queued ? KIT_DO_DISCARD : KIT_DO_DISCARD_NOTE, i),
                      restore ? CLAY_STRING("Restore this note") : CLAY_STRING("Discard this note"),
                      restore ? CLAY_STRING("Restore") : CLAY_STRING("Discard"),
                      restore ? CLAY_ID("restore-note") : CLAY_ID("discard-note"));
        } else if (offer == KIT_OFFER_ELSEWHERE) {
            Clay_String said = CLAY_STRING("Sent from another device");
            Clay_ElementId id = CLAY_ID("elsewhere");
            scene_node(KIT_ROLE_TEXT, 0, group, 0, said, id);
            CLAY({.id = id}) {
                CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
            }
        }
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0)}, .childAlignment = {.x = CLAY_ALIGN_X_RIGHT}}}) {
            uint32_t action = KIT_ACTION_AT(queued ? KIT_DO_ENTRY : KIT_DO_EXPAND, i, 1);
            Clay_ElementId id = CLAY_ID("close-note");
            scene_node(KIT_ROLE_BUTTON, 0, group, action, CLAY_STRING("Close"), id);
            framed(id, CLAY_SIZING_FIT(BASE.touch), scene_pressed() == action ? faded(KIT_INK, 0.8f) : tone(KIT_INK),
                   KIT_INK, CLAY_STRING("Close"), KIT_BOLD, KIT_PAPER);
        }
    }
}

/* A row opened, recent row I of LIST, or with QUEUED the failed queue
 * entry I: a square slip across the screen, pulled out of the list, its
 * state's edge down its left, tally for the queued entry. Its head, the
 * date and time in full and Close's cross, is the control that folds it
 * again. Under it, in the reading type, the note's whole text, each
 * recording's transcript and the photos; then its details, wrapped, why a
 * queued entry failed, and the foot row. The text, each transcript, and
 * the targets, the triage note and why it failed can be selected; the
 * targets' and the note's nodes name nothing, as the item's name says
 * them. It is kept out of line, as the sections' layout it would join is
 * large enough that it costs the module a kilobyte there. */
SHARED static void open_row(uint32_t i, int32_t list, bool queued) {
    const kit_recent_row *r = queued ? NULL : &S->recent[i];
    const kit_queue_row *q = queued ? &S->queue[i] : NULL;
    bool placeholder;
    Clay_String first = queued ? queue_first(q) : first_of(r, &placeholder), stamp = text_of(S->stamp);
    Clay_String body = text_of(S->body), when = stamp.length ? stamp : text_of(queued ? q->when : r->when);
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    float room = width_now - BASE.open_edge - BASE.edge_gap - BASE.slip_right;
    Clay_ElementId id = queued ? CLAY_IDI("queue-entry", i) : CLAY_IDI("recent-item", item_of(i));
    Clay_ElementId head = queued ? CLAY_IDI("queue-head", i) : CLAY_IDI("recent-head", item_of(i));
    Clay_ElementId text = queued ? CLAY_IDI("queue-body", i) : CLAY_IDI("recent-body", item_of(i));
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, queued ? queue_said(q, first, FAILED_WORD) : details_said(r, when),
                              id);
    uint32_t action = KIT_ACTION(queued ? KIT_DO_ENTRY : KIT_DO_EXPAND, i);
    if (!queued) {
        scene_position(item, S->recent_first + i + 1);
    }
    scene_node(KIT_ROLE_BUTTON, KIT_EXPANDED, item, action, first, head);
    bool pressed = scene_pressed() == action;
    uint32_t recordings = S->recording_count < KIT_RECORDINGS ? S->recording_count : KIT_RECORDINGS;
    uint32_t photos = S->photo_count < KIT_PHOTOS ? S->photo_count : KIT_PHOTOS;
    Clay_String stand_in = S->body_state == KIT_BODY_LOADING  ? CLAY_STRING("(loading)")
                           : S->body_state == KIT_BODY_FAILED ? CLAY_STRING("(could not load the whole note)")
                           : body.length == 0 && recordings == 0 && photos == 0 ? first
                                                                                : (Clay_String){0};
    if (stand_in.length > 0) {
        scene_node(KIT_ROLE_TEXT, 0, item, 0, stand_in, text);
    }
    texts_wrapped = 0;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 6, 8}}}) {
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                                   .padding = {BASE.open_edge + BASE.edge_gap, BASE.slip_right, 0, 14},
                                   .layoutDirection = CLAY_TOP_TO_BOTTOM},
              .backgroundColor = tone(KIT_SLIP)}) {
            edge(queued ? KIT_TALLY : state_mark(text_of(r->state)), BASE.open_edge, KIT_KEY);
            CLAY({.id = head, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.open_head)},
                                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_SLIP, 0)}) {
                one_line(when, line(BASE.body, KIT_BOLD, tone(KIT_INK)), true);
                icon(KIT_ICON_REMOVE, BASE.icon, KIT_INK);
            }
            CLAY({.id = text, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                                         .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                if (stand_in.length > 0) {
                    CLAY_TEXT(stand_in, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
                } else {
                    if (body.length > 0) {
                        wrapped(body, line(BASE.read, KIT_REGULAR, tone(KIT_INK)), room, 12, item, body);
                    }
                    for (uint32_t k = 0; k < recordings; k++) {
                        transcript(k, recordings, item, room, queued);
                    }
                    if (photos > 0) {
                        photo_columns(i, photos, item, room);
                    }
                }
                if (S->body_state == KIT_BODY_CUT) {
                    CLAY_TEXT(CLAY_STRING("(the rest is too long to show here)"),
                              words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
                }
            }
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 16, 0},
                             .childGap = 2, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                if (queued) {
                    Clay_String why = text_of(q->error);
                    queue_meta(q, (Clay_String){0}, FAILED_WORD, KIT_TALLY);
                    if (why.length > 0) {
                        wrapped(why, line(BASE.meta, KIT_BOLD, tone(KIT_TALLY)), room, 4, item, why);
                    }
                } else {
                    Clay_String note = text_of(r->note);
                    meta_line(r, (Clay_String){0});
                    if (r->targets.length > 0) {
                        wrapped(targets_said(r), meta, room, 4, item, (Clay_String){0});
                    }
                    if (note.length > 0) {
                        wrapped(note, meta, room, 4, item, (Clay_String){0});
                    }
                }
                note_actions(i, item, queued);
            }
        }
    }
}

/* After the rows: Show older items while the last page was full. */
static void older(void) {
    if (!has(KIT_MORE)) {
        return;
    }
    bool loading = has(KIT_LOADING_OLDER);
    uint32_t action = loading ? 0 : KIT_ACTION(KIT_DO_OLDER, 0);
    bool pressed = action != 0 && scene_pressed() == action;
    Clay_String label = loading ? CLAY_STRING("Loading older items") : CLAY_STRING("Show older items");
    Clay_ElementId id = CLAY_ID("older");
    scene_node(KIT_ROLE_BUTTON, loading ? KIT_DISABLED : 0, -1, action, label, id);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 12, 0}}}) {
        framed(id, CLAY_SIZING_GROW(0), pressed_tone(KIT_PAPER, pressed), KIT_QUIET, label, KIT_BOLD, KIT_QUIET);
    }
}

static uint32_t recent_count(void) { return S->recent_count < KIT_RECENT ? S->recent_count : KIT_RECENT; }

/* Handled, beside the recent list's heading: a toggle that adds the
 * handled items to the list, which otherwise holds the open ones. */
static void handled_toggle(void) {
    pill(CLAY_STRING("Show handled notes"), CLAY_STRING("Handled"), has(KIT_SHOW_HANDLED), KIT_ROLE_TOGGLE,
         KIT_ACTION(KIT_DO_HANDLED, 0), -1, CLAY_ID("handled"), CLAY_SIZING_FIT(BASE.touch));
}

/* The mark's tray, empty, SIZE wide, centred in a box W by H. */
static void tray_mark(float size, float w, float h) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(w), CLAY_SIZING_FIXED(h)}}}) {
        CLAY({.floating = {.attachTo = CLAY_ATTACH_TO_PARENT,
                           .attachPoints = {.element = CLAY_ATTACH_POINT_CENTER_CENTER,
                                            .parent = CLAY_ATTACH_POINT_CENTER_CENTER}}}) {
            icon(KIT_ICON_TRAY, size, KIT_QUIET);
        }
    }
}

/* What stands in for the open notes when there are none, and nothing
 * waits to upload: until the list loads, that it is loading, cannot be
 * reached or waits for the update the service asks for; with Handled on and handled notes to list, one quiet line over
 * them; else the empty tray, "Nothing waiting", what to do, and what
 * Handled shows, or with Handled on that there are no notes yet. */
static void recent_empty(void) {
    bool loaded = has(KIT_RECENT_LOADED), handled = has(KIT_SHOW_HANDLED);
    Clay_ElementId id = CLAY_ID("recent-empty");
    if (loaded && (S->queue_count > 0 || (S->recent_total > 0 && (!handled || S->open_count > 0)))) {
        return;
    }
    Clay_String nothing = CLAY_STRING("Nothing waiting");
    if (!loaded || S->recent_total > 0) {
        Clay_String said = loaded ? nothing : has(KIT_OFFLINE) ? CLAY_STRING("Unavailable offline")
                           : has(KIT_REFUSED) ? CLAY_STRING("Unavailable until updated") : CLAY_STRING("Loading");
        scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                                   .padding = {BASE.pad, BASE.pad, 0, 12}, .childGap = 10,
                                   .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            if (loaded) {
                tray_mark(BASE.icon, BASE.icon, 11);
            }
            CLAY_TEXT(said, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
        }
        return;
    }
    Clay_String what = CLAY_STRING("Record or type a note. It waits here until it is filed.");
    Clay_String more = handled ? CLAY_STRING("No notes yet.")
                               : CLAY_STRING("Handled shows notes filed, done, discarded or archived.");
    scene_node(KIT_ROLE_HEADING, 0, -1, 0, nothing, CLAY_ID("nothing"));
    scene_begin_string();
    scene_append_text(what);
    scene_append(" ", 1);
    scene_append_text(more);
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, scene_end_string(), id);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.pad, BASE.pad, 20, 8},
                     .childGap = 6, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.layout = {.padding = {0, 0, 0, 8}}}) {
            tray_mark(57.6f, 56, 25);
        }
        CLAY({.id = CLAY_ID("nothing")}) {
            CLAY_TEXT(nothing, words(BASE.head, KIT_BOLD, tone(KIT_INK)));
        }
        CLAY({.id = id, .layout = {.childGap = 6, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            CLAY_TEXT(what, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
            CLAY_TEXT(more, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
        }
    }
}

/* The pile's head: "Recent", how many notes are open, once there are, and
 * Handled, 4 above what follows; then what stands in for an empty list,
 * the captures waiting to upload, and the list its rows' sections fill. */
static void recent_head(void) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {BASE.pad, 12, 0, 0},
                     .childGap = 10, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        heading(CLAY_STRING("Recent"), CLAY_ID("recent-title"));
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 5, 0}}}) {
            if (has(KIT_RECENT_LOADED) && S->open_count > 0) {
                Clay_ElementId id = CLAY_ID("open-count");
                scene_begin_string();
                scene_append_uint(S->open_count);
                scene_append_text(CLAY_STRING(" open"));
                Clay_String said = scene_end_string();
                scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
                CLAY({.id = id}) {
                    CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
                }
            }
        }
        handled_toggle();
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(4)}}}) {}
    recent_empty();
    if (S->queue_count > 0) {
        waiting();
    }
    if (recent_count() > 0) {
        int32_t list = scene_span(KIT_ROLE_LIST, CLAY_STRING("Recent"), CLAY_ID("recent-list"));
        scene_position(list, S->recent_total);
    }
}

/* Row I of the window, open or folded, under its day when it is the first
 * of its day's. */
static void recent_row(uint32_t i) {
    const kit_recent_row *r = &S->recent[i];
    bool open = S->expanded == (int32_t)i;
    if (r->marks & KIT_ROW_DAY) {
        /* Over the opened row, whose section lies across the screen, the
         * heading keeps the inset the folded rows' sections give it. */
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                         .padding = {open ? BASE.slip_margin : 0, 0, 0, 0}}}) {
            pile_heading(text_of(r->day), r->marks & KIT_ROW_AFTER_ROW ? BASE.day_gap : 0, KIT_SPAN,
                         CLAY_IDI("day", item_of(i)));
        }
    }
    if (open) {
        open_row(i, KIT_SPAN, false);
        return;
    }
    folded_row(i, KIT_SPAN);
}

/* The room the list's rows before or after the window take. */
static void list_room(float height) {
    scene_in_span();
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(height)}}}) {}
}

/* Settings ------------------------------------------------------------------ */

/* A quiet line or two under a setting's control, as screen readers read it
 * too, 8 below the control. */
static void quiet_line(Clay_String said, Clay_ElementId id) {
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 2, 0}}}) {
        CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
    }
}

/* A setting's field: its label, 6 above its control, and 18 under it all
 * to the next. */
static const Clay_ElementDeclaration FIELD = {
    .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 0, 18}, .childGap = 6,
               .layoutDirection = CLAY_TOP_TO_BOTTOM}};

static void field_label(Clay_String name) { CLAY_TEXT(name, words(BASE.meta, KIT_BOLD, tone(KIT_QUIET))); }

/* A segmented control, labelled NAME: one pill BASE.touch tall across the
 * page's text, ringed in quiet, split evenly into its COUNT options LABELS,
 * the PICKED one filled with ink. The options float over the ring, which
 * Clay would draw over them, so the picked one covers it. It is a radio
 * group of that name; option I's action is CONTROL's with row I. */
static void segmented(Clay_String name, const Clay_String *labels, uint32_t count, uint32_t picked,
                      uint32_t control, Clay_String key) {
    field_label(name);
    Clay_ElementId id = CLAY_SID(key);
    int32_t group = scene_node(KIT_ROLE_RADIOS, 0, -1, 0, name, id);
    Clay_Sizing size = {CLAY_SIZING_FIXED(width_now - 2 * BASE.pad), CLAY_SIZING_FIXED(BASE.touch)};
    CLAY({.id = id, .layout = {.sizing = size}, .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2),
          .border = {.color = tone(KIT_QUIET), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
        CLAY({.layout = {.sizing = size}, .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {
            for (uint32_t i = 0; i < count; i++) {
                uint32_t action = KIT_ACTION(control, i);
                bool on = i == picked, pressed = scene_pressed() == action;
                Clay_ElementId option = CLAY_SIDI(key, i + 1);
                scene_node(KIT_ROLE_RADIO, on ? KIT_PRESSED : 0, group, action, labels[i], option);
                CLAY({.id = option,
                      .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)},
                                 .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
                      .backgroundColor = on || pressed ? pressed_tone(on ? KIT_INK : KIT_PAPER, pressed) : (Clay_Color){0},
                      .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2)}) {
                    CLAY_TEXT(labels[i], words(BASE.body, on ? KIT_BOLD : KIT_REGULAR, tone(on ? KIT_PAPER : KIT_INK)));
                }
            }
        }
    }
}

static const Clay_String THEMES[] = {CLAY_STRING_CONST("System"), CLAY_STRING_CONST("Light"),
                                     CLAY_STRING_CONST("Dark")};
static const Clay_String DARK_STYLES[] = {CLAY_STRING_CONST("Standard"), CLAY_STRING_CONST("Black")};
static const Clay_String PHOTO_SIZES[] = {CLAY_STRING_CONST("Smaller"), CLAY_STRING_CONST("Original")};

/* Where the chosen microphone's sound comes from. */
static void microphone_said(void) {
    Clay_String said;
    switch (S->microphone) {
    case KIT_MIC_BLUETOOTH: said = CLAY_STRING("Records from the headset, at call quality."); break;
    case KIT_MIC_WIRED: said = CLAY_STRING("Records from the microphone on the headset's cord."); break;
    case KIT_MIC_USB: said = CLAY_STRING("Records from the microphone plugged into the phone."); break;
    case KIT_MIC_OTHER: said = CLAY_STRING("Records from the input named above."); break;
    default: said = CLAY_STRING("Records from the phone's own microphone, even with a headset connected."); break;
    }
    quiet_line(said, CLAY_ID("microphone-said"));
}

/* A plain line BASE.touch tall under a rule: KEY in quiet, and VALUE in ink
 * at its end, read as one text, "KEY, VALUE". */
static void key_value(Clay_String key, Clay_String value, Clay_ElementId id) {
    scene_begin_string();
    scene_append_text(key);
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(value);
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, scene_end_string(), id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)},
                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(1)}}, .backgroundColor = tone(KIT_RULE)}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)}, .childGap = 16,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            CLAY_TEXT(key, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childAlignment = {.x = CLAY_ALIGN_X_RIGHT}}}) {
                one_line(value, line(BASE.body, KIT_REGULAR, tone(KIT_INK)), false);
            }
        }
    }
}

/* The end of the page, always shown: the microphone, the photos' size, the
 * theme and, while it may be dark, the dark style, then the recording's
 * quality and the service's version. */
static void settings(void) {
    CLAY({.id = CLAY_ID("settings"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                                                .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 0, 10}}}) {
            heading(CLAY_STRING("Settings"), CLAY_ID("settings-title"));
        }
        CLAY(FIELD) {
            field_label(CLAY_STRING("Microphone"));
            Clay_ElementId mic = CLAY_ID("microphone");
            scene_field(KIT_FIELD_MICROPHONE, -1, CLAY_STRING("Microphone"), mic);
            /* The field's pill, its chevron at the end the field leaves for it. */
            CLAY({.id = mic,
                  .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(56)}, .padding = {0, 14, 0, 0},
                             .childAlignment = {CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(28),
                  .border = {.color = tone(KIT_QUIET), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
                icon(KIT_ICON_CHEVRON, BASE.icon, KIT_INK);
            }
            microphone_said();
        }
        bool original = mode(KIT_ORIGINALS);
        CLAY(FIELD) {
            segmented(CLAY_STRING("Photos"), PHOTO_SIZES, 2, original, KIT_DO_ORIGINALS, CLAY_STRING("photos"));
            quiet_line(original ? CLAY_STRING("Original: the photo as the camera made it, location included.")
                                : CLAY_STRING("Smaller: at most 2560 px on the longer side, location removed."),
                       CLAY_ID("photos-said"));
        }
        uint32_t theme = mode(KIT_THEME_LIGHT) ? 1 : mode(KIT_THEME_DARK) ? 2 : 0;
        CLAY(FIELD) {
            segmented(CLAY_STRING("Theme"), THEMES, 3, theme, KIT_DO_THEME, CLAY_STRING("theme"));
        }
        if (theme != 1) {
            CLAY(FIELD) {
                segmented(CLAY_STRING("Dark style"), DARK_STYLES, 2, mode(KIT_STYLE_BLACK), KIT_DO_DARK_STYLE,
                          CLAY_STRING("dark-style"));
                quiet_line(theme == 0 ? CLAY_STRING("Used when the phone is dark. Black is for OLED screens.")
                                      : CLAY_STRING("Black is for OLED screens."),
                           CLAY_ID("dark-style-said"));
            }
        }
        scene_begin_string();
        scene_append_uint(S->bitrate / 1000);
        scene_append_text(CLAY_STRING(" kbps"));
        key_value(CLAY_STRING("Recording quality"), scene_end_string(), CLAY_ID("bitrate"));
        if (S->version.length) {
            key_value(CLAY_STRING("Version"), text_of(S->version), CLAY_ID("version"));
        }
    }
}

/* The contract's screen side ------------------------------------------------ */

const uint32_t *ui_palette(const tray_state *state) { return skin_row(state->flags); }

/* The content's sections: the pile's head with what waits to upload, the
 * room for the rows before the window, each row of the window, the room for
 * the rows after it, Show older items and the settings. */
enum section_kind { RECENT, BEFORE, ROW, AFTER, OLDER, SETTINGS };

static struct {
    uint32_t count;
    uint8_t kind[KIT_RECENT + 8];
    uint8_t row_of[KIT_RECENT + 8];
    float below; /* room at the end for the dock, so the content's last scrolls clear of it */
} sections;

uint32_t ui_sections(const tray_state *state, float width, float dock) {
    S = state;
    P = ui_palette(state);
    width_now = width;
    sections.below = dock + 24;
    uint32_t n = 0;
    sections.kind[n++] = RECENT;
    if (recent_count() > 0 && S->recent_before > 0) {
        sections.kind[n++] = BEFORE;
    }
    for (uint32_t i = 0; i < recent_count(); i++) {
        sections.row_of[n] = (uint8_t)i;
        sections.kind[n++] = ROW;
    }
    if (recent_count() > 0 && S->recent_after > 0) {
        sections.kind[n++] = AFTER;
    }
    if (has(KIT_MORE)) {
        sections.kind[n++] = OLDER;
    }
    sections.kind[n++] = SETTINGS;
    sections.count = n;
    return n;
}

static uint64_t key_text(uint64_t key, kit_text t) {
    Clay_String s = text_of(t);
    return scene_key(key, s.chars, (uint32_t)s.length);
}

static uint64_t key_word(uint64_t key, uint32_t word) { return scene_key(key, &word, sizeof word); }

/* Whether the pressed control is one of CONTROL's. */
static bool pressing(uint32_t control) { return KIT_CONTROL(scene_pressed()) == control; }

/* KEY with what the opened note shows, and which of its photos is pressed. */
static uint64_t key_opened(uint64_t key) {
    key = key_word(key_text(key_text(key, S->body), S->stamp), S->body_state);
    key = key_word(key, S->recording_count);
    for (uint32_t k = 0; k < S->recording_count && k < KIT_RECORDINGS; k++) {
        const kit_recording *rec = &S->recordings[k];
        key = key_word(key_word(key_text(key, rec->transcript), (uint32_t)rec->duration), rec->state);
    }
    key = key_word(key, S->photo_count);
    for (uint32_t k = 0; k < S->photo_count && k < KIT_PHOTOS; k++) {
        key = key_word(key_word(key, S->photos[k]), S->photo_shapes[k]);
    }
    return key_word(key, pressing(KIT_DO_VIEW) ? scene_pressed() & ~0xffu : 0);
}

kit_section ui_section_key(uint32_t i) {
    uint32_t kind = sections.kind[i];
    uint64_t key = key_word(14695981039346656037ULL, kind);
    switch (kind) {
    case RECENT:
        for (uint32_t q = 0; q < queue_count(); q++) {
            const kit_queue_row *r = &S->queue[q];
            key = key_text(key_text(key_text(key_text(key, r->what), r->when), r->hint), r->error);
            key = key_word(key_word(key_word(key_word(key, r->recordings), r->photos), r->state), (uint32_t)r->duration);
        }
        key = key_word(key, S->queue_count);
        key = key_word(key, S->flags & (KIT_RECENT_LOADED | KIT_OFFLINE | KIT_REFUSED | KIT_SHOW_HANDLED));
        key = key_word(key_word(key, S->open_count), S->recent_total);
        key = key_word(key, (uint32_t)S->entry);
        if (S->entry >= 0) {
            key = key_opened(key);
        }
        key = key_word(key, pressing(KIT_DO_HANDLED) || pressing(KIT_DO_DISCARD) || pressing(KIT_DO_ENTRY)
                                ? scene_pressed()
                                : 0);
        break;
    case BEFORE:
        key = scene_key(key, &S->recent_before, sizeof S->recent_before);
        break;
    case AFTER:
        key = scene_key(key, &S->recent_after, sizeof S->recent_after);
        break;
    case ROW: {
        uint32_t row = sections.row_of[i];
        const kit_recent_row *r = &S->recent[row];
        const kit_text *texts = &r->text;
        for (uint32_t t = 0; t < 9; t++) {
            key = key_text(key, texts[t]);
        }
        bool open = S->expanded == (int32_t)row;
        key = key_word(key_word(key_word(key, r->item), r->transcript), open);
        key = key_word(key_word(key_word(key, r->recordings), r->photos), r->marks);
        key = key_word(key_word(key, scene_pressed() == KIT_ACTION(KIT_DO_EXPAND, row)), has(KIT_SHOW_HANDLED));
        if (open) {
            key = key_opened(key);
            key = key_word(key, scene_pressed() == KIT_ACTION_AT(KIT_DO_EXPAND, row, 1));
            key = key_word(key_word(key, S->offer), pressing(KIT_DO_DISCARD_NOTE) || pressing(KIT_DO_RESTORE_NOTE) ||
                                                        pressing(KIT_DO_ARCHIVE_NOTE) || pressing(KIT_DO_UNARCHIVE_NOTE));
        }
        return (kit_section){key, row, S->recent_first + row + 1};
    }
    case OLDER:
        key = key_word(key, has(KIT_LOADING_OLDER));
        key = key_word(key, pressing(KIT_DO_OLDER));
        break;
    default:
        key = key_text(key_word(key_word(key, S->bitrate), S->microphone), S->version);
        key = key_word(key, S->modes & (KIT_ORIGINALS | KIT_THEME_LIGHT | KIT_THEME_DARK | KIT_STYLE_BLACK));
        key = key_word(key, pressing(KIT_DO_ORIGINALS) || pressing(KIT_DO_THEME) || pressing(KIT_DO_DARK_STYLE)
                                ? scene_pressed()
                                : 0);
        key = scene_key(key, &sections.below, sizeof sections.below);
        break;
    }
    return (kit_section){key, KIT_NO_ROW, 0};
}

void ui_section(uint32_t i) {
    uint32_t kind = sections.kind[i];
    /* Above each part of the page, and between the pile's parts. */
    uint16_t top = kind == RECENT ? 12 : kind == SETTINGS ? 30 : kind == OLDER ? 4 : 0;
    /* Its rows are inset as slips are, but for the opened one, which lies
     * across the screen. */
    bool open = kind == ROW && S->expanded == sections.row_of[i];
    uint16_t side = kind == RECENT || open ? 0 : kind == ROW ? BASE.slip_margin : BASE.pad;
    uint16_t bottom = kind == SETTINGS ? (uint16_t)sections.below : 0;
    CLAY({.id = CLAY_ID("section"), .layout = {.sizing = {CLAY_SIZING_FIXED(width_now), CLAY_SIZING_FIT(0)},
                                               .padding = {side, side, top, bottom},
                                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        switch (kind) {
        case RECENT:
            recent_head();
            break;
        case BEFORE:
            list_room(S->recent_before);
            break;
        case ROW:
            recent_row(sections.row_of[i]);
            break;
        case AFTER:
            list_room(S->recent_after);
            break;
        case OLDER:
            older();
            break;
        default:
            settings();
            break;
        }
    }
}

void ui_dock(const tray_state *state, float width) {
    S = state;
    P = ui_palette(state);
    width_now = width;
    dock(width);
}

/* A recording's timer and level redraw the dock each display frame, or
 * under reduced motion ten times a second. The progress lines, the
 * receipt's and the hold's, wake nothing: the host runs them. */
double ui_wake(const tray_state *state) {
    if (state->flags & KIT_RECORDING) {
        return state->flags & KIT_REDUCED_MOTION ? 100 : 0;
    }
    return -1;
}
