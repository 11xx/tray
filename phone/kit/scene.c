/* Freestanding scene layer: gishur layout arenas, text measurement and
 * wrapping, section caching, command emission, and accessibility tree. */

#ifdef __clang__
#pragma STDC FP_CONTRACT OFF
#endif

#ifdef __FAST_MATH__
#error "scene requires IEEE-754 floating-point arithmetic; disable -ffast-math"
#endif

#include "kit.h"

#include <stdalign.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "gishur.h"

enum {
    MAX_ELEMENTS = 4096,
    DOCK_ELEMENTS = 512,
    MAX_ATTACH = 256,
    DOCK_ATTACH = 64,
    MAX_DEPTH = 64,
    MAX_COMMANDS = 4096,
    DOCK_COMMANDS = 512,
    MAX_NODES = 512,
    DOCK_NODES = 64,
    SCRATCH = 131072,
    DOCK_SCRATCH = 8192,
    MEASURES = 4096,
    SIZES = 128,
    MAX_LINES = 1024,
    MAX_TEXTS = 1024,
    MAX_WORDS = 16384,
    MAX_WRAPPED = 4096,
    MAX_EDGES = 128,
    MAX_OVERLAYS = MAX_ATTACH + MAX_EDGES,
    ID_MAP_CAP = 8192,
    MEASURE_WINDOW = 64,
    MAX_SECTIONS = 160,
    TEXT_STORE = 1 << 18,
    LAYOUT_HEIGHT = 1 << 20,
    ARENA = 3 << 20,
    DOCK_ARENA = 512 << 10,
};

static tray_state state;

static _Alignas(16) unsigned char arena[ARENA];
static _Alignas(16) unsigned char dock_arena[DOCK_ARENA];

typedef struct part {
    gishur_ctx *layout;
    uint32_t max_elements;
    uint32_t max_attach;
    kit_frame_header *header;
    kit_command *commands;
    uint32_t max_commands;
    char *scratch;
    uint32_t scratch_size;
    uint32_t used;
    uint32_t kept;
    kit_node *nodes;
    scene_id *ids;
    uint32_t *actions;
    uint32_t max_nodes;
    uint32_t count;
    uint32_t layouts;
} part;

static struct {
    kit_frame_header header;
    kit_command commands[MAX_COMMANDS];
} content_frame;

static struct {
    kit_frame_header header;
    kit_command commands[DOCK_COMMANDS];
} dock_frame;

static char content_scratch[SCRATCH];
static char dock_scratch[DOCK_SCRATCH];
static kit_node content_nodes[MAX_NODES];
static kit_node dock_nodes[DOCK_NODES];
static scene_id content_ids[MAX_NODES];
static scene_id dock_ids[DOCK_NODES];
static uint32_t content_actions[MAX_NODES];
static uint32_t dock_actions[DOCK_NODES];

static part content = {
    .max_elements = MAX_ELEMENTS,
    .max_attach = MAX_ATTACH,
    .header = &content_frame.header,
    .commands = content_frame.commands,
    .max_commands = MAX_COMMANDS,
    .scratch = content_scratch,
    .scratch_size = SCRATCH,
    .nodes = content_nodes,
    .ids = content_ids,
    .actions = content_actions,
    .max_nodes = MAX_NODES,
};

static part dock = {
    .max_elements = DOCK_ELEMENTS,
    .max_attach = DOCK_ATTACH,
    .header = &dock_frame.header,
    .commands = dock_frame.commands,
    .max_commands = DOCK_COMMANDS,
    .scratch = dock_scratch,
    .scratch_size = DOCK_SCRATCH,
    .nodes = dock_nodes,
    .ids = dock_ids,
    .actions = dock_actions,
    .max_nodes = DOCK_NODES,
};

typedef struct fit {
    float least, most, height;
} fit;

typedef struct section {
    uint64_t key;
    uint32_t row, position;
    float top, height;
    uint32_t command, commands;
    uint32_t node, nodes;
    uint32_t text, texts;
    bool in_span;
    bool field[KIT_FIELDS];
    float fields[KIT_FIELDS][4];
} section;

typedef struct store {
    kit_frame_header header;
    kit_command commands[MAX_COMMANDS];
    uint32_t hashes[MAX_COMMANDS];
    kit_node nodes[MAX_NODES];
    int32_t parents[MAX_NODES];
    uint32_t actions[MAX_NODES];
    bool spans[MAX_NODES];
    char text[TEXT_STORE];
    section sections[MAX_SECTIONS];
    uint32_t count, node_count, text_used;
    float width;
    const uint32_t *palette;
} store;

static store stores[2];
static uint32_t shown_store;

typedef struct line_text {
    uint32_t kind;
    scene_str text;
    float width;
    scene_color color;
    uint16_t size, font;
    uint32_t handle;
    float radius;
} line_text;

typedef struct paint_node {
    uint32_t bg;
    uint32_t border_color;
    float radius;
    float border_width;
    int32_t custom_idx;
    int32_t text_idx;
    uint32_t first_child;
    uint32_t last_child;
    uint32_t next_sibling;
    bool is_popover;
    bool has_clip;
    bool scrolls;
    bool clip_x;
    bool clip_y;
} paint_node;

typedef struct edge_overlay {
    uint32_t parent_idx;
    float width;
    uint32_t color;
    uint32_t key_color;
} edge_overlay;

typedef enum overlay_kind {
    OVERLAY_POPOVER = 0,
    OVERLAY_EDGE,
} overlay_kind;

typedef struct overlay_entry {
    overlay_kind kind;
    uint32_t index;
} overlay_entry;

typedef struct id_entry {
    uint32_t key;
    uint32_t node_idx;
    uint32_t gen;
} id_entry;

typedef struct measured_word {
    uint32_t start;
    uint32_t len;
    float width;
} measured_word;

typedef struct wrapped_line {
    const char *chars;
    uint32_t len;
    float width;
    float height;
} wrapped_line;

typedef struct measured_para {
    uint32_t line_start;
    uint32_t line_count;
} measured_para;

typedef struct text_entry {
    const char *chars;
    uint32_t len;
    uint32_t color;
    uint16_t font;
    uint16_t size;
    uint16_t line_height;
    scene_wrap wrap;
    bool measured;
    bool contains_newlines;
    float space_w;
    float unwrapped_w;
    float min_w;
    uint32_t word_start;
    uint32_t word_count;
} text_entry;

static struct {
    gishur_decl decls[MAX_ELEMENTS];
    gishur_attach attachments[MAX_ATTACH];
    paint_node paints[MAX_ELEMENTS];
    edge_overlay edges[MAX_EDGES];
    overlay_entry overlays[MAX_OVERLAYS];
    id_entry id_map[ID_MAP_CAP];
    text_entry texts[MAX_TEXTS];
    measured_word words[MAX_WORDS];
    wrapped_line wrapped[MAX_WRAPPED];
    measured_para paras[MAX_TEXTS];
    uint32_t open_stack[MAX_DEPTH];
    uint32_t open_depth;
    uint32_t decl_count;
    uint32_t attach_count;
    uint32_t edge_count;
    uint32_t overlay_count;
    uint32_t text_count;
    uint32_t word_count;
    uint32_t wrapped_count;
    uint32_t para_count;
    uint32_t max_nodes;
    uint32_t max_attach;
    uint32_t id_gen;
    gishur_frame frame;
} build;

static struct {
    bool ready;
    uint32_t error;
    part *at;
    float width;
    bool in_span;
    bool spans[MAX_NODES];
    struct {
        kit_tree_header header;
        kit_node nodes[MAX_NODES + DOCK_NODES];
    } tree;
    uint32_t actions[MAX_NODES + DOCK_NODES];
    bool docked[MAX_NODES + DOCK_NODES];
    uint32_t string_start;
    scene_id field_ids[KIT_FIELDS];
    bool field_shown[KIT_FIELDS];
    float fields[KIT_FIELDS][4];
    bool field_docked[KIT_FIELDS];
    float dock_fields[KIT_FIELDS][4];
    float content[KIT_FIELDS];
    fit fits[KIT_FIELDS];
    uint32_t pressed;
    float room;
    line_text lines[MAX_LINES];
    uint32_t line_count;
    struct {
        kit_lines_header header;
        kit_line lines[KIT_LINES];
    } progress;
    scene_id progress_ids[KIT_LINES];
} scene;

