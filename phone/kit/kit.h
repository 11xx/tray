/* The kit's host contract: what the WebAssembly module imports from its
 * host, what it exports to it, and the memory layouts the two share.
 *
 * The module is freestanding: no libc, no WASI. gishur lays the screen out;
 * scene.c turns solved layout trees into the command buffers below and
 * keeps the accessibility tree and the native fields' rects; ui/tray.c
 * declares the screen. JavaScript owns the data and every effect. It writes
 * what the screen shows into the state block, asks for layouts, draws their
 * commands on canvases, mirrors the tree as DOM nodes and carries out the
 * actions the module names. Keys, focus and screen readers reach the
 * controls through the mirror's native elements, so the module takes no key
 * events.
 *
 * The screen has two parts, laid out apart. The content scrolls: the host
 * draws it into canvases inside a native scroller, beside the mirror and
 * the native fields, so the browser scrolls all of them together and a
 * scroll costs the module nothing. The dock stays at the bottom of the
 * viewport over the content, and on the software keyboard while it is up:
 * the host draws it on a layer of its own, which alone redraws while a
 * recording runs. A native field may lie in either part.
 *
 * Coordinates are CSS pixels. The content's commands, nodes and field rects
 * are in content coordinates, from the content's top left; the dock's are in
 * dock coordinates, from the dock's top left. Every multi-byte value is
 * little-endian, as wasm memory is. */

#ifndef KIT_H
#define KIT_H

#include <stdbool.h>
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
 * kit_layout(width) -> kit_frame_header *
 *   Lays the screen out for a viewport WIDTH wide and answers the content's
 *   commands, for its whole height. The tree and the field rects follow
 *   it. Only the state, the width and kit_press's and kit_field_content's
 *   effects change a layout, so the host lays out again only after them.
 *   The content is a column of sections (ui_sections), each laid out on
 *   its own and kept while its key stays the same, so a layout lays out
 *   again only the sections whose look changed, and moves the rest. When
 *   no section changed or moved, as for a change only the dock shows, the
 *   commands and their generation stay as they were. The answer stays
 *   valid until the next call.
 *
 * kit_dock() -> kit_frame_header *
 *   Lays the dock alone out again, at the last layout's width and for the
 *   clock now, and answers its commands; the header's height is the dock's.
 *   It leaves the content, the tree and the field rects as they are. The
 *   answer is at the same address every time, and kit_layout lays the dock
 *   out there too, so a frame that lays the content out needs no kit_dock.
 *   The answer stays valid until the next call of either.
 *
 * kit_tree() -> kit_tree_header *
 *   The accessibility tree of the last layout: the dock's nodes, which come
 *   first in the reading order, then the content's.
 *
 * kit_sections() -> kit_sections_header *
 *   The last layout's sections (ui_sections), top to bottom: where each
 *   lies in the content, and the recent row it shows, so the host can
 *   place the rows the state block leaves out.
 *
 * kit_field_rect(field) -> float[4]
 *   x, y, width and height of a native field in the last layout, in the
 *   coordinates of the part it lies in, the content's or the dock's; all
 *   zero while the field is not shown. That part's commands draw inside it
 *   only what encloses it whole, as the fill and the frame of a box it lies
 *   in, and what the field leaves room for, as a choice's chevron.
 *
 * kit_lines() -> kit_lines_header *
 *   The dock's progress lines in its last layout, kit_layout's or
 *   kit_dock's (kit_line below): where each lies and how it runs. The
 *   dock's commands draw none of them; the host draws each over the dock's
 *   drawing and runs it on the page's compositor, so a line that runs
 *   costs the module no layout.
 *
 * kit_field_content(field, height) -> changed
 *   The height the native field FIELD's content takes at the field's
 *   width, its padding included: for a textarea, its scrollHeight while
 *   its own height is none. A dock's field that follows its content
 *   (scene_fit) takes it at the next layout; answers 1 when that changes
 *   the field's height in it, so the host lays out again, else 0. Content
 *   that changes within the field's least height, or past its most, which
 *   the field then scrolls, changes nothing.
 *
 * kit_activate(node) -> action
 *   Activates tree node NODE, as a click, a key or a screen reader does,
 *   and names what the host must carry out (KIT_ACTION below), or 0.
 *
 * kit_action(node) -> action
 *   What activating tree node NODE would name, without activating it, so
 *   the host can tell the app which control a pointer holds down.
 *
 * kit_press(node, down) -> shown
 *   A pointer went down on tree node NODE, or came up. The module only
 *   draws a pressed control as pressed; activation comes through
 *   kit_activate. Answers the parts that look different (KIT_SHOWN below),
 *   or 0.
 *
 * kit_level(level)
 *   The input level now, 0 to 1 on the meter's scale, while recording.
 *
 * kit_wake() -> milliseconds
 *   How long until the dock's next frame is due: 0 for the next display
 *   frame, or -1 when nothing changes until the state does.
 *
 * kit_palette() -> uint32_t[KIT_COLORS]
 *   The current appearance's colours as 0xRRGGBBAA, for the page around the
 *   canvases: the native fields, the mirror's focus ring and its selection,
 *   and the browser's theme colour.
 *
 * kit_error() -> code
 *   KIT_OK, or the first layout error since the module started. */

