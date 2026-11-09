/* The phone app's one screen.
 *
 * The content, top to bottom: what is waiting, the note field and Send,
 * the captures waiting to upload, the recent items and the settings. The
 * dock, the destinations and the record bar, is laid out apart: the host
 * holds it at the bottom of the viewport where a thumb rests, over the
 * content as it scrolls. */

#include "kit.h"

enum {
    PAD = 20,          /* the page's side margin */
    TOUCH = 48,        /* the least height of anything that takes a tap */
    BAR = 112,         /* the record bar's height */
    NOTE = 168,        /* the note field's height */
    DOCK_TOP = 14,     /* the dock's padding above the destinations */
    DOCK_GAP = 12,     /* between the destinations and the record bar */
    DOCK_BOTTOM = 18,
    BAR_RADIUS = 24,
    BUCKET_MS = 80,    /* the trace keeps the loudest level of each bucket */
    HISTORY = 256,     /* buckets kept */
    PITCH = 6,         /* a trace bar and the gap after it */
    STROKE = 3,        /* a trace bar's width */
    TRACE = 64,        /* the trace's height */
    SLIP_LEFT = 12,    /* a slip's padding left of its rail */
    RAIL = 5,          /* a slip's colour rail */
    RAIL_GAP = 14,     /* between the rail and the slip's content */
    SLIP_RIGHT = 16,
    INSET = 8,         /* an opened row's content inside its slip */
    LONG_WORD = 16,    /* bytes a word needs before it can outgrow a line */
};

typedef struct type_step { uint16_t size, line; } type_step;
/* The type scale: meta, body, heading, the record label and the timer. */
static const type_step META = {14, 20}, BODY = {17, 24}, HEAD = {21, 28}, LABEL = {28, 34}, TIMER = {40, 46};

static const uint32_t LIGHT[KIT_COLORS] = {
    [KIT_PAPER] = 0xf0f3efff, [KIT_SLIP] = 0xffffffff,  [KIT_INK] = 0x15241dff,    [KIT_QUIET] = 0x51625aff,
    [KIT_STEEL] = 0x1d6a51ff, [KIT_ON_STEEL] = 0xffffffff, [KIT_TALLY] = 0xc3301fff, [KIT_ON_TALLY] = 0xffffffff,
    [KIT_AMBER] = 0x8a5300ff, [KIT_CANARY] = 0xe9c62eff, [KIT_RULE] = 0xcdd7d1ff,   [KIT_FOCUS] = 0x15241dff,
};
static const uint32_t DARK[KIT_COLORS] = {
    [KIT_PAPER] = 0x13201bff, [KIT_SLIP] = 0x1c2c25ff,  [KIT_INK] = 0xe4eee8ff,    [KIT_QUIET] = 0xa1b5abff,
    [KIT_STEEL] = 0x7ccba8ff, [KIT_ON_STEEL] = 0x0e1f18ff, [KIT_TALLY] = 0xff7a68ff, [KIT_ON_TALLY] = 0x2a0b06ff,
    [KIT_AMBER] = 0xedb85aff, [KIT_CANARY] = 0xe2c447ff, [KIT_RULE] = 0x31443bff,   [KIT_FOCUS] = 0xf2d34aff,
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

static void one_line(Clay_String s, Clay_TextElementConfig config, bool grow) { scene_line(s, config, grow); }

static void clock_text(uint32_t seconds) {
    scene_append_uint(seconds / 60);
    scene_append(":", 1);
    if (seconds % 60 < 10) {
        scene_append("0", 1);
    }
    scene_append_uint(seconds % 60);
}

static bool has(uint32_t flag) { return (S->flags & flag) != 0; }

/* What names recent row I's elements: its item, wherever the row is. */
static uint32_t item_of(uint32_t i) { return S->recent[i].item != 0 ? S->recent[i].item : i; }

/* Capture ----------------------------------------------------------------- */

static void summary(void) {
    uint32_t waiting = 0, problems = 0;
    for (uint32_t i = 0; i < S->queue_count && i < KIT_QUEUE; i++) {
        uint32_t st = S->queue[i].state;
        problems += st == KIT_QUEUE_CONFLICT || st == KIT_QUEUE_REFUSED;
        waiting += st == KIT_QUEUE_READY;
    }
    scene_begin_string();
    uint32_t mark = KIT_STEEL;
    if (problems > 0) {
        scene_append_uint(problems);
        scene_append_text(CLAY_STRING(" to retry or discard"));
        mark = KIT_AMBER;
    } else if (waiting > 0) {
        scene_append_uint(waiting);
        scene_append_text(CLAY_STRING(" waiting to upload"));
        mark = KIT_CANARY;
    } else {
        scene_append_text(CLAY_STRING("Nothing waiting"));
    }
    Clay_String said = scene_end_string();
    Clay_ElementId id = CLAY_ID("summary");
    scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(40)}, .childGap = 10,
                               .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(10), CLAY_SIZING_FIXED(10)}}, .backgroundColor = tone(mark),
              .cornerRadius = CLAY_CORNER_RADIUS(5)}) {}
        one_line(said, line(BODY, problems ? KIT_BOLD : KIT_REGULAR, tone(problems ? KIT_AMBER : KIT_QUIET)), true);
    }
}