static void fail(uint32_t code) {
    if (scene.error == KIT_OK) {
        scene.error = code;
    }
}

static uint32_t rgba(scene_color c) {
    return (uint32_t)c.r << 24 | (uint32_t)c.g << 16 | (uint32_t)c.b << 8 | (uint32_t)c.a;
}

scene_id scene_hash_id(scene_str label, uint32_t index) {
    uint32_t h = 2166136261u;
    for (uint32_t i = 0; i < label.length; i++) {
        h = (h ^ (uint8_t)label.chars[i]) * 16777619u;
    }
    h = (h ^ index) * 16777619u;
    return (scene_id){.value = h != 0U ? h : 1U};
}

/* Measurement cache keyed by exact text bytes, size, weight, and salt. */

typedef struct measure {
    uint64_t key;
    float width;
    uint32_t frame;
} measure;

static struct {
    measure slots[MEASURES];
    uint32_t count;
    uint32_t frame;
    float line[SIZES];
} measures;

static uint64_t measure_key(const char *chars, uint32_t length, uint32_t size, uint32_t weight, uint32_t salt) {
    uint64_t h = 1469598103934665603ULL ^ ((uint64_t)size << 48 ^ (uint64_t)weight << 32 ^ (uint64_t)length);
    for (uint32_t i = 0; i < length; i++) {
        h = (h ^ (uint8_t)chars[i]) * 1099511628211ULL;
    }
    h = (h ^ salt) * 1099511628211ULL;
    return h == 0 ? 1 : h;
}

static measure *measure_slot(uint64_t key) {
    for (uint32_t i = (uint32_t)key & (MEASURES - 1);; i = (i + 1) & (MEASURES - 1)) {
        if (measures.slots[i].key == key) {
            return &measures.slots[i];
        }
        if (measures.slots[i].key == 0) {
            return measures.count < MEASURES / 8 * 7 ? &measures.slots[i] : NULL;
        }
    }
}

static void measures_begin(void) {
    measures.frame++;
    if (measures.count < MEASURES / 4 * 3) {
        return;
    }
    static measure was[MEASURES];
    __builtin_memcpy(was, measures.slots, sizeof was);
    __builtin_memset(measures.slots, 0, sizeof measures.slots);
    measures.count = 0;
    for (uint32_t i = 0; i < MEASURES; i++) {
        measure *m = was[i].key != 0 && was[i].frame + 1 == measures.frame ? measure_slot(was[i].key) : NULL;
        if (m != NULL) {
            *m = was[i];
            measures.count++;
        }
    }
}

static uint32_t weight_of(uint16_t font) {
    return font == KIT_BOLD ? 700 : 400;
}

static float line_of(uint32_t size) {
    if (size >= SIZES) {
        return line_height(size);
    }
    if (measures.line[size] == 0) {
        measures.line[size] = line_height(size);
    }
    return measures.line[size];
}

static float width_of(const char *chars, uint32_t length, uint32_t size, uint32_t weight, uint32_t salt) {
    uint64_t key = measure_key(chars, length, size, weight, salt);
    measure *m = measure_slot(key);
    if (m == NULL) {
        return measure_text(chars, length, size, weight);
    }
    if (m->key == 0) {
        m->width = measure_text(chars, length, size, weight);
        m->key = key;
        measures.count++;
    }
    m->frame = measures.frame;
    return m->width;
}

/* Measure a word in context so shaped lines sum to their drawn width. */
static float word_width(const char *base, uint32_t start, uint32_t length, uint32_t size, uint32_t weight) {
    if (length == 0) {
        return 0.0f;
    }
    if (start == 0 || base[start - 1] != ' ') {
        return width_of(base + start, length, size, weight, 0);
    }
    uint32_t from = start - 1;
    while (from > 0 && base[from - 1] != '\n' && start - from < MEASURE_WINDOW) {
        from--;
    }
    const char *paragraph = base + from;
    float through = width_of(paragraph, start - from + length, size, weight, 0);
    float before = width_of(paragraph, start - from - 1, size, weight, 0);
    float space = width_of(" ", 1, size, weight, 0);
    float w = through - before - space;
    return w > 0.0f ? w : 0.0f;
}

static bool push_word(uint32_t start, uint32_t len, float width) {
    if (build.word_count >= MAX_WORDS) {
        fail(KIT_ERROR_TEXT);
        return false;
    }
    build.words[build.word_count++] = (measured_word){.start = start, .len = len, .width = width};
    return true;
}

static bool push_wrapped_line(const char *chars, uint32_t len, float width, float height) {
    if (build.wrapped_count >= MAX_WRAPPED) {
        fail(KIT_ERROR_TEXT);
        return false;
    }
    build.wrapped[build.wrapped_count++] = (wrapped_line){
        .chars = chars,
        .len = len,
        .width = width,
        .height = height,
    };
    return true;
}

static bool tokenize_text(text_entry *te) {
    te->measured = true;
    te->word_start = build.word_count;
    te->contains_newlines = false;
    te->space_w = 0.0f;
    te->unwrapped_w = 0.0f;
    te->min_w = 0.0f;
    te->word_count = 0;

    if (te->len == 0) {
        return true;
    }
    uint32_t weight = weight_of(te->font);
    if (te->wrap == SCENE_WRAP_NONE) {
        float w = width_of(te->chars, te->len, te->size, weight, 0);
        te->unwrapped_w = w;
        te->min_w = w;
        return true;
    }

    bool has_break = false;
    for (uint32_t i = 0; i < te->len; i++) {
        if (te->chars[i] == ' ' || te->chars[i] == '\n') {
            has_break = true;
            break;
        }
    }
    if (!has_break) {
        float w = width_of(te->chars, te->len, te->size, weight, 0);
        if (!push_word(0, te->len, w)) {
            return false;
        }
        te->unwrapped_w = w;
        te->min_w = w;
        te->word_count = 1;
        return true;
    }

    te->space_w = width_of(" ", 1, te->size, weight, 0);
    uint32_t start = 0;
    float line_w = 0.0f;
    float max_line_w = 0.0f;
    float min_w = 0.0f;

    for (uint32_t end = 0; end < te->len; end++) {
        char ch = te->chars[end];
        if (ch != ' ' && ch != '\n') {
            continue;
        }
        uint32_t wlen = end - start;
        float w = wlen > 0 ? word_width(te->chars, start, wlen, te->size, weight) : 0.0f;
        if (w > min_w) {
            min_w = w;
        }
        if (ch == ' ') {
            if (!push_word(start, wlen + 1, w + te->space_w)) {
                return false;
            }
            line_w += w + te->space_w;
        } else {
            if (wlen > 0 && !push_word(start, wlen, w)) {
                return false;
            }
            if (!push_word(end + 1, 0, 0.0f)) {
                return false;
            }
            line_w += w;
            if (line_w > max_line_w) {
                max_line_w = line_w;
            }
            te->contains_newlines = true;
            line_w = 0.0f;
        }
        start = end + 1;
    }
    if (te->len > start) {
        uint32_t wlen = te->len - start;
        float w = word_width(te->chars, start, wlen, te->size, weight);
        if (!push_word(start, wlen, w)) {
            return false;
        }
        line_w += w;
        if (w > min_w) {
            min_w = w;
        }
    }
    if (line_w > max_line_w) {
        max_line_w = line_w;
    }
    te->unwrapped_w = max_line_w;
    te->min_w = min_w;
    te->word_count = build.word_count - te->word_start;
    return true;
}

