/* The phone app's one screen.
 *
 * The content, top to bottom: the composer, the captures waiting to
 * upload, the recent items and the settings. The composer is the parts
 * the note holds, recordings then photos, over the note box: the note
 * field with its tools along the box's foot, Link, Photo and Camera, three
 * equal icon buttons. Under the box, the status line and Send at the far
 * end, so the field, its tools and Send stay together in the room the
 * keyboard leaves. The dock, the
 * destinations and the record bar, is laid out apart: the host holds it at
 * the bottom of the viewport where a thumb rests, over the content as it
 * scrolls. */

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

/* Helpers ------------------------------------------------------------------ */

static Clay_Color color(uint32_t c) {
    return (Clay_Color){(float)(c >> 24), (float)(c >> 16 & 0xff), (float)(c >> 8 & 0xff), (float)(c & 0xff)};
}

static Clay_Color tone(uint32_t role) { return color(P[role]); }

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

static Clay_TextElementConfig *words(type_step t, uint16_t font, Clay_Color c) {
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

static bool has(uint32_t flag) { return (S->flags & flag) != 0; }

static bool mode(uint32_t flag) { return (S->modes & flag) != 0; }

static void icon(uint32_t which, float size, uint32_t role) { scene_icon(which, size, tone(role)); }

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
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.tool_pill), CLAY_SIZING_FIXED(BASE.undo_pill)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = on || pressed ? pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed) : (Clay_Color){0},
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.undo_pill / 2)}) {
            icon(which, BASE.icon, on ? KIT_ON_STEEL : KIT_INK);
        }
    }
}

/* Undo, after the status line: a steel-ringed pill in a control BASE.touch tall,
 * the row's height, so offering it moves nothing on the page. */