struct tray_state;
struct kit_frame_header;
struct kit_tree_header;
struct kit_lines_header;
struct tray_state *kit_state(void);
const struct kit_frame_header *kit_layout(float width);
const struct kit_frame_header *kit_dock(void);
const struct kit_tree_header *kit_tree(void);
const struct kit_sections_header *kit_sections(void);
const float *kit_field_rect(uint32_t field);
const struct kit_lines_header *kit_lines(void);
uint32_t kit_field_content(uint32_t field, float height);
uint32_t kit_activate(uint32_t node);
uint32_t kit_action(uint32_t node);
uint32_t kit_press(uint32_t node, uint32_t down);
void kit_level(float level);
double kit_wake(void);
const uint32_t *kit_palette(void);
uint32_t kit_error(void);

/* Commands ------------------------------------------------------------- */

enum kit_command_kind {
    KIT_RECT = 1,   /* fill x, y, w, h with color, corners rounded by radius */
    KIT_BORDER = 2, /* stroke inside x, y, w, h, size pixels wide, rounded by radius */
    KIT_TEXT = 3,   /* a line of text, its line box at x, y, w, h; with cut, the text
                       too wide for w, on at most cut lines that share h, broken after
                       a space, else at a character, the last cut at a character
                       with an ellipsis after it */
    KIT_CLIP = 4,   /* draw only inside x, y, w, h until the matching KIT_UNCLIP; with
                       scrolls, what it holds moved left by the scroll of the node
                       that scrolls sideways (KIT_SCROLLS) */
    KIT_UNCLIP = 5,
    KIT_ICON = 6,   /* the icon icon (kit_icon) stroked in color, fitted to x, y, w, h */
    KIT_IMAGE = 7,  /* the image image, cropped to fill x, y, w, h, corners rounded by
                       radius; color fills the box until the host holds the image */
};

/* The icons: vector paths the host keeps (draw.js), all on one 24-unit
 * grid and stroked 2 units wide with round ends, so an icon of any size
 * keeps the set's weight. */
enum kit_icon { KIT_ICON_LINK = 1, KIT_ICON_PHOTO = 2, KIT_ICON_CAMERA = 3, KIT_ICON_REMOVE = 4,
                KIT_ICON_WAVE = 5, KIT_ICON_SWITCH = 6, KIT_ICON_CHEVRON = 7, KIT_ICON_TRAY = 8,
                KIT_ICON_ADD = 9, KIT_ICON_BIN = 10 };

typedef struct kit_command {   /* 48 bytes */
    uint32_t kind;             /*  0 */
    float x, y, w, h;          /*  4 */
    uint32_t color;            /* 20: 0xRRGGBBAA */
    union {
        float radius;          /* 24: KIT_RECT, KIT_BORDER and KIT_IMAGE */
        uint32_t cut;          /* 24: KIT_TEXT, the lines to cut it to w on, else 0 */
        uint32_t scrolls;      /* 24: KIT_CLIP, 1 when it scrolls sideways, else 0 */
        uint32_t icon;         /* 24: KIT_ICON, its kit_icon */
    };
    float size;                /* 28: KIT_BORDER line width, KIT_TEXT font size */
    uint32_t weight;           /* 32: KIT_TEXT font weight */
    union {
        uint32_t text;         /* 36: KIT_TEXT address of its UTF-8 bytes */
        uint32_t image;        /* 36: KIT_IMAGE, the host's handle of the image */
    };
    uint32_t length;           /* 40: KIT_TEXT byte length */
    uint32_t hash;             /* 44: of the rest, the text's bytes for its address;
                                      the same for commands that draw the same, and
                                      different for another image */
} kit_command;

typedef struct kit_frame_header { /* 16 bytes, then count commands */
    uint32_t count;               /*  0 */
    float height;                 /*  4: the content's height, or the dock's */
    uint32_t background;          /*  8: the colour to clear a canvas to */
    uint32_t generation;          /* 12: counts the part's layouts; the same
                                         generation has the same commands */
} kit_frame_header;

/* kit_press's answer: the parts to draw again. */
enum kit_shown { KIT_SHOWN_CONTENT = 1, KIT_SHOWN_DOCK = 2 };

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
    KIT_ROLE_RADIOS = 9,  /* a labelled group of radios, of which one is checked */
    KIT_ROLE_RADIO = 10,  /* one choice of its group, checked with KIT_PRESSED */
};

enum kit_node_flags {
    KIT_PRESSED = 1,      /* a toggle that is on, or a radio that is checked */
    KIT_EXPANDED = 2,     /* a disclosure button that is open */
    KIT_COLLAPSED = 4,    /* a disclosure button that is closed */
    KIT_DISABLED = 8,
    KIT_OVER = 16,        /* the dock, held at the bottom of the viewport over the
                             content; it and the nodes in it are in dock coordinates */
    KIT_UNTOUCHED = 32,   /* a control for keys and screen readers alone: a pointer
                             reaches what lies under it */
    KIT_SELECTABLE = 64,  /* text a reader may select and copy, drawn by the content's
                             text commands whose middles lie in its box; its name, when
                             it has one, is that text whole */
    KIT_SCROLLS = 128,    /* a group of the dock whose nodes scroll sideways in it, as
                             the mirror scrolls them: they are placed as if unscrolled,
                             and the host draws what the scrolling clip holds moved by
                             the scroll */
};

