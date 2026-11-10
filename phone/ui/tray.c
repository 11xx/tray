/* The phone app's one screen.
 *
 * The content, top to bottom: the composer, the pile and the settings. The
 * pile is Recent's head, the captures waiting to upload, as slips under
 * their heading, and the recent notes by day: an open note a slip, a
 * handled one lying flat. The composer is the parts
 * the note holds, recordings then photos, over the note box: the note
 * field with its tools along the box's foot, Link, Photo and Camera, three
 * equal icon buttons. Under the box, the status line and Send at the far
 * end, so the field, its tools and Send stay together in the room the
 * keyboard leaves. The dock, the
 * destinations and the record bar, is laid out apart: the host holds it at
 * the bottom of the viewport where a thumb rests, over the content as it
 * scrolls. Above it lies the notice slot, and a test copy's band is its top
 * edge. */

#include "skin.h"

enum {
    BUCKET_MS = 80,    /* the trace keeps the loudest level of each bucket */
    HISTORY = 256,     /* buckets kept */
    LONG_WORD = 16,    /* bytes a word needs before it can outgrow a line */
};

static const tray_state *S;
static const uint32_t *P;
static float width_now; /* the viewport's width this frame */
static bool settings_open;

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
 * the element it lies in, from X across it. A canary edge has a keyline in
 * the key on its inner side, where canary alone is too faint. */
static void edge(uint32_t role, uint16_t width, float x) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width + 1), CLAY_SIZING_GROW(0)}},
          .floating = {.attachTo = CLAY_ATTACH_TO_PARENT, .offset = {x, 0}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_GROW(0)}}, .backgroundColor = tone(role)}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)}},
              .backgroundColor = role == KIT_CANARY ? tone(KIT_KEY) : (Clay_Color){0}}) {}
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

/* One of the note box's tools: an icon button BASE.tool by BASE.touch, unframed on
 * the box's fill. A steel pill behind the icon shows it on, as a picked
 * destination is, and a pill of the ink's tint shows it pressed. */
static void tool(uint32_t control, uint32_t which, Clay_String name, bool toggle, bool on, int32_t box,
                 Clay_ElementId id) {
    uint32_t action = KIT_ACTION(control, 0);
    bool pressed = scene_pressed() == action;
    scene_node(toggle ? KIT_ROLE_TOGGLE : KIT_ROLE_BUTTON, on ? KIT_PRESSED : 0, box, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(BASE.tool), CLAY_SIZING_FIXED(BASE.touch)},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.tool_pill), CLAY_SIZING_FIXED(BASE.pill)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = on || pressed ? pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed) : (Clay_Color){0},
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.pill / 2)}) {
            icon(which, BASE.icon, on ? KIT_ON_STEEL : KIT_INK);
        }
    }
}

/* Undo, after the status line: a steel-ringed pill in a control BASE.touch tall,
 * the row's height, so offering it moves nothing on the page. */
static void undo_control(float pill_w) {
    uint32_t action = KIT_ACTION(KIT_DO_UNDO, 0);
    Clay_ElementId id = CLAY_ID("undo");
    scene_node(KIT_ROLE_BUTTON, 0, -1, action, CLAY_STRING("Undo"), id);
    framed(id, CLAY_SIZING_FIXED(pill_w), pressed_tone(KIT_SLIP, scene_pressed() == action), KIT_STEEL,
           CLAY_STRING("Undo"), KIT_BOLD, KIT_STEEL);
}

/* Under the note box, one row BASE.touch tall: the status line, which says
 * only what the screen does not show, an error, work under way, or what
 * Undo would take back, with Undo after it; and Send at the far end. The
 * line is cut to the room Send leaves, so what it says moves nothing, and
 * Undo keeps BASE.send_gap and more from Send. Send comes before Undo in the
 * reading order, right after the note's tools. */
static void send_row(void) {
    uint32_t action = KIT_ACTION(KIT_DO_SEND, 0);
    bool ready = has(KIT_HAS_NOTE), pressed = scene_pressed() == action;
    Clay_ElementId id = CLAY_ID("send");
    scene_node(KIT_ROLE_BUTTON, 0, -1, action, CLAY_STRING("Send"), id);
    bool undo = has(KIT_UNDO);
    float pill_w = undo ? scene_width(CLAY_STRING("Undo"), BASE.body.size, KIT_BOLD) + 2 * BASE.chip_pad + 4 : 0;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .childGap = 12,
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {2, BASE.send_gap, 0, 0},
                         .childGap = 12, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            one_line(text_of(S->status), line(BASE.meta, KIT_REGULAR, tone(S->status_error ? KIT_TALLY : KIT_QUIET)),
                     false);
            if (undo) {
                undo_control(pill_w);
            }
        }
        framed(id, CLAY_SIZING_FIT(96), pressed_tone(ready ? KIT_STEEL : KIT_PAPER, pressed), ready ? KIT_STEEL : KIT_RULE,
               CLAY_STRING("Send"), KIT_BOLD, ready ? KIT_ON_STEEL : KIT_QUIET);
    }
}

/* The composer's parts ---------------------------------------------------- */

static uint32_t attachment_count(void) {
    return S->attachment_count < KIT_ATTACHMENTS ? S->attachment_count : KIT_ATTACHMENTS;
}

/* The control that takes part I out of the composer, BASE.touch square, its
 * mark drawn by MARK. */
static Clay_ElementDeclaration remover(uint32_t i, Clay_String name, Clay_ElementId id) {
    scene_node(KIT_ROLE_BUTTON, 0, -1, KIT_ACTION(KIT_DO_REMOVE, i), name, id);
    return (Clay_ElementDeclaration){.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(BASE.touch), CLAY_SIZING_FIXED(BASE.touch)},
                                                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}}};
}

/* A recording the composer holds: a pill with its length, as tall as a
 * destination, and the control that takes it out at its end. N counts the
 * composer's recordings from 1. */