static void undo_control(float pill_w) {
    uint32_t action = KIT_ACTION(KIT_DO_UNDO, 0);
    bool pressed = scene_pressed() == action;
    Clay_ElementId id = CLAY_ID("undo");
    scene_node(KIT_ROLE_BUTTON, 0, -1, action, CLAY_STRING("Undo"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(pill_w), CLAY_SIZING_FIXED(BASE.touch)},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.undo_pill)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = pressed_tone(KIT_SLIP, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.undo_pill / 2),
              .border = {.color = tone(KIT_STEEL), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
            CLAY_TEXT(CLAY_STRING("Undo"), words(BASE.body, KIT_BOLD, tone(KIT_STEEL)));
        }
    }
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
    float pill_w = undo ? scene_width(CLAY_STRING("Undo"), BASE.body.size, KIT_BOLD) + 2 * 18 + 4 : 0;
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
        CLAY({.id = id,
              .layout = {.sizing = {CLAY_SIZING_FIT(96), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {28, 28, 0, 0},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = ready ? pressed_tone(KIT_STEEL, pressed) : pressed_tone(KIT_PAPER, pressed),
              .cornerRadius = CLAY_CORNER_RADIUS(BASE.control_radius),
              .border = {.color = ready ? tone(KIT_STEEL) : tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
            CLAY_TEXT(CLAY_STRING("Send"), words(BASE.body, KIT_BOLD, tone(ready ? KIT_ON_STEEL : KIT_QUIET)));
        }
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
          .border = {.color = tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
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
        scene_image(S->attachments[i].image, side, side, 12, tone(KIT_RULE));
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
                  .border = {.color = tone(KIT_INK), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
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

/* A pill TOUCH tall that is a choice: framed in rule, or filled with steel
 * while ON. Its node has ROLE, a toggle or a radio, in GROUP. WIDTH is its
 * name's with padding, or GROW(0) for an even share of its row. */
static void pill(Clay_String name, bool on, uint32_t role, uint32_t action, int32_t group, Clay_ElementId id,
                 Clay_SizingAxis width) {
    bool pressed = scene_pressed() == action;
    scene_node(role, on ? KIT_PRESSED : 0, group, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {width, CLAY_SIZING_FIXED(BASE.touch)}, .padding = {BASE.chip_pad, BASE.chip_pad, 0, 0},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed),
          .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2),
          .border = {.color = tone(on ? KIT_STEEL : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
        CLAY_TEXT(name, words(BASE.body, on ? KIT_BOLD : KIT_REGULAR, tone(on ? KIT_ON_STEEL : KIT_INK)));
    }
}

static void chip(uint32_t i, int32_t group) {
    pill(text_of(S->destinations[i]), S->picked == (int32_t)i, KIT_ROLE_TOGGLE, KIT_ACTION(KIT_DO_DESTINATION, i), group,
         CLAY_IDI("destination", i), CLAY_SIZING_FIT(BASE.touch));
}

/* The destinations packed into rows of ROOM: where each row starts, and
 * how many rows. */
typedef struct packing {
    uint32_t breaks[KIT_DESTINATIONS + 1];
    uint32_t rows;
} packing;

static const Clay_String FOR = CLAY_STRING_CONST("For");

static uint32_t destination_count(void) {
    return S->destination_count < KIT_DESTINATIONS ? S->destination_count : KIT_DESTINATIONS;
}

static packing pack(float room) {
    packing p = {.rows = 0};
    uint32_t count = destination_count();
    float x = scene_width(FOR, BASE.body.size, KIT_REGULAR) + BASE.for_gap;
    p.breaks[p.rows++] = 0;
    for (uint32_t i = 0; i < count; i++) {
        uint16_t font = S->picked == (int32_t)i ? KIT_BOLD : KIT_REGULAR;
        float w = scene_width(text_of(S->destinations[i]), BASE.body.size, font) + 2 * BASE.chip_pad + 4;
        if (x + w > room && i > p.breaks[p.rows - 1]) {
            p.breaks[p.rows++] = i;
            x = 0;
        }
        x += w + BASE.chip_gap;
    }
    p.breaks[p.rows] = count;
    return p;
}

static void destinations(const packing *p, int32_t parent) {
    if (destination_count() == 0) {
        return;
    }
    Clay_ElementId id = CLAY_ID("destinations");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, parent, 0, CLAY_STRING("Destination"), id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = BASE.chip_gap,
                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        for (uint32_t r = 0; r < p->rows; r++) {
            CLAY({.layout = {.childGap = BASE.chip_gap, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
                if (r == 0) {
                    CLAY({.layout = {.padding = {0, BASE.for_gap - BASE.chip_gap, 0, 0}}}) {
                        CLAY_TEXT(FOR, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
                    }
                }
                for (uint32_t i = p->breaks[r]; i < p->breaks[r + 1]; i++) {
                    chip(i, group);
                }
            }
        }
    }
}

/* What the record bar says a recording goes into while Link is on. */
static const Clay_String INTO = CLAY_STRING_CONST("into the note");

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
    float timer_w = scene_width(seconds >= 600 ? CLAY_STRING("00:00") : CLAY_STRING("0:00"), BASE.timer.size, KIT_BOLD);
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
        CLAY_TEXT(timer, words(BASE.timer, KIT_BOLD, fg));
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
    bool linked = mode(recording || saving ? KIT_INTO : KIT_LINKED);
    Clay_ElementId id = CLAY_ID("record");
    Clay_String name = recording ? (linked ? CLAY_STRING("Stop recording into the note") : CLAY_STRING("Stop recording"))
                       : saving  ? CLAY_STRING("Saving the recording")
                       : linked  ? CLAY_STRING("Start recording into the note")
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
                if (!saving && linked) {
                    one_line(INTO, line(BASE.body, KIT_REGULAR, fg), true);
                }
            }
        }
    }
}

/* The note box, one control: its fill, its frame and, in the mirror, its
 * focus ring hold the note field and, along its foot, the tools. The field
 * has the box less the tools' row. It follows its text: from BASE.note, the box
 * grows with each line the field needs, by the tools' row at most, where
 * the field has the room it would have filling the box, and the text
 * scrolls past it. */
static void note_box(void) {
    Clay_ElementId box = CLAY_ID("note-box"), note = CLAY_ID("note");
    int32_t group = scene_node(KIT_ROLE_GROUP, 0, -1, 0, CLAY_STRING("Note"), box);
    float least = BASE.note - 2 * BASE.frame - BASE.touch;
    float field = scene_fit(KIT_FIELD_NOTE, least, least + BASE.touch);
    scene_field(KIT_FIELD_NOTE, group, CLAY_STRING("Note"), note);
    CLAY({.id = box,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = CLAY_PADDING_ALL(BASE.frame),
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(BASE.box_radius),
          .border = {.color = tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.frame)}}) {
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

/* The dock: the destinations and the record bar, held at the bottom of the
 * viewport, within reach of a thumb, whatever the scroll. */
static float dock_height(const packing *p) {
    float chips = destination_count() == 0 ? 0 : p->rows * BASE.touch + (p->rows - 1) * BASE.chip_gap + BASE.dock_gap;
    return BASE.dock_top + chips + BASE.bar + BASE.dock_bottom;
}

static void dock(float width, const packing *p) {
    Clay_ElementId id = CLAY_ID("dock");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_OVER, -1, 0, CLAY_STRING("Capture"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIXED(dock_height(p))},
                     .padding = {BASE.pad, BASE.pad, BASE.dock_top, BASE.dock_bottom}, .childGap = BASE.dock_gap,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_PAPER)}) {
        /* Its edge, over the padding above the destinations. */
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIXED(1)}},
              .backgroundColor = tone(KIT_RULE), .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {}
        destinations(p, group);
        record_bar(width - 2 * BASE.pad, group);
    }
}