static void send_row(void) {
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(TOUCH)}, .childGap = 12,
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        one_line(text_of(S->status), line(BODY, KIT_REGULAR, tone(S->status_error ? KIT_TALLY : KIT_QUIET)), true);
        uint32_t action = KIT_ACTION(KIT_DO_SEND, 0);
        bool ready = has(KIT_HAS_NOTE), pressed = scene_pressed() == action;
        Clay_ElementId id = CLAY_ID("send");
        scene_node(KIT_ROLE_BUTTON, 0, -1, action, CLAY_STRING("Send"), id);
        CLAY({.id = id,
              .layout = {.sizing = {CLAY_SIZING_FIT(96), CLAY_SIZING_FIXED(TOUCH)}, .padding = {28, 28, 0, 0},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = ready ? pressed_tone(KIT_STEEL, pressed) : pressed_tone(KIT_PAPER, pressed),
              .cornerRadius = CLAY_CORNER_RADIUS(14),
              .border = {.color = ready ? tone(KIT_STEEL) : tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(2)}}) {
            CLAY_TEXT(CLAY_STRING("Send"), words(BODY, KIT_BOLD, tone(ready ? KIT_ON_STEEL : KIT_QUIET)));
        }
    }
}

static void chip(uint32_t i, int32_t group) {
    Clay_String name = text_of(S->destinations[i]);
    bool picked = S->picked == (int32_t)i;
    uint32_t action = KIT_ACTION(KIT_DO_DESTINATION, i);
    bool pressed = scene_pressed() == action;
    Clay_ElementId id = CLAY_IDI("destination", i);
    scene_node(KIT_ROLE_TOGGLE, picked ? KIT_PRESSED : 0, group, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIT(TOUCH), CLAY_SIZING_FIXED(TOUCH)}, .padding = {20, 20, 0, 0},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(picked ? KIT_STEEL : KIT_SLIP, pressed),
          .cornerRadius = CLAY_CORNER_RADIUS(TOUCH / 2),
          .border = {.color = tone(picked ? KIT_STEEL : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(2)}}) {
        CLAY_TEXT(name, words(BODY, picked ? KIT_BOLD : KIT_REGULAR, tone(picked ? KIT_ON_STEEL : KIT_INK)));
    }
}

/* The destinations packed into rows of ROOM: where each row starts, and
 * how many rows. */
typedef struct packing {
    uint32_t breaks[KIT_DESTINATIONS + 1];
    uint32_t rows;
} packing;

static const Clay_String FOR = CLAY_STRING_CONST("For");
enum { CHIP_PAD = 20, CHIP_GAP = 8, FOR_GAP = 12 };

static uint32_t destination_count(void) {
    return S->destination_count < KIT_DESTINATIONS ? S->destination_count : KIT_DESTINATIONS;
}