static void recording_pill(uint32_t i, uint32_t n) {
    const kit_attachment *a = &S->attachments[i];
    scene_begin_string();
    clock_text(a->duration > 0 ? (uint32_t)a->duration : 0);
    Clay_String length = scene_end_string();
    scene_begin_string();
    scene_append_text(CLAY_STRING("Remove recording "));
    scene_append_uint(n);
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(length);
    Clay_String name = scene_end_string();
    bool pressed = scene_pressed() == KIT_ACTION(KIT_DO_REMOVE, i);
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIT(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {BASE.pill_pad, 0, 0, 0},
                     .childGap = 8, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2),
          .border = {.color = tone(KIT_QUIET), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
        icon(KIT_ICON_WAVE, 20, KIT_STEEL);
        CLAY_TEXT(length, words(BASE.body, KIT_BOLD, tone(KIT_INK)));
        CLAY(remover(i, name, CLAY_IDI("remove", i))) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(32), CLAY_SIZING_FIXED(32)},
                             .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = pressed ? faded(KIT_RULE, 1) : faded(KIT_SLIP, 0),
                  .cornerRadius = CLAY_CORNER_RADIUS(16)}) {
                icon(KIT_ICON_REMOVE, 18, KIT_QUIET);
            }
        }
    }
}

/* A photo the composer holds: its thumbnail, SIDE square, with the control
 * that takes it out over its top right corner. N counts its photos from 1. */
static void photo_tile(uint32_t i, uint32_t n, float side) {
    scene_begin_string();
    scene_append_text(CLAY_STRING("Remove photo "));
    scene_append_uint(n);
    Clay_String name = scene_end_string();
    bool pressed = scene_pressed() == KIT_ACTION(KIT_DO_REMOVE, i);
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIXED(side)}}}) {
        scene_image(S->attachments[i].image, side, side, 0, tone(KIT_RULE));
        Clay_ElementDeclaration control = remover(i, name, CLAY_IDI("remove", i));
        control.layout.childAlignment = (Clay_ChildAlignment){CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_TOP};
        control.layout.padding = (Clay_Padding){0, 6, 6, 0};
        control.floating = (Clay_FloatingElementConfig){
            .attachTo = CLAY_ATTACH_TO_PARENT,
            .attachPoints = {.element = CLAY_ATTACH_POINT_RIGHT_TOP, .parent = CLAY_ATTACH_POINT_RIGHT_TOP}};
        CLAY(control) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.badge), CLAY_SIZING_FIXED(BASE.badge)},
                             .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = pressed_tone(KIT_SLIP, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.badge / 2),
                  .border = {.color = tone(KIT_INK), .width = CLAY_BORDER_OUTSIDE(2)}}) {
                icon(KIT_ICON_REMOVE, 16, KIT_INK);
            }
        }
    }
}

/* The parts above the note field, ROOM wide: the recordings in rows of
 * pills, then the photos in a grid whose tiles fill the width. */
static void attachments(float room) {
    uint32_t count = attachment_count();
    if (count == 0) {
        return;
    }
    CLAY({.id = CLAY_ID("attachments"),
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = BASE.tile_gap,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        /* The recordings, packed into rows. */
        uint32_t n = 0, at = 0;
        while (at < count) {
            while (at < count && S->attachments[at].kind != KIT_PART_AUDIO) {
                at++;
            }
            if (at == count) {
                break;
            }
            float x = 0;
            CLAY({.layout = {.childGap = 8}}) {
                for (; at < count; at++) {
                    if (S->attachments[at].kind != KIT_PART_AUDIO) {
                        continue;
                    }
                    float w = BASE.pill_pad + 20 + 8 + 4 * BASE.body.size * 0.62f + 8 + BASE.touch;
                    if (x > 0 && x + w > room) {
                        break;
                    }
                    x += w + 8;
                    recording_pill(at, ++n);
                }
            }
        }
        /* The photos, in a grid. */
        uint32_t across = (uint32_t)((room + BASE.tile_gap) / (BASE.tile + BASE.tile_gap));
        across = across < 3 ? 3 : across;
        float side = (room - (across - 1) * BASE.tile_gap) / across;
        n = 0;
        at = 0;
        while (at < count) {
            while (at < count && S->attachments[at].kind != KIT_PART_IMAGE) {
                at++;
            }
            if (at == count) {
                break;
            }
            CLAY({.layout = {.childGap = BASE.tile_gap}}) {
                for (uint32_t in_row = 0; at < count && in_row < across; at++) {
                    if (S->attachments[at].kind == KIT_PART_IMAGE) {
                        photo_tile(at, ++n, side);
                        in_row++;
                    }
                }
            }
        }
    }
}

/* A control that is a choice, LABEL: framed in quiet, or filled with steel
 * while ON. Its node, named NAME, has ROLE, a toggle or a radio, in GROUP.
 * WIDTH is its label's with padding, or GROW(0) for an even share of its
 * row. */
SHARED static void pill(Clay_String name, Clay_String label, bool on, uint32_t role, uint32_t action, int32_t group,
                 Clay_ElementId id, Clay_SizingAxis width) {
    scene_node(role, on ? KIT_PRESSED : 0, group, action, name, id);
    framed(id, width, pressed_tone(on ? KIT_STEEL : KIT_SLIP, scene_pressed() == action), on ? KIT_STEEL : KIT_QUIET,
           label, on ? KIT_BOLD : KIT_REGULAR, on ? KIT_ON_STEEL : KIT_INK);
}

static void chip(uint32_t i, int32_t group) {
    Clay_String name = text_of(S->destinations[i]);
    pill(name, name, S->picked == (int32_t)i, KIT_ROLE_TOGGLE, KIT_ACTION(KIT_DO_DESTINATION, i), group,
         CLAY_IDI("destination", i), CLAY_SIZING_FIT(BASE.touch));
}

static const Clay_String FOR = CLAY_STRING_CONST("For");

static uint32_t destination_count(void) {
    return S->destination_count < KIT_DESTINATIONS ? S->destination_count : KIT_DESTINATIONS;
}

/* The destinations, "For" and a pill each in their order, on one row that
 * never wraps, from edge to edge of the screen, so a pill an edge cuts shows
 * there are more. The row scrolls sideways as the mirror scrolls its group
 * (KIT_SCROLLS), drawn moved by the host. */
static void destinations(int32_t parent) {
    if (destination_count() == 0) {
        return;
    }
    Clay_ElementId id = CLAY_ID("destinations");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_SCROLLS, parent, 0, CLAY_STRING("Destination"), id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(width_now), CLAY_SIZING_FIXED(BASE.touch)}},
          .clip = {.horizontal = true}, .userData = (void *)1}) {
        CLAY({.layout = {.padding = {BASE.pad, BASE.pad, 0, 0}, .childGap = BASE.chip_gap,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            CLAY({.layout = {.padding = {0, BASE.for_gap - BASE.chip_gap, 0, 0}}}) {
                CLAY_TEXT(FOR, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
            }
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

/* What the record bar says while Record is held to discard: what holding
 * on and letting go do. */
static const Clay_String HOLDING = CLAY_STRING_CONST("Keep holding to discard");
static const Clay_String LET_GO = CLAY_STRING_CONST("Let go to keep recording");

static void level_meter(double elapsed, float room);

/* How far a hold to discard has run, 0 to 1. */
static float hold_progress(double elapsed) {
    double into = elapsed - S->hold_at;
    if (into <= 0 || S->hold_for == 0) {
        return 0;
    }
    return into >= S->hold_for ? 1 : (float)(into / S->hold_for);
}

/* The hold's fuse along the record bar's foot, INNER wide: a faint track,
 * and over it the share of the hold run, burning towards the end, where
 * the recording is discarded. Reduced motion shows the track alone. */
static void hold_fuse(float inner, float progress) {
    Clay_Color fg = tone(KIT_ON_TALLY);
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(inner), CLAY_SIZING_FIXED(BASE.fuse)}},
          .backgroundColor = faded(KIT_ON_TALLY, 0.3f), .cornerRadius = CLAY_CORNER_RADIUS(BASE.fuse / 2.0f),
          .floating = {.attachTo = CLAY_ATTACH_TO_PARENT, .offset = {24, -14},
                       .attachPoints = {.element = CLAY_ATTACH_POINT_LEFT_BOTTOM,
                                        .parent = CLAY_ATTACH_POINT_LEFT_BOTTOM}}}) {
        if (!has(KIT_REDUCED_MOTION) && progress > 0) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(inner * progress), CLAY_SIZING_GROW(0)}},
                  .backgroundColor = fg, .cornerRadius = CLAY_CORNER_RADIUS(BASE.fuse / 2.0f)}) {}
        }
    }
}