static bool wrap_text_lines(const text_entry *te, float max_width, float line_h, float *out_max_w) {
    if (te->wrap == SCENE_WRAP_NONE || (!te->contains_newlines && te->unwrapped_w <= max_width)) {
        *out_max_w = te->unwrapped_w;
        return push_wrapped_line(te->chars, te->len, te->unwrapped_w, line_h);
    }

    float max_w = 0.0f;
    float line_w = 0.0f;
    uint32_t line_len = 0;
    uint32_t line_start = 0;
    uint32_t wi = te->word_start;
    uint32_t word_end = te->word_start + te->word_count;

    while (wi < word_end) {
        const measured_word *mw = &build.words[wi];
        bool ends_space = mw->len > 0 && te->chars[mw->start + mw->len - 1] == ' ';
        /* Trailing space hangs past the margin so wrapping tracks drawn width. */
        float drawn_w = mw->width - (ends_space ? te->space_w : 0.0f);

        if (line_len == 0 && line_w + drawn_w > max_width) {
            if (!push_wrapped_line(te->chars + mw->start, mw->len, mw->width, line_h)) {
                return false;
            }
            if (mw->width > max_w) {
                max_w = mw->width;
            }
            wi++;
            line_start = mw->start + mw->len;
        } else if (mw->len == 0 || line_w + drawn_w > max_width) {
            bool final_space = line_len > 0 && te->chars[line_start + line_len - 1] == ' ';
            uint32_t out_len = final_space ? line_len - 1 : line_len;
            float out_w = final_space ? line_w - te->space_w : line_w;
            if (!push_wrapped_line(te->chars + line_start, out_len, out_w, line_h)) {
                return false;
            }
            if (out_w > max_w) {
                max_w = out_w;
            }
            if (line_len == 0 || mw->len == 0) {
                wi++;
            }
            line_w = 0.0f;
            line_len = 0;
            line_start = mw->start;
        } else {
            line_w += mw->width;
            line_len += mw->len;
            wi++;
        }
    }
    if (line_len > 0) {
        if (!push_wrapped_line(te->chars + line_start, line_len, line_w, line_h)) {
            return false;
        }
        if (line_w > max_w) {
            max_w = line_w;
        }
    }
    *out_max_w = max_w;
    return true;
}

static gishur_status scene_measure_cb(void *user_data, gishur_id node_id, const gishur_text_spec *text,
                                      const gishur_text_constraint *constraint, gishur_paragraph_result *out_result) {
    (void)user_data;
    (void)node_id;
    if (text->style_id >= build.text_count) {
        return GISHUR_ERR_TEXT_MEASURE;
    }

    text_entry *te = &build.texts[text->style_id];
    float line_h = te->line_height > 0 ? (float)te->line_height : line_of(te->size);
    if (!te->measured && !tokenize_text(te)) {
        return GISHUR_ERR_TEXT_MEASURE;
    }
    if (te->len == 0) {
        *out_result = (gishur_paragraph_result){
            .width = 0.0f,
            .height = line_h,
            .first_baseline = line_h,
            .last_baseline = line_h,
        };
        return GISHUR_OK;
    }

    if (constraint->max_width <= 0.0f) {
        *out_result = (gishur_paragraph_result){
            .width = te->unwrapped_w,
            .height = line_h,
            .first_baseline = line_h,
            .last_baseline = line_h,
            .min_content_width = te->min_w,
            .max_content_width = te->unwrapped_w,
            .line_count = 1U,
        };
        return GISHUR_OK;
    }

    if (build.para_count >= MAX_TEXTS) {
        fail(KIT_ERROR_TEXT);
        return GISHUR_ERR_TEXT_MEASURE;
    }
    uint32_t line_start = build.wrapped_count;
    float max_w = 0.0f;
    if (!wrap_text_lines(te, constraint->max_width, line_h, &max_w)) {
        return GISHUR_ERR_TEXT_MEASURE;
    }
    uint32_t para_idx = build.para_count++;
    uint32_t count = build.wrapped_count - line_start;
    build.paras[para_idx] = (measured_para){.line_start = line_start, .line_count = count};

    *out_result = (gishur_paragraph_result){
        .token = {.handle = (uint64_t)para_idx + 1U, .version = 1U},
        .width = max_w,
        .height = (float)count * line_h,
        .first_baseline = line_h,
        .last_baseline = (float)count * line_h,
        .min_content_width = te->min_w,
        .max_content_width = te->unwrapped_w,
        .line_count = count,
    };
    return GISHUR_OK;
}

/* Scratch strings for the active layout. */

static char *scratch_take(uint32_t length) {
    part *p = scene.at;
    if (p->used + length > p->scratch_size) {
        fail(KIT_ERROR_COMMANDS);
        return NULL;
    }
    char *at = p->scratch + p->used;
    p->used += length;
    return at;
}

void scene_begin_string(void) {
    scene.string_start = scene.at->used;
}

void scene_append(const char *chars, uint32_t length) {
    char *to = scratch_take(length);
    if (to != NULL) {
        __builtin_memcpy(to, chars, length);
    }
}

void scene_append_text(scene_str text) {
    scene_append(text.chars, text.length);
}

void scene_append_uint(uint32_t value) {
    char digits[10];
    uint32_t n = 0;
    do {
        digits[n++] = (char)('0' + value % 10);
        value /= 10;
    } while (value > 0);
    char *to = scratch_take(n);
    for (uint32_t i = 0; to != NULL && i < n; i++) {
        to[i] = digits[n - 1 - i];
    }
}

scene_str scene_end_string(void) {
    part *p = scene.at;
    return (scene_str){.chars = p->scratch + scene.string_start, .length = p->used - scene.string_start};
}

scene_str scene_string(const char *chars, uint32_t length) {
    return (scene_str){.chars = chars, .length = length};
}

float scene_width(scene_str text, uint16_t size, uint16_t font) {
    return width_of(text.chars, text.length, size, weight_of(font), 0);
}

/* Declarative layout tree builder backed by gishur. */

static void id_map_insert(uint32_t key, uint32_t node_idx) {
    for (uint32_t step = 0; step < ID_MAP_CAP; step++) {
        uint32_t slot = (key + step) & (ID_MAP_CAP - 1U);
        id_entry *e = &build.id_map[slot];
        if (e->gen != build.id_gen) {
            *e = (id_entry){.key = key, .node_idx = node_idx, .gen = build.id_gen};
            return;
        }
        if (e->key == key) {
            fail(KIT_ERROR_DUPLICATE_ID);
            return;
        }
    }
    fail(KIT_ERROR_ELEMENTS);
}

static bool find_box(scene_id id, gishur_box *out_box) {
    if (id.value == 0U || build.frame.boxes == NULL) {
        return false;
    }
    for (uint32_t step = 0; step < ID_MAP_CAP; step++) {
        uint32_t slot = (id.value + step) & (ID_MAP_CAP - 1U);
        const id_entry *e = &build.id_map[slot];
        if (e->gen != build.id_gen) {
            return false;
        }
        if (e->key == id.value) {
            if (e->node_idx < build.frame.node_count) {
                *out_box = build.frame.boxes[e->node_idx];
                return true;
            }
            return false;
        }
    }
    return false;
}

static gishur_align map_align(scene_align align) {
    switch (align) {
    case SCENE_ALIGN_CENTER:
        return GISHUR_ALIGN_CENTER;
    case SCENE_ALIGN_END:
        return GISHUR_ALIGN_END;
    case SCENE_ALIGN_START:
        return GISHUR_ALIGN_START;
    }
    return GISHUR_ALIGN_START;
}

static gishur_axis_sizing map_axis(scene_axis axis) {
    switch (axis.kind) {
    case SCENE_SIZE_FIXED:
        return gishur_size_fixed(axis.min);
    case SCENE_SIZE_GROW:
        return gishur_size_grow(axis.min, axis.max);
    case SCENE_SIZE_FIT:
        return gishur_size_fit(axis.min, axis.max);
    }
    return gishur_size_fit(0.0f, 0.0f);
}