typedef struct kit_node {      /* 48 bytes */
    uint32_t role;             /*  0 */
    uint32_t flags;            /*  4 */
    int32_t parent;            /*  8: the node it lies in, or -1 */
    uint32_t key;              /* 12: stable across frames while it means the same control */
    float x, y, w, h;          /* 16: content coordinates */
    uint32_t name;             /* 32: address of its accessible name, UTF-8 */
    uint32_t length;           /* 36 */
    uint32_t hash;             /* 40: of its role, flags, key, position and name's
                                      bytes: the same for nodes the mirror shows alike,
                                      wherever */
    uint32_t position;         /* 44: an item's place in its list, from 1; a list's
                                      count of items in all, built or not; else 0 */
} kit_node;

typedef struct kit_tree_header { /* 8 bytes, then count nodes, parents first */
    uint32_t count;
    uint32_t hash;               /* of the nodes, their names' bytes for their
                                    addresses; the same for trees that read the same */
} kit_tree_header;

typedef struct kit_section_box { /* 16 bytes */
    float top, height;           /* in the content */
    uint32_t row;                /* the recent row it shows, or KIT_NO_ROW */
    uint32_t reserved;
} kit_section_box;

typedef struct kit_sections_header { /* 8 bytes, then count kit_section_boxes */
    uint32_t count;
    uint32_t reserved;
} kit_sections_header;

/* A progress line of the dock: a track the whole of its box, and over it
 * the run, drawn from the box's left end for a share of its width that
 * moves at an even pace from FROM at the clock's AT to TO SPAN ms later,
 * and stays at TO after. A line with no SPAN stands still at FROM, as
 * every line does under reduced motion. */
typedef struct kit_line {      /* 48 bytes */
    double at;                 /*  0: now_ms() when the run's share is from */
    float x, y, w, h;          /*  8: dock coordinates */
    uint32_t color;            /* 24: the run's, 0xRRGGBBAA */
    uint32_t track;            /* 28: the track's, clear for none */
    float from, to;            /* 32: the run's share of w, 0 to 1 */
    float span;                /* 40: ms, or 0 */
    uint32_t key;              /* 44: stable while it is the same line */
} kit_line;

enum { KIT_LINES = 4 };

typedef struct kit_lines_header { /* 8 bytes, then count kit_lines */
    uint32_t count;
    uint32_t reserved;
} kit_lines_header;

/* Native fields, by kit_field_rect's argument. */
enum kit_field { KIT_FIELD_NOTE = 0, KIT_FIELD_MICROPHONE = 1, KIT_FIELD_HINT = 2, KIT_FIELDS = 3 };

/* Actions: the row in the low byte, the control in the next, and an
 * argument above them, such as which of a row's photos. A row is a recent
 * row's place in the window, a queue entry's or a part's place in the
 * composer. */
#define KIT_ACTION(control, row) ((uint32_t)(control) << 8 | ((uint32_t)(row) & 0xff))
#define KIT_ACTION_AT(control, row, at) ((uint32_t)(at) << 16 | KIT_ACTION(control, row))
#define KIT_CONTROL(action) ((action) >> 8 & 0xff)
enum kit_control {
    KIT_DO_DESTINATION = 1, /* row: the hint label's index, picked or unpicked; a pointer
                               held on it past a tap removes the label instead */
    KIT_DO_RECORD = 2,      /* start or stop recording */
    KIT_DO_SEND = 3,        /* send the note */
    KIT_DO_RETRY = 4,       /* send again every queue entry that failed and may yet go */
    KIT_DO_DISCARD = 5,     /* row: the queue entry to take out of the queue */
    KIT_DO_EXPAND = 7,      /* row: the recent row to show whole, or to fold again */
    KIT_DO_OLDER = 8,       /* fetch the next older page of recent */
    KIT_DO_HANDLED = 9,     /* show handled items in recent, or only open ones again */
    KIT_DO_LINK = 10,       /* turn Link on or off: whether a recording joins the composer */
    KIT_DO_PHOTO = 11,      /* pick photos to join the composer */
    KIT_DO_CAMERA = 12,     /* open the camera's viewfinder */
    KIT_DO_REMOVE = 13,     /* row: the composer's part to take out of it */
    KIT_DO_VIEW = 14,       /* row: the opened note's recent row, or its queue entry;
                               at: its photo to show full screen */
    KIT_DO_ORIGINALS = 15,  /* row: the photos' size chosen, 0 Smaller, encoded on the
                               phone, 1 Original, kept as taken */
    KIT_DO_UNDO = 16,       /* undo what status says just happened */
    KIT_DO_DISCARD_NOTE = 17, /* row: discard the expanded row's note */
    KIT_DO_RESTORE_NOTE = 18, /* row: reopen the expanded row's discarded note */
    KIT_DO_DROP = 19,       /* stop the recording running and keep nothing of it */
    KIT_DO_THEME = 20,      /* row: the Theme chosen, 0 System, 1 Light, 2 Dark */
    KIT_DO_DARK_STYLE = 21, /* row: the Dark style chosen, 0 Standard, 1 Black */
    KIT_DO_ENTRY = 22,      /* row: the failed queue entry to show whole, or to fold again */
    KIT_DO_ADD_HINT = 23,   /* open the field that adds a hint label (KIT_FIELD_HINT) */
    KIT_DO_REMOVE_HINT = 24, /* row: the hint label to remove */
    KIT_DO_UPDATE = 25,     /* apply the update ready now */
    KIT_DO_ARCHIVE_NOTE = 26, /* row: archive the expanded row's open note */
    KIT_DO_UNARCHIVE_NOTE = 27, /* row: bring the expanded row's archived note back to open */
    KIT_DO_EMPTY = 28,      /* empty the composer of its text and every part it holds */
};