/* The record bar while recording: the timer, the input level and Stop;
 * under the timer, while Link is on, that it records into the note. While Record is held to discard, what
 * holding on and letting go do stand where the level was and Stop, over
 * the hold's fuse. */
static void recording_face(float inner) {
    double elapsed = now_ms() - S->started;
    uint32_t seconds = elapsed > 0 ? (uint32_t)(elapsed / 1000) : 0;
    bool holding = has(KIT_HOLDING);
    scene_begin_string();
    clock_text(seconds);
    Clay_String timer = scene_end_string();
    Clay_String stop = CLAY_STRING("Stop");
    Clay_Color fg = tone(KIT_ON_TALLY);
    float timer_w = scene_width(seconds >= 600 ? CLAY_STRING("00:00") : CLAY_STRING("0:00"), BASE.label.size, KIT_BOLD);
    float stop_w = 16 + 10 + scene_width(stop, BASE.head.size, KIT_BOLD);
    float room = inner - 2 * 24 - timer_w - stop_w - 2 * 20;
    if (room < BASE.pitch) {
        room = BASE.pitch;
    }
    bool linked = mode(KIT_INTO);
    float into_w = linked ? scene_width(INTO, BASE.meta.size, KIT_REGULAR) : 0;
    if (into_w > timer_w) {
        room -= into_w - timer_w;
        timer_w = into_w;
    }
    if (room < BASE.pitch) {
        room = BASE.pitch;
    }
    CLAY({.id = CLAY_ID("timer"), .layout = {.sizing = {CLAY_SIZING_FIXED(timer_w), CLAY_SIZING_FIT(0)},
                                            .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY_TEXT(timer, words(BASE.label, KIT_BOLD, fg));
        if (linked) {
            CLAY_TEXT(INTO, words(BASE.meta, KIT_REGULAR, fg));
        }
    }
    if (holding) {
        CLAY({.id = CLAY_ID("holding"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 2,
                                                  .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            one_line(HOLDING, line(BASE.body, KIT_BOLD, fg), true);
            one_line(LET_GO, line(BASE.meta, KIT_REGULAR, fg), true);
        }
        hold_fuse(inner - 2 * 24, hold_progress(elapsed));
        return;
    }
    /* The level, in a box at least BASE.touch tall for Discard recording's node. */
    CLAY({.id = CLAY_ID("level"), .layout = {.sizing = {CLAY_SIZING_FIXED(room), CLAY_SIZING_FIT(BASE.touch)},
                                            .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        level_meter(elapsed, room);
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 10,
                     .childAlignment = {CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(16), CLAY_SIZING_FIXED(16)}}, .backgroundColor = fg,
              .cornerRadius = CLAY_CORNER_RADIUS(3)}) {}
        CLAY_TEXT(stop, words(BASE.head, KIT_BOLD, fg));
    }
}

/* The input level, ROOM wide, ELAPSED into the recording. */
static void level_meter(double elapsed, float room) {
    Clay_Color fg = tone(KIT_ON_TALLY);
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
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.bar)}, .padding = {24, 24, 0, 0},
                     .childGap = 20, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(back, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.bar_radius)}) {
        if (recording) {
            recording_face(inner);
        } else {
            Clay_Color fg = tone(saving ? KIT_PAPER : KIT_ON_STEEL);
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(24), CLAY_SIZING_FIXED(24)}}, .backgroundColor = fg,
                  .cornerRadius = CLAY_CORNER_RADIUS(12)}) {}
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                CLAY_TEXT(saving ? CLAY_STRING("Saving") : CLAY_STRING("Record"), words(BASE.label, KIT_BOLD, fg));
                /* The destination is the picked chip's to show. */
                if (!saving && (linked || copy)) {
                    one_line(linked ? INTO : INTO_COPY, line(BASE.body, KIT_REGULAR, fg), true);
                }
            }
        }
    }
}