/* The lists ------------------------------------------------------------ */

static void heading(Clay_String title, Clay_ElementId id) {
    scene_node(KIT_ROLE_HEADING, 0, -1, 0, title, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
        CLAY_TEXT(title, words(BASE.head, KIT_BOLD, tone(KIT_INK)));
    }
}

static Clay_String queue_state(uint32_t st) {
    switch (st) {
    case KIT_QUEUE_RECORDING:
        return CLAY_STRING("Recording");
    case KIT_QUEUE_CONFLICT:
        return CLAY_STRING("Conflict");
    case KIT_QUEUE_REFUSED:
        return CLAY_STRING("Refused");
    default:
        return CLAY_STRING("Waiting");
    }
}

/* What a queue entry is: its text's first line, else "Voice note" and its
 * length for one recording, else what it holds. */
static Clay_String queue_what(const kit_queue_row *q) {
    if (q->what.length > 0) {
        return text_of(q->what);
    }
    scene_begin_string();
    if (q->recordings == 1 && q->photos == 0) {
        scene_append_text(CLAY_STRING("Voice note"));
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

static void small_button(Clay_String label, Clay_String name, uint32_t action, int32_t parent, Clay_ElementId id,
                         bool strong) {
    bool pressed = scene_pressed() == action;
    scene_node(KIT_ROLE_BUTTON, 0, parent, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIT(88), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {20, 20, 0, 0},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(KIT_PAPER, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.control_radius),
          .border = {.color = tone(strong ? KIT_INK : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
        CLAY_TEXT(label, words(BASE.body, KIT_BOLD, tone(strong ? KIT_INK : KIT_QUIET)));
    }
}

static void queue_slip(uint32_t i, int32_t list) {
    const kit_queue_row *q = &S->queue[i];
    bool problem = q->state == KIT_QUEUE_CONFLICT || q->state == KIT_QUEUE_REFUSED;
    Clay_String what = queue_what(q), when = text_of(q->when), hint = text_of(q->hint);
    Clay_String st = queue_state(q->state), error = text_of(q->error);
    scene_begin_string();
    scene_append_text(what);
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(when);
    if (hint.length > 0) {
        scene_append_text(CLAY_STRING(", for "));
        scene_append_text(hint);
    }
    scene_append_text(CLAY_STRING(", "));
    scene_append_text(st);
    if (error.length > 0) {
        scene_append_text(CLAY_STRING(": "));
        scene_append_text(error);
    }
    Clay_String said = scene_end_string();
    Clay_ElementId id = CLAY_IDI("queue-entry", i);
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, said, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {12, 16, 14, 14}, .childGap = 14},
          .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(BASE.box_radius)}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(5), CLAY_SIZING_GROW(0)}},
              .backgroundColor = tone(problem ? KIT_AMBER : KIT_CANARY), .cornerRadius = CLAY_CORNER_RADIUS(2.5f)}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 4,
                         .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            one_line(what, line(BASE.body, KIT_REGULAR, tone(KIT_INK)), true);
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 14}}) {
                one_line(when, line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)), false);
                if (hint.length > 0) {
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("for "));
                    scene_append_text(hint);
                    one_line(scene_end_string(), line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)), false);
                }
                one_line(st, line(BASE.meta, KIT_BOLD, tone(problem ? KIT_AMBER : KIT_QUIET)), false);
            }
            if (error.length > 0) {
                CLAY_TEXT(error, words(BASE.meta, KIT_REGULAR, tone(problem ? KIT_AMBER : KIT_QUIET)));
            }
            if (problem) {
                CLAY({.layout = {.padding = {0, 0, 8, 0}, .childGap = 10}}) {
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("Retry "));
                    scene_append_text(what);
                    small_button(CLAY_STRING("Retry"), scene_end_string(), KIT_ACTION(KIT_DO_RETRY, i), item,
                                 CLAY_IDI("retry", i), true);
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

/* The captures not yet received, under the composer, so their coming and
 * going moves nothing above them, headed by how many need a decision or
 * else how many wait. */
static void waiting(void) {
    uint32_t count = S->queue_count < KIT_QUEUE ? S->queue_count : KIT_QUEUE;
    if (count == 0) {
        return;
    }
    uint32_t ready = 0, problems = 0;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t st = S->queue[i].state;
        problems += st == KIT_QUEUE_CONFLICT || st == KIT_QUEUE_REFUSED;
        ready += st == KIT_QUEUE_READY;
    }
    scene_begin_string();
    if (problems > 0) {
        scene_append_uint(problems);
        scene_append_text(CLAY_STRING(" to retry or discard"));
    } else if (ready > 0) {
        scene_append_uint(ready);
        scene_append_text(CLAY_STRING(" waiting to upload"));
    } else {
        scene_append_text(CLAY_STRING("Waiting to upload"));
    }
    Clay_String said = scene_end_string();
    CLAY({.id = CLAY_ID("waiting"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        heading(said, CLAY_ID("waiting-title"));
        Clay_ElementId id = CLAY_ID("queue");
        int32_t list = scene_node(KIT_ROLE_LIST, 0, -1, 0, CLAY_STRING("Waiting to upload"), id);
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 10,
                                   .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            for (uint32_t i = 0; i < count; i++) {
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
        return KIT_RULE;
    }
    return KIT_STEEL;
}

/* What a recent row says first: its first line, or what stands in for it. */
static Clay_String first_of(const kit_recent_row *r, bool *placeholder) {
    Clay_String first = text_of(r->text);
    *placeholder = first.length == 0;
    if (*placeholder) {
        first = r->transcript == KIT_TRANSCRIPT_PENDING  ? CLAY_STRING("(transcribing)")
                : r->transcript == KIT_TRANSCRIPT_FAILED ? CLAY_STRING("(transcription failed)")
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

/* The meta line: the time when WHEN is given, the source and duration, the
 * destination, with DETAILS the targets and the note, cut to what room is
 * left, and the state with its mark at the right. */
static void meta_line(const kit_recent_row *r, Clay_String when, bool details) {
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    Clay_String source = text_of(r->source), duration = text_of(r->duration), hint = text_of(r->hint);
    Clay_String st = text_of(r->state);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 14,
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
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
            /* What it holds, as icons: its recordings' lengths, its
             * photos' count. */
            if (source.length > 0) {
                one_line(source, meta, false);
            }
            Clay_TextElementConfig *held = CLAY_TEXT_CONFIG({.textColor = tone(KIT_QUIET), .fontSize = BASE.meta.size,
                                                             .lineHeight = BASE.meta.line,
                                                             .wrapMode = CLAY_TEXT_WRAP_NONE});
            if (r->recordings > 0) {
                CLAY({.layout = {.childGap = 4, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
                    icon(KIT_ICON_WAVE, BASE.small_icon, KIT_QUIET);
                    scene_begin_string();
                    if (duration.length > 0) {
                        scene_append_text(duration);
                    } else {
                        scene_append_uint(r->recordings);
                    }
                    CLAY_TEXT(scene_end_string(), held);
                }
            }
            if (r->photos > 0) {
                CLAY({.layout = {.childGap = 4, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
                    icon(KIT_ICON_PHOTO, BASE.small_icon, KIT_QUIET);
                    scene_begin_string();
                    scene_append_uint(r->photos);
                    CLAY_TEXT(scene_end_string(), held);
                }
            }
        }
        if (hint.length > 0) {
            scene_begin_string();
            scene_append_text(CLAY_STRING("for "));
            scene_append_text(hint);
            one_line(scene_end_string(), meta, false);
        }
        Clay_String note = text_of(r->note);
        if (details && (r->targets.length > 0 || note.length > 0)) {
            Clay_String targets = r->targets.length > 0 ? targets_said(r) : (Clay_String){0};
            scene_begin_string();
            scene_append_text(targets);
            if (targets.length > 0 && note.length > 0) {
                scene_append_text(CLAY_STRING(". "));
            }
            scene_append_text(note);
            one_line(scene_end_string(), meta, false);
        }
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 8,
                         .childAlignment = {CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_CENTER}}}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(8), CLAY_SIZING_FIXED(8)}},
                  .backgroundColor = tone(state_mark(st)), .cornerRadius = CLAY_CORNER_RADIUS(4)}) {}
            CLAY_TEXT(st, words(BASE.meta, KIT_BOLD, tone(KIT_INK)));
        }
    }
}