/* Colours, by kit_palette's index. */
enum kit_color {
    KIT_PAPER, KIT_SLIP, KIT_INK, KIT_QUIET, KIT_STEEL, KIT_ON_STEEL, KIT_TALLY, KIT_ON_TALLY,
    KIT_AMBER, KIT_CANARY, KIT_RULE, KIT_FOCUS,
    KIT_SELECTION, /* translucent, over selected text, which shows through it */
    KIT_ON_AMBER, KIT_KEY, /* the keyline beside a canary edge, clear where it is not drawn */
    KIT_COPPER, /* an archived note's edge: amber's darker kin, apart from canary */
    KIT_COLORS
};

enum kit_error { KIT_OK = 0, KIT_ERROR_ARENA = 1, KIT_ERROR_ELEMENTS = 2, KIT_ERROR_TEXT = 3,
                 KIT_ERROR_LAYOUT = 4, KIT_ERROR_COMMANDS = 5, KIT_ERROR_TREE = 6,
                 KIT_ERROR_DUPLICATE_ID = 7 };

/* The state block --------------------------------------------------------
 *
 * Fixed-size, written by the host in place. Text is UTF-8 in pool, named by
 * a kit_text; the host lays the pool out afresh on each write: every short
 * detail first, then the expanded row's targets, note, text and its
 * recordings' transcripts within KIT_BODY bytes of their own, then each
 * free text cut to a line or two, so free text is what a full pool cuts
 * short. Offsets are from the block's
 * start and are checked below.
 *
 * The recent list may be any length; the block holds its window, the rows
 * near the viewport, at most KIT_RECENT of them: recent_count rows from row
 * recent_first, of recent_total in all. The rows before the window and
 * after it are laid out as room alone, recent_before and recent_after
 * pixels tall, so a layout costs the same however long the list is. A row
 * is as tall as its text's lines, its heading and its handled state make
 * it: the host reckons each row's height from what it holds, and learns
 * the heights of the rows laid out from kit_sections. */

enum { KIT_DESTINATIONS = 16, KIT_QUEUE = 24, KIT_RECENT = 128, KIT_BODY = 16384, KIT_POOL = 98304 };

enum { KIT_ATTACHMENTS = 16, KIT_RECORDINGS = 8, KIT_PHOTOS = 16 };

typedef struct kit_text { uint32_t at, length; } kit_text; /* bytes pool[at .. at + length) */

enum kit_flags {
    KIT_DARK = 1,            /* the dark appearance */
    KIT_BLACK = 8192,        /* with KIT_DARK, the black appearance: dark on a black page */
    KIT_REDUCED_MOTION = 2,  /* prefers-reduced-motion */
    KIT_RECORDING = 4,       /* a recording is running since started */
    KIT_SAVING = 8,          /* a recording is being stopped and stored */
    KIT_HAS_NOTE = 16,       /* the composer holds text or a part, so Send sends */
    KIT_RECENT_LOADED = 32,  /* recent holds the service's answer */
    KIT_OFFLINE = 64,        /* the service could not be reached for recent */
    KIT_MORE = 128,          /* recent's last page was full, so older items may follow */
    KIT_LOADING_OLDER = 256, /* the next older page is being fetched */
    KIT_TYPING = 512,        /* the note field has the focus */
    KIT_SHOW_HANDLED = 1024, /* recent holds handled items too, not only open ones */
    KIT_UNDO = 2048,         /* Undo is offered for the capture, discard or archive receipt names */
    KIT_HOLDING = 4096,      /* Record is held to discard the recording, from hold_at */
    KIT_KEYBOARD = 16384,    /* the software keyboard is up, and the dock on it */
    KIT_ADDING = 32768,      /* the field that adds a hint label is open */
    KIT_UPDATE = 65536,      /* a new version of the app is ready to apply */
    KIT_REFUSED = 131072,    /* the service refused this version of the app as too old */
    KIT_UPDATING = 262144,   /* the update is being looked for, downloaded or applied */
    KIT_JUST_SAID = 524288,  /* status was said moments ago, so it shows over failed captures */
};

/* What the expanded row offers to change, in tray_state's offer: its note
 * is this device's and open, or this device discarded it and its media is
 * still held; or its note is open and was sent from elsewhere, so it is
 * not this device's to discard; or its note is archived. An open note,
 * DISCARD or ELSEWHERE, is offered Archive too, from any device. */
enum kit_offer { KIT_OFFER_NONE = 0, KIT_OFFER_DISCARD = 1, KIT_OFFER_RESTORE = 2, KIT_OFFER_ELSEWHERE = 3,
                 KIT_OFFER_UNARCHIVE = 4 };