/* The note box, one control, a square slip: its fill, its frame and, in
 * the mirror, its focus ring hold the note field and, along its foot, the
 * tools. Once it holds anything, it has the open edge, left of the field.
 * The field has the box less the tools' row. It follows its text: from
 * BASE.note, the box grows with each line the field needs, by the tools'
 * row at most, where the field has the room it would have filling the
 * box, and the text scrolls past it. */
static void note_box(void) {
    Clay_ElementId box = CLAY_ID("note-box"), note = CLAY_ID("note");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, -1, 0, CLAY_STRING("Note"), box);
    float least = BASE.note - 2 * BASE.outline - BASE.touch;
    float field = scene_fit(KIT_FIELD_NOTE, least, least + BASE.touch);
    scene_field(KIT_FIELD_NOTE, group, CLAY_STRING("Note"), note);
    CLAY({.id = box,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.edge + 1, BASE.outline, BASE.outline, BASE.outline},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_SLIP),
          .border = {.color = tone(KIT_QUIET), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
        if (has(KIT_HAS_NOTE)) {
            edge(KIT_CANARY, BASE.edge, 0);
        }
        CLAY({.id = note, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(field)}}}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .childGap = BASE.tool_gap}}) {
            tool(KIT_DO_LINK, KIT_ICON_LINK, CLAY_STRING("Link recordings to this note"), true, mode(KIT_LINKED),
                 group, CLAY_ID("tool-link"));
            tool(KIT_DO_PHOTO, KIT_ICON_PHOTO, CLAY_STRING("Add photos"), false, false, group, CLAY_ID("tool-photo"));
            tool(KIT_DO_CAMERA, KIT_ICON_CAMERA, CLAY_STRING("Take a photo"), false, false, group,
                 CLAY_ID("tool-camera"));
        }
    }
}

/* The top of the content, the composer: its parts, the note box, and the
 * status line and Send. */
static void capture(void) {
    CLAY({.id = CLAY_ID("capture"),
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.pad, BASE.pad, BASE.pad, 0},
                     .childGap = 14, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        attachments(width_now - 2 * BASE.pad);
        note_box();
        send_row();
    }
}

static uint32_t queue_count(void) { return S->queue_count < KIT_QUEUE ? S->queue_count : KIT_QUEUE; }

/* A queue entry failed: the service holds a different note under its ID, or
 * refused it. It is sent again only by Retry. */
static bool failed(uint32_t st) { return st == KIT_QUEUE_CONFLICT || st == KIT_QUEUE_REFUSED; }

static uint32_t failed_count(void) {
    uint32_t n = 0;
    for (uint32_t i = 0; i < queue_count(); i++) {
        n += failed(S->queue[i].state);
    }
    return n;
}

/* The notice slot's height with its gap to the dock: the failed notice's
 * while a capture has failed, else the offline notice's while the service
 * cannot be reached, else none. */
static float notice_height(void) {
    return failed_count() > 0 ? BASE.notice + BASE.notice_gap : has(KIT_OFFLINE) ? BASE.band + BASE.notice_gap : 0;
}

/* The notice slot, just above the dock, inset as slips are, holding one
 * notice at a time: while a capture has failed, a tally notice saying how
 * many, with one Retry for all of them, and else, while the service cannot
 * be reached, a thin ink one. Each is text in GROUP for a screen reader. */
static void notice(int32_t group) {
    uint32_t n = failed_count();
    if (notice_height() == 0) {
        return;
    }
    Clay_String title = CLAY_STRING("Offline. Notes wait on this phone."), then = {0};
    if (n > 0) {
        scene_begin_string();
        append_count(n, CLAY_STRING("note not sent"), CLAY_STRING("notes not sent"));
        title = scene_end_string();
        then = n == 1 ? CLAY_STRING("Tap Retry to send it") : CLAY_STRING("Tap Retry to send them");
    }
    scene_begin_string();
    scene_append_text(title);
    if (n > 0) {
        scene_append_text(CLAY_STRING(". "));
        scene_append_text(then);
    }
    Clay_ElementId id = CLAY_ID("notice");
    scene_node(KIT_ROLE_TEXT, 0, group, 0, scene_end_string(), id);
    uint32_t fg = n > 0 ? KIT_ON_TALLY : KIT_PAPER;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.slip_margin, BASE.slip_margin, 0, BASE.notice_gap}}}) {
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(notice_height() - BASE.notice_gap)},
                                   .padding = {BASE.slip_pad, BASE.slip_pad, 0, 0}, .childGap = BASE.slip_pad,
                                   .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = tone(n > 0 ? KIT_TALLY : KIT_INK)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                one_line(title, n > 0 ? line(BASE.body, KIT_BOLD, tone(fg)) : line(BASE.meta, KIT_REGULAR, tone(fg)),
                         true);
                if (n > 0) {
                    one_line(then, line(BASE.meta, KIT_REGULAR, tone(fg)), true);
                }
            }
            if (n > 0) {
                uint32_t action = KIT_ACTION(KIT_DO_RETRY, 0);
                Clay_ElementId retry = CLAY_ID("retry");
                scene_node(KIT_ROLE_BUTTON, 0, group, action, CLAY_STRING("Retry"), retry);
                framed(retry, CLAY_SIZING_FIT(0), pressed_tone(KIT_TALLY, scene_pressed() == action), KIT_ON_TALLY,
                       CLAY_STRING("Retry"), KIT_BOLD, KIT_ON_TALLY);
            }
        }
    }
}

