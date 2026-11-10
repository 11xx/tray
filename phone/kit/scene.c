/* The scene: Clay's arenas and text measurement, the two layouts (the
 * content, a column of sections laid out each on its own and kept, and the
 * dock), the emitter that turns Clay's render commands into the kit's
 * commands, and the tree, the field rects and the progress lines the host
 * places over the canvases. kit.h describes the contract.
 *
 * The measurement cache and one-line fitting follow mahaf's gui/cbits/scene.c
 * (revision 7d1ad4778). */

#define CLAY_IMPLEMENTATION
#include "kit.h"

enum {
    MAX_ELEMENTS = 4096,
    DOCK_ELEMENTS = 512,
    MAX_COMMANDS = 4096, /* as many as Clay's render commands for MAX_ELEMENTS */
    DOCK_COMMANDS = 512,
    MAX_NODES = 512,
    DOCK_NODES = 64,
    SCRATCH = 131072,
    DOCK_SCRATCH = 8192,
    MEASURES = 4096, /* a power of two */
    SIZES = 128,
    MAX_LINES = 1024,
    MEASURE_WINDOW = 64, /* bytes of a paragraph a word is measured with */
    MAX_SECTIONS = 160,
    TEXT_STORE = 1 << 18, /* the bytes of the content's texts and names */
    LAYOUT_HEIGHT = 1 << 20,
    ARENA = 6 << 20,
    DOCK_ARENA = 1 << 20,
};

static tray_state state;

/* Clay's memory for each layout; start checks it is enough. */
static _Alignas(16) uint8_t arena[ARENA];
static _Alignas(16) uint8_t dock_arena[DOCK_ARENA];

/* What one layout leaves: its commands, its strings, and its tree nodes
 * with their elements and actions. */
typedef struct part {
    Clay_Context *clay;
    kit_frame_header *header; /* the commands follow it */
    kit_command *commands;
    uint32_t max_commands;
    char *scratch; /* the layout's strings */
    uint32_t scratch_size;
    uint32_t used;
    uint32_t kept; /* the strings before it, which the tree names */
    kit_node *nodes;
    Clay_ElementId *ids;
    uint32_t *actions;
    uint32_t max_nodes;
    uint32_t count;
    uint32_t layouts; /* the header's generation */
} part;

static struct {
    kit_frame_header header;
    kit_command commands[MAX_COMMANDS];
} content_frame;
static struct {
    kit_frame_header header;
    kit_command commands[DOCK_COMMANDS];
} dock_frame;
static char content_scratch[SCRATCH], dock_scratch[DOCK_SCRATCH];
static kit_node content_nodes[MAX_NODES], dock_nodes[DOCK_NODES];
static Clay_ElementId content_ids[MAX_NODES], dock_ids[DOCK_NODES];
static uint32_t content_actions[MAX_NODES], dock_actions[DOCK_NODES];

static part content = {.header = &content_frame.header, .commands = content_frame.commands,
                       .max_commands = MAX_COMMANDS,
                       .scratch = content_scratch, .scratch_size = SCRATCH,
                       .nodes = content_nodes, .ids = content_ids, .actions = content_actions,
                       .max_nodes = MAX_NODES};
static part dock = {.header = &dock_frame.header, .commands = dock_frame.commands,
                    .max_commands = DOCK_COMMANDS,
                    .scratch = dock_scratch, .scratch_size = DOCK_SCRATCH,
                    .nodes = dock_nodes, .ids = dock_ids, .actions = dock_actions,
                    .max_nodes = DOCK_NODES};

/* A dock's field that follows its content (scene_fit): the height it was
 * given, and the least and the most it may take; height 0 for a field that
 * does not. */
typedef struct fit { float least, most, height; } fit;

/* The content as laid out: its sections (lay_content below). */
typedef struct section {
    uint64_t key;
    uint32_t row, position;
    float top, height;
    uint32_t command, commands; /* its ranges in the store */
    uint32_t node, nodes;
    uint32_t text, texts;
    bool in_span; /* scene_in_span */
    bool field[KIT_FIELDS];
    float fields[KIT_FIELDS][4]; /* in the section */
} section;

