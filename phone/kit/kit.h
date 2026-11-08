/* The kit's host contract: what the WebAssembly module imports from its
 * host, what it exports to it, and the memory layouts the two share.
 *
 * The module is freestanding: no libc, no WASI. Clay lays the screen out;
 * scene.c turns Clay's render commands into the command buffer below and
 * keeps the accessibility tree and the native fields' rects; ui/tray.c
 * declares the screen. JavaScript owns the data and every effect. It writes
 * what the screen shows into the state block, asks for frames, draws their
 * commands on a canvas, mirrors the tree as DOM nodes and carries out the
 * actions the module names. Keys, focus and screen readers reach the
 * controls through the mirror's native elements, so the module takes no key
 * events.
 *
 * Coordinates are CSS pixels. Commands are in viewport coordinates, with the
 * scroll offset already applied; tree nodes and field rects are in content
 * coordinates, so the host can place DOM nodes inside a native scroller.
 * Every multi-byte value is little-endian, as wasm memory is. */

#ifndef KIT_H
#define KIT_H

#include <stddef.h>
#include <stdint.h>

#define KIT_IMPORT(name) __attribute__((import_module("kit"), import_name(#name)))
#define KIT_EXPORT(name) __attribute__((export_name(#name)))

/* Imports, module "kit". These are the module's only imports. ----------- */

/* The advance width of LENGTH bytes of UTF-8 at TEXT, in the host's one
 * typeface at SIZE pixels and WEIGHT (100 to 900). */
KIT_IMPORT(measure_text) float measure_text(const char *text, uint32_t length, uint32_t size, uint32_t weight);

/* The height of one line of text at SIZE pixels: the typeface's ascent plus
 * descent. */
KIT_IMPORT(line_height) float line_height(uint32_t size);

/* A monotonic clock in milliseconds, the clock the host stamps a
 * recording's start with. Every displayed time is computed from it, never
 * from a count of frames. */
KIT_IMPORT(now_ms) double now_ms(void);

/* Exports. ------------------------------------------------------------- */

/* kit_state() -> tray_state *
 *   The state block (below), which the host rewrites whenever what the
 *   screen shows changes. It starts zeroed.
 *
 * kit_frame(width, height, scroll) -> kit_frame_header *
 *   Lays the screen out for a viewport of WIDTH by HEIGHT and draws it with
 *   the content scrolled up by SCROLL. The answer stays valid until the
 *   next call.
 *
 * kit_tree() -> kit_tree_header *
 *   The accessibility tree of the last frame.
 *
 * kit_field_rect(field) -> float[4]
 *   x, y, width and height of a native field in the last frame, in content
 *   coordinates; all zero while the field is not shown. The canvas draws
 *   nothing inside it but a layer over the content, from the frame's cover
 *   down.
 *
 * kit_activate(node) -> action
 *   Activates tree node NODE, as a click, a key or a screen reader does,
 *   and names what the host must carry out (KIT_ACTION below), or 0.
 *
 * kit_pointer(x, y, down) -> changed
 *   A pointer at content coordinates X, Y, pressed or not. The module only
 *   draws the control under a pressed pointer as pressed; activation comes
 *   through kit_activate. Answers 1 when the next frame looks different.
 *
 * kit_level(level)
 *   The input level now, 0 to 1 on the meter's scale, while recording.
 *
 * kit_wake() -> milliseconds
 *   How long until the next frame is due: 0 for the next display frame,
 *   or -1 when nothing changes until the state does.
 *
 * kit_palette() -> uint32_t[KIT_COLORS]
 *   The current theme's colours as 0xRRGGBBAA, for the native fields and
 *   the mirror's focus ring.
 *
 * kit_error() -> code
 *   KIT_OK, or the first layout error since the module started. */

struct tray_state;
struct kit_frame_header;
struct kit_tree_header;
struct tray_state *kit_state(void);
const struct kit_frame_header *kit_frame(float width, float height, float scroll);
const struct kit_tree_header *kit_tree(void);
const float *kit_field_rect(uint32_t field);
uint32_t kit_activate(uint32_t node);
uint32_t kit_pointer(float x, float y, uint32_t down);
void kit_level(float level);
double kit_wake(void);
const uint32_t *kit_palette(void);
uint32_t kit_error(void);

/* Commands ------------------------------------------------------------- */