/* The dock: the notice slot, the band that marks a test copy of the
 * service, the destinations and the record bar, held at the bottom of the
 * viewport, within reach of a thumb, whatever the scroll. */
static float dock_height(void) {
    float chips = destination_count() == 0 ? 0 : BASE.touch + BASE.dock_gap;
    return notice_height() + (S->label.length > 0 ? BASE.band : 0) + BASE.dock_top + chips + BASE.bar +
           BASE.dock_bottom;
}

static void dock(float width) {
    Clay_ElementId id = CLAY_ID("dock");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_OVER, -1, 0, CLAY_STRING("Capture"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIXED(dock_height())},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_PAPER)}) {
        notice(group);
        /* Its top edge: the band, on a test copy, else a rule. */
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
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)},
                         .padding = {0, 0, BASE.dock_top - (S->label.length > 0 ? 0 : 1), BASE.dock_bottom},
                         .childGap = BASE.dock_gap, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            destinations(group);
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.pad, BASE.pad, 0, 0}}}) {
                record_bar(width - 2 * BASE.pad, group);
            }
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

/* A button on a slip: LABEL in bold, framed in quiet, or STRONG in ink. */
SHARED static void small_button(Clay_String label, Clay_String name, uint32_t action, int32_t parent, Clay_ElementId id,
                         bool strong) {
    scene_node(KIT_ROLE_BUTTON, 0, parent, action, name, id);
    framed(id, CLAY_SIZING_FIT(88), pressed_tone(KIT_SLIP, scene_pressed() == action), strong ? KIT_INK : KIT_QUIET,
           label, KIT_BOLD, strong ? KIT_INK : KIT_QUIET);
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

/* On a meta line in META's type: "for" the destination HINT, if any. */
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

/* Queue entry I as a slip of LIST: amber edged, and its word, while it waits
 * or is sent; tally edged once it failed, with Discard for a note the
 * service will not take. Its text, or what it holds, then its time, "text"
 * or its recordings' length and its photos, and its destination; the last
 * failed attempt, or why it was refused, on a line of its own. */
static void queue_slip(uint32_t i, int32_t list) {
    const kit_queue_row *q = &S->queue[i];
    bool fail = failed(q->state), typed = q->what.length > 0;
    uint32_t role = fail ? KIT_TALLY : KIT_AMBER;
    Clay_String what = typed ? text_of(q->what) : queue_what(q), when = text_of(q->when), hint = text_of(q->hint);
    Clay_String error = text_of(q->error);
    Clay_String word = fail ? CLAY_STRING("failed") : q->state == KIT_QUEUE_SENDING ? CLAY_STRING("sending")
                                                                                   : CLAY_STRING("waiting");
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    scene_begin_string();
    scene_append_text(what);
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(when);
    if (hint.length > 0) {
        scene_append_text(CLAY_STRING(", for "));
        scene_append_text(hint);
    }
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(word);
    if (error.length > 0) {
        scene_append_text(CLAY_STRING(": "));
        scene_append_text(error);
    }
    Clay_ElementId id = CLAY_IDI("queue-entry", i);
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, scene_end_string(), id);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 0, BASE.slip_gap}}}) {
        CLAY(slip_frame(id, true, false)) {
            edge(role, BASE.edge, 0);
            slip_text(what, false, !typed && q->recordings == 1 && q->photos == 0);
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 2,
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                CLAY(meta_row()) {
                    one_line(when, meta, false);
                    if (typed && q->recordings == 0) {
                        one_line(CLAY_STRING("text"), meta, false);
                    }
                    if (typed && q->recordings > 0 && q->duration >= 0) {
                        scene_begin_string();
                        clock_text((uint32_t)q->duration);
                        marked(KIT_ICON_WAVE, scene_end_string());
                    }
                    if (typed && q->photos > 0) {
                        marked_count(KIT_ICON_PHOTO, q->photos);
                    }
                    for_hint(hint, meta);
                    state_word(word, role);
                }
                if (error.length > 0) {
                    one_line(error, line(BASE.meta, KIT_BOLD, tone(role)), true);
                }
            }
            if (fail) {
                CLAY({.layout = {.padding = {0, 0, 8, 0}}}) {
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("Discard "));
                    scene_append_text(what);
                    small_button(CLAY_STRING("Discard"), scene_end_string(), KIT_ACTION(KIT_DO_DISCARD, i), item,
                                 CLAY_IDI("discard", i), false);
                }
            }
        }
    }
}

/* The captures not yet received, at the top of the pile under their
 * heading, each a slip. */