static gishur_anchor_point map_anchor(scene_anchor anchor) {
    static const gishur_anchor_point table[] = {
        [SCENE_ANCHOR_LEFT_TOP] = GISHUR_ANCHOR_LEFT_TOP,
        [SCENE_ANCHOR_LEFT_CENTER] = GISHUR_ANCHOR_LEFT_CENTER,
        [SCENE_ANCHOR_LEFT_BOTTOM] = GISHUR_ANCHOR_LEFT_BOTTOM,
        [SCENE_ANCHOR_CENTER_TOP] = GISHUR_ANCHOR_CENTER_TOP,
        [SCENE_ANCHOR_CENTER_CENTER] = GISHUR_ANCHOR_CENTER_CENTER,
        [SCENE_ANCHOR_CENTER_BOTTOM] = GISHUR_ANCHOR_CENTER_BOTTOM,
        [SCENE_ANCHOR_RIGHT_TOP] = GISHUR_ANCHOR_RIGHT_TOP,
        [SCENE_ANCHOR_RIGHT_CENTER] = GISHUR_ANCHOR_RIGHT_CENTER,
        [SCENE_ANCHOR_RIGHT_BOTTOM] = GISHUR_ANCHOR_RIGHT_BOTTOM,
    };
    return table[anchor];
}

static void link_child(uint32_t parent_idx, uint32_t child_idx) {
    paint_node *parent = &build.paints[parent_idx];
    if (parent->first_child == UINT32_MAX) {
        parent->first_child = child_idx;
        parent->last_child = child_idx;
    } else {
        build.paints[parent->last_child].next_sibling = child_idx;
        parent->last_child = child_idx;
    }
}

static uint32_t open_node_raw(scene_box_spec spec, int32_t custom_idx) {
    if (build.open_depth >= MAX_DEPTH) {
        fail(KIT_ERROR_LAYOUT);
        return UINT32_MAX;
    }
    bool parent_invalid = build.open_depth > 0 && build.open_stack[build.open_depth - 1] == UINT32_MAX;
    if (parent_invalid || build.decl_count >= build.max_nodes) {
        if (!parent_invalid) {
            fail(KIT_ERROR_ELEMENTS);
        }
        build.open_stack[build.open_depth++] = UINT32_MAX;
        return UINT32_MAX;
    }

    uint32_t idx = build.decl_count++;
    gishur_node_idx parent =
        build.open_depth > 0 ? gishur_node_idx_make(build.open_stack[build.open_depth - 1]) : gishur_node_idx_invalid();
    if (spec.id.value != 0U) {
        id_map_insert(spec.id.value, idx);
    }

    gishur_id gid = gishur_id_make(spec.id.value != 0U ? (uint64_t)spec.id.value : (UINT64_C(1) << 32) | (uint64_t)idx);
    gishur_decl d = gishur_decl_default(gid, parent);
    d.axis = spec.layout.dir == SCENE_COLUMN ? GISHUR_AXIS_VERTICAL : GISHUR_AXIS_HORIZONTAL;
    if (spec.layout.dir == SCENE_COLUMN) {
        d.main_align = map_align(spec.layout.align.y);
        d.cross_align = map_align(spec.layout.align.x);
    } else {
        d.main_align = map_align(spec.layout.align.x);
        d.cross_align = map_align(spec.layout.align.y);
    }
    d.width = map_axis(spec.layout.sizing.width);
    d.height = map_axis(spec.layout.sizing.height);
    d.padding = gishur_edges_make((float)spec.layout.padding.left, (float)spec.layout.padding.right,
                                  (float)spec.layout.padding.top, (float)spec.layout.padding.bottom);
    d.gap = (float)spec.layout.gap;

    paint_node pn = {
        .bg = rgba(spec.background),
        .border_color = rgba(spec.border.color),
        .radius = spec.radius,
        .border_width = (float)spec.border.width,
        .custom_idx = custom_idx,
        .text_idx = -1,
        .first_child = UINT32_MAX,
        .last_child = UINT32_MAX,
        .next_sibling = UINT32_MAX,
    };

    if (gishur_node_idx_is_valid(parent) && !spec.overlay.to_parent) {
        const paint_node *pp = &build.paints[parent.value];
        /* Preserve full content extent on axes clipped by the parent container. */
        if (pp->clip_x) {
            d.flags |= GISHUR_DECL_MIN_WHOLE_X;
        }
        if (pp->clip_y) {
            d.flags |= GISHUR_DECL_MIN_WHOLE_Y;
        }
    }

    if (spec.overlay.to_parent) {
        if (build.attach_count >= build.max_attach || build.overlay_count >= MAX_OVERLAYS) {
            fail(KIT_ERROR_ELEMENTS);
        } else {
            uint32_t ai = build.attach_count++;
            build.attachments[ai] = (gishur_attach){
                .kind = GISHUR_ATTACH_POPOVER,
                .topology = gishur_topology_empty(),
                .data.popover =
                    {
                        .offset_x = spec.overlay.offset_x,
                        .offset_y = spec.overlay.offset_y,
                        .element_point = map_anchor(spec.overlay.element),
                        .target_point = map_anchor(spec.overlay.parent),
                    },
            };
            d.attach = gishur_attach_idx_make(ai);
            pn.is_popover = true;
            build.overlays[build.overlay_count++] = (overlay_entry){.kind = OVERLAY_POPOVER, .index = idx};
        }
    } else if (spec.clip.horizontal || spec.clip.vertical) {
        if (build.attach_count >= build.max_attach) {
            fail(KIT_ERROR_ELEMENTS);
        } else {
            uint32_t ai = build.attach_count++;
            uint32_t cflags =
                (spec.clip.horizontal ? GISHUR_SCROLL_CLIP_X : 0U) | (spec.clip.vertical ? GISHUR_SCROLL_CLIP_Y : 0U);
            build.attachments[ai] = (gishur_attach){
                .kind = GISHUR_ATTACH_CLIP_SCROLL,
                .flags = cflags,
                .topology = gishur_topology_empty(),
                .data.scroll =
                    {
                        .scroll_x = -spec.clip.offset_x,
                        .scroll_y = -spec.clip.offset_y,
                    },
            };
            d.attach = gishur_attach_idx_make(ai);
            pn.has_clip = true;
            pn.scrolls = spec.clip.scrolls;
            pn.clip_x = spec.clip.horizontal;
            pn.clip_y = spec.clip.vertical;
        }
    }

    build.decls[idx] = d;
    build.paints[idx] = pn;
    if (gishur_node_idx_is_valid(parent) && !pn.is_popover) {
        link_child(parent.value, idx);
    }
    build.open_stack[build.open_depth++] = idx;
    return idx;
}

void scene_open(scene_box_spec spec) {
    (void)open_node_raw(spec, -1);
}

void scene_close(void) {
    if (build.open_depth > 0) {
        build.open_depth--;
    }
}

void scene_text(scene_str text, scene_text_style style) {
    if (build.open_depth == 0 || build.open_stack[build.open_depth - 1] == UINT32_MAX) {
        return;
    }
    if (build.decl_count >= build.max_nodes) {
        fail(KIT_ERROR_ELEMENTS);
        return;
    }
    if (build.text_count >= MAX_TEXTS) {
        fail(KIT_ERROR_TEXT);
        return;
    }

    uint32_t parent_idx = build.open_stack[build.open_depth - 1];
    uint32_t ti = build.text_count++;
    uint32_t idx = build.decl_count++;

    gishur_decl d = gishur_decl_default(gishur_id_make((UINT64_C(1) << 32) | (uint64_t)idx),
                                        gishur_node_idx_make(parent_idx));
    d.flags = GISHUR_DECL_HAS_TEXT;
    const paint_node *pp = &build.paints[parent_idx];
    if (pp->clip_x) {
        d.flags |= GISHUR_DECL_MIN_WHOLE_X;
    }
    if (pp->clip_y) {
        d.flags |= GISHUR_DECL_MIN_WHOLE_Y;
    }
    d.text = (gishur_text_spec){
        .utf8 = text.length > 0 ? text.chars : "",
        .len = text.length,
        .style_id = ti,
        .flags = (uint32_t)style.wrap,
    };

    build.texts[ti] = (text_entry){
        .chars = text.length > 0 ? text.chars : "",
        .len = text.length,
        .color = rgba(style.color),
        .font = style.font,
        .size = style.size,
        .line_height = style.line_height,
        .wrap = style.wrap,
    };
    build.decls[idx] = d;
    build.paints[idx] = (paint_node){
        .custom_idx = -1,
        .text_idx = (int32_t)ti,
        .first_child = UINT32_MAX,
        .last_child = UINT32_MAX,
        .next_sibling = UINT32_MAX,
    };
    link_child(parent_idx, idx);
}