/* The composer's modes and the settings' choices, in tray_state's modes. */
enum kit_modes {
    KIT_LINKED = 1,          /* Link is on: a recording joins the composer */
    KIT_ORIGINALS = 2,       /* photos are kept as taken, not encoded on the phone */
    KIT_INTO = 4,            /* the recording running or being stored joins the composer */
    KIT_THEME_LIGHT = 8,     /* the Theme chosen is Light */
    KIT_THEME_DARK = 16,     /* the Theme chosen is Dark; with neither, System */
    KIT_STYLE_BLACK = 32,    /* the Dark style chosen is Black, else Standard */
};

/* The kind of microphone chosen in the settings, in tray_state's microphone. */
enum kit_microphone {
    KIT_MIC_PHONE = 0,       /* the phone's own */
    KIT_MIC_BLUETOOTH = 1,   /* a Bluetooth headset, at call quality */
    KIT_MIC_WIRED = 2,       /* a headset on a cord */
    KIT_MIC_USB = 3,         /* a USB microphone */
    KIT_MIC_OTHER = 4,       /* an input the browser names */
};

/* A queue entry's state: recording, waiting, being sent, or failed. A
 * failed entry is sent again only when asked to (KIT_DO_RETRY), and only
 * while the service may yet take it: FAILED when it may, as what it
 * refused may change, REFUSED when it refused the note itself and would
 * again. */
enum kit_queue_state { KIT_QUEUE_RECORDING = 0, KIT_QUEUE_READY = 1, KIT_QUEUE_FAILED = 2,
                       KIT_QUEUE_REFUSED = 3, KIT_QUEUE_SENDING = 4 };

typedef struct kit_queue_row { /* 48 bytes */
    kit_text what;             /*  0: the note's text's first line, or empty */
    kit_text when;             /*  8: the capture time, as the host formats it */
    kit_text hint;             /* 16 */
    kit_text error;            /* 24: why it failed, as a sentence, or empty */
    uint32_t recordings;       /* 32: its recordings */
    uint32_t state;            /* 36: kit_queue_state */
    int32_t duration;          /* 40: its recordings' whole seconds, or -1 */
    uint32_t photos;           /* 44: its photos */
} kit_queue_row;

/* What the composer holds, in order: its recordings and its photos. */
enum kit_part { KIT_PART_AUDIO = 1, KIT_PART_IMAGE = 2 };

typedef struct kit_attachment { /* 16 bytes */
    uint32_t kind;              /*  0: kit_part */
    uint32_t image;             /*  4: a photo's thumbnail's handle (KIT_IMAGE) */
    int32_t duration;           /*  8: a recording's whole seconds, or -1 */
    uint32_t reserved;          /* 12 */
} kit_attachment;

/* One of the expanded row's recordings. */
typedef struct kit_recording { /* 16 bytes */
    kit_text transcript;       /*  0: its whole transcript, or empty */
    int32_t duration;          /*  8: whole seconds, or -1 */
    uint32_t state;            /* 12: kit_transcript, when transcript is empty */
} kit_recording;

enum kit_transcript { KIT_TRANSCRIPT_NONE = 0, KIT_TRANSCRIPT_PENDING = 1, KIT_TRANSCRIPT_FAILED = 2 };

/* What the expanded row's text and transcripts are showing. */
enum kit_body { KIT_BODY_SHOWN = 0, KIT_BODY_LOADING = 1, KIT_BODY_FAILED = 2,
                KIT_BODY_CUT = 3 /* shown up to KIT_BODY bytes of their own */ };

/* A recent row's marks: it is the first of its day's rows, so its day heads
 * it, and that heading follows a row, so it lies further from it. */
enum kit_row_marks { KIT_ROW_DAY = 1, KIT_ROW_AFTER_ROW = 2 };

typedef struct kit_recent_row { /* 96 bytes */
    kit_text text;              /*  0: the first line, or empty */
    kit_text when;              /*  8: its time of day */
    kit_text source;            /* 16: "text", "emacs", ..., or empty for a phone note
                                       with parts, which they say */
    kit_text duration;          /* 24: its recordings' length, "0:42", or empty */
    kit_text hint;              /* 32 */
    kit_text state;             /* 40: open, archived, filed, done or discarded */
    kit_text targets;           /* 48: comma-separated; whole on the expanded row */
    kit_text note;              /* 56: whole on the expanded row */
    kit_text day;               /* 64: its day: "Today", "Yesterday" or its date */
    uint32_t transcript;        /* 72: kit_transcript, when text is empty */
    uint32_t item;              /* 76: a hash of the item's id, the same for as
                                       long as the row shows the same item */
    uint32_t recordings;        /* 80: its recordings */
    uint32_t photos;            /* 84: its photos */
    uint32_t marks;             /* 88: kit_row_marks */
    uint32_t reserved;          /* 92 */
} kit_recent_row;