enum kit_command_kind {
    KIT_RECT = 1,   /* fill x, y, w, h with color, corners rounded by radius */
    KIT_BORDER = 2, /* stroke inside x, y, w, h, size pixels wide, rounded by radius */
    KIT_TEXT = 3,   /* one line of text, its line box at x, y, w, h */
    KIT_CLIP = 4,   /* draw only inside x, y, w, h until the matching KIT_UNCLIP */
    KIT_UNCLIP = 5,
};

typedef struct kit_command {   /* 48 bytes */
    uint32_t kind;             /*  0 */
    float x, y, w, h;          /*  4 */
    uint32_t color;            /* 20: 0xRRGGBBAA */
    float radius;              /* 24 */
    float size;                /* 28: KIT_BORDER line width, KIT_TEXT font size */
    uint32_t weight;           /* 32: KIT_TEXT font weight */
    uint32_t text;             /* 36: KIT_TEXT address of its UTF-8 bytes */
    uint32_t length;           /* 40: KIT_TEXT byte length */
    uint32_t reserved;         /* 44 */
} kit_command;

typedef struct kit_frame_header { /* 16 bytes, then count commands */
    uint32_t count;               /*  0 */
    float content_height;         /*  4: the whole content's height */
    uint32_t background;          /*  8: the colour to clear the canvas to */
    float cover;                  /* 12: the viewport y from which a layer the canvas
                                           draws over the content covers it, or the
                                           viewport's height; native fields are cut there */
} kit_frame_header;

/* The accessibility tree ------------------------------------------------ */

enum kit_role {
    KIT_ROLE_GROUP = 1,   /* a labelled group of controls */
    KIT_ROLE_BUTTON = 2,
    KIT_ROLE_TOGGLE = 3,  /* a button with aria-pressed */
    KIT_ROLE_HEADING = 4, /* a section heading, level 2 */
    KIT_ROLE_LIST = 5,
    KIT_ROLE_ITEM = 6,    /* a list item; its name is its text */
    KIT_ROLE_TEXT = 7,    /* static text */
    KIT_ROLE_FIELD = 8,   /* a native field the host owns; key is its kit_field */
};

enum kit_node_flags {
    KIT_PRESSED = 1,      /* a toggle that is on */
    KIT_EXPANDED = 2,     /* a disclosure button that is open */
    KIT_COLLAPSED = 4,    /* a disclosure button that is closed */
    KIT_DISABLED = 8,
    KIT_OVER = 16,        /* lies over the content, as the canvas draws it */
};

typedef struct kit_node {      /* 40 bytes */
    uint32_t role;             /*  0 */
    uint32_t flags;            /*  4 */
    int32_t parent;            /*  8: the node it lies in, or -1 */
    uint32_t key;              /* 12: stable across frames while it means the same control */
    float x, y, w, h;          /* 16: content coordinates */
    uint32_t name;             /* 32: address of its accessible name, UTF-8 */
    uint32_t length;           /* 36 */
} kit_node;

typedef struct kit_tree_header { /* 8 bytes, then count nodes, parents first */
    uint32_t count;
    uint32_t reserved;
} kit_tree_header;

/* Native fields, by kit_field_rect's argument. */
enum kit_field { KIT_FIELD_NOTE = 0, KIT_FIELD_MICROPHONE = 1, KIT_FIELDS = 2 };

/* Actions: the control in the high bits, the row in the low byte. */
#define KIT_ACTION(control, row) ((uint32_t)(control) << 8 | ((uint32_t)(row) & 0xff))
enum kit_control {
    KIT_DO_DESTINATION = 1, /* row: the destination's index */
    KIT_DO_RECORD = 2,      /* start or stop recording */
    KIT_DO_SEND = 3,        /* send the note */
    KIT_DO_RETRY = 4,       /* row: the queue entry */
    KIT_DO_DISCARD = 5,     /* row: the queue entry */
    KIT_DO_SETTINGS = 6,    /* the settings were opened or closed */
    KIT_DO_EXPAND = 7,      /* row: the recent row to show whole, or to fold again */
    KIT_DO_OLDER = 8,       /* fetch the next older page of recent */
};