static Clay_String targets_said(const kit_recent_row *r) {
    scene_begin_string();
    scene_append_text(CLAY_STRING("to "));
    scene_append_text(text_of(r->targets));
    return scene_end_string();
}

/* A row folded: the first line, and the meta line with the targets and
 * the note, each cut to fit, so every folded row is as tall as the next.
 * The whole row is the control that opens it. */
static void folded_row(uint32_t i, int32_t list) {
    const kit_recent_row *r = &S->recent[i];
    bool placeholder;
    Clay_String first = first_of(r, &placeholder), when = text_of(r->when);
    Clay_ElementId id = CLAY_IDI("recent-item", item_of(i));
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, details_said(r, when), id);
    scene_position(item, S->recent_first + i + 1);
    uint32_t action = KIT_ACTION(KIT_DO_EXPAND, i);
    scene_node(KIT_ROLE_BUTTON, KIT_COLLAPSED, item, action, first, id);
    bool pressed = scene_pressed() == action;
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 14, 14},
                               .childGap = 4, .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_PAPER, 0),
          .cornerRadius = CLAY_CORNER_RADIUS(BASE.press_radius)}) {
        one_line(first, line(BASE.body, KIT_REGULAR, tone(placeholder ? KIT_QUIET : KIT_INK)), true);
        meta_line(r, when, true);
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

/* Recording K of the expanded row: its length under the wave, then its
 * transcript whole, or what stands in for it. */
static void transcript(uint32_t k, int32_t item, float room) {
    const kit_recording *r = &S->recordings[k];
    Clay_String text = text_of(r->transcript);
    scene_begin_string();
    scene_append_text(CLAY_STRING("Recording"));
    if (S->recording_count > 1) {
        scene_append(" ", 1);
        scene_append_uint(k + 1);
    }
    if (r->duration >= 0) {
        scene_append_text(CLAY_STRING(", "));
        clock_text((uint32_t)r->duration);
    }
    Clay_String head = scene_end_string();
    Clay_String stand_in = text.length > 0                         ? (Clay_String){0}
                           : r->state == KIT_TRANSCRIPT_PENDING ? CLAY_STRING("(transcribing)")
                           : r->state == KIT_TRANSCRIPT_FAILED  ? CLAY_STRING("(transcription failed)")
                                                                : CLAY_STRING("(no transcript)");
    Clay_ElementId head_id = CLAY_IDI("recording-head", k), text_id = CLAY_IDI("recording-text", k);
    scene_node(KIT_ROLE_TEXT, 0, item, 0, head, head_id);
    if (stand_in.length > 0) {
        scene_node(KIT_ROLE_TEXT, 0, item, 0, stand_in, text_id);
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 6, .padding = {0, 0, 4, 0},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.id = head_id, .layout = {.childGap = 6, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            icon(KIT_ICON_WAVE, BASE.small_icon, KIT_STEEL);
            CLAY_TEXT(head, words(BASE.meta, KIT_BOLD, tone(KIT_QUIET)));
        }
        CLAY({.id = text_id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
            if (stand_in.length > 0) {
                CLAY_TEXT(stand_in, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
            } else {
                wrapped(text, line(BASE.body, KIT_REGULAR, tone(KIT_INK)), room, 12, item, text);
            }
        }
    }
}

/* The expanded row I's COUNT photos, three across ROOM, each the control
 * that shows it full screen. */
static void photo_grid(uint32_t i, uint32_t count, int32_t item, float room) {
    enum { ACROSS = 3, GAP = 8 };
    float side = (room - (ACROSS - 1) * GAP) / ACROSS;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = GAP, .padding = {0, 0, 4, 0},
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        for (uint32_t at = 0; at < count; at += ACROSS) {
            CLAY({.layout = {.childGap = GAP}}) {
                for (uint32_t k = at; k < count && k < at + ACROSS; k++) {
                    uint32_t action = KIT_ACTION_AT(KIT_DO_VIEW, i, k);
                    bool pressed = scene_pressed() == action;
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("Photo "));
                    scene_append_uint(k + 1);
                    scene_append_text(CLAY_STRING(" of "));
                    scene_append_uint(count);
                    Clay_ElementId id = CLAY_IDI("recent-photo", k);
                    scene_node(KIT_ROLE_BUTTON, 0, item, action, scene_end_string(), id);
                    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIXED(side)}}}) {
                        scene_image(S->photos[k], side, side, 10, tone(KIT_RULE));
                        if (pressed) {
                            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(side), CLAY_SIZING_FIXED(side)}},
                                  .border = {.color = tone(KIT_INK), .width = CLAY_BORDER_OUTSIDE(3)},
                                  .cornerRadius = CLAY_CORNER_RADIUS(10),
                                  .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {}
                        }
                    }
                }
            }
        }
    }
}