static packing pack(float room) {
    packing p = {.rows = 0};
    uint32_t count = destination_count();
    float x = scene_width(FOR, BODY.size, KIT_REGULAR) + FOR_GAP;
    p.breaks[p.rows++] = 0;
    for (uint32_t i = 0; i < count; i++) {
        uint16_t font = S->picked == (int32_t)i ? KIT_BOLD : KIT_REGULAR;
        float w = scene_width(text_of(S->destinations[i]), BODY.size, font) + 2 * CHIP_PAD + 4;
        if (x + w > room && i > p.breaks[p.rows - 1]) {
            p.breaks[p.rows++] = i;
            x = 0;
        }
        x += w + CHIP_GAP;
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
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = CHIP_GAP,
                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        for (uint32_t r = 0; r < p->rows; r++) {
            CLAY({.layout = {.childGap = CHIP_GAP, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
                if (r == 0) {
                    CLAY({.layout = {.padding = {0, FOR_GAP - CHIP_GAP, 0, 0}}}) {
                        CLAY_TEXT(FOR, words(BODY, KIT_REGULAR, tone(KIT_QUIET)));
                    }
                }
                for (uint32_t i = p->breaks[r]; i < p->breaks[r + 1]; i++) {
                    chip(i, group);
                }
            }
        }
    }
}

/* The record bar while recording: the timer, the input level and Stop. */
static void recording_face(float inner) {
    double elapsed = now_ms() - S->started;
    uint32_t seconds = elapsed > 0 ? (uint32_t)(elapsed / 1000) : 0;
    scene_begin_string();
    clock_text(seconds);
    Clay_String timer = scene_end_string();
    Clay_String stop = CLAY_STRING("Stop");
    Clay_Color fg = tone(KIT_ON_TALLY);
    float timer_w = scene_width(seconds >= 600 ? CLAY_STRING("00:00") : CLAY_STRING("0:00"), TIMER.size, KIT_BOLD);
    float stop_w = 16 + 10 + scene_width(stop, HEAD.size, KIT_BOLD);
    float room = inner - 2 * 24 - timer_w - stop_w - 2 * 20;
    if (room < PITCH) {
        room = PITCH;
    }
    CLAY({.id = CLAY_ID("timer"), .layout = {.sizing = {CLAY_SIZING_FIXED(timer_w), CLAY_SIZING_FIT(0)}}}) {
        CLAY_TEXT(timer, words(TIMER, KIT_BOLD, fg));
    }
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
        uint32_t bars = (uint32_t)(room / PITCH);
        int64_t now = bucket_at(elapsed);
        double into = elapsed - (double)now * BUCKET_MS;
        float slide = (float)(into / BUCKET_MS) * PITCH;
        CLAY({.id = CLAY_ID("meter"),
              .layout = {.sizing = {CLAY_SIZING_FIXED(room), CLAY_SIZING_FIXED(TRACE)}, .childGap = PITCH - STROKE,
                         .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
              .clip = {.horizontal = true, .childOffset = {PITCH - slide, 0}}}) {
            for (uint32_t i = 0; i <= bars; i++) {
                int64_t b = now - (int64_t)(bars - i);
                float h = b < 0 ? 0 : 4 + peak_at(b) * (TRACE - 4);
                CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(STROKE), CLAY_SIZING_FIXED(h)}},
                      .backgroundColor = b < 0 ? faded(KIT_ON_TALLY, 0) : fg,
                      .cornerRadius = CLAY_CORNER_RADIUS(STROKE / 2.0f)}) {}
            }
        }
    }
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 10,
                     .childAlignment = {CLAY_ALIGN_X_RIGHT, CLAY_ALIGN_Y_CENTER}}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(16), CLAY_SIZING_FIXED(16)}}, .backgroundColor = fg,
              .cornerRadius = CLAY_CORNER_RADIUS(3)}) {}
        CLAY_TEXT(stop, words(HEAD, KIT_BOLD, fg));
    }
}

static void record_bar(float inner, int32_t parent) {
    bool recording = has(KIT_RECORDING), saving = has(KIT_SAVING) && !recording;
    uint32_t action = KIT_ACTION(KIT_DO_RECORD, 0);
    bool pressed = scene_pressed() == action;
    uint32_t back = recording ? KIT_TALLY : saving ? KIT_QUIET : KIT_STEEL;
    Clay_ElementId id = CLAY_ID("record");
    Clay_String name = recording ? CLAY_STRING("Stop recording")
                       : saving  ? CLAY_STRING("Saving the recording")
                                 : CLAY_STRING("Start recording");
    scene_node(KIT_ROLE_BUTTON, saving ? KIT_DISABLED : 0, parent, saving ? 0 : action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(BAR)}, .padding = {24, 24, 0, 0},
                     .childGap = 20, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(back, pressed), .cornerRadius = CLAY_CORNER_RADIUS(BAR_RADIUS)}) {
        if (recording) {
            recording_face(inner);
        } else {
            Clay_Color fg = tone(saving ? KIT_PAPER : KIT_ON_STEEL);
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(24), CLAY_SIZING_FIXED(24)}}, .backgroundColor = fg,
                  .cornerRadius = CLAY_CORNER_RADIUS(12)}) {}
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)},
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                CLAY_TEXT(saving ? CLAY_STRING("Saving") : CLAY_STRING("Record"), words(LABEL, KIT_BOLD, fg));
                if (!saving && S->picked >= 0 && (uint32_t)S->picked < S->destination_count) {
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("for "));
                    scene_append_text(text_of(S->destinations[S->picked]));
                    one_line(scene_end_string(), line(BODY, KIT_REGULAR, fg), true);
                }
            }
        }
    }
}