typedef struct tray_state {
    uint32_t flags;                            /*    0: kit_flags */
    int32_t picked;                            /*    4: the picked hint label, or -1 */
    double started;                            /*    8: now_ms() when recording started */
    uint32_t bitrate;                          /*   16: bits per second */
    uint32_t destination_count;                /*   20 */
    kit_text destinations[KIT_DESTINATIONS];   /*   24: the hint labels */
    kit_text status;                           /*  152: what the screen does not show otherwise,
                                                          an error or work under way, or empty */
    uint32_t status_error;                     /*  160: 1 when status reports a failure */
    uint32_t queue_count;                      /*  164 */
    kit_queue_row queue[KIT_QUEUE];            /*  168 */
    uint32_t recent_count;                     /*   1320: the window's rows */
    int32_t expanded;                          /*   1324: the window's row shown whole, or -1 */
    kit_recent_row recent[KIT_RECENT];         /*   1328: the window */
    kit_text body;                             /*  13616: the expanded row's text, whole */
    kit_text stamp;                            /*  13624: its date and time in full */
    uint32_t body_state;                       /*  13632: kit_body */
    uint32_t recent_first;                     /*  13636: the list's row the window starts at */
    uint32_t recent_total;                     /*  13640: the list's rows in all */
    float recent_before;                       /*  13644: the height of the rows before the window */
    float recent_after;                        /*  13648: the height of the rows after it */
    uint32_t modes;                            /*  13652: kit_modes */
    uint32_t attachment_count;                 /*  13656 */
    kit_attachment attachments[KIT_ATTACHMENTS]; /* 13660: the composer's parts */
    uint32_t recording_count;                  /*  13916 */
    kit_recording recordings[KIT_RECORDINGS];  /*  13920: the expanded row's recordings */
    uint32_t photo_count;                      /*  14048 */
    uint32_t photos[KIT_PHOTOS];               /*  14052: the expanded row's photos'
                                                          thumbnails' handles, 0 for one
                                                          the host does not hold yet */
    uint32_t microphone;                       /*  14116: kit_microphone, chosen in the settings */
    uint32_t offer;                            /*  14120: kit_offer */
    uint32_t hold_at;                          /*  14124: ms after started that a hold
                                                          to discard shows, while holding */
    uint32_t hold_for;                         /*  14128: ms from then until it discards */
    uint32_t open_count;                       /*  14132: the service's open notes, all of
                                                          them, once recent is loaded */
    kit_text version;                          /*  14136: the service's version, shown
                                                          at the settings' end when not empty */
    kit_text label;                            /*  14144: the instance's label, shown in a
                                                          band atop the dock when not empty */
    uint16_t photo_shapes[KIT_PHOTOS];         /*  14152: the expanded row's photos'
                                                          heights per their widths, in
                                                          1024ths, 0 for one not known */
    kit_text receipt;                          /*  14184: what Undo would undo, while
                                                          it is offered: "Note sent" */
    kit_text receipt_meta;                     /*  14192: what it held and where it
                                                          went: "2 photos, for garden" */
    double undo_at;                            /*  14200: now_ms() when Undo was offered */
    uint32_t undo_for;                         /*  14208: ms from then that it lasts */
    int32_t entry;                             /*  14212: the failed queue entry shown
                                                          whole, or -1; the expanded
                                                          row's fields describe it then */
    char pool[KIT_POOL];                       /*  14216 */
} tray_state;                                  /* 112520 bytes */

#define KIT_CHECK(field, at) _Static_assert(offsetof(tray_state, field) == (at), #field)
KIT_CHECK(started, 8);
KIT_CHECK(destinations, 24);
KIT_CHECK(status, 152);
KIT_CHECK(queue, 168);
KIT_CHECK(recent_count, 1320);
KIT_CHECK(expanded, 1324);
KIT_CHECK(recent, 1328);
KIT_CHECK(body, 13616);
KIT_CHECK(stamp, 13624);
KIT_CHECK(body_state, 13632);
KIT_CHECK(recent_first, 13636);
KIT_CHECK(recent_total, 13640);
KIT_CHECK(recent_before, 13644);
KIT_CHECK(recent_after, 13648);
KIT_CHECK(modes, 13652);
KIT_CHECK(attachment_count, 13656);
KIT_CHECK(attachments, 13660);
KIT_CHECK(recording_count, 13916);
KIT_CHECK(recordings, 13920);
KIT_CHECK(photo_count, 14048);
KIT_CHECK(photos, 14052);
KIT_CHECK(microphone, 14116);
KIT_CHECK(offer, 14120);
KIT_CHECK(hold_at, 14124);
KIT_CHECK(hold_for, 14128);
KIT_CHECK(open_count, 14132);
KIT_CHECK(version, 14136);
KIT_CHECK(label, 14144);
KIT_CHECK(photo_shapes, 14152);
KIT_CHECK(receipt, 14184);
KIT_CHECK(undo_at, 14200);
KIT_CHECK(entry, 14212);
KIT_CHECK(pool, 14216);
_Static_assert(sizeof(tray_state) == 112520, "tray_state size");
_Static_assert(sizeof(kit_command) == 48, "kit_command size");
_Static_assert(sizeof(kit_node) == 48, "kit_node size");
_Static_assert(sizeof(kit_line) == 48, "kit_line size");
_Static_assert(sizeof(kit_queue_row) == 48, "kit_queue_row size");
_Static_assert(sizeof(kit_recent_row) == 96, "kit_recent_row size");
_Static_assert(sizeof(kit_attachment) == 16, "kit_attachment size");
_Static_assert(sizeof(kit_recording) == 16, "kit_recording size");