/* Colours, by kit_palette's index. */
enum kit_color {
    KIT_PAPER, KIT_SLIP, KIT_INK, KIT_QUIET, KIT_STEEL, KIT_ON_STEEL, KIT_TALLY, KIT_ON_TALLY,
    KIT_AMBER, KIT_CANARY, KIT_RULE, KIT_FOCUS, KIT_COLORS
};

enum kit_error { KIT_OK = 0, KIT_ERROR_ARENA = 1, KIT_ERROR_ELEMENTS = 2, KIT_ERROR_TEXT = 3,
                 KIT_ERROR_LAYOUT = 4, KIT_ERROR_COMMANDS = 5, KIT_ERROR_TREE = 6,
                 KIT_ERROR_DUPLICATE_ID = 7 };

/* The state block --------------------------------------------------------
 *
 * Fixed-size, written by the host in place. Text is UTF-8 in pool, named by
 * a kit_text; the host lays the pool out afresh on each write: every short
 * detail first, then the expanded row's body, targets and note within
 * KIT_BODY bytes of their own, then each free text cut to a line or two, so
 * free text is what a full pool cuts short. Offsets are from the block's
 * start and are checked below. */

enum { KIT_DESTINATIONS = 8, KIT_QUEUE = 24, KIT_RECENT = 100, KIT_BODY = 16384, KIT_POOL = 98304 };

typedef struct kit_text { uint32_t at, length; } kit_text; /* bytes pool[at .. at + length) */

enum kit_flags {
    KIT_DARK = 1,            /* the dark theme */
    KIT_REDUCED_MOTION = 2,  /* prefers-reduced-motion */
    KIT_RECORDING = 4,       /* a recording is running since started */
    KIT_SAVING = 8,          /* a recording is being stopped and stored */
    KIT_HAS_NOTE = 16,       /* the note field holds text */
    KIT_RECENT_LOADED = 32,  /* recent holds the service's answer */
    KIT_OFFLINE = 64,        /* the service could not be reached for recent */
    KIT_MORE = 128,          /* recent's last page was full, so older items may follow */
    KIT_LOADING_OLDER = 256, /* the next older page is being fetched */
};

enum kit_queue_state { KIT_QUEUE_RECORDING = 0, KIT_QUEUE_READY = 1, KIT_QUEUE_CONFLICT = 2,
                       KIT_QUEUE_REFUSED = 3 };

typedef struct kit_queue_row { /* 48 bytes */
    kit_text what;             /*  0: a text's first line; empty for a voice note */
    kit_text when;             /*  8: the capture time, as the host formats it */
    kit_text hint;             /* 16 */
    kit_text error;            /* 24: the last failed attempt, or why it was refused */
    uint32_t voice;            /* 32: 1 for a voice note */
    uint32_t state;            /* 36: kit_queue_state */
    int32_t duration;          /* 40: whole seconds, or -1 */
    uint32_t reserved;         /* 44 */
} kit_queue_row;

enum kit_transcript { KIT_TRANSCRIPT_NONE = 0, KIT_TRANSCRIPT_PENDING = 1, KIT_TRANSCRIPT_FAILED = 2 };

/* What the expanded row's body is showing. */
enum kit_body { KIT_BODY_SHOWN = 0, KIT_BODY_LOADING = 1, KIT_BODY_FAILED = 2,
                KIT_BODY_CUT = 3 /* shown up to KIT_BODY bytes of its own */ };

typedef struct kit_recent_row { /* 72 bytes */
    kit_text text;              /*  0: the first line, or empty */
    kit_text when;              /*  8 */
    kit_text source;            /* 16: "voice", "text", "emacs", ... */
    kit_text duration;          /* 24: "0:42", or empty */
    kit_text hint;              /* 32 */
    kit_text state;             /* 40: open, filed, done or discarded */
    kit_text targets;           /* 48: comma-separated; whole on the expanded row */
    kit_text note;              /* 56: whole on the expanded row */
    uint32_t transcript;        /* 64: kit_transcript, when text is empty */
    uint32_t reserved;          /* 68 */
} kit_recent_row;