/* What the opened row I offers to change, at the foot of its slip: Discard
 * for this device's open note, quiet as the queue's Discard, since Undo
 * takes it back; Restore, in ink, for a note this device discarded. */
static void offer(uint32_t i, int32_t item) {
    if (S->offer != KIT_OFFER_DISCARD && S->offer != KIT_OFFER_RESTORE) {
        return;
    }
    bool restore = S->offer == KIT_OFFER_RESTORE;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 10, 0}}}) {
        if (restore) {
            small_button(CLAY_STRING("Restore"), CLAY_STRING("Restore this note"),
                         KIT_ACTION(KIT_DO_RESTORE_NOTE, i), item, CLAY_ID("restore-note"), true);
        } else {
            small_button(CLAY_STRING("Discard"), CLAY_STRING("Discard this note"),
                         KIT_ACTION(KIT_DO_DISCARD_NOTE, i), item, CLAY_ID("discard-note"), false);
        }
    }
}

/* A row opened: a slip pulled out of the list, with its date and time in
 * full and Hide over the note's whole text, then its details, wrapped. The
 * header is the control that folds it again. The text, each transcript,
 * and the targets and the triage note at the foot can be selected; the
 * targets' and the note's nodes name nothing, as the item's name says
 * them. */
static void open_row(uint32_t i, int32_t list) {
    const kit_recent_row *r = &S->recent[i];
    bool placeholder;
    Clay_String first = first_of(r, &placeholder), stamp = text_of(S->stamp), body = text_of(S->body);
    Clay_String note = text_of(r->note), st = text_of(r->state);
    Clay_TextElementConfig meta = line(BASE.meta, KIT_REGULAR, tone(KIT_QUIET));
    float room = width_now - 2 * BASE.pad - BASE.slip_left - BASE.rail - BASE.rail_gap - BASE.slip_right - 2 * BASE.inset;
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
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 10, 10}}}) {
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.slip_left, BASE.slip_right, 6, 16},
                                   .childGap = BASE.rail_gap},
              .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(BASE.box_radius)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(BASE.rail), CLAY_SIZING_GROW(0)}},
                  .backgroundColor = tone(state_mark(st)), .cornerRadius = CLAY_CORNER_RADIUS(BASE.rail / 2.0f)}) {}
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                CLAY({.id = head, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch + 4)}, .childGap = 12,
                                             .padding = {BASE.inset, BASE.inset, 0, 0}, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
                      .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_SLIP, 0),
                      .cornerRadius = CLAY_CORNER_RADIUS(BASE.press_radius)}) {
                    one_line(stamp.length ? stamp : text_of(r->when), line(BASE.body, KIT_BOLD, tone(KIT_INK)), true);
                    CLAY_TEXT(CLAY_STRING("Hide"), words(BASE.body, KIT_REGULAR, tone(KIT_STEEL)));
                }
                CLAY({.id = text, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                                             .padding = {BASE.inset, BASE.inset, 0, 0}, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                    if (stand_in.length > 0) {
                        CLAY_TEXT(stand_in, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
                    } else {
                        if (body.length > 0) {
                            wrapped(body, line(BASE.body, KIT_REGULAR, tone(KIT_INK)), room, 12, item, body);
                        }
                        for (uint32_t k = 0; k < recordings; k++) {
                            transcript(k, item, room);
                        }
                        if (photos > 0) {
                            photo_grid(i, photos, item, room);
                        }
                    }
                    if (S->body_state == KIT_BODY_CUT) {
                        CLAY_TEXT(CLAY_STRING("(the rest is too long to show here)"),
                                  words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
                    }
                }
                CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {BASE.inset, BASE.inset, 10, 10},
                                 .childGap = 4, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(1)}},
                          .backgroundColor = tone(KIT_RULE)}) {}
                    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(6)}}}) {}
                    meta_line(r, (Clay_String){0}, false);
                    if (r->targets.length > 0) {
                        wrapped(targets_said(r), meta, room, 4, item, (Clay_String){0});
                    }
                    if (note.length > 0) {
                        wrapped(note, meta, room, 4, item, (Clay_String){0});
                    }
                    offer(i, item);
                }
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
        CLAY({.id = id,
              .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = pressed_tone(KIT_PAPER, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BASE.control_radius),
              .border = {.color = tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
            CLAY_TEXT(label, words(BASE.body, KIT_BOLD, tone(KIT_QUIET)));
        }
    }
}

