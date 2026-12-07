#define CLAY_IMPLEMENTATION
#include "clay.h"

#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct test_state {
    uint32_t error_count;
    Clay_ErrorType last_error;
    uint32_t internal_error_count;
    bool weighted_measure;
} test_state;

static test_state g_state;

static void record_error(Clay_ErrorData error) {
    g_state.error_count++;
    g_state.last_error = error.errorType;
    if (error.errorType == CLAY_ERROR_TYPE_INTERNAL_ERROR) {
        g_state.internal_error_count++;
    }
}

static Clay_Dimensions measure_text(Clay_StringSlice text, Clay_TextElementConfig *config, void *user) {
    (void)user;
    float width = 0.0f;
    if (g_state.weighted_measure) {
        for (int32_t i = 0; i < text.length; i++) {
            unsigned char ch = (unsigned char)text.chars[i];
            width += 4.0f + (float)(ch % 17U);
        }
    } else {
        width = (float)text.length * 10.0f;
    }
    float height =
        config->lineHeight > 0 ? (float)config->lineHeight : (float)(config->fontSize > 0 ? config->fontSize : 16);
    return (Clay_Dimensions){
        .width = width,
        .height = height,
    };
}

typedef struct clay_fixture {
    void *memory;
    Clay_Context *ctx;
} clay_fixture;

static clay_fixture fixture_open(int32_t max_elements, int32_t max_words, int32_t max_scrollers, float w, float h) {
    g_state = (test_state){0};
    Clay_SetCurrentContext(NULL);
    Clay_SetMaxElementCount(max_elements);
    Clay_SetMaxMeasureTextCacheWordCount(max_words);
    Clay_SetMaxScrollContainerCount(max_scrollers);
    uint32_t needed = Clay_MinMemorySize();
    void *memory = calloc(1, needed);
    assert(memory != NULL);
    Clay_Arena arena = Clay_CreateArenaWithCapacityAndMemory(needed, memory);
    Clay_Context *ctx = Clay_Initialize(arena, (Clay_Dimensions){.width = w, .height = h},
                                        (Clay_ErrorHandler){.errorHandlerFunction = record_error});
    assert(ctx != NULL);
    Clay_SetMeasureTextFunction(measure_text, NULL);
    Clay_SetCullingEnabled(false);
    return (clay_fixture){
        .memory = memory,
        .ctx = ctx,
    };
}

static void fixture_close(clay_fixture *f) {
    Clay_SetCurrentContext(NULL);
    free(f->memory);
    *f = (clay_fixture){0};
}

static void test_debug_view_compile_switch(void) {
    clay_fixture f = fixture_open(1024, 2048, 16, 800.0f, 600.0f);
    Clay_SetDebugModeEnabled(true);
#ifdef CLAY_DISABLE_DEBUG_VIEW
    assert(!Clay_IsDebugModeEnabled());
#else
    assert(Clay_IsDebugModeEnabled());
#endif

    Clay_BeginLayout();
    CLAY({
        .id = CLAY_ID("main_box"),
        .layout = {.sizing = {CLAY_SIZING_GROW(0), CLAY_SIZING_GROW(0)}},
        .backgroundColor = {10, 20, 30, 255},
    }) {}
    Clay_RenderCommandArray cmds = Clay_EndLayout();
    assert(g_state.error_count == 0);

    Clay_ElementData main_box = Clay_GetElementData(CLAY_ID("main_box"));
    assert(main_box.found);
#ifdef CLAY_DISABLE_DEBUG_VIEW
    assert(main_box.boundingBox.width == 800.0f);
    assert(cmds.length == 1);
#else
    assert(main_box.boundingBox.width == 400.0f);
    assert(cmds.length > 1);
    Clay_SetDebugModeEnabled(false);
    assert(!Clay_IsDebugModeEnabled());
#endif
    fixture_close(&f);
}