typedef struct store {
    kit_frame_header header; /* the commands follow it */
    kit_command commands[MAX_COMMANDS];
    uint32_t hashes[MAX_COMMANDS]; /* each command's hash in its section */
    kit_node nodes[MAX_NODES];
    int32_t parents[MAX_NODES]; /* in its section, -1, or KIT_SPAN */
    uint32_t actions[MAX_NODES];
    bool spans[MAX_NODES];
    char text[TEXT_STORE];
    section sections[MAX_SECTIONS];
    uint32_t count, node_count, text_used;
    float width;
    const uint32_t *palette;
} store;

static store stores[2];
static uint32_t shown_store; /* the store the host reads */

/* What a custom element draws: a scene_line's text on LINES lines, its
 * start that reaches past that many of the layout's width, or all of it,
 * and that start's width; or a scene_icon's icon, or a scene_image's
 * image, in SIZE and FONT. */
typedef struct line_text {
    uint32_t kind; /* KIT_TEXT, KIT_ICON or KIT_IMAGE */
    Clay_String text;
    float width;
    Clay_Color color;
    uint16_t size, font;
    uint32_t handle; /* the icon or the image, or a text's lines */
    float radius;
} line_text;

static struct {
    bool ready;
    uint32_t error;
    part *at;             /* the layout being declared */
    float width;          /* the last kit_layout's */
    bool in_span;         /* the section being declared called scene_in_span */
    bool spans[MAX_NODES]; /* the section's nodes made by scene_span */
    struct {
        kit_tree_header header;
        kit_node nodes[MAX_NODES + DOCK_NODES];
    } tree;               /* the content's nodes with the dock's among them */
    uint32_t actions[MAX_NODES + DOCK_NODES];
    bool docked[MAX_NODES + DOCK_NODES];
    uint32_t string_start;
    Clay_ElementId field_ids[KIT_FIELDS];
    bool field_shown[KIT_FIELDS]; /* by the section or the dock being declared */
    float fields[KIT_FIELDS][4];  /* the content's */
    bool field_docked[KIT_FIELDS]; /* the dock's last layout shows the field */
    float dock_fields[KIT_FIELDS][4];
    float content[KIT_FIELDS]; /* kit_field_content's heights */
    fit fits[KIT_FIELDS];      /* the dock's last layout's */
    uint32_t pressed;
    float room;            /* the width of the layout being declared */
    line_text lines[MAX_LINES]; /* the layout's scene_line texts */
    uint32_t line_count;
    struct {
        kit_lines_header header;
        kit_line lines[KIT_LINES];
    } progress;           /* the dock's last layout's progress lines */
    Clay_ElementId progress_ids[KIT_LINES];
} scene;

static void fail(uint32_t code) {
    if (scene.error == KIT_OK) {
        scene.error = code;
    }
}

static void layout_error(Clay_ErrorData error) {
    switch (error.errorType) {
    case CLAY_ERROR_TYPE_ARENA_CAPACITY_EXCEEDED:
        fail(KIT_ERROR_ARENA);
        break;
    case CLAY_ERROR_TYPE_ELEMENTS_CAPACITY_EXCEEDED:
        fail(KIT_ERROR_ELEMENTS);
        break;
    case CLAY_ERROR_TYPE_TEXT_MEASUREMENT_CAPACITY_EXCEEDED:
        fail(KIT_ERROR_TEXT);
        break;
    case CLAY_ERROR_TYPE_DUPLICATE_ID:
        fail(KIT_ERROR_DUPLICATE_ID);
        break;
    default:
        fail(KIT_ERROR_LAYOUT);
        break;
    }
}

/* Measurements kept ------------------------------------------------------
 *
 * Each crossing to the host costs a call and a canvas measurement, so a
 * width is measured once and kept under its text's bytes, size and weight
 * while frames keep using it. */

typedef struct measure {
    uint64_t key; /* 0 for an empty slot */
    float width;
    uint32_t frame; /* the last frame that used it */
} measure;

static struct {
    measure slots[MEASURES];
    uint32_t count;
    uint32_t frame;
    float line[SIZES]; /* line_height by size, 0 until asked */
} measures;