void scene_edge(float width, scene_color color, scene_color key) {
    if (build.open_depth == 0 || build.open_stack[build.open_depth - 1] == UINT32_MAX) {
        return;
    }
    if (build.edge_count >= MAX_EDGES || build.overlay_count >= MAX_OVERLAYS) {
        fail(KIT_ERROR_ELEMENTS);
        return;
    }
    uint32_t ei = build.edge_count++;
    build.edges[ei] = (edge_overlay){
        .parent_idx = build.open_stack[build.open_depth - 1],
        .width = width,
        .color = rgba(color),
        .key_color = rgba(key),
    };
    build.overlays[build.overlay_count++] = (overlay_entry){.kind = OVERLAY_EDGE, .index = ei};
}

#define LINE_ADVANCE 0.4f

void scene_line(scene_str text, scene_text_style style, bool grow, uint32_t lines) {
    float height = style.line_height > 0 ? (float)style.line_height : line_of(style.size);
    if (scene.line_count == MAX_LINES) {
        fail(KIT_ERROR_TREE);
        return;
    }
    uint32_t weight = weight_of(style.font);
    float room = scene.room * (float)lines;
    uint32_t want = (uint32_t)(room / ((float)style.size * LINE_ADVANCE)) + 1;
    uint32_t end = 0;
    float width = 0;
    for (;;) {
        for (uint32_t count = 0; end < text.length; end++) {
            if (((uint8_t)text.chars[end] & 0xc0) != 0x80 && count++ == want) {
                break;
            }
        }
        width = width_of(text.chars, end, style.size, weight, 0);
        if (end == text.length || width >= room) {
            break;
        }
        want *= 2;
        end = 0;
    }
    int32_t custom_idx = (int32_t)scene.line_count;
    scene.lines[scene.line_count++] = (line_text){
        .kind = KIT_TEXT,
        .text = scene_string(text.chars, end),
        .width = width,
        .color = style.color,
        .size = style.size,
        .font = style.font,
        .handle = lines,
    };
    scene_axis w_axis = grow ? scene_size_grow(0) : (width > 0.0f ? scene_size_grow_max(0, width) : scene_size_fixed(0));
    scene_box_spec spec = {
        .layout = {.sizing = {w_axis, scene_size_fixed(height * (float)lines)}},
    };
    (void)open_node_raw(spec, custom_idx);
    scene_close();
}

static void drawn_box(line_text l, float w, float h) {
    if (scene.line_count == MAX_LINES) {
        fail(KIT_ERROR_TREE);
        return;
    }
    int32_t custom_idx = (int32_t)scene.line_count;
    scene.lines[scene.line_count++] = l;
    scene_box_spec spec = {
        .layout = {.sizing = {scene_size_fixed(w), scene_size_fixed(h)}},
    };
    (void)open_node_raw(spec, custom_idx);
    scene_close();
}

void scene_icon(uint32_t icon, float size, scene_color color) {
    drawn_box((line_text){.kind = KIT_ICON, .color = color, .handle = icon}, size, size);
}

void scene_image(uint32_t handle, float w, float h, float radius, scene_color color) {
    drawn_box((line_text){.kind = KIT_IMAGE, .color = color, .handle = handle, .radius = radius}, w, h);
}

/* Accessibility tree, native fields, and progress lines. */

int32_t scene_node(uint32_t role, uint32_t flags, int32_t parent, uint32_t action, scene_str name, scene_id id) {
    part *p = scene.at;
    uint32_t n = p->count;
    if (n == p->max_nodes) {
        fail(KIT_ERROR_TREE);
        return parent;
    }
    p->count = n + 1;
    p->nodes[n] = (kit_node){
        .role = role,
        .flags = flags,
        .parent = parent,
        .key = id.value,
        .name = (uint32_t)(uintptr_t)name.chars,
        .length = name.length,
    };
    p->ids[n] = id;
    p->actions[n] = action;
    return (int32_t)n;
}

void scene_field(uint32_t field, int32_t parent, scene_str name, scene_id id) {
    if (field < KIT_FIELDS) {
        scene.field_ids[field] = id;
        scene.field_shown[field] = true;
        int32_t node = scene_node(KIT_ROLE_FIELD, 0, parent, 0, name, id);
        if (node >= 0 && (uint32_t)node < scene.at->count) {
            scene.at->nodes[node].key = field;
        }
    }
}

void scene_progress(scene_id id, scene_color color, scene_color track, float from, float to, double at, float span) {
    uint32_t n = scene.progress.header.count;
    if (scene.at != &dock || n == KIT_LINES) {
        return;
    }
    scene.progress.header.count = n + 1;
    scene.progress_ids[n] = id;
    scene.progress.lines[n] = (kit_line){
        .at = at,
        .color = rgba(color),
        .track = rgba(track),
        .from = from,
        .to = to,
        .span = span,
        .key = id.value,
    };
}

static float held(float height, float least, float most) {
    return height < least ? least : height > most ? most : height;
}

float scene_fit(uint32_t field, float least, float most) {
    if (field >= KIT_FIELDS || scene.at != &dock) {
        return least;
    }
    float height = held(scene.content[field], least, most);
    scene.fits[field] = (fit){least, most, height};
    return height;
}

static bool refits(void) {
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        const fit *x = &scene.fits[f];
        if (x->height > 0 && held(scene.content[f], x->least, x->most) != x->height) {
            return true;
        }
    }
    return false;
}

int32_t scene_span(uint32_t role, scene_str name, scene_id id) {
    int32_t n = scene_node(role, 0, -1, 0, name, id);
    if (n >= 0 && (uint32_t)n < MAX_NODES && scene.at == &content) {
        scene.spans[n] = true;
    }
    return n;
}

void scene_in_span(void) {
    scene.in_span = true;
}

void scene_position(int32_t node, uint32_t position) {
    if (node >= 0 && (uint32_t)node < scene.at->count) {
        scene.at->nodes[node].position = position;
    }
}

uint64_t scene_key(uint64_t key, const void *bytes, uint32_t length) {
    const uint8_t *b = bytes;
    for (uint32_t i = 0; i < length; i++) {
        key = (key ^ b[i]) * 1099511628211ULL;
    }
    return (key ^ length) * 1099511628211ULL;
}

uint32_t scene_pressed(void) {
    return scene.pressed;
}

static uint32_t node_hash(const kit_node *n);

static void tree_merge(void) {
    const store *shown = &stores[shown_store];
    uint32_t count = shown->node_count;
    uint32_t n = 0;
    uint32_t h = 2166136261u;
    for (uint32_t i = 0; i < count + dock.count; i++) {
        bool docked = i < dock.count;
        uint32_t from = docked ? i : i - dock.count;
        kit_node node = docked ? dock.nodes[from] : shown->nodes[from];
        if (node.parent >= 0 && !docked) {
            node.parent += (int32_t)dock.count;
        }
        if (docked) {
            node.hash = node_hash(&node);
        }
        scene.tree.nodes[n] = node;
        scene.actions[n] = docked ? dock.actions[from] : shown->actions[from];
        scene.docked[n] = docked;
        const uint32_t *words = (const uint32_t *)&node;
        for (uint32_t w = 0; w < 8; w++) {
            h = (h ^ words[w]) * 16777619u;
        }
        h = (h ^ node.hash) * 16777619u;
        n++;
    }
    scene.tree.header.count = n;
    scene.tree.header.hash = h;
}

/* Command emitter walking solved gishur boxes in paint order. */

static kit_command *emit(uint32_t kind, float x, float y, float w, float h) {
    part *p = scene.at;
    kit_frame_header *hdr = p->header;
    if (hdr->count == p->max_commands) {
        fail(KIT_ERROR_COMMANDS);
        return NULL;
    }
    kit_command *c = &p->commands[hdr->count++];
    *c = (kit_command){.kind = kind, .x = x, .y = y, .w = w, .h = h};
    return c;
}