/* The top of the content: what is waiting, the note field and Send. */
static void capture(void) {
    CLAY({.id = CLAY_ID("capture"),
          .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {PAD, PAD, 8, 0},
                     .childGap = 14, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        summary();
        Clay_ElementId note = CLAY_ID("note");
        scene_field(KIT_FIELD_NOTE, -1, CLAY_STRING("Note"), note);
        CLAY({.id = note, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(NOTE)}}}) {}
        send_row();
    }
}

/* The dock: the destinations and the record bar, held at the bottom of the
 * viewport, within reach of a thumb, whatever the scroll. */
static float dock_height(const packing *p) {
    float chips = destination_count() == 0 ? 0 : p->rows * TOUCH + (p->rows - 1) * CHIP_GAP + DOCK_GAP;
    return DOCK_TOP + chips + BAR + DOCK_BOTTOM;
}

static void dock(float width, const packing *p) {
    Clay_ElementId id = CLAY_ID("dock");
    int32_t group = scene_node(KIT_ROLE_GROUP, KIT_OVER, -1, 0, CLAY_STRING("Capture"), id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIXED(dock_height(p))},
                     .padding = {PAD, PAD, DOCK_TOP, DOCK_BOTTOM}, .childGap = DOCK_GAP,
                     .layoutDirection = CLAY_TOP_TO_BOTTOM},
          .backgroundColor = tone(KIT_PAPER)}) {
        /* Its edge, over the padding above the destinations. */
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(width), CLAY_SIZING_FIXED(1)}},
              .backgroundColor = tone(KIT_RULE), .floating = {.attachTo = CLAY_ATTACH_TO_PARENT}}) {}
        destinations(p, group);
        record_bar(width - 2 * PAD, group);
    }
}

/* The lists ------------------------------------------------------------ */