static void test_scroll_container_capacity_above_ten(void) {
    Clay_SetCurrentContext(NULL);
    Clay_SetMaxScrollContainerCount(CLAY_DEFAULT_MAX_SCROLL_CONTAINER_COUNT);
    assert(Clay_GetMaxScrollContainerCount() >= 100);

    clay_fixture f = fixture_open(512, 1024, 24, 400.0f, 400.0f);
    assert(Clay_GetMaxScrollContainerCount() == 24);

    Clay_BeginLayout();
    for (uint32_t i = 0; i < 20; i++) {
        CLAY({
            .id = CLAY_IDI("scroller", i),
            .layout =
                {
                    .sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(50.0f)},
                    .layoutDirection = CLAY_TOP_TO_BOTTOM,
                },
            .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
        }) {
            CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(200.0f)}}}) {}
        }
    }
    (void)Clay_EndLayout();
    assert(g_state.error_count == 0);

    for (uint32_t i = 0; i < 20; i++) {
        Clay_ScrollContainerData data = Clay_GetScrollContainerData(CLAY_IDI("scroller", i));
        assert(data.found);
        assert(data.scrollContainerDimensions.width == 100.0f);
        assert(data.scrollContainerDimensions.height == 50.0f);
        assert(data.contentDimensions.height == 200.0f);
    }
    fixture_close(&f);
}

static void test_scroll_container_address_reuse(void) {
    clay_fixture f = fixture_open(256, 512, 16, 400.0f, 400.0f);

    Clay_BeginLayout();
    CLAY({
        .id = CLAY_ID("pane_a"),
        .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(50.0f)},
                   .layoutDirection = CLAY_TOP_TO_BOTTOM},
        .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
    }){CLAY({.id = CLAY_ID("child_a"),
             .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(300.0f)}}}){}}(void)Clay_EndLayout();
    Clay_ScrollContainerData data_a = Clay_GetScrollContainerData(CLAY_ID("pane_a"));
    assert(data_a.found);
    data_a.scrollPosition->y = -75.0f;

    /* Omit UpdateScrollContainers so pane_a stays in scrollContainerDatas while pane_b reuses its slot. */
    Clay_BeginLayout();
    CLAY({
        .id = CLAY_ID("pane_b"),
        .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(80.0f)},
                   .layoutDirection = CLAY_TOP_TO_BOTTOM},
        .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
    }){CLAY({.id = CLAY_ID("child_b"),
             .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(400.0f)}}}){}}(void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    assert(!Clay_GetScrollContainerData(CLAY_ID("pane_a")).found);

    Clay_ScrollContainerData data_b = Clay_GetScrollContainerData(CLAY_ID("pane_b"));
    assert(data_b.found);
    assert(data_b.scrollContainerDimensions.height == 80.0f);
    assert(data_b.contentDimensions.height == 400.0f);
    assert(data_b.scrollPosition->y == 0.0f);
    assert(Clay_GetElementData(CLAY_ID("child_b")).boundingBox.y == 0.0f);

    /* Re-open pane_a at a shifted element index and verify its saved offset still applies by ID. */
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("spacer"), .layout = {.sizing = {CLAY_SIZING_FIXED(20.0f), CLAY_SIZING_FIXED(20.0f)}}}) {}
    CLAY({
        .id = CLAY_ID("pane_a"),
        .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(50.0f)},
                   .layoutDirection = CLAY_TOP_TO_BOTTOM},
        .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
    }){CLAY({.id = CLAY_ID("child_a"),
             .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIXED(300.0f)}}}){}}(void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    assert(Clay_GetElementData(CLAY_ID("child_a")).boundingBox.y == -75.0f);
    fixture_close(&f);
}

static void test_scroll_container_swapback_cleanup(void) {
    clay_fixture f = fixture_open(256, 512, 16, 400.0f, 400.0f);

    Clay_BeginLayout();
    for (uint32_t i = 0; i < 4; i++) {
        CLAY({
            .id = CLAY_IDI("swap_s", i),
            .layout = {.sizing = {CLAY_SIZING_FIXED(80.0f), CLAY_SIZING_FIXED(40.0f)}},
            .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
        }) {}
    }
    (void)Clay_EndLayout();
    Clay_UpdateScrollContainers(false, (Clay_Vector2){0.0f, 0.0f}, 0.0f);
    assert(f.ctx->scrollContainerDatas.length == 4);

    Clay_BeginLayout();
    CLAY({
        .id = CLAY_IDI("swap_s", 3),
        .layout = {.sizing = {CLAY_SIZING_FIXED(80.0f), CLAY_SIZING_FIXED(40.0f)}},
        .clip = {.vertical = true, .childOffset = Clay_GetScrollOffset()},
    }){}(void)Clay_EndLayout();
    Clay_UpdateScrollContainers(false, (Clay_Vector2){0.0f, 0.0f}, 0.0f);
    assert(g_state.error_count == 0);
    assert(f.ctx->scrollContainerDatas.length == 1);
    assert(Clay_GetScrollContainerData(CLAY_IDI("swap_s", 3)).found);
    fixture_close(&f);
}