static uint32_t recent_count(void) { return S->recent_count < KIT_RECENT ? S->recent_count : KIT_RECENT; }

/* Whether row I of the window has a rule drawn above it: not the list's
 * first row, nor the row after the open one. */
static bool ruled(uint32_t i) {
    bool after_open = i == 0 ? has(KIT_OPEN_BEFORE) : S->expanded == (int32_t)i - 1;
    return S->recent_first + i > 0 && !after_open;
}

/* Handled, beside the recent list's heading: a toggle that adds the
 * handled items to the list, which otherwise holds the open ones. It
 * carries the mark filed and done rows wear. */
static void handled_toggle(void) {
    bool on = has(KIT_SHOW_HANDLED);
    uint32_t action = KIT_ACTION(KIT_DO_HANDLED, 0);
    bool pressed = scene_pressed() == action;
    Clay_ElementId id = CLAY_ID("handled");
    scene_node(KIT_ROLE_TOGGLE, on ? KIT_PRESSED : 0, -1, action, CLAY_STRING("Show handled notes"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIT(BASE.touch), CLAY_SIZING_FIXED(BASE.touch)}, .padding = {16, 20, 0, 0},
                     .childGap = 8, .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed),
          .cornerRadius = CLAY_CORNER_RADIUS(BASE.touch / 2),
          .border = {.color = tone(on ? KIT_STEEL : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(BASE.edge)}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(8), CLAY_SIZING_FIXED(8)}},
              .backgroundColor = tone(on ? KIT_ON_STEEL : KIT_STEEL), .cornerRadius = CLAY_CORNER_RADIUS(4)}) {}
        CLAY_TEXT(CLAY_STRING("Handled"), words(BASE.body, on ? KIT_BOLD : KIT_REGULAR, tone(on ? KIT_ON_STEEL : KIT_INK)));
    }
}