/* The scene, for the screen's C (scene.c) ------------------------------- */

/* Font ids in scene text styles, by weight. */
enum { KIT_REGULAR = 0, KIT_BOLD = 1 };

typedef struct scene_str {
    const char *chars;
    uint32_t length;
} scene_str;

#define SCENE_STR_CONST(lit) {lit, (uint32_t)(sizeof(lit) - 1)}
#define SCENE_STR(lit) ((scene_str)SCENE_STR_CONST(lit))

typedef struct scene_color {
    float r, g, b, a;
} scene_color;

typedef struct scene_id {
    uint32_t value;
} scene_id;

scene_id scene_hash_id(scene_str label, uint32_t index);

#define SCENE_ID(lit) scene_hash_id(SCENE_STR(lit), 0U)
#define SCENE_IDI(lit, idx) scene_hash_id(SCENE_STR(lit), (uint32_t)(idx))
#define SCENE_SID(str) scene_hash_id((str), 0U)
#define SCENE_SIDI(str, idx) scene_hash_id((str), (uint32_t)(idx))

typedef enum scene_size_kind {
    SCENE_SIZE_FIT = 0,
    SCENE_SIZE_GROW,
    SCENE_SIZE_FIXED,
} scene_size_kind;

typedef struct scene_axis {
    scene_size_kind kind;
    float min;
    float max;
} scene_axis;

typedef struct scene_sizing {
    scene_axis width;
    scene_axis height;
} scene_sizing;

static inline scene_axis scene_size_fit(float min_val) {
    return (scene_axis){.kind = SCENE_SIZE_FIT, .min = min_val, .max = 0.0f};
}

static inline scene_axis scene_size_grow(float min_val) {
    return (scene_axis){.kind = SCENE_SIZE_GROW, .min = min_val, .max = 0.0f};
}

static inline scene_axis scene_size_grow_max(float min_val, float max_val) {
    return (scene_axis){.kind = SCENE_SIZE_GROW, .min = min_val, .max = max_val};
}

static inline scene_axis scene_size_fixed(float value) {
    return (scene_axis){.kind = SCENE_SIZE_FIXED, .min = value, .max = value};
}

typedef enum scene_dir {
    SCENE_ROW = 0,
    SCENE_COLUMN,
} scene_dir;

typedef enum scene_align {
    SCENE_ALIGN_START = 0,
    SCENE_ALIGN_CENTER,
    SCENE_ALIGN_END,
} scene_align;

typedef enum scene_anchor {
    SCENE_ANCHOR_LEFT_TOP = 0,
    SCENE_ANCHOR_LEFT_CENTER,
    SCENE_ANCHOR_LEFT_BOTTOM,
    SCENE_ANCHOR_CENTER_TOP,
    SCENE_ANCHOR_CENTER_CENTER,
    SCENE_ANCHOR_CENTER_BOTTOM,
    SCENE_ANCHOR_RIGHT_TOP,
    SCENE_ANCHOR_RIGHT_CENTER,
    SCENE_ANCHOR_RIGHT_BOTTOM,
} scene_anchor;

typedef struct scene_padding {
    uint16_t left, right, top, bottom;
} scene_padding;

typedef struct scene_alignment {
    scene_align x, y;
} scene_alignment;

typedef struct scene_layout {
    scene_sizing sizing;
    scene_padding padding;
    uint16_t gap;
    scene_alignment align;
    scene_dir dir;
} scene_layout;

typedef struct scene_border {
    scene_color color;
    uint16_t width;
} scene_border;

typedef struct scene_clip {
    bool horizontal;
    bool vertical;
    bool scrolls;
    float offset_x;
    float offset_y;
} scene_clip;

typedef struct scene_overlay {
    bool to_parent;
    float offset_x;
    float offset_y;
    scene_anchor element;
    scene_anchor parent;
} scene_overlay;

typedef struct scene_box_spec {
    scene_id id;
    scene_layout layout;
    scene_color background;
    float radius;
    scene_border border;
    scene_clip clip;
    scene_overlay overlay;
} scene_box_spec;

typedef enum scene_wrap {
    SCENE_WRAP_WORDS = 0,
    SCENE_WRAP_NONE,
} scene_wrap;

typedef struct scene_text_style {
    scene_color color;
    uint16_t font;
    uint16_t size;
    uint16_t line_height;
    scene_wrap wrap;
} scene_text_style;

void scene_open(scene_box_spec spec);
void scene_close(void);

#define SCENE_CAT_RAW_(a, b) a##b
#define SCENE_CAT_(a, b) SCENE_CAT_RAW_(a, b)
#define SCENE_SPEC(spec)                                                                           \
    for (int SCENE_CAT_(scene_once_, __LINE__) = (scene_open((spec)), 1);                          \
         SCENE_CAT_(scene_once_, __LINE__); SCENE_CAT_(scene_once_, __LINE__) = 0, scene_close())
#define SCENE_BOX(...) SCENE_SPEC(((scene_box_spec)__VA_ARGS__))