static void heading(Clay_String title, Clay_ElementId id) {
    scene_node(KIT_ROLE_HEADING, 0, -1, 0, title, id);
    CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
        CLAY_TEXT(title, words(HEAD, KIT_BOLD, tone(KIT_INK)));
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

/* What a queue entry is: its text's first line, or "Voice note" and its
 * length. */
static Clay_String queue_what(const kit_queue_row *q) {
    if (!q->voice) {
        return text_of(q->what);
    }
    scene_begin_string();
    scene_append_text(CLAY_STRING("Voice note"));
    if (q->duration >= 0) {
        scene_append(" ", 1);
        clock_text((uint32_t)q->duration);
    }
    return scene_end_string();
}

static void small_button(Clay_String label, Clay_String name, uint32_t action, int32_t parent, Clay_ElementId id,
                         bool strong) {
    bool pressed = scene_pressed() == action;
    scene_node(KIT_ROLE_BUTTON, 0, parent, action, name, id);
    CLAY({.id = id,
          .layout = {.sizing = {CLAY_SIZING_FIT(88), CLAY_SIZING_FIXED(TOUCH)}, .padding = {20, 20, 0, 0},
                     .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(KIT_PAPER, pressed), .cornerRadius = CLAY_CORNER_RADIUS(14),
          .border = {.color = tone(strong ? KIT_INK : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(2)}}) {
        CLAY_TEXT(label, words(BODY, KIT_BOLD, tone(strong ? KIT_INK : KIT_QUIET)));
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
          .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(16)}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(5), CLAY_SIZING_GROW(0)}},
              .backgroundColor = tone(problem ? KIT_AMBER : KIT_CANARY), .cornerRadius = CLAY_CORNER_RADIUS(2.5f)}) {}
        CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 4,
                         .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
            one_line(what, line(BODY, KIT_REGULAR, tone(KIT_INK)), true);
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 14}}) {
                one_line(when, line(META, KIT_REGULAR, tone(KIT_QUIET)), false);
                if (hint.length > 0) {
                    scene_begin_string();
                    scene_append_text(CLAY_STRING("for "));
                    scene_append_text(hint);
                    one_line(scene_end_string(), line(META, KIT_REGULAR, tone(KIT_QUIET)), false);
                }
                one_line(st, line(META, KIT_BOLD, tone(problem ? KIT_AMBER : KIT_QUIET)), false);
            }
            if (error.length > 0) {
                CLAY_TEXT(error, words(META, KIT_REGULAR, tone(problem ? KIT_AMBER : KIT_QUIET)));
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

static void waiting(void) {
    uint32_t count = S->queue_count < KIT_QUEUE ? S->queue_count : KIT_QUEUE;
    if (count == 0) {
        return;
    }
    CLAY({.id = CLAY_ID("waiting"), .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                                               .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
        heading(CLAY_STRING("Waiting to upload"), CLAY_ID("waiting-title"));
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
                                                         : CLAY_STRING("(empty)");
    }
    return first;
}

/* A row's details as one sentence, for its list item: WHEN, then its
 * source, duration, destination, state, targets and note. */
static Clay_String details_said(const kit_recent_row *r, Clay_String when) {
    Clay_String parts[] = {when, text_of(r->source), text_of(r->duration), text_of(r->hint), text_of(r->state)};
    Clay_String targets = text_of(r->targets), note = text_of(r->note);
    scene_begin_string();
    bool any = false;
    for (uint32_t p = 0; p < sizeof parts / sizeof parts[0]; p++) {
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
    Clay_TextElementConfig meta = line(META, KIT_REGULAR, tone(KIT_QUIET));
    Clay_String source = text_of(r->source), duration = text_of(r->duration), hint = text_of(r->hint);
    Clay_String st = text_of(r->state);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 14,
                     .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}}}) {
        if (when.length > 0) {
            one_line(when, meta, false);
        }
        scene_begin_string();
        scene_append_text(source);
        if (duration.length > 0) {
            scene_append(" ", 1);
            scene_append_text(duration);
        }
        one_line(scene_end_string(), meta, false);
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
            CLAY_TEXT(st, words(META, KIT_BOLD, tone(KIT_INK)));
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
          .cornerRadius = CLAY_CORNER_RADIUS(12)}) {
        one_line(first, line(BODY, KIT_REGULAR, tone(placeholder ? KIT_QUIET : KIT_INK)), true);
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

/* TEXT wrapped to ROOM in CONFIG's type, in paragraphs split at blank
 * lines, GAP apart; a single line break stays inside its paragraph. */
static void wrapped(Clay_String text, Clay_TextElementConfig config, float room, uint16_t gap) {
    const char *at = text.chars, *end = text.chars + text.length;
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = gap,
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

/* A row opened: a slip pulled out of the list, with its date and time in
 * full and Hide over the note's whole text, then its details, wrapped. The
 * header is the control that folds it again. */
static void open_row(uint32_t i, int32_t list) {
    const kit_recent_row *r = &S->recent[i];
    bool placeholder;
    Clay_String first = first_of(r, &placeholder), stamp = text_of(S->stamp), body = text_of(S->body);
    Clay_String note = text_of(r->note), st = text_of(r->state);
    Clay_TextElementConfig meta = line(META, KIT_REGULAR, tone(KIT_QUIET));
    float room = width_now - 2 * PAD - SLIP_LEFT - RAIL - RAIL_GAP - SLIP_RIGHT - 2 * INSET;
    Clay_ElementId id = CLAY_IDI("recent-item", item_of(i)), head = CLAY_IDI("recent-head", item_of(i));
    Clay_ElementId text = CLAY_IDI("recent-body", item_of(i));
    int32_t item = scene_node(KIT_ROLE_ITEM, 0, list, 0, details_said(r, stamp.length ? stamp : text_of(r->when)), id);
    scene_position(item, S->recent_first + i + 1);
    uint32_t action = KIT_ACTION(KIT_DO_EXPAND, i);
    scene_node(KIT_ROLE_BUTTON, KIT_EXPANDED, item, action, first, head);
    bool pressed = scene_pressed() == action;
    Clay_String stand_in = S->body_state == KIT_BODY_LOADING  ? CLAY_STRING("(loading)")
                           : S->body_state == KIT_BODY_FAILED ? CLAY_STRING("(could not load the whole note)")
                           : body.length == 0                 ? first
                                                              : (Clay_String){0};
    scene_node(KIT_ROLE_TEXT, 0, item, 0, stand_in.length ? stand_in : body, text);
    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {0, 0, 10, 10}}}) {
        CLAY({.id = id, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {SLIP_LEFT, SLIP_RIGHT, 6, 16},
                                   .childGap = RAIL_GAP},
              .backgroundColor = tone(KIT_SLIP), .cornerRadius = CLAY_CORNER_RADIUS(16)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(RAIL), CLAY_SIZING_GROW(0)}},
                  .backgroundColor = tone(state_mark(st)), .cornerRadius = CLAY_CORNER_RADIUS(RAIL / 2.0f)}) {}
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                             .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                CLAY({.id = head, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(TOUCH + 4)}, .childGap = 12,
                                             .padding = {INSET, INSET, 0, 0}, .childAlignment = {.y = CLAY_ALIGN_Y_CENTER}},
                      .backgroundColor = pressed ? faded(KIT_RULE, 0.6f) : faded(KIT_SLIP, 0),
                      .cornerRadius = CLAY_CORNER_RADIUS(12)}) {
                    one_line(stamp.length ? stamp : text_of(r->when), line(BODY, KIT_BOLD, tone(KIT_INK)), true);
                    CLAY_TEXT(CLAY_STRING("Hide"), words(BODY, KIT_REGULAR, tone(KIT_STEEL)));
                }
                CLAY({.id = text, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .childGap = 12,
                                             .padding = {INSET, INSET, 0, 0}, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                    if (stand_in.length > 0) {
                        CLAY_TEXT(stand_in, words(BODY, KIT_REGULAR, tone(KIT_QUIET)));
                    } else {
                        wrapped(body, line(BODY, KIT_REGULAR, tone(KIT_INK)), room, 12);
                    }
                    if (S->body_state == KIT_BODY_CUT) {
                        CLAY_TEXT(CLAY_STRING("(the rest is too long to show here)"),
                                  words(META, KIT_REGULAR, tone(KIT_QUIET)));
                    }
                }
                CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}, .padding = {INSET, INSET, 10, 10},
                                 .childGap = 4, .layoutDirection = CLAY_TOP_TO_BOTTOM}}) {
                    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(1)}},
                          .backgroundColor = tone(KIT_RULE)}) {}
                    CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(6)}}}) {}
                    meta_line(r, (Clay_String){0}, false);
                    if (r->targets.length > 0) {
                        wrapped(targets_said(r), meta, room, 4);
                    }
                    if (note.length > 0) {
                        wrapped(note, meta, room, 4);
                    }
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
              .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(TOUCH)},
                         .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
              .backgroundColor = pressed_tone(KIT_PAPER, pressed), .cornerRadius = CLAY_CORNER_RADIUS(14),
              .border = {.color = tone(KIT_RULE), .width = CLAY_BORDER_OUTSIDE(2)}}) {
            CLAY_TEXT(label, words(BODY, KIT_BOLD, tone(KIT_QUIET)));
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
          .layout = {.sizing = {CLAY_SIZING_FIT(TOUCH), CLAY_SIZING_FIXED(TOUCH)}, .padding = {16, 20, 0, 0},
                     .childGap = 8, .childAlignment = {CLAY_ALIGN_X_CENTER, CLAY_ALIGN_Y_CENTER}},
          .backgroundColor = pressed_tone(on ? KIT_STEEL : KIT_SLIP, pressed),
          .cornerRadius = CLAY_CORNER_RADIUS(TOUCH / 2),
          .border = {.color = tone(on ? KIT_STEEL : KIT_RULE), .width = CLAY_BORDER_OUTSIDE(2)}}) {
        CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(8), CLAY_SIZING_FIXED(8)}},
              .backgroundColor = tone(on ? KIT_ON_STEEL : KIT_STEEL), .cornerRadius = CLAY_CORNER_RADIUS(4)}) {}
        CLAY_TEXT(CLAY_STRING("Handled"), words(BODY, on ? KIT_BOLD : KIT_REGULAR, tone(on ? KIT_ON_STEEL : KIT_INK)));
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
        CLAY_TEXT(empty, words(BODY, KIT_REGULAR, tone(KIT_QUIET)));
        if (open_only) {
            CLAY_TEXT(hint, words(META, KIT_REGULAR, tone(KIT_QUIET)));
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
              .cornerRadius = CLAY_CORNER_RADIUS(12)}) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIT(0)}}}) {
                CLAY_TEXT(CLAY_STRING("Settings"), words(HEAD, KIT_BOLD, tone(KIT_INK)));
            }
            CLAY_TEXT(settings_open ? CLAY_STRING("Hide") : CLAY_STRING("Show"), words(BODY, KIT_REGULAR, tone(KIT_STEEL)));
        }
        if (settings_open) {
            CLAY_TEXT(CLAY_STRING("Microphone"), words(META, KIT_BOLD, tone(KIT_QUIET)));
            Clay_ElementId mic = CLAY_ID("microphone");
            scene_field(KIT_FIELD_MICROPHONE, -1, CLAY_STRING("Microphone"), mic);
            CLAY({.id = mic, .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_FIXED(TOUCH)}}}) {}
            scene_begin_string();
            scene_append_text(CLAY_STRING("Bitrate "));
            scene_append_uint(S->bitrate / 1000);
            scene_append_text(CLAY_STRING(" kbps"));
            Clay_String said = scene_end_string();
            Clay_ElementId rate = CLAY_ID("bitrate");
            scene_node(KIT_ROLE_TEXT, 0, -1, 0, said, rate);
            CLAY({.id = rate, .layout = {.padding = {0, 0, 6, 0}, .childGap = 10}}) {
                CLAY_TEXT(CLAY_STRING("Bitrate"), words(META, KIT_BOLD, tone(KIT_QUIET)));
                CLAY_TEXT(scene_string(said.chars + 8, (uint32_t)said.length - 8), words(META, KIT_REGULAR, tone(KIT_INK)));
            }
        }
    }
}