/* What stands in for an empty recent list. With only open items shown, it
 * points to Handled for the rest. */
static void recent_empty(void) {
    bool open_only = has(KIT_RECENT_LOADED) && !has(KIT_SHOW_HANDLED);
    Clay_String empty = !has(KIT_RECENT_LOADED) ? (has(KIT_OFFLINE) ? CLAY_STRING("Unavailable offline")
                                                                     : CLAY_STRING("Loading"))
                        : open_only             ? CLAY_STRING("No open notes")
                                                : CLAY_STRING("No items yet");
    Clay_String hint = CLAY_STRING("Tap Handled to show notes already filed, done or discarded.");
    Clay_String said = empty;
    if (open_only) {
        scene_begin_string();
        scene_append_text(empty);
        scene_append_text(CLAY_STRING(". "));
        scene_append_text(hint);
        said = scene_end_string();
    }
    Clay_ElementId id = CLAY_ID("recent-empty");
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 10, 10},
                               .childGap = 4, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY_TEXT(empty, words(BASE.body, KIT_REGULAR, tone(KIT_QUIET)));
        if (open_only) {
            CLAY_TEXT(hint, words(BASE.meta, KIT_REGULAR, tone(KIT_QUIET)));
        }
    }
}

/* The recent list's heading with Handled, what stands in for an empty
 * list, and the list its rows' sections fill. */