/* The content for a viewport WIDTH wide is a column of sections, top to
 * bottom, each the viewport's width and as tall as it is. ui_sections
 * answers how many there are for STATE, with the dock DOCK tall, laid out
 * for the same state, which the next calls describe.
 * A section's key is the same for any two states that show it alike, the
 * width and the appearance aside, which the kit adds: a section whose key is
 * one of the last layout's is moved there instead of laid out again. Its
 * row is the recent row its actions name in their low byte, or KIT_NO_ROW;
 * a section moved to another row has its actions renamed to match. Each
 * section is declared into an open layout as one element with the id
 * "section". A section's position is the list
 * place its nodes' positions count from, or 0: a section moved to another
 * place has its nodes' positions moved with it, so a row's key need not
 * hold its place in the list. */
enum { KIT_NO_ROW = 0xffffffffu };
typedef struct kit_section { uint64_t key; uint32_t row, position; } kit_section;
uint32_t ui_sections(const tray_state *state, float width, float dock);
kit_section ui_section_key(uint32_t i);
void ui_section(uint32_t i);
/* The dock for a viewport WIDTH wide, declared into a layout of its own. Its
 * outermost element has the id "dock", as tall as the dock. */
void ui_dock(const tray_state *state, float width);
/* The screen's answer to kit_wake. */
double ui_wake(const tray_state *state);
/* The screen's palette for the appearance STATE's flags name (KIT_DARK,
 * KIT_BLACK). */
const uint32_t *ui_palette(const tray_state *state);

/* A tree node for the element ID, placed once layout has run; answers its
 * index for children to name as parent. ACTION is what activating it does,
 * or 0. PARENT is a node of the same section, -1 for none, or KIT_SPAN. */
int32_t scene_node(uint32_t role, uint32_t flags, int32_t parent, uint32_t action, scene_str name,
                   scene_id id);
/* A node, keyed by ID, that holds nodes of the sections after its own:
 * those that name KIT_SPAN as their parent, up to the next span. Its box
 * is the smallest that holds theirs and the sections that call
 * scene_in_span. Answers its index. */
enum { KIT_SPAN = -2 };
int32_t scene_span(uint32_t role, scene_str name, scene_id id);
/* The section being declared lies in the open span, which holds it whole,
 * as it holds rows the section stands in for. */
void scene_in_span(void);
/* NODE's position (kit_node). */
void scene_position(int32_t node, uint32_t position);
/* KEY with LENGTH bytes at BYTES folded into it, for a section's key. */
uint64_t scene_key(uint64_t key, const void *bytes, uint32_t length);
/* The native field FIELD, labelled NAME, is at element ID of the part being
 * declared, the content or the dock: a tree node, so it takes its place in
 * the reading and focus order, and kit_field_rect's answer. */
void scene_field(uint32_t field, int32_t parent, scene_str name, scene_id id);
/* The height of the dock's native field FIELD that follows its content: the
 * height kit_field_content last reported, LEAST until it reports one, held
 * between LEAST and MOST, for the field's element to take, so a field
 * grows and shrinks a line at a time with what it holds and the dock with
 * it, and content past MOST scrolls inside the field. Elsewhere, LEAST. */
float scene_fit(uint32_t field, float least, float most);
/* The element ID of the dock being declared is a progress line, keyed by
 * ID (kit_line): its run in COLOR over its track in TRACK, from the share
 * FROM at the clock's AT to TO SPAN ms later. Its element draws nothing. */
void scene_progress(scene_id id, scene_color color, scene_color track, float from, float to, double at,
                    float span);
/* The action of the control a pressed pointer is on, or 0. */
uint32_t scene_pressed(void);

/* A layout's strings, kept until it is laid out again: begin one, append
 * to it, and end it to get the scene_str. */
void scene_begin_string(void);
void scene_append(const char *chars, uint32_t length);
void scene_append_text(scene_str text);
void scene_append_uint(uint32_t value);
scene_str scene_end_string(void);
/* LENGTH bytes at CHARS, as a scene_str. */
scene_str scene_string(const char *chars, uint32_t length);
/* TEXT laid out as a wrapped or single-line text leaf inside the open box. */
void scene_text(scene_str text, scene_text_style style);
/* TEXT in STYLE's type on at most LINES lines, that gives way when its
 * row is short of room, drawn cut with an ellipsis on its last line
 * (KIT_TEXT's cut). Its box is LINES lines tall, its text on the first of
 * them when it fits one, and takes the text's own width, or with GROW all
 * the room its row leaves. */
void scene_line(scene_str text, scene_text_style style, bool grow, uint32_t lines);
/* A vertical state edge WIDTH wide in COLOR down the open box's left side,
 * with a 1 px inner keyline in KEY when KEY is non-transparent. */
void scene_edge(float width, scene_color color, scene_color key);
/* TEXT's width at SIZE in font FONT (KIT_REGULAR or KIT_BOLD). */
float scene_width(scene_str text, uint16_t size, uint16_t font);
/* The icon ICON (kit_icon) in a box SIZE square, stroked in COLOR. */
void scene_icon(uint32_t icon, float size, scene_color color);
/* The image HANDLE cropped to fill a box W by H, its corners rounded by
 * RADIUS, over COLOR until the host holds it (KIT_IMAGE). */
void scene_image(uint32_t handle, float w, float h, float radius, scene_color color);

#endif