/* The contract's screen side ------------------------------------------------ */

const uint32_t *ui_palette(const tray_state *state) { return state->flags & KIT_DARK ? DARK : LIGHT; }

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
    packing p = pack(width - 2 * PAD);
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
static bool pressing(uint32_t control) { return scene_pressed() >> 8 == control; }

kit_section ui_section_key(uint32_t i) {
    uint32_t kind = sections.kind[i];
    uint64_t key = key_word(14695981039346656037ULL, kind);
    switch (kind) {
    case CAPTURE:
        key = key_word(key, S->queue_count);
        for (uint32_t q = 0; q < S->queue_count && q < KIT_QUEUE; q++) {
            key = key_word(key, S->queue[q].state);
        }
        key = key_text(key, S->status);
        key = key_word(key, S->status_error);
        key = key_word(key, has(KIT_HAS_NOTE));
        key = key_word(key, pressing(KIT_DO_SEND));
        break;
    case WAITING:
        for (uint32_t q = 0; q < S->queue_count && q < KIT_QUEUE; q++) {
            const kit_queue_row *r = &S->queue[q];
            key = key_text(key_text(key_text(key_text(key, r->what), r->when), r->hint), r->error);
            key = key_word(key_word(key_word(key, r->voice), r->state), (uint32_t)r->duration);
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
        key = key_word(key, !open && ruled(row));
        key = key_word(key, scene_pressed() == KIT_ACTION(KIT_DO_EXPAND, row));
        if (open) {
            key = key_word(key_text(key_text(key, S->body), S->stamp), S->body_state);
        }
        return (kit_section){key, row, S->recent_first + row + 1};
    }
    case OLDER:
        key = key_word(key, has(KIT_LOADING_OLDER));
        key = key_word(key, pressing(KIT_DO_OLDER));
        break;
    default:
        key = key_word(key_word(key, settings_open), S->bitrate);
        key = key_word(key, pressing(KIT_DO_SETTINGS));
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
    uint16_t side = kind == CAPTURE ? 0 : PAD;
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
    packing p = pack(width - 2 * PAD);
    dock(width, &p);
}

double ui_wake(const tray_state *state) {
    if (!(state->flags & KIT_RECORDING)) {
        return -1;
    }
    return state->flags & KIT_REDUCED_MOTION ? 100 : 0;
}

void ui_activated(uint32_t action) {
    if (action >> 8 == KIT_DO_SETTINGS) {
        settings_open = !settings_open;
    }
}