static uint64_t measure_key(const char *chars, uint32_t length, uint32_t size, uint32_t weight, uint32_t salt) {
    uint64_t h = 1469598103934665603ULL ^ ((uint64_t)size << 48 ^ (uint64_t)weight << 32 ^ (uint64_t)length);
    for (uint32_t i = 0; i < length; i++) {
        h = (h ^ (uint8_t)chars[i]) * 1099511628211ULL;
    }
    h = (h ^ salt) * 1099511628211ULL;
    return h == 0 ? 1 : h;
}

/* The slot a measurement is kept in, or the empty slot it would take; NULL
 * once the table holds seven eighths of its slots, so a search always ends
 * at an empty one. */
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

/* Starts a content layout's measuring: once the kept measurements fill most
 * of their table, only those the last content layout and the dock's layouts
 * since then used stay. */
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

static uint32_t weight_of(uint16_t font) { return font == KIT_BOLD ? 700 : 400; }

static float line_of(uint32_t size) {
    if (size >= SIZES) {
        return line_height(size);
    }
    if (measures.line[size] == 0) {
        measures.line[size] = line_height(size);
    }
    return measures.line[size];
}

/* The width of LENGTH bytes at CHARS, from the host once while it is kept. */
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

/* Clay's measurement of a text. Layout sizes a text from its words and the
 * spaces after them, each measured on its own, and a line shaped whole can
 * measure wider than that sum, so a line drawn at the width layout gave it
 * would overrun it. A word after a space therefore measures as its
 * paragraph up to the word's end, less its paragraph up to that space and
 * less a space: a paragraph's words and spaces then sum to its own measure.
 * Shaping reaches only a few characters back, so the paragraph is taken
 * from at most MEASURE_WINDOW bytes before the word, which keeps a long
 * paragraph's measuring linear in its length and leaves any paragraph
 * shorter than the window exact. */
static Clay_Dimensions clay_measure(Clay_StringSlice text, Clay_TextElementConfig *config, void *user) {
    (void)user;
    uint32_t size = config->fontSize, weight = weight_of(config->fontId);
    float height = config->lineHeight > 0 ? config->lineHeight : line_of(size);
    int32_t start = (int32_t)(text.chars - text.baseChars);
    if (start == 0 || text.baseChars[start - 1] != ' ') {
        return (Clay_Dimensions){width_of(text.chars, (uint32_t)text.length, size, weight, 0), height};
    }
    int32_t from = start - 1;
    while (from > 0 && text.baseChars[from - 1] != '\n' && start - from < MEASURE_WINDOW) {
        from--;
    }
    const char *paragraph = text.baseChars + from;
    float through = width_of(paragraph, (uint32_t)(start - from + text.length), size, weight, 0);
    float before = width_of(paragraph, (uint32_t)(start - from - 1), size, weight, 0);
    float space = width_of(" ", 1, size, weight, 0);
    float width = through - before - space;
    return (Clay_Dimensions){width > 0 ? width : 0, height};
}

/* Strings ---------------------------------------------------------------- */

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

void scene_begin_string(void) { scene.string_start = scene.at->used; }

void scene_append(const char *chars, uint32_t length) {
    char *to = scratch_take(length);
    if (to != NULL) {
        __builtin_memcpy(to, chars, length);
    }
}

void scene_append_text(Clay_String text) { scene_append(text.chars, (uint32_t)text.length); }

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

Clay_String scene_end_string(void) {
    part *p = scene.at;
    return (Clay_String){.length = (int32_t)(p->used - scene.string_start), .chars = p->scratch + scene.string_start};
}

Clay_String scene_string(const char *chars, uint32_t length) {
    return (Clay_String){.length = (int32_t)length, .chars = chars};
}

float scene_width(Clay_String text, uint16_t size, uint16_t font) {
    return width_of(text.chars, (uint32_t)text.length, size, weight_of(font), 0);
}

/* A letter's width as a share of its type's size, near the average: a
 * line's start is first taken as the characters that fill the layout's
 * width at it, then twice as many until it reaches past that width. */
#define LINE_ADVANCE 0.4f