static void emit_text(float x, float y, float w, float h, const char *chars, uint32_t len, uint32_t color,
                      uint32_t size, uint32_t weight, float natural_width, uint32_t lines) {
    uint32_t cut = natural_width > w + 0.5f ? lines : 0;
    if (!cut && natural_width < w) {
        w = natural_width;
    }
    if (!cut && lines > 1) {
        h /= (float)lines;
    }
    kit_command *c = emit(KIT_TEXT, x, y, w, h);
    if (c != NULL) {
        c->color = color;
        c->cut = cut;
        c->size = (float)size;
        c->weight = weight;
        c->text = (uint32_t)(uintptr_t)chars;
        c->length = len;
    }
}

static void emit_text_node(uint32_t idx, const gishur_box *box, const text_entry *te) {
    if (te->len == 0) {
        return;
    }
    gishur_paragraph_result pr = {0};
    if (!gishur_frame_find_paragraph(&build.frame, gishur_node_idx_make(idx), &pr)) {
        return;
    }
    if (pr.token.handle == 0U || pr.token.handle > (uint64_t)build.para_count) {
        return;
    }
    const measured_para *para = &build.paras[pr.token.handle - 1U];
    uint32_t weight = weight_of(te->font);
    float y = box->y;
    for (uint32_t i = 0; i < para->line_count; i++) {
        const wrapped_line *wl = &build.wrapped[para->line_start + i];
        if (wl->len > 0) {
            emit_text(box->x, y, wl->width, wl->height, wl->chars, wl->len, te->color, te->size, weight, wl->width, 0);
        }
        y += wl->height;
    }
}

static void emit_node(uint32_t idx) {
    const gishur_box *box = &build.frame.boxes[idx];
    const paint_node *pn = &build.paints[idx];

    if (pn->has_clip) {
        kit_command *c = emit(KIT_CLIP, box->x, box->y, box->width, box->height);
        if (c != NULL) {
            c->scrolls = pn->scrolls ? 1U : 0U;
        }
    }

    if (pn->custom_idx >= 0) {
        const line_text *l = &scene.lines[pn->custom_idx];
        if (l->kind == KIT_TEXT) {
            emit_text(box->x, box->y, box->width, box->height, l->text.chars, l->text.length, rgba(l->color), l->size,
                      weight_of(l->font), l->width, l->handle);
        } else {
            kit_command *c = emit(l->kind, box->x, box->y, box->width, box->height);
            if (c != NULL && l->kind == KIT_ICON) {
                c->color = rgba(l->color);
                c->icon = l->handle;
            } else if (c != NULL) {
                c->color = rgba(l->color);
                c->radius = l->radius;
                c->image = l->handle;
            }
        }
    } else if (pn->text_idx >= 0) {
        emit_text_node(idx, box, &build.texts[pn->text_idx]);
    } else if ((pn->bg & 0xffU) != 0U) {
        kit_command *c = emit(KIT_RECT, box->x, box->y, box->width, box->height);
        if (c != NULL) {
            c->color = pn->bg;
            c->radius = pn->radius;
        }
    }

    for (uint32_t child = pn->first_child; child != UINT32_MAX; child = build.paints[child].next_sibling) {
        emit_node(child);
    }

    if (pn->border_width > 0.0f && (pn->border_color & 0xffU) != 0U) {
        kit_command *c = emit(KIT_BORDER, box->x, box->y, box->width, box->height);
        if (c != NULL) {
            c->color = pn->border_color;
            c->radius = pn->radius;
            c->size = pn->border_width;
        }
    }

    if (pn->has_clip) {
        emit(KIT_UNCLIP, 0.0f, 0.0f, 0.0f, 0.0f);
    }
}

static void emit_all(void) {
    for (uint32_t i = 0; i < build.frame.node_count; i++) {
        if (!gishur_node_idx_is_valid(build.decls[i].parent) && !build.paints[i].is_popover) {
            emit_node(i);
        }
    }
    for (uint32_t i = 0; i < build.overlay_count; i++) {
        overlay_entry ov = build.overlays[i];
        if (ov.kind == OVERLAY_POPOVER) {
            if (ov.index < build.frame.node_count) {
                emit_node(ov.index);
            }
            continue;
        }
        const edge_overlay *e = &build.edges[ov.index];
        if (e->parent_idx >= build.frame.node_count) {
            continue;
        }
        const gishur_box *pb = &build.frame.boxes[e->parent_idx];
        if ((e->color & 0xffU) != 0U) {
            kit_command *c = emit(KIT_RECT, pb->x, pb->y, e->width, pb->height);
            if (c != NULL) {
                c->color = e->color;
            }
        }
        if ((e->key_color & 0xffU) != 0U) {
            kit_command *c = emit(KIT_RECT, pb->x + e->width, pb->y, 1.0f, pb->height);
            if (c != NULL) {
                c->color = e->key_color;
            }
        }
    }
}

static void seal(part *p) {
    for (uint32_t n = 0; n < p->header->count; n++) {
        kit_command *c = &p->commands[n];
        const uint32_t *words = (const uint32_t *)c;
        uint32_t h = 2166136261u;
        for (uint32_t w = 0; w < (c->kind == KIT_IMAGE ? 10 : 9); w++) {
            h = (h ^ words[w]) * 16777619u;
        }
        h = (h ^ c->length) * 16777619u;
        const uint8_t *bytes = (const uint8_t *)(uintptr_t)c->text;
        for (uint32_t i = 0; c->kind == KIT_TEXT && i < c->length; i++) {
            h = (h ^ bytes[i]) * 16777619u;
        }
        c->hash = h;
    }
}

/* Exports and layout lifecycle. */

KIT_EXPORT(kit_state) tray_state *kit_state(void) {
    return &state;
}

KIT_EXPORT(kit_error) uint32_t kit_error(void) {
    return scene.error;
}

static gishur_ctx *make_context(uint32_t elements, uint32_t attachments, unsigned char *memory, size_t size) {
    gishur_limits lim = {
        .max_nodes = elements,
        .max_attachments = attachments,
        .max_depth = MAX_DEPTH,
        .max_evals = elements * 16U,
        .max_text_calls = elements * 2U,
        .max_cache_entries = 0U,
    };
    size_t needed = gishur_required_memory(&lim);
    if (needed == 0U || needed > size) {
        fail(KIT_ERROR_ARENA);
        return NULL;
    }
    gishur_mem_desc mem = {
        .data = memory,
        .size = size,
        .alignment = 16U,
        .kind = GISHUR_STORAGE_RAW_BYTES,
    };
    gishur_ctx *made = NULL;
    if (gishur_init(mem, &lim, &made) != GISHUR_OK) {
        fail(KIT_ERROR_ARENA);
        return NULL;
    }
    return made;
}

static bool start(void) {
    content.layout = make_context(MAX_ELEMENTS, MAX_ATTACH, arena, ARENA);
    dock.layout = make_context(DOCK_ELEMENTS, DOCK_ATTACH, dock_arena, DOCK_ARENA);
    return content.layout != NULL && dock.layout != NULL;
}

static void begin(part *p, float width) {
    scene.at = p;
    p->used = p->kept;
    p->count = 0;
    p->header->count = 0;
    scene.line_count = 0;
    scene.room = width;

    build.open_depth = 0;
    build.decl_count = 0;
    build.attach_count = 0;
    build.edge_count = 0;
    build.overlay_count = 0;
    build.text_count = 0;
    build.word_count = 0;
    build.wrapped_count = 0;
    build.para_count = 0;
    build.max_nodes = p->max_elements;
    build.max_attach = p->max_attach;
    build.frame = (gishur_frame){0};
    if (++build.id_gen == 0U) {
        __builtin_memset(build.id_map, 0, sizeof build.id_map);
        build.id_gen = 1U;
    }
}