static void test_word_cache_freelist_and_cleanup(void) {
    /* Capacity 12 (< 32) also guards against measureTextHashMap bucket div-by-zero. */
    clay_fixture f = fixture_open(16, 12, 8, 200.0f, 400.0f);
    Clay_TextElementConfig cfg = {.fontSize = 16, .wrapMode = CLAY_TEXT_WRAP_WORDS};

    Clay_BeginLayout();
    Clay_String s0 = {.length = 11, .chars = "w1a w1b w1c"};
    Clay_String s1 = {.length = 11, .chars = "w2a w2b w2c"};
    Clay_String s2 = {.length = 11, .chars = "w3a w3b w3c"};
    Clay_String s3 = {.length = 11, .chars = "w4a w4b w4c"};
    CLAY_TEXT(s0, CLAY_TEXT_CONFIG(cfg));
    CLAY_TEXT(s1, CLAY_TEXT_CONFIG(cfg));
    CLAY_TEXT(s2, CLAY_TEXT_CONFIG(cfg));
    CLAY_TEXT(s3, CLAY_TEXT_CONFIG(cfg));
    (void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    assert(f.ctx->measuredWords.length == 12);

    for (int i = 0; i < 4; i++) {
        Clay_BeginLayout();
        (void)Clay_EndLayout();
    }

    /* Find a fresh 3-word text mapping to s0's bucket so lookup evicts stale entries into the free list. */
    uint32_t cap = (uint32_t)f.ctx->measureTextHashMap.capacity;
    uint32_t target_bucket = Clay__HashStringContentsWithConfig(&s0, &cfg) % cap;
    Clay_String initial[4] = {s0, s1, s2, s3};
    int32_t in_bucket = 0;
    for (size_t i = 0; i < 4; i++) {
        if (Clay__HashStringContentsWithConfig(&initial[i], &cfg) % cap == target_bucket) {
            in_bucket++;
        }
    }
    assert(in_bucket >= 1);

    char probe_buf[32] = {0};
    Clay_String probe = {0};
    for (int n = 0; n < 4096; n++) {
        int len = snprintf(probe_buf, sizeof probe_buf, "p%d q%d r%d", n, n, n);
        assert(len > 0 && len < (int)sizeof probe_buf);
        probe = (Clay_String){.length = len, .chars = probe_buf};
        if (Clay__HashStringContentsWithConfig(&probe, &cfg) % cap == target_bucket) {
            break;
        }
    }
    assert(probe.length > 0);

    Clay_BeginLayout();
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(60.0f), CLAY_SIZING_FIT(0)}}}) {
        CLAY_TEXT(probe, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    assert(f.ctx->measuredWords.length == 12);
    assert(f.ctx->measuredWordsFreeList.length == (in_bucket - 1) * 3);
    fixture_close(&f);
}

static void test_word_cache_failure_reclamation(void) {
    clay_fixture f = fixture_open(32, 5, 8, 120.0f, 400.0f);
    Clay_TextElementConfig cfg = {.fontSize = 16, .wrapMode = CLAY_TEXT_WRAP_WORDS};

    /* 6 words exceed capacity 5; partial words and cache item must all be reclaimed cleanly. */
    Clay_BeginLayout();
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(60.0f), CLAY_SIZING_FIT(0)}}}) {
        Clay_String too_many = {.length = 27, .chars = "one two three four five six"};
        CLAY_TEXT(too_many, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(g_state.last_error == CLAY_ERROR_TYPE_TEXT_MEASUREMENT_CAPACITY_EXCEEDED);
    assert(g_state.internal_error_count == 0);
    int32_t avail_words =
        (f.ctx->measuredWords.capacity - f.ctx->measuredWords.length) + f.ctx->measuredWordsFreeList.length;
    assert(avail_words == 5);
    int32_t avail_chunks = (f.ctx->measureTextKeyChunks.capacity - f.ctx->measureTextKeyChunks.length) +
                           f.ctx->measureTextKeyChunksFreeList.length;
    assert(avail_chunks == f.ctx->measureTextKeyChunks.capacity);

    /* Newline right at the 5-word cap adds two word records in one step and must unwind cleanly too. */
    g_state.error_count = 0;
    Clay_BeginLayout();
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(60.0f), CLAY_SIZING_FIT(0)}}}) {
        Clay_String nl_overflow = {.length = 19, .chars = "a1 a2 a3 a4 a5\nend"};
        CLAY_TEXT(nl_overflow, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(g_state.last_error == CLAY_ERROR_TYPE_TEXT_MEASUREMENT_CAPACITY_EXCEEDED);
    assert(g_state.internal_error_count == 0);
    avail_words = (f.ctx->measuredWords.capacity - f.ctx->measuredWords.length) + f.ctx->measuredWordsFreeList.length;
    assert(avail_words == 5);

    /* A 5-word text now fits cleanly into the reclaimed slots without resetting the cache. */
    g_state.error_count = 0;
    Clay_BeginLayout();
    CLAY({.layout = {.sizing = {CLAY_SIZING_FIXED(120.0f), CLAY_SIZING_FIT(0)}}}) {
        Clay_String exact_fit = {.length = 9, .chars = "a b c d e"};
        CLAY_TEXT(exact_fit, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    fixture_close(&f);
}

typedef struct hash_slot {
    uint32_t hash;
    uint32_t index;
    bool used;
} hash_slot;

static bool find_dynamic_hash_collision(Clay_TextElementConfig *cfg, char out_a[32], char out_b[32]) {
    enum { TABLE_SIZE = 1 << 18 };
    hash_slot *table = calloc(TABLE_SIZE, sizeof *table);
    assert(table != NULL);
    bool found = false;

    for (uint32_t i = 0; i < 200000U; i++) {
        char buf[32];
        int len = snprintf(buf, sizeof buf, "k%u_%x", i, i * 2654435761U);
        Clay_String s = {.length = len, .chars = buf};
        uint32_t h = Clay__HashStringContentsWithConfig(&s, cfg);
        uint32_t pos = h & (TABLE_SIZE - 1U);
        while (table[pos].used) {
            if (table[pos].hash == h) {
                int len_a = snprintf(out_a, 32, "k%u_%x", table[pos].index, table[pos].index * 2654435761U);
                int len_b = snprintf(out_b, 32, "k%u_%x", i, i * 2654435761U);
                Clay_String sa = {.length = len_a, .chars = out_a};
                Clay_String sb = {.length = len_b, .chars = out_b};
                Clay_Dimensions wa = measure_text(
                    (Clay_StringSlice){.length = sa.length, .chars = sa.chars, .baseChars = sa.chars}, cfg, NULL);
                Clay_Dimensions wb = measure_text(
                    (Clay_StringSlice){.length = sb.length, .chars = sb.chars, .baseChars = sb.chars}, cfg, NULL);
                if (wa.width != wb.width) {
                    found = true;
                    break;
                }
            }
            pos = (pos + 1U) & (TABLE_SIZE - 1U);
        }
        if (found) {
            break;
        }
        table[pos] = (hash_slot){.hash = h, .index = i, .used = true};
    }

    free(table);
    return found;
}

static uint32_t mix_static_addr(const char *chars) {
    uint64_t addr = (uint64_t)(uintptr_t)chars;
    uint32_t h = (uint32_t)(addr ^ (addr >> 32));
    h += (h << 10);
    h ^= (h >> 6);
    return h;
}

static bool find_static_hash_collision(const char *pool, uint32_t pool_len, Clay_TextElementConfig *cfg,
                                       Clay_String *out_a, Clay_String *out_b) {
    enum { TABLE_SIZE = 1 << 17, MAX_GAP = 2048 };
    hash_slot *table = calloc(TABLE_SIZE, sizeof *table);
    assert(table != NULL);
    bool found = false;

    for (uint32_t off = 0; off + MAX_GAP + 2U < pool_len && !found; off++) {
        uint32_t h1 = mix_static_addr(pool + off);
        uint32_t bucket = h1 >> 11;
        uint32_t pos = bucket & (TABLE_SIZE - 1U);
        while (table[pos].used) {
            if (table[pos].hash == bucket) {
                uint32_t prev_off = table[pos].index;
                uint32_t prev_h1 = mix_static_addr(pool + prev_off);
                if (prev_h1 != h1) {
                    uint32_t low_off = prev_h1 < h1 ? prev_off : off;
                    uint32_t high_off = prev_h1 < h1 ? off : prev_off;
                    uint32_t gap = prev_h1 < h1 ? (h1 - prev_h1) : (prev_h1 - h1);
                    Clay_String sa = {
                        .isStaticallyAllocated = true, .length = (int32_t)(gap + 1U), .chars = pool + low_off};
                    Clay_String sb = {.isStaticallyAllocated = true, .length = 1, .chars = pool + high_off};
                    if (Clay__HashStringContentsWithConfig(&sa, cfg) == Clay__HashStringContentsWithConfig(&sb, cfg)) {
                        *out_a = sa;
                        *out_b = sb;
                        found = true;
                        break;
                    }
                }
            }
            pos = (pos + 1U) & (TABLE_SIZE - 1U);
        }
        if (!found) {
            table[pos] = (hash_slot){.hash = bucket, .index = off, .used = true};
        }
    }

    free(table);
    return found;
}

static void test_measure_cache_collisions(void) {
    clay_fixture f = fixture_open(256, 1024, 16, 40000.0f, 400.0f);
    g_state.weighted_measure = true;
    Clay_TextElementConfig cfg = {.fontSize = 16, .wrapMode = CLAY_TEXT_WRAP_NONE};

    char dyn_a[32] = {0};
    char dyn_b[32] = {0};
    assert(find_dynamic_hash_collision(&cfg, dyn_a, dyn_b));
    Clay_String sa = {.length = (int32_t)strlen(dyn_a), .chars = dyn_a};
    Clay_String sb = {.length = (int32_t)strlen(dyn_b), .chars = dyn_b};
    assert(Clay__HashStringContentsWithConfig(&sa, &cfg) == Clay__HashStringContentsWithConfig(&sb, &cfg));

    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("dyn_a")}) {
        CLAY_TEXT(sa, CLAY_TEXT_CONFIG(cfg));
    }
    CLAY({.id = CLAY_ID("dyn_b")}) {
        CLAY_TEXT(sb, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(Clay_GetElementData(CLAY_ID("dyn_a")).boundingBox.width !=
           Clay_GetElementData(CLAY_ID("dyn_b")).boundingBox.width);

    enum { STATIC_POOL_SIZE = 65536 + 4096 };
    char *static_pool = calloc(STATIC_POOL_SIZE, 1);
    assert(static_pool != NULL);
    for (uint32_t i = 0; i < STATIC_POOL_SIZE; i++) {
        static_pool[i] = (char)('A' + (i * 7U + 3U) % 26U);
    }
    Clay_String stat_a = {0};
    Clay_String stat_b = {0};
    assert(find_static_hash_collision(static_pool, STATIC_POOL_SIZE, &cfg, &stat_a, &stat_b));
    assert(Clay__HashStringContentsWithConfig(&stat_a, &cfg) == Clay__HashStringContentsWithConfig(&stat_b, &cfg));

    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("stat_a")}) {
        CLAY_TEXT(stat_a, CLAY_TEXT_CONFIG(cfg));
    }
    CLAY({.id = CLAY_ID("stat_b")}) {
        CLAY_TEXT(stat_b, CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(Clay_GetElementData(CLAY_ID("stat_a")).boundingBox.width !=
           Clay_GetElementData(CLAY_ID("stat_b")).boundingBox.width);

    fixture_close(&f);
    free(static_pool);
}

static void test_measure_cache_buffer_reuse_and_config(void) {
    clay_fixture f = fixture_open(256, 1024, 16, 1000.0f, 400.0f);
    g_state.weighted_measure = true;
    Clay_TextElementConfig cfg = {.fontSize = 16, .wrapMode = CLAY_TEXT_WRAP_NONE};

    char scratch[32];
    memcpy(scratch, "AAAAA", 5);
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("buf")}) {
        CLAY_TEXT(((Clay_String){.length = 5, .chars = scratch}), CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    float w_first = Clay_GetElementData(CLAY_ID("buf")).boundingBox.width;

    memcpy(scratch, "PPPPP", 5);
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("buf")}) {
        CLAY_TEXT(((Clay_String){.length = 5, .chars = scratch}), CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    float w_second = Clay_GetElementData(CLAY_ID("buf")).boundingBox.width;
    assert(w_first != w_second);

    Clay_TextElementConfig cfg_h20 = {.fontSize = 16, .lineHeight = 20, .wrapMode = CLAY_TEXT_WRAP_NONE};
    Clay_TextElementConfig cfg_h32 = {.fontSize = 16, .lineHeight = 32, .wrapMode = CLAY_TEXT_WRAP_NONE};
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("lh20")}) {
        CLAY_TEXT(CLAY_STRING("same"), CLAY_TEXT_CONFIG(cfg_h20));
    }
    CLAY({.id = CLAY_ID("lh32")}) {
        CLAY_TEXT(CLAY_STRING("same"), CLAY_TEXT_CONFIG(cfg_h32));
    }
    (void)Clay_EndLayout();
    assert(Clay_GetElementData(CLAY_ID("lh20")).boundingBox.height == 20.0f);
    assert(Clay_GetElementData(CLAY_ID("lh32")).boundingBox.height == 32.0f);
    fixture_close(&f);
}

static void test_ephemeral_key_fallback(void) {
    clay_fixture f = fixture_open(32, 4, 8, 1000.0f, 400.0f);
    g_state.weighted_measure = true;
    Clay_TextElementConfig cfg = {.fontSize = 16, .wrapMode = CLAY_TEXT_WRAP_NONE};

    char scratch[96];
    memset(scratch, 'A', 90);
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("long_dyn")}) {
        CLAY_TEXT(((Clay_String){.length = 90, .chars = scratch}), CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    float w1 = Clay_GetElementData(CLAY_ID("long_dyn")).boundingBox.width;

    memset(scratch, 'P', 90);
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("long_dyn")}) {
        CLAY_TEXT(((Clay_String){.length = 90, .chars = scratch}), CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    float w2 = Clay_GetElementData(CLAY_ID("long_dyn")).boundingBox.width;
    assert(g_state.error_count == 0);
    assert(w1 != w2);
    fixture_close(&f);
}

static void test_hash_data_symmetry_and_length_mixing(void) {
    const uint8_t sym_a[] = "aaaaaaaaaaaaaaaa";
    const uint8_t sym_b[] = "1234567812345678";
    uint64_t h_sym_a = Clay__HashData(sym_a, 16);
    uint64_t h_sym_b = Clay__HashData(sym_b, 16);
    assert(h_sym_a != 0);
    assert(h_sym_b != 0);
    assert(h_sym_a != h_sym_b);

    const uint8_t half_ab[] = "ABCDEFGH12345678";
    const uint8_t half_ba[] = "12345678ABCDEFGH";
    assert(Clay__HashData(half_ab, 16) != Clay__HashData(half_ba, 16));

    const uint8_t zeros[16] = {0};
    const uint8_t abc_padded[8] = {'a', 'b', 'c', 0, 0, 0, 0, 0};
    uint64_t hashes[7] = {
        Clay__HashData(zeros, 0),      Clay__HashData(zeros, 1),      Clay__HashData(zeros, 2),
        Clay__HashData(zeros, 16),     Clay__HashData(abc_padded, 3), Clay__HashData(abc_padded, 4),
        Clay__HashData(abc_padded, 8),
    };
    for (size_t i = 0; i < 7; i++) {
        for (size_t j = i + 1; j < 7; j++) {
            assert(hashes[i] != hashes[j]);
        }
    }

    assert(Clay__MemCmp(NULL, NULL, 0));
    assert(Clay__MemCmp("0123456789abcdefZ", "0123456789abcdefZ", 17));
    assert(!Clay__MemCmp("0123456789abcdefZ", "0123456789abcdefY", 17));
}

static void test_trailing_space_overhang_preserved(void) {
    clay_fixture f = fixture_open(64, 128, 8, 100.0f, 400.0f);
    Clay_TextElementConfig cfg = {.fontSize = 16, .lineHeight = 20, .wrapMode = CLAY_TEXT_WRAP_WORDS};

    /* "aaaaa bbbb" is 100px wide; its trailing space hangs to 110px but must not break early. */
    Clay_BeginLayout();
    CLAY({.id = CLAY_ID("col"), .layout = {.sizing = {CLAY_SIZING_FIXED(100.0f), CLAY_SIZING_FIT(0)}}}) {
        CLAY_TEXT(CLAY_STRING("aaaaa bbbb cccc"), CLAY_TEXT_CONFIG(cfg));
    }
    (void)Clay_EndLayout();
    assert(g_state.error_count == 0);
    assert(Clay_GetElementData(CLAY_ID("col")).boundingBox.height == 40.0f);
    fixture_close(&f);
}

int main(void) {
    test_debug_view_compile_switch();
    test_scroll_container_capacity_above_ten();
    test_scroll_container_address_reuse();
    test_scroll_container_swapback_cleanup();
    test_word_cache_freelist_and_cleanup();
    test_word_cache_failure_reclamation();
    test_measure_cache_collisions();
    test_measure_cache_buffer_reuse_and_config();
    test_ephemeral_key_fallback();
    test_hash_data_symmetry_and_length_mixing();
    test_trailing_space_overhang_preserved();
    return 0;
}