/* A box that sizes like the text and gives way to nothing, the text drawn
 * from the box's command and cut to its width, so the text's own width
 * never holds its row open. Layout measures the text once, whole, rather
 * than word by word, and only its start that reaches past LINES of the
 * layout's width, which no box is wider than: a long text costs what its
 * lines do. */
void scene_line(Clay_String text, Clay_TextElementConfig config, bool grow, uint32_t lines) {
    float height = config.lineHeight > 0 ? config.lineHeight : line_of(config.fontSize);
    if (scene.line_count == MAX_LINES) {
        fail(KIT_ERROR_TREE);
        return;
    }
    uint32_t weight = weight_of(config.fontId);
    float room = scene.room * lines;
    uint32_t want = (uint32_t)(room / (config.fontSize * LINE_ADVANCE)) + 1;
    uint32_t end = 0;
    float width = 0;
    for (;;) {
        for (uint32_t count = 0; end < (uint32_t)text.length; end++) {
            if (((uint8_t)text.chars[end] & 0xc0) != 0x80 && count++ == want) {
                break;
            }
        }
        width = width_of(text.chars, end, config.fontSize, weight, 0);
        if (end == (uint32_t)text.length || width >= room) {
            break;
        }
        want *= 2;
        end = 0;
    }
    line_text *l = &scene.lines[scene.line_count++];
    *l = (line_text){KIT_TEXT, scene_string(text.chars, end), width, config.textColor, config.fontSize, config.fontId,
                     lines};
    CLAY({.layout = {.sizing = {grow ? CLAY_SIZING_GROW(0) : CLAY_SIZING_GROW(0, width), CLAY_SIZING_FIXED(height * lines)}},
          .custom = {.customData = l}}) {}
}

/* A custom element W by H drawing what L says. */
static void drawn_box(line_text l, float w, float h) {
    if (scene.line_count == MAX_LINES) {
        fail(KIT_ERROR_TREE);
        return;
    }
    line_text *at = &scene.lines[scene.line_count++];
    *at = l;
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(w), CLAY_SIZING_FIXED(h)}}, .custom = {.customData = at}}) {}
}

void scene_icon(uint32_t icon, float size, Clay_Color color) {
    drawn_box((line_text){.kind = KIT_ICON, .color = color, .handle = icon}, size, size);
}

void scene_image(uint32_t handle, float w, float h, float radius, Clay_Color color) {
    drawn_box((line_text){.kind = KIT_IMAGE, .color = color, .handle = handle, .radius = radius}, w, h);
}

static uint32_t rgba(Clay_Color c);

/* The tree and the fields --------------------------------------------------- */

int32_t scene_node(uint32_t role, uint32_t flags, int32_t parent, uint32_t action, Clay_String name,
                   Clay_ElementId id) {
    part *p = scene.at;
    uint32_t n = p->count;
    if (n == p->max_nodes) {
        fail(KIT_ERROR_TREE);
        return parent;
    }
    p->count = n + 1;
    p->nodes[n] = (kit_node){.role = role,
                             .flags = flags,
                             .parent = parent,
                             .key = id.id,
                             .name = (uint32_t)(uintptr_t)name.chars,
                             .length = (uint32_t)name.length};
    p->ids[n] = id;
    p->actions[n] = action;
    return (int32_t)n;
}

void scene_field(uint32_t field, int32_t parent, Clay_String name, Clay_ElementId id) {
    if (field < KIT_FIELDS) {
        scene.field_ids[field] = id;
        scene.field_shown[field] = true;
        int32_t node = scene_node(KIT_ROLE_FIELD, 0, parent, 0, name, id);
        scene.at->nodes[node].key = field;
    }
}

void scene_progress(Clay_ElementId id, Clay_Color color, Clay_Color track, float from, float to, double at,
                    float span) {
    uint32_t n = scene.progress.header.count;
    if (scene.at != &dock || n == KIT_LINES) {
        return;
    }
    scene.progress.header.count = n + 1;
    scene.progress_ids[n] = id;
    scene.progress.lines[n] = (kit_line){.at = at, .color = rgba(color), .track = rgba(track), .from = from,
                                         .to = to, .span = span, .key = id.id};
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

/* Whether the dock laid out again would give a field that follows its
 * content another height. */
static bool refits(void) {
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        const fit *x = &scene.fits[f];
        if (x->height > 0 && held(scene.content[f], x->least, x->most) != x->height) {
            return true;
        }
    }
    return false;
}