static void waiting(void) {
    Clay_String title = CLAY_STRING("Waiting to upload");
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                     .padding = {BASE.slip_margin, BASE.slip_margin, 0, BASE.day_gap},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        pile_heading(title, 0, -1, CLAY_ID("waiting"));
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

static uint32_t state_mark(Clay_String st) {
    if (st.length == 4 && __builtin_memcmp(st.chars, "open", 4) == 0) {
        return KIT_CANARY;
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
 * source, what it holds, destination, state, targets and note. */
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

/* The meta line: the time when WHEN is given, then what the note holds, its
 * source, or its recordings' lengths and its photos' count, and its
 * destination, and its state at the end, but for a folded row's open, which
 * its slip says. */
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
                if (duration.length > 0) {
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
        if (when.length == 0 || state_mark(st) != KIT_CANARY) {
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
            edge(mark, BASE.edge, 0);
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
 * what stands in for it. */
static void transcript(uint32_t k, uint32_t count, int32_t item, float room) {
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
    Clay_String stand_in = text.length > 0                         ? (Clay_String){0}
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
            } else {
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

/* The opened row I's foot row, BASE.touch tall under 8 more above it:
 * what it offers to change, at the left, Discard for this device's open
 * note, Restore for one this device discarded, or for a note sent from
 * elsewhere why it offers neither; and Close, filled with ink, at the
 * right. */
static void note_actions(uint32_t i, int32_t item) {
    Clay_ElementId row = CLAY_ID("note-actions");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, item, 0, CLAY_STRING("Actions"), row);
    CLAY({.id = row, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 8, 0},
                                .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        if (S->offer == KIT_OFFER_DISCARD || S->offer == KIT_OFFER_RESTORE) {
            bool restore = S->offer == KIT_OFFER_RESTORE;
            uint32_t action = KIT_ACTION(restore ? KIT_DO_RESTORE_NOTE : KIT_DO_DISCARD_NOTE, i);
            Clay_ElementId id = restore ? CLAY_ID("restore-note") : CLAY_ID("discard-note");
            scene_node(KIT_ROLE_BUTTON, 0, group, action,
                       restore ? CLAY_STRING("Restore this note") : CLAY_STRING("Discard this note"), id);
            framed(id, CLAY_SIZING_FIT(BASE.touch), pressed_tone(KIT_SLIP, scene_pressed() == action), KIT_QUIET,
                   restore ? CLAY_STRING("Restore") : CLAY_STRING("Discard"), KIT_BOLD, KIT_INK);
        } else if (S->offer == KIT_OFFER_ELSEWHERE) {
            Clay_String said = CLAY_STRING("Sent from another device");
            Clay_ElementId id = CLAY_ID("elsewhere");
            scene_node(KIT_ROLE_TEXT, 0, group, 0, said, id);
            CLAY({.id = id}) {
                CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
            }
        }
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0)}}}) {}
        uint32_t action = KIT_ACTION_AT(KIT_DO_EXPAND, i, 1);
        Clay_ElementId id = CLAY_ID("close-note");
        scene_node(KIT_ROLE_BUTTON, 0, group, action, CLAY_STRING("Close"), id);
        framed(id, CLAY_SIZING_FIT(BASE.touch), scene_pressed() == action ? faded(KIT_INK, 0.8f) : tone(KIT_INK),
               KIT_INK, CLAY_STRING("Close"), KIT_BOLD, KIT_PAPER);
    }
}

/* A row opened: a square slip across the screen, pulled out of the list,
 * its state's edge down its left. Its head, the date and time in full and
 * Close's cross, is the control that folds it again. Under it, in the
 * reading type, the note's whole text, each recording's transcript and
 * the photos; then its details, wrapped, and the foot row. The text, each
 * transcript, and the targets and the triage note at the foot can be
 * selected; the targets' and the note's nodes name nothing, as the item's
 * name says them. It is kept out of line, as the sections' layout it would
 * join is large enough that it costs the module a kilobyte there. */
SHARED static void open_row(uint32_t i, int32_t list) {
    const kit_recent_row *r = &S->recent[i];
    bool placeholder;
    Clay_String first = first_of(r, &placeholder), stamp = text_of(S->stamp), body = text_of(S->body);
    Clay_String note = text_of(r->note), st = text_of(r->state);
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    float room = width_now - BASE.open_edge - BASE.edge_gap - BASE.slip_right;
    Clay_ElementId id = CLAY_IDI("recent-item", item_of(i)), head = CLAY_IDI("recent-head", item_of(i));
    Clay_ElementId text = CLAY_IDI("recent-body", item_of(i));
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, details_said(r, stamp.length ? stamp : text_of(r->when)), id);
    scene_position(item, S->recent_first + i + 1);
    uint32_t action = KIT_ACTION(KIT_DO_EXPAND, i);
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
            edge(state_mark(st), BASE.open_edge, 0);
            CLAY({.id = head, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.open_head)},
                                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_SLIP, 0)}) {
                one_line(stamp.length ? stamp : text_of(r->when), line(BASE.body, KIT_BOLD, tone(KIT_INK)), true);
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
                        transcript(k, recordings, item, room);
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
                meta_line(r, (Clay_String){0});
                if (r->targets.length > 0) {
                    wrapped(targets_said(r), meta, room, 4, item, (Clay_String){0});
                }
                if (note.length > 0) {
                    wrapped(note, meta, room, 4, item, (Clay_String){0});
                }
                note_actions(i, item);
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
 * waits to upload: until the list loads, that it is loading or cannot be
 * reached; with Handled on and handled notes to list, one quiet line over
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
                                                                : CLAY_STRING("Loading");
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
                               : CLAY_STRING("Handled shows notes already filed, done or discarded.");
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
 * Handled; then what stands in for an empty list, the captures waiting to
 * upload, and the list its rows' sections fill. */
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
            pile_heading(text_of(r->day), r->marks & KIT_ROW_AFTER_SLIP ? BASE.day_gap : 0, KIT_SPAN,
                         CLAY_IDI("day", item_of(i)));
        }
    }
    if (open) {
        open_row(i, KIT_SPAN);
        return;
    }
    folded_row(i, KIT_SPAN);
}

/* The room the list's rows before or after the window take. */
static void list_room(float height) {
    scene_in_span();
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(height)}}}) {}
}

/* A quiet line or two under a setting, as screen readers read it too. */
static void quiet_line(Clay_String said, Clay_ElementId id) {
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 0, 6}}}) {
        CLAY_TEXT(said, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
    }
}

/* The photos' setting: a switch that keeps photos as taken, and what it
 * means. */