static void record_solve_error(gishur_status status) {
    switch (status) {
    case GISHUR_OK:
        break;
    case GISHUR_ERR_NO_CAPACITY:
        fail(KIT_ERROR_ELEMENTS);
        break;
    case GISHUR_ERR_TEXT_MEASURE:
        fail(KIT_ERROR_TEXT);
        break;
    default:
        fail(KIT_ERROR_LAYOUT);
        break;
    }
}

static void end(scene_id root) {
    part *p = scene.at;
    gishur_solve_config cfg = {
        .viewport_width = scene.room,
        .viewport_height = (float)LAYOUT_HEIGHT,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE | GISHUR_MODE_POPOVER,
        .text_host = {.measure = scene_measure_cb, .user_data = NULL},
    };
    gishur_status status = gishur_solve_decls(p->layout, &cfg, build.decls, build.decl_count, build.attachments,
                                              build.attach_count, &build.frame);
    if (status != GISHUR_OK) {
        record_solve_error(status);
        build.frame = (gishur_frame){0};
    }

    gishur_box root_box = {0};
    p->header->height = find_box(root, &root_box) ? root_box.height : 0.0f;
    p->header->background = ui_palette(&state)[KIT_PAPER];
    for (uint32_t n = 0; n < p->count; n++) {
        gishur_box b = {0};
        (void)find_box(p->ids[n], &b);
        p->nodes[n].x = b.x;
        p->nodes[n].y = b.y;
        p->nodes[n].w = b.width;
        p->nodes[n].h = b.height;
    }
    emit_all();
    seal(p);
    p->header->generation = ++p->layouts;
}

static void lay_dock(bool tree) {
    if (tree) {
        dock.kept = 0;
    }
    __builtin_memset(scene.field_shown, 0, sizeof scene.field_shown);
    __builtin_memset(scene.fits, 0, sizeof scene.fits);
    scene.progress.header.count = 0;
    begin(&dock, scene.width);
    ui_dock(&state, scene.width);
    end(SCENE_ID("dock"));
    for (uint32_t n = 0; n < scene.progress.header.count; n++) {
        gishur_box b = {0};
        (void)find_box(scene.progress_ids[n], &b);
        kit_line *l = &scene.progress.lines[n];
        l->x = b.x;
        l->y = b.y;
        l->w = b.width;
        l->h = b.height;
    }
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        gishur_box b = {0};
        if (scene.field_shown[f]) {
            (void)find_box(scene.field_ids[f], &b);
        }
        scene.field_docked[f] = scene.field_shown[f];
        scene.dock_fields[f][0] = b.x;
        scene.dock_fields[f][1] = b.y;
        scene.dock_fields[f][2] = b.width;
        scene.dock_fields[f][3] = b.height;
    }
    if (tree) {
        dock.kept = dock.used;
    }
}

/* Section cache and double-buffered content store. */

static uint32_t float_bits(float f) {
    uint32_t u;
    __builtin_memcpy(&u, &f, sizeof u);
    return u;
}

static uint32_t placed(uint32_t hash, float top) {
    return (hash ^ float_bits(top)) * 16777619u;
}

static char *keep_text(store *to, const char *chars, uint32_t length) {
    if (to->text_used + length > TEXT_STORE) {
        fail(KIT_ERROR_COMMANDS);
        return NULL;
    }
    char *at = to->text + to->text_used;
    __builtin_memcpy(at, chars, length);
    to->text_used += length;
    return at;
}

static uint32_t node_hash(const kit_node *n) {
    uint32_t h = 2166136261u;
    uint32_t words[5] = {n->role, n->flags, n->key, n->length, n->position};
    for (uint32_t w = 0; w < 5; w++) {
        h = (h ^ words[w]) * 16777619u;
    }
    const uint8_t *b = (const uint8_t *)(uintptr_t)n->name;
    for (uint32_t i = 0; i < n->length; i++) {
        h = (h ^ b[i]) * 16777619u;
    }
    return h;
}

static section *lay_section(store *to, uint32_t i, kit_section key, float top) {
    if (to->count == MAX_SECTIONS) {
        fail(KIT_ERROR_TREE);
        return NULL;
    }
    scene.in_span = false;
    __builtin_memset(scene.field_shown, 0, sizeof scene.field_shown);
    __builtin_memset(scene.spans, 0, sizeof scene.spans);
    begin(&content, to->width);
    ui_section(i);
    end(SCENE_ID("section"));
    section *d = &to->sections[to->count++];
    *d = (section){
        .key = key.key,
        .row = key.row,
        .position = key.position,
        .top = top,
        .height = content.header->height,
        .command = to->header.count,
        .node = to->node_count,
        .text = to->text_used,
        .in_span = scene.in_span,
    };
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        gishur_box b = {0};
        if (scene.field_shown[f]) {
            (void)find_box(scene.field_ids[f], &b);
        }
        d->field[f] = scene.field_shown[f];
        d->fields[f][0] = b.x;
        d->fields[f][1] = b.y;
        d->fields[f][2] = b.width;
        d->fields[f][3] = b.height;
    }
    for (uint32_t n = 0; n < content.header->count; n++) {
        if (to->header.count == MAX_COMMANDS) {
            fail(KIT_ERROR_COMMANDS);
            break;
        }
        kit_command c = content.commands[n];
        if (c.kind == KIT_TEXT) {
            char *kept = keep_text(to, (const char *)(uintptr_t)c.text, c.length);
            c.text = (uint32_t)(uintptr_t)kept;
            c.length = kept != NULL ? c.length : 0;
        }
        to->hashes[to->header.count] = c.hash;
        c.y += top;
        c.hash = placed(c.hash, top);
        to->commands[to->header.count++] = c;
    }
    for (uint32_t n = 0; n < content.count; n++) {
        if (to->node_count == MAX_NODES) {
            fail(KIT_ERROR_TREE);
            break;
        }
        kit_node node = content.nodes[n];
        char *kept = keep_text(to, (const char *)(uintptr_t)node.name, node.length);
        node.name = (uint32_t)(uintptr_t)kept;
        node.length = kept != NULL ? node.length : 0;
        node.hash = node_hash(&node);
        node.y += top;
        to->parents[to->node_count] = node.parent;
        to->spans[to->node_count] = scene.spans[n];
        to->actions[to->node_count] = content.actions[n];
        to->nodes[to->node_count++] = node;
    }
    d->commands = to->header.count - d->command;
    d->nodes = to->node_count - d->node;
    d->texts = to->text_used - d->text;
    return d;
}

static section *move_section(store *to, const store *from, const section *s, float top, uint32_t row,
                             uint32_t position) {
    if (to->count == MAX_SECTIONS || to->header.count + s->commands > MAX_COMMANDS ||
        to->node_count + s->nodes > MAX_NODES) {
        fail(KIT_ERROR_TREE);
        return NULL;
    }
    char *kept = keep_text(to, from->text + s->text, s->texts);
    if (kept == NULL) {
        return NULL;
    }
    intptr_t rebase = kept - (from->text + s->text);
    float shift = top - s->top;
    section *d = &to->sections[to->count++];
    *d = *s;
    d->top = top;
    d->row = row;
    d->position = position;
    d->command = to->header.count;
    d->node = to->node_count;
    d->text = (uint32_t)(kept - to->text);
    for (uint32_t n = 0; n < s->commands; n++) {
        kit_command c = from->commands[s->command + n];
        uint32_t hash = from->hashes[s->command + n];
        if (c.kind == KIT_TEXT) {
            c.text = (uint32_t)((intptr_t)c.text + rebase);
        }
        c.y += shift;
        c.hash = placed(hash, top);
        to->hashes[to->header.count] = hash;
        to->commands[to->header.count++] = c;
    }
    for (uint32_t n = 0; n < s->nodes; n++) {
        kit_node node = from->nodes[s->node + n];
        uint32_t action = from->actions[s->node + n];
        node.name = (uint32_t)((intptr_t)node.name + rebase);
        node.y += shift;
        if (action != 0 && s->row != KIT_NO_ROW && row != KIT_NO_ROW && (action & 0xff) == (s->row & 0xff)) {
            action = (action & ~0xffu) | (row & 0xff);
        }
        if (node.position != 0 && s->position != 0 && position != s->position) {
            node.position += position - s->position;
            node.hash = node_hash(&node);
        }
        to->parents[to->node_count] = from->parents[s->node + n];
        to->spans[to->node_count] = from->spans[s->node + n];
        to->actions[to->node_count] = action;
        to->nodes[to->node_count++] = node;
    }
    return d;
}