int32_t scene_span(uint32_t role, Clay_String name, Clay_ElementId id) {
    int32_t n = scene_node(role, 0, -1, 0, name, id);
    if (n >= 0 && (uint32_t)n < MAX_NODES && scene.at == &content) {
        scene.spans[n] = true;
    }
    return n;
}

void scene_in_span(void) { scene.in_span = true; }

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

uint32_t scene_pressed(void) { return scene.pressed; }

static uint32_t node_hash(const kit_node *n);

/* The tree: the dock's nodes, then the content's, each content node's
 * parent renumbered to match. */
static void tree_merge(void) {
    const store *shown = &stores[shown_store];
    uint32_t count = shown->node_count, n = 0;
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

/* The emitter -------------------------------------------------------------- */

static uint32_t rgba(Clay_Color c) {
    return (uint32_t)c.r << 24 | (uint32_t)c.g << 16 | (uint32_t)c.b << 8 | (uint32_t)c.a;
}

static kit_command *emit(uint32_t kind, Clay_BoundingBox box) {
    part *p = scene.at;
    kit_frame_header *h = p->header;
    if (h->count == p->max_commands) {
        fail(KIT_ERROR_COMMANDS);
        return NULL;
    }
    kit_command *c = &p->commands[h->count++];
    *c = (kit_command){.kind = kind, .x = box.x, .y = box.y, .w = box.width, .h = box.height};
    return c;
}

/* A text at BOX; with LINES, a text WIDTH wide on its own line, cut to the
 * box's width on at most LINES lines where it is wider (KIT_TEXT's cut),
 * which the drawing does, off the page's main thread, and else on the
 * box's first line. */
static void emit_text(Clay_BoundingBox box, Clay_StringSlice text, Clay_Color color, uint32_t size,
                      uint32_t weight, float width, uint32_t lines) {
    uint32_t cut = width > box.width + 0.5f ? lines : 0;
    if (!cut && width < box.width) {
        box.width = width;
    }
    if (!cut && lines > 1) {
        box.height /= lines;
    }
    kit_command *c = emit(KIT_TEXT, box);
    if (c != NULL) {
        c->color = rgba(color);
        c->cut = cut;
        c->size = size;
        c->weight = weight;
        c->text = (uint32_t)(uintptr_t)text.chars;
        c->length = (uint32_t)text.length;
    }
}

static void emit_all(Clay_RenderCommandArray commands) {
    for (int32_t i = 0; i < commands.length; i++) {
        Clay_RenderCommand *r = Clay_RenderCommandArray_Get(&commands, i);
        Clay_BoundingBox box = r->boundingBox;
        switch (r->commandType) {
        case CLAY_RENDER_COMMAND_TYPE_RECTANGLE: {
            kit_command *c = emit(KIT_RECT, box);
            if (c != NULL) {
                c->color = rgba(r->renderData.rectangle.backgroundColor);
                c->radius = r->renderData.rectangle.cornerRadius.topLeft;
            }
            break;
        }
        case CLAY_RENDER_COMMAND_TYPE_BORDER: {
            kit_command *c = emit(KIT_BORDER, box);
            if (c != NULL) {
                c->color = rgba(r->renderData.border.color);
                c->radius = r->renderData.border.cornerRadius.topLeft;
                c->size = r->renderData.border.width.left;
            }
            break;
        }
        case CLAY_RENDER_COMMAND_TYPE_TEXT: {
            Clay_TextRenderData *t = &r->renderData.text;
            emit_text(box, t->stringContents, t->textColor, t->fontSize, weight_of(t->fontId), box.width, 0);
            break;
        }
        case CLAY_RENDER_COMMAND_TYPE_CUSTOM: {
            const line_text *l = r->renderData.custom.customData;
            if (l->kind == KIT_TEXT) {
                Clay_StringSlice text = {.length = l->text.length, .chars = l->text.chars};
                emit_text(box, text, l->color, l->size, weight_of(l->font), l->width, l->handle);
                break;
            }
            kit_command *c = emit(l->kind, box);
            if (c != NULL && l->kind == KIT_ICON) {
                c->color = rgba(l->color);
                c->icon = l->handle;
            } else if (c != NULL) {
                c->color = rgba(l->color);
                c->radius = l->radius;
                c->image = l->handle;
            }
            break;
        }
        case CLAY_RENDER_COMMAND_TYPE_SCISSOR_START: {
            /* A clip whose element carries user data scrolls sideways. */
            kit_command *c = emit(KIT_CLIP, box);
            if (c != NULL) {
                c->scrolls = r->userData != NULL;
            }
            break;
        }
        case CLAY_RENDER_COMMAND_TYPE_SCISSOR_END:
            emit(KIT_UNCLIP, (Clay_BoundingBox){0});
            break;
        default:
            break;
        }
    }
}

/* Gives each of P's commands its hash: of its words but the text's
 * address, of the text's bytes, and of an image's handle. */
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

/* Exports ------------------------------------------------------------------ */

KIT_EXPORT(kit_state) tray_state *kit_state(void) { return &state; }

KIT_EXPORT(kit_error) uint32_t kit_error(void) { return scene.error; }

/* A Clay context of its own for a layout of at most ELEMENTS elements in
 * MEMORY, or NULL when SIZE bytes are too few. */
static Clay_Context *context(int32_t elements, uint8_t *memory, uint32_t size) {
    Clay_SetCurrentContext(NULL);
    Clay_SetMaxElementCount(elements);
    Clay_SetMaxMeasureTextCacheWordCount(elements * 4);
    uint32_t needed = Clay_MinMemorySize();
    if (needed > size) {
        fail(KIT_ERROR_ARENA);
        return NULL;
    }
    Clay_Context *made = Clay_Initialize(Clay_CreateArenaWithCapacityAndMemory(needed, memory),
                                         (Clay_Dimensions){0, LAYOUT_HEIGHT},
                                         (Clay_ErrorHandler){.errorHandlerFunction = layout_error});
    Clay_SetMeasureTextFunction(clay_measure, NULL);
    Clay_SetCullingEnabled(false);
    return made;
}

static bool start(void) {
    content.clay = context(MAX_ELEMENTS, arena, ARENA);
    dock.clay = context(DOCK_ELEMENTS, dock_arena, DOCK_ARENA);
    return content.clay != NULL && dock.clay != NULL;
}

/* Begins a layout of P, WIDTH wide, as tall as its content: a layout as tall
 * as the viewport would squeeze it to fit, wrapped text and all. */
static void begin(part *p, float width) {
    scene.at = p;
    Clay_SetCurrentContext(p->clay);
    /* Forgets the clipping elements the last layout closed: Clay keeps ten. */
    Clay_UpdateScrollContainers(false, (Clay_Vector2){0, 0}, 0);
    p->used = p->kept;
    p->count = 0;
    p->header->count = 0;
    scene.line_count = 0;
    scene.room = width;
    Clay_SetLayoutDimensions((Clay_Dimensions){width, LAYOUT_HEIGHT});
    Clay_BeginLayout();
}

/* Ends the layout begun: places its nodes, measures ROOT and emits its
 * commands. */
static void end(Clay_ElementId root) {
    part *p = scene.at;
    Clay_RenderCommandArray commands = Clay_EndLayout();
    Clay_ElementData data = Clay_GetElementData(root);
    p->header->height = data.found ? data.boundingBox.height : 0;
    p->header->background = ui_palette(&state)[KIT_PAPER];
    for (uint32_t n = 0; n < p->count; n++) {
        Clay_BoundingBox b = Clay_GetElementData(p->ids[n]).boundingBox;
        p->nodes[n].x = b.x;
        p->nodes[n].y = b.y;
        p->nodes[n].w = b.width;
        p->nodes[n].h = b.height;
    }
    emit_all(commands);
    seal(p);
    p->header->generation = ++p->layouts;
}

/* Lays the dock out, and keeps the rects of the fields it shows and the
 * heights it gave those that follow their content. Its strings from
 * kit_layout's layout of it stay, for the tree to name, while kit_dock lays
 * it out again after them. */
static void lay_dock(bool tree) {
    if (tree) {
        dock.kept = 0;
    }
    __builtin_memset(scene.field_shown, 0, sizeof scene.field_shown);
    __builtin_memset(scene.fits, 0, sizeof scene.fits);
    scene.progress.header.count = 0;
    begin(&dock, scene.width);
    ui_dock(&state, scene.width);
    end(CLAY_ID("dock"));
    for (uint32_t n = 0; n < scene.progress.header.count; n++) {
        Clay_BoundingBox b = Clay_GetElementData(scene.progress_ids[n]).boundingBox;
        kit_line *l = &scene.progress.lines[n];
        l->x = b.x;
        l->y = b.y;
        l->w = b.width;
        l->h = b.height;
    }
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        Clay_BoundingBox b = scene.field_shown[f] ? Clay_GetElementData(scene.field_ids[f]).boundingBox
                                                  : (Clay_BoundingBox){0};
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

/* The content's sections ---------------------------------------------------
 *
 * Each layout of the content builds a store: its sections' commands, nodes
 * and the bytes of their texts and names, each section's a range of each.
 * A section whose key is one of the last store's is copied from it, moved
 * to its new place; any other is laid out and its texts copied in, so a
 * store owns every byte it names. The two stores take turns: the host
 * reads the last one while the next is built. */


static uint32_t float_bits(float f) {
    uint32_t u;
    __builtin_memcpy(&u, &f, sizeof u);
    return u;
}

/* A command's hash in the content: its hash in its section and its
 * section's place. */
static uint32_t placed(uint32_t hash, float top) { return (hash ^ float_bits(top)) * 16777619u; }

/* LENGTH bytes at CHARS copied into TO's texts; their new address, or NULL
 * when the store is full. */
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

/* Section I laid out, KEY and ROW, at TOP of TO. */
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
    end(CLAY_ID("section"));
    section *d = &to->sections[to->count++];
    *d = (section){.key = key.key, .row = key.row, .position = key.position, .top = top,
                   .height = content.header->height, .command = to->header.count,
                   .node = to->node_count, .text = to->text_used, .in_span = scene.in_span};
    for (uint32_t f = 0; f < KIT_FIELDS; f++) {
        Clay_BoundingBox b = scene.field_shown[f] ? Clay_GetElementData(scene.field_ids[f]).boundingBox
                                                  : (Clay_BoundingBox){0};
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

/* Section S of FROM copied to TO at TOP, its actions renamed for ROW and
 * its nodes' positions moved to count from POSITION. */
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

/* The content's nodes' parents in the content, and each span's box the
 * smallest that holds its nodes' and the sections that lie in it. */
static void join_nodes(store *to) {
    int32_t span = -1;
    static int32_t holder[MAX_SECTIONS]; /* the span each section lies in, or -1 */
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

/* Lays the content out: its sections, each laid out again only when its
 * key is not one the last layout kept. Leaves the last store shown, its
 * generation and all, when every section is as and where it was. */
static void lay_content(float width) {
    store *last = &stores[shown_store], *next = &stores[!shown_store];
    const uint32_t *palette = ui_palette(&state);
    uint32_t count = ui_sections(&state, width, dock.header->height);
    count = count < MAX_SECTIONS ? count : MAX_SECTIONS;
    static kit_section keys[MAX_SECTIONS];
    static int32_t found[MAX_SECTIONS];
    static bool taken[MAX_SECTIONS];
    __builtin_memset(taken, 0, sizeof taken);
    bool same = last->header.generation > 0 && count == last->count && width == last->width &&
                palette == last->palette;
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

KIT_EXPORT(kit_tree) const kit_tree_header *kit_tree(void) { return &scene.tree.header; }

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

KIT_EXPORT(kit_lines) const kit_lines_header *kit_lines(void) { return &scene.progress.header; }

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

/* KIT_SHOWN_CONTENT or KIT_SHOWN_DOCK for the part ACTION's control is
 * in, or 0 for none. */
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

KIT_EXPORT(kit_wake) double kit_wake(void) { return ui_wake(&state); }

KIT_EXPORT(kit_palette) const uint32_t *kit_palette(void) { return ui_palette(&state); }