static void originals(void) {
    bool on = mode(KIT_ORIGINALS);
    uint32_t action = KIT_ACTION(KIT_DO_ORIGINALS, 0);
    bool pressed = scene_pressed() == action;
    CLAY_TEXT(CLAY_STRING("Photos"), words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
    Clay_ElementId id = CLAY_ID("originals");
    scene_node(KIT_ROLE_TOGGLE, on ? KIT_PRESSED : 0, -1, action, CLAY_STRING("Keep original photos"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {0, 4, 0, 0},
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_PAPER, 0),
          .cornerRadius = CLAY_CORNER_RADIUS(BASE.press_radius)}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
            CLAY_TEXT(CLAY_STRING("Keep original photos"), words(BASE.body, KIT_REGULAR, tone(KIT_INK)));
        }
        /* The switch: a track, steel while on, its knob at the end it is at. */
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(48), CLAY_SIZING_FIXED(28)}, .padding = {4, 4, 4, 4},
                         .childAlignment = {on ? CLAY_ALIGN_X_RIGHT : CLAY_ALIGN_X_LEFT, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = tone(on ? KIT_STEEL : KIT_RULE), .cornerRadius = CLAY_CORNER_RADIUS(14)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(20), CLAY_SIZING_FIXED(20)}},
                  .backgroundColor = tone(on ? KIT_ON_STEEL : KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(10)}) {}
        }
    }
    Clay_String said = on ? CLAY_STRING("Photos are sent as taken, with their size and location.")
                          : CLAY_STRING("Photos are made at most 2560 pixels on their longer side, "
                                        "and their location is removed.");
    quiet_line(said, CLAY_ID("originals-said"));
}

/* A segmented control: the label NAME over a radio group of that name,
 * its COUNT options LABELS sharing a row evenly as pills, the PICKED one
 * filled. Option I's action is CONTROL's with row I. */
static void segmented(Clay_String name, const Clay_String *labels, uint32_t count, uint32_t picked,
                      uint32_t control, Clay_String key) {
    CLAY_TEXT(name, words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
    Clay_ElementId id = CLAY_SID(key);
    int32_t group = scene_node(KIT_ROLE_RADIOS, 0, -1, 0, name, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = BASE.chip_gap}}) {
        for (uint32_t i = 0; i < count; i++) {
            pill(labels[i], labels[i], i == picked, KIT_ROLE_RADIO, KIT_ACTION(control, i), group, CLAY_SIDI(key, i + 1),
                 CLAY_SIZING_GROW(0));
        }
    }
}

static const Clay_String THEMES[] = {CLAY_STRING_CONST("System"), CLAY_STRING_CONST("Light"),
                                     CLAY_STRING_CONST("Dark")};
static const Clay_String DARK_STYLES[] = {CLAY_STRING_CONST("Standard"), CLAY_STRING_CONST("Black")};

/* Theme, and while it may be dark, Dark style with when it applies. */
static void appearance(void) {
    uint32_t theme = mode(KIT_THEME_LIGHT) ? 1 : mode(KIT_THEME_DARK) ? 2 : 0;
    segmented(CLAY_STRING("Theme"), THEMES, 3, theme, KIT_DO_THEME, CLAY_STRING("theme"));
    if (theme == 1) {
        return;
    }
    segmented(CLAY_STRING("Dark style"), DARK_STYLES, 2, mode(KIT_STYLE_BLACK), KIT_DO_DARK_STYLE,
              CLAY_STRING("dark-style"));
    quiet_line(theme == 0 ? CLAY_STRING("Used when the phone is dark. Black is for OLED screens.")
                          : CLAY_STRING("Black is for OLED screens."),
               CLAY_ID("dark-style-said"));
}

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

static void settings(void) {
    uint32_t action = KIT_ACTION(KIT_DO_SETTINGS, 0);
    bool pressed = scene_pressed() == action;
    CLAY({.id = CLAY_ID("settings"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 10,
                                                .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        Clay_ElementId id = CLAY_ID("settings-toggle");
        scene_node(KIT_ROLE_BUTTON, settings_open ? KIT_EXPANDED : KIT_COLLAPSED, -1, action, CLAY_STRING("Settings"),
                   id);
        CLAY({.id = id,
              .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(56)}, .padding = {0, 4, 0, 0},
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_PAPER, 0),
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.press_radius)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
                CLAY_TEXT(CLAY_STRING("Settings"), words(BASE.head, KIT_BOLD, tone(KIT_INK)));
            }
            CLAY_TEXT(settings_open ? CLAY_STRING("Hide") : CLAY_STRING("Show"), words(BASE.body, KIT_REGULAR, tone(KIT_STEEL)));
        }
        if (settings_open) {
            CLAY_TEXT(CLAY_STRING("Microphone"), words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
            Clay_ElementId mic = CLAY_ID("microphone");
            scene_field(KIT_FIELD_MICROPHONE, -1, CLAY_STRING("Microphone"), mic);
            /* The field's pill, its chevron at the end the field leaves for it. */
            CLAY({.id = mic,
                  .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {0, 16, 0, 0},
                             .childAlignment = {CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_CENTER}},
                  .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2),
                  .border = {.color = tone(KIT_QUIET), .width = CLAY_BORDER_OUTSIDE(BASE.outline)}}) {
                icon(KIT_ICON_CHEVRON, BASE.icon, KIT_INK);
            }
            microphone_said();
            scene_begin_string();
            scene_append_text(CLAY_STRING("Bitrate "));
            scene_append_uint(S->bitrate / 1000);
            scene_append_text(CLAY_STRING(" kbps"));
            Clay_String said = scene_end_string();
            Clay_ElementId rate = CLAY_ID("bitrate");
            scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, rate);
            CLAY({.id = rate, .layout = {.padding = {0, 0, 6, 0}, .childGap = 10}}) {
                CLAY_TEXT(CLAY_STRING("Bitrate"), words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
                CLAY_TEXT(scene_string(said.chars + 8, (uint32_t)said.length - 8), words(BASE.meta, KIT_REGULAR, tone(KIT_INK)));
            }
            originals();
            appearance();
            if (S->version.length) {
                quiet_line(text_of(S->version), CLAY_ID("version"));
            }
        }
    }
}