static void join_nodes(store *to) {
    int32_t span = -1;
    static int32_t holder[MAX_SECTIONS];
    for (uint32_t i = 0; i < to->count; i++) {
        const section *d = &to->sections[i];
        holder[i] = d->in_span ? span : -1;
        for (uint32_t n = d->node; n < d->node + d->nodes; n++) {
            int32_t parent = to->parents[n];
            to->nodes[n].parent = parent == KIT_SPAN ? span : parent >= 0 ? (int32_t)d->node + parent : -1;
            if (to->spans[n]) {
                span = (int32_t)n;
                to->nodes[n].x = to->nodes[n].y = to->nodes[n].w = to->nodes[n].h = 0;
            }
        }
    }
    for (uint32_t n = 0; n < to->node_count; n++) {
        int32_t p = to->nodes[n].parent;
        if (p < 0 || !to->spans[p]) {
            continue;
        }
        kit_node *outer = &to->nodes[p];
        const kit_node *inner = &to->nodes[n];
        if (outer->w == 0 && outer->h == 0) {
            outer->x = inner->x;
            outer->y = inner->y;
            outer->w = inner->w;
            outer->h = inner->h;
            continue;
        }
        float right = outer->x + outer->w > inner->x + inner->w ? outer->x + outer->w : inner->x + inner->w;
        float bottom = outer->y + outer->h > inner->y + inner->h ? outer->y + outer->h : inner->y + inner->h;
        outer->x = outer->x < inner->x ? outer->x : inner->x;
        outer->y = outer->y < inner->y ? outer->y : inner->y;
        outer->w = right - outer->x;
        outer->h = bottom - outer->y;
    }
    for (uint32_t i = 0; i < to->count; i++) {
        if (holder[i] < 0) {
            continue;
        }
        kit_node *outer = &to->nodes[holder[i]];
        const section *d = &to->sections[i];
        if (outer->w == 0 && outer->h == 0) {
            outer->w = to->width;
            outer->y = d->top;
            outer->h = d->height;
            continue;
        }
        float bottom = outer->y + outer->h > d->top + d->height ? outer->y + outer->h : d->top + d->height;
        outer->y = outer->y < d->top ? outer->y : d->top;
        outer->h = bottom - outer->y;
    }
}

static void lay_content(float width) {
    store *last = &stores[shown_store];
    store *next = &stores[!shown_store];
    const uint32_t *palette = ui_palette(&state);
    uint32_t count = ui_sections(&state, width, dock.header->height);
    count = count < MAX_SECTIONS ? count : MAX_SECTIONS;
    static kit_section keys[MAX_SECTIONS];
    static int32_t found[MAX_SECTIONS];
    static bool taken[MAX_SECTIONS];
    __builtin_memset(taken, 0, sizeof taken);
    bool same = last->header.generation > 0 && count == last->count && width == last->width && palette == last->palette;
    for (uint32_t i = 0; i < count; i++) {
        keys[i] = ui_section_key(i);
        uint64_t k = keys[i].key;
        k = scene_key(k, &width, sizeof width);
        k = scene_key(k, &palette, sizeof palette);
        keys[i].key = k;
        found[i] = -1;
        for (uint32_t j = 0; width == last->width && j < last->count; j++) {
            uint32_t at = (i + j) % last->count;
            if (!taken[at] && last->sections[at].key == k) {
                found[i] = (int32_t)at;
                taken[at] = true;
                break;
            }
        }
        same = same && found[i] == (int32_t)i && last->sections[i].row == keys[i].row &&
               last->sections[i].position == keys[i].position;
    }
    if (same) {
        return;
    }
    measures_begin();
    next->header = (kit_frame_header){.background = palette[KIT_PAPER], .generation = last->header.generation + 1};
    next->count = next->node_count = next->text_used = 0;
    next->width = width;
    next->palette = palette;
    float top = 0;
    for (uint32_t i = 0; i < count; i++) {
        section *d = found[i] >= 0 ? move_section(next, last, &last->sections[found[i]], top, keys[i].row,
                                                  keys[i].position)
                                   : lay_section(next, i, keys[i], top);
        if (d == NULL) {
            break;
        }
        top += d->height;
    }
    next->header.height = top;
    join_nodes(next);
    shown_store = !shown_store;
    __builtin_memset(scene.fields, 0, sizeof scene.fields);
    for (uint32_t i = 0; i < next->count; i++) {
        const section *d = &next->sections[i];
        for (uint32_t f = 0; f < KIT_FIELDS; f++) {
            if (d->field[f]) {
                scene.fields[f][0] = d->fields[f][0];
                scene.fields[f][1] = d->fields[f][1] + d->top;
                scene.fields[f][2] = d->fields[f][2];
                scene.fields[f][3] = d->fields[f][3];
            }
        }
    }
}

KIT_EXPORT(kit_layout) const kit_frame_header *kit_layout(float width) {
    if (!scene.ready && !(scene.ready = start())) {
        return &stores[shown_store].header;
    }
    scene.width = width;
    lay_dock(true);
    lay_content(width);
    tree_merge();
    return &stores[shown_store].header;
}

KIT_EXPORT(kit_dock) const kit_frame_header *kit_dock(void) {
    if (!scene.ready) {
        dock.header->count = 0;
        return dock.header;
    }
    lay_dock(false);
    return dock.header;
}

KIT_EXPORT(kit_tree) const kit_tree_header *kit_tree(void) {
    return &scene.tree.header;
}

static struct {
    kit_sections_header header;
    kit_section_box boxes[MAX_SECTIONS];
} boxes;

KIT_EXPORT(kit_sections) const kit_sections_header *kit_sections(void) {
    const store *shown = &stores[shown_store];
    boxes.header.count = shown->count;
    for (uint32_t i = 0; i < shown->count; i++) {
        const section *d = &shown->sections[i];
        boxes.boxes[i] = (kit_section_box){.top = d->top, .height = d->height, .row = d->row};
    }
    return &boxes.header;
}

KIT_EXPORT(kit_field_rect) const float *kit_field_rect(uint32_t field) {
    static const float none[4];
    return field >= KIT_FIELDS ? none : scene.field_docked[field] ? scene.dock_fields[field] : scene.fields[field];
}

KIT_EXPORT(kit_lines) const kit_lines_header *kit_lines(void) {
    return &scene.progress.header;
}

KIT_EXPORT(kit_field_content) uint32_t kit_field_content(uint32_t field, float height) {
    if (field >= KIT_FIELDS) {
        return 0;
    }
    scene.content[field] = height;
    return refits();
}

KIT_EXPORT(kit_activate) uint32_t kit_activate(uint32_t node) {
    if (node >= scene.tree.header.count) {
        return 0;
    }
    return scene.actions[node];
}

KIT_EXPORT(kit_action) uint32_t kit_action(uint32_t node) {
    return node < scene.tree.header.count ? scene.actions[node] : 0;
}

static uint32_t shown_in(uint32_t action) {
    for (uint32_t n = 0; action != 0 && n < scene.tree.header.count; n++) {
        if (scene.actions[n] == action) {
            return scene.docked[n] ? KIT_SHOWN_DOCK : KIT_SHOWN_CONTENT;
        }
    }
    return 0;
}

KIT_EXPORT(kit_press) uint32_t kit_press(uint32_t node, uint32_t down) {
    uint32_t pressed = down && node < scene.tree.header.count ? scene.actions[node] : 0;
    if (pressed == scene.pressed) {
        return 0;
    }
    uint32_t changed = shown_in(scene.pressed) | shown_in(pressed);
    scene.pressed = pressed;
    return changed;
}

KIT_EXPORT(kit_wake) double kit_wake(void) {
    return ui_wake(&state);
}

KIT_EXPORT(kit_palette) const uint32_t *kit_palette(void) {
    return ui_palette(&state);
}