typedef struct tray_state {
    uint32_t flags;                            /*    0: kit_flags */
    int32_t picked;                            /*    4: the picked destination, or -1 */
    double started;                            /*    8: now_ms() when recording started */
    uint32_t bitrate;                          /*   16: bits per second */
    uint32_t destination_count;                /*   20 */
    kit_text destinations[KIT_DESTINATIONS];   /*   24 */
    kit_text status;                           /*   88: the last thing that happened */
    uint32_t status_error;                     /*   96: 1 when status reports a failure */
    uint32_t queue_count;                      /*  100 */
    kit_queue_row queue[KIT_QUEUE];            /*  104 */
    uint32_t recent_count;                     /* 1256 */
    int32_t expanded;                          /* 1260: the recent row shown whole, or -1 */
    kit_recent_row recent[KIT_RECENT];         /* 1264 */
    kit_text body;                             /* 8464: the expanded row's whole text */
    kit_text stamp;                            /* 8472: its date and time in full */
    uint32_t body_state;                       /* 8480: kit_body */
    uint32_t reserved;                         /* 8484 */
    char pool[KIT_POOL];                       /* 8488 */
} tray_state;                                  /* 106792 bytes */

#define KIT_CHECK(field, at) _Static_assert(offsetof(tray_state, field) == (at), #field)
KIT_CHECK(started, 8);
KIT_CHECK(destinations, 24);
KIT_CHECK(status, 88);
KIT_CHECK(queue, 104);
KIT_CHECK(recent_count, 1256);
KIT_CHECK(expanded, 1260);
KIT_CHECK(recent, 1264);
KIT_CHECK(body, 8464);
KIT_CHECK(stamp, 8472);
KIT_CHECK(body_state, 8480);
KIT_CHECK(pool, 8488);
_Static_assert(sizeof(tray_state) == 106792, "tray_state size");
_Static_assert(sizeof(kit_command) == 48, "kit_command size");
_Static_assert(sizeof(kit_node) == 40, "kit_node size");
_Static_assert(sizeof(kit_queue_row) == 48, "kit_queue_row size");
_Static_assert(sizeof(kit_recent_row) == 72, "kit_recent_row size");

/* The scene, for the screen's C (scene.c) ------------------------------- */

#include "clay.h"

/* Font ids in Clay's text configs, by weight. */
enum { KIT_REGULAR = 0, KIT_BOLD = 1 };


/* The screen for a WIDTH by HEIGHT viewport scrolled by SCROLL, declared
 * into the layout Clay has open. Its outermost element has the id
 * "screen", whose height is the content's. */
void ui_frame(const tray_state *state, float width, float height, float scroll);
/* The screen's answer to kit_wake, and its own effect of an activation. */
double ui_wake(const tray_state *state);
void ui_activated(uint32_t action);
/* The screen's palette for the theme state asks for. */
const uint32_t *ui_palette(const tray_state *state);

/* A tree node for the element ID, placed once layout has run; answers its
 * index for children to name as parent. ACTION is what activating it does,
 * or 0. */
int32_t scene_node(uint32_t role, uint32_t flags, int32_t parent, uint32_t action, Clay_String name,
                   Clay_ElementId id);
/* The native field FIELD, labelled NAME, is at element ID this frame: a
 * tree node, so it takes its place in the reading and focus order, and
 * kit_field_rect's answer. */
void scene_field(uint32_t field, int32_t parent, Clay_String name, Clay_ElementId id);
/* Floating elements declared from now on, scene_line's texts among them,
 * draw at Z: above the content for a layer that floats over it. */
void scene_layer(int16_t z);
/* The action of the control a pressed pointer is on, or 0. */
uint32_t scene_pressed(void);
/* A layer the canvas draws over the content covers it from content y Y
 * down, this frame. */
void scene_cover(float y);

/* Per-frame strings, kept until the frame is drawn: begin one, append to
 * it, and end it to get the Clay_String. */
void scene_begin_string(void);
void scene_append(const char *chars, uint32_t length);
void scene_append_text(Clay_String text);
void scene_append_uint(uint32_t value);
Clay_String scene_end_string(void);
/* LENGTH bytes at CHARS, as a Clay_String. */
Clay_String scene_string(const char *chars, uint32_t length);
/* One line of TEXT in CONFIG's type that gives way when its row is short of
 * room, drawn cut at a character with an ellipsis after it. Its box takes
 * the text's own width, or with GROW all the room its row leaves. */
void scene_line(Clay_String text, Clay_TextElementConfig config, bool grow);
/* TEXT's width at SIZE in font FONT (KIT_REGULAR or KIT_BOLD). */
float scene_width(Clay_String text, uint16_t size, uint16_t font);

#endif