static void recent_head(void) {
    uint32_t count = recent_count();
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 4,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
            heading(CLAY_STRING("Recent"), CLAY_ID("recent-title"));
            handled_toggle();
        }
        if (count == 0) {
            recent_empty();
        }
    }
    if (count > 0) {
        int32_t list = scene_span(KIT_ROLE_LIST, CLAY_STRING("Recent"), CLAY_ID("recent-list"));
        scene_position(list, S->recent_total);
    }
}

/* Row I of the window, open or folded; a folded row under the room for a
 * rule, drawn where ruled says. */
static void recent_row(uint32_t i) {
    if (S->expanded == (int32_t)i) {
        open_row(i, KIT_SPAN);
        return;
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(1)}},
          .backgroundColor = ruled(i) ? tone(KIT_RULE) : faded(KIT_PAPER, 0)}) {}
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
            pill(labels[i], i == picked, KIT_ROLE_RADIO, KIT_ACTION(control, i), group, CLAY_SIDI(key, i + 1),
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
            CLAY({.id = mic, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BASE.touch)}}}) {}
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

/* The content's sections: the capture, what waits to upload, the recent
 * list's heading, the room for the rows before the window, each row of the
 * window, the room for the rows after it, Show older items and the
 * settings. */
enum section_kind { CAPTURE, WAITING, RECENT, BEFORE, ROW, AFTER, OLDER, SETTINGS };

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
    packing p = pack(width - 2 * BASE.pad);
    sections.below = dock_height(&p) + 24;
    uint32_t n = 0;
    sections.kind[n++] = CAPTURE;
    if (S->queue_count > 0) {
        sections.kind[n++] = WAITING;
    }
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
    case WAITING:
        for (uint32_t q = 0; q < S->queue_count && q < KIT_QUEUE; q++) {
            const kit_queue_row *r = &S->queue[q];
            key = key_text(key_text(key_text(key_text(key, r->what), r->when), r->hint), r->error);
            key = key_word(key_word(key_word(key_word(key, r->recordings), r->photos), r->state), (uint32_t)r->duration);
        }
        key = key_word(key, pressing(KIT_DO_RETRY) || pressing(KIT_DO_DISCARD) ? scene_pressed() : 0);
        break;
    case RECENT:
        key = key_word(key, recent_count() == 0 ? S->flags & (KIT_RECENT_LOADED | KIT_OFFLINE) : 1);
        key = key_word(key, has(KIT_SHOW_HANDLED));
        key = key_word(key, pressing(KIT_DO_HANDLED));
        key = key_word(key, S->queue_count > 0);
        key = key_word(key, S->recent_total);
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
        for (uint32_t t = 0; t < 8; t++) {
            key = key_text(key, texts[t]);
        }
        bool open = S->expanded == (int32_t)row;
        key = key_word(key_word(key_word(key, r->item), r->transcript), open);
        key = key_word(key_word(key, r->recordings), r->photos);
        key = key_word(key, !open && ruled(row));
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
                key = key_word(key, S->photos[k]);
            }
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
    /* Above each part of the page, and between the recent list's parts. */
    uint16_t top = kind == WAITING ? 28 : kind == RECENT ? (S->queue_count > 0 ? 32 : 28)
                   : kind == SETTINGS ? 32 : kind == OLDER ? 4 : 0;
    uint16_t side = kind == CAPTURE ? 0 : BASE.pad;
    uint16_t bottom = kind == SETTINGS ? (uint16_t)sections.below : kind == RECENT && recent_count() > 0 ? 4 : 0;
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
        case WAITING:
            waiting();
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
    packing p = pack(width - 2 * BASE.pad);
    dock(width, &p);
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