/* The contract's screen side ------------------------------------------------ */

const uint32_t *ui_palette(const tray_state *state) { return skin_row(state->flags); }

/* The content's sections: the capture, the pile's head with what waits to
 * upload, the room for the rows before the window, each row of the window,
 * the room for the rows after it, Show older items and the settings. */
enum section_kind { CAPTURE, RECENT, BEFORE, ROW, AFTER, OLDER, SETTINGS };

static struct {
    uint32_t count;
    uint8_t kind[KIT_RECENT + 8];
    uint8_t row_of[KIT_RECENT + 8];
    float below; /* room at the end for the dock, so the content's last scrolls clear of it */
} sections;

uint32_t ui_sections(const tray_state *state, float width) {
    S = state;
    P = ui_palette(state);
    width_now = width;
    sections.below = dock_height() + 24;
    uint32_t n = 0;
    sections.kind[n++] = CAPTURE;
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

kit_section ui_section_key(uint32_t i) {
    uint32_t kind = sections.kind[i];
    uint64_t key = key_word(14695981039346656037ULL, kind);
    switch (kind) {
    case CAPTURE:
        key = key_text(key, S->status);
        key = key_word(key, S->status_error);
        key = key_word(key, has(KIT_HAS_NOTE));
        key = key_word(key, mode(KIT_LINKED));
        for (uint32_t a = 0; a < attachment_count(); a++) {
            const kit_attachment *at = &S->attachments[a];
            key = key_word(key_word(key_word(key, at->kind), at->image), (uint32_t)at->duration);
        }
        key = key_word(key, has(KIT_UNDO));
        key = key_word(key, pressing(KIT_DO_SEND) || pressing(KIT_DO_LINK) || pressing(KIT_DO_PHOTO) ||
                                    pressing(KIT_DO_CAMERA) || pressing(KIT_DO_REMOVE) || pressing(KIT_DO_UNDO)
                                ? scene_pressed()
                                : 0);
        break;
    case RECENT:
        for (uint32_t q = 0; q < queue_count(); q++) {
            const kit_queue_row *r = &S->queue[q];
            key = key_text(key_text(key_text(key_text(key, r->what), r->when), r->hint), r->error);
            key = key_word(key_word(key_word(key_word(key, r->recordings), r->photos), r->state), (uint32_t)r->duration);
        }
        key = key_word(key, S->queue_count);
        key = key_word(key, S->flags & (KIT_RECENT_LOADED | KIT_OFFLINE | KIT_SHOW_HANDLED));
        key = key_word(key_word(key, S->open_count), S->recent_total);
        key = key_word(key, pressing(KIT_DO_HANDLED) || pressing(KIT_DO_DISCARD) ? scene_pressed() : 0);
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
        key = key_word(key, scene_pressed() == KIT_ACTION(KIT_DO_EXPAND, row));
        if (open) {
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
            key = key_word(key, scene_pressed() == KIT_ACTION_AT(KIT_DO_EXPAND, row, 1));
            key = key_word(key, pressing(KIT_DO_VIEW) ? scene_pressed() & ~0xffu : 0);
            key = key_word(key_word(key, S->offer), pressing(KIT_DO_DISCARD_NOTE) || pressing(KIT_DO_RESTORE_NOTE));
        }
        return (kit_section){key, row, S->recent_first + row + 1};
    }
    case OLDER:
        key = key_word(key, has(KIT_LOADING_OLDER));
        key = key_word(key, pressing(KIT_DO_OLDER));
        break;
    default:
        key = key_text(key_word(key_word(key_word(key, settings_open), S->bitrate), S->microphone), S->version);
        key = key_word(key, pressing(KIT_DO_SETTINGS));
        key = key_word(key_word(key, mode(KIT_ORIGINALS)), pressing(KIT_DO_ORIGINALS));
        key = key_word(key, S->modes & (KIT_THEME_LIGHT | KIT_THEME_DARK | KIT_STYLE_BLACK));
        key = key_word(key, pressing(KIT_DO_THEME) || pressing(KIT_DO_DARK_STYLE) ? scene_pressed() : 0);
        key = scene_key(key, &sections.below, sizeof sections.below);
        break;
    }
    return (kit_section){key, KIT_NO_ROW, 0};
}

void ui_section(uint32_t i) {
    uint32_t kind = sections.kind[i];
    /* Above each part of the page, and between the pile's parts. */
    uint16_t top = kind == RECENT ? 12 : kind == SETTINGS ? 32 : kind == OLDER ? 4 : 0;
    /* Its rows are inset as slips are, but for the opened one, which lies
     * across the screen. */
    bool open = kind == ROW && S->expanded == sections.row_of[i];
    uint16_t side = kind == CAPTURE || kind == RECENT || open ? 0 : kind == ROW ? BASE.slip_margin : BASE.pad;
    uint16_t bottom = kind == SETTINGS ? (uint16_t)sections.below : kind == RECENT ? 4 : 0;
    CLAY({.id = CLAY_ID("section"), .layout = {.sizing = {CLAY_SIZING_FIXED(width_now), CLAY_SIZING_FIT(0)},
                                               .padding = {side, side, top, bottom},
                                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        switch (kind) {
        case CAPTURE:
            capture();
            /* The dock's controls come next to the note's in the reading
             * and focus order. */
            scene_dock();
            break;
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

double ui_wake(const tray_state *state) {
    if (!(state->flags & KIT_RECORDING)) {
        return -1;
    }
    return state->flags & KIT_REDUCED_MOTION ? 100 : 0;
}

void ui_activated(uint32_t action) {
    if (KIT_CONTROL(action) == KIT_DO_SETTINGS) {
        settings_open = !settings_open;
    }
}
