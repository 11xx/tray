#ifdef __clang__
#pragma STDC FP_CONTRACT OFF
#endif

#include "gishur.h"

#include <assert.h>
#include <stdalign.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct measure_env {
    uint32_t calls;
} measure_env;

static gishur_status weighted_measure(void *user_data, gishur_id node_id, const gishur_text_spec *text,
                                      const gishur_text_constraint *constraint, gishur_paragraph_result *out_result) {
    (void)node_id;
    measure_env *env = (measure_env *)user_data;
    env->calls++;
    float w = 0.0f;
    for (uint32_t i = 0; i < text->len; i++) {
        unsigned char ch = (unsigned char)text->utf8[i];
        w += 4.0f + (float)(ch % 17U);
    }
    float h = (text->style_id == 1U) ? 32.0f : 20.0f;
    if (constraint->max_width > 0.0f && w > constraint->max_width) {
        w = constraint->max_width;
        h *= 2.0f;
    }
    *out_result = (gishur_paragraph_result){
        .token = {.handle = env->calls, .version = 1U},
        .width = w,
        .height = h,
        .first_baseline = h,
        .last_baseline = h,
        .min_content_width = 12.0f,
        .max_content_width = w,
        .line_count = 1U,
    };
    return GISHUR_OK;
}

typedef struct gishur_fixture {
    void *memory;
    gishur_ctx *ctx;
} gishur_fixture;

static gishur_fixture fixture_open(uint32_t max_nodes, uint32_t max_attachments, uint32_t max_depth,
                                   uint32_t max_text_calls, uint32_t max_cache) {
    gishur_limits lim = {
        .max_nodes = max_nodes,
        .max_attachments = max_attachments,
        .max_depth = max_depth,
        .max_evals = max_nodes * 16U,
        .max_text_calls = max_text_calls,
        .max_cache_entries = max_cache,
    };
    size_t req = gishur_required_memory(&lim);
    assert(req > 0U);
    void *memory = calloc(1U, req);
    assert(memory != NULL);

    gishur_mem_desc mem = {
        .data = memory,
        .size = req,
        .alignment = alignof(max_align_t),
        .kind = GISHUR_STORAGE_ALLOCATED,
    };
    gishur_ctx *ctx = NULL;
    assert(gishur_init(mem, &lim, &ctx) == GISHUR_OK);
    assert(ctx != NULL);
    return (gishur_fixture){.memory = memory, .ctx = ctx};
}

static void fixture_close(gishur_fixture *f) {
    free(f->memory);
    *f = (gishur_fixture){0};
}

static void test_scroll_container_capacity_above_ten(void) {
    enum { SCROLLER_COUNT = 24, NODE_COUNT = 1 + SCROLLER_COUNT * 2 };
    gishur_fixture f = fixture_open(128U, 64U, 16U, 32U, 0U);
    gishur_decl decls[NODE_COUNT];
    gishur_attach attaches[SCROLLER_COUNT];

    decls[0] = gishur_decl_default(gishur_id_make(1U), gishur_node_idx_invalid());
    decls[0].axis = GISHUR_AXIS_VERTICAL;
    decls[0].width = gishur_size_fixed(400.0f);
    decls[0].height = gishur_size_fit(0.0f, 0.0f);

    for (uint32_t i = 0; i < SCROLLER_COUNT; i++) {
        uint32_t sc_idx = 1U + i * 2U;
        uint32_t ch_idx = sc_idx + 1U;
        attaches[i] = (gishur_attach){
            .kind = GISHUR_ATTACH_CLIP_SCROLL,
            .flags = GISHUR_SCROLL_CLIP_Y,
            .topology = gishur_topology_empty(),
            .data.scroll = {.scroll_y = (float)(i * 5U)},
        };

        decls[sc_idx] = gishur_decl_default(gishur_id_make(100U + i), gishur_node_idx_make(0U));
        decls[sc_idx].axis = GISHUR_AXIS_VERTICAL;
        decls[sc_idx].width = gishur_size_fixed(100.0f);
        decls[sc_idx].height = gishur_size_fixed(50.0f);
        decls[sc_idx].attach = gishur_attach_idx_make(i);

        decls[ch_idx] = gishur_decl_default(gishur_id_make(200U + i), gishur_node_idx_make(sc_idx));
        decls[ch_idx].width = gishur_size_fixed(100.0f);
        decls[ch_idx].height = gishur_size_fixed(200.0f);
    }

    gishur_solve_config cfg = {
        .viewport_width = 400.0f,
        .viewport_height = 2000.0f,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE,
    };
    gishur_frame frame = {0};
    assert(gishur_solve_decls(f.ctx, &cfg, decls, NODE_COUNT, attaches, SCROLLER_COUNT, &frame) == GISHUR_OK);
    assert(frame.node_count == NODE_COUNT);

    for (uint32_t i = 0; i < SCROLLER_COUNT; i++) {
        gishur_box sc_box = {0};
        gishur_box ch_box = {0};
        assert(gishur_frame_find_box(&frame, gishur_id_make(100U + i), NULL, &sc_box));
        assert(gishur_frame_find_box(&frame, gishur_id_make(200U + i), NULL, &ch_box));
        assert((sc_box.flags & GISHUR_BOX_CLIPPED) != 0U);
        assert(sc_box.width == 100.0f && sc_box.height == 50.0f);
        assert(frame.attachments[i].data.scroll.content_height == 200.0f);
        assert(ch_box.y == sc_box.y - (float)(i * 5U));
    }
    fixture_close(&f);
}

static void test_scroll_container_id_isolation_across_frames(void) {
    gishur_fixture f = fixture_open(32U, 16U, 8U, 16U, 0U);
    gishur_solve_config cfg = {
        .viewport_width = 400.0f,
        .viewport_height = 400.0f,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE,
    };

    gishur_attach att_a = {
        .kind = GISHUR_ATTACH_CLIP_SCROLL,
        .flags = GISHUR_SCROLL_CLIP_Y,
        .topology = gishur_topology_empty(),
        .data.scroll = {.scroll_y = 75.0f},
    };
    gishur_decl d1[2];
    d1[0] = gishur_decl_default(gishur_id_make(10U), gishur_node_idx_invalid());
    d1[0].axis = GISHUR_AXIS_VERTICAL;
    d1[0].width = gishur_size_fixed(100.0f);
    d1[0].height = gishur_size_fixed(50.0f);
    d1[0].attach = gishur_attach_idx_make(0U);
    d1[1] = gishur_decl_default(gishur_id_make(11U), gishur_node_idx_make(0U));
    d1[1].width = gishur_size_fixed(100.0f);
    d1[1].height = gishur_size_fixed(300.0f);

    gishur_frame frame = {0};
    assert(gishur_solve_decls(f.ctx, &cfg, d1, 2U, &att_a, 1U, &frame) == GISHUR_OK);
    gishur_box child = {0};
    assert(gishur_frame_find_box(&frame, gishur_id_make(11U), NULL, &child));
    assert(child.y == -75.0f);

    /* Reuse node slot 0 for a distinct pane with scroll 0; pane A must not alias it. */
    gishur_attach att_b = {
        .kind = GISHUR_ATTACH_CLIP_SCROLL,
        .flags = GISHUR_SCROLL_CLIP_Y,
        .topology = gishur_topology_empty(),
        .data.scroll = {.scroll_y = 0.0f},
    };
    gishur_decl d2[2];
    d2[0] = gishur_decl_default(gishur_id_make(20U), gishur_node_idx_invalid());
    d2[0].axis = GISHUR_AXIS_VERTICAL;
    d2[0].width = gishur_size_fixed(100.0f);
    d2[0].height = gishur_size_fixed(80.0f);
    d2[0].attach = gishur_attach_idx_make(0U);
    d2[1] = gishur_decl_default(gishur_id_make(21U), gishur_node_idx_make(0U));
    d2[1].width = gishur_size_fixed(100.0f);
    d2[1].height = gishur_size_fixed(400.0f);

    assert(gishur_solve_decls(f.ctx, &cfg, d2, 2U, &att_b, 1U, &frame) == GISHUR_OK);
    assert(!gishur_frame_find_box(&frame, gishur_id_make(10U), NULL, NULL));
    assert(gishur_frame_find_box(&frame, gishur_id_make(21U), NULL, &child));
    assert(child.y == 0.0f);

    /* Re-open pane A at a shifted index after a 20 px spacer. */
    gishur_decl d3[4];
    d3[0] = gishur_decl_default(gishur_id_make(1U), gishur_node_idx_invalid());
    d3[0].axis = GISHUR_AXIS_VERTICAL;
    d3[0].width = gishur_size_fixed(200.0f);
    d3[0].height = gishur_size_fit(0.0f, 0.0f);
    d3[1] = gishur_decl_default(gishur_id_make(2U), gishur_node_idx_make(0U));
    d3[1].width = gishur_size_fixed(20.0f);
    d3[1].height = gishur_size_fixed(20.0f);
    d3[2] = d1[0];
    d3[2].parent = gishur_node_idx_make(0U);
    d3[3] = d1[1];
    d3[3].parent = gishur_node_idx_make(2U);

    assert(gishur_solve_decls(f.ctx, &cfg, d3, 4U, &att_a, 1U, &frame) == GISHUR_OK);
    assert(gishur_frame_find_box(&frame, gishur_id_make(11U), NULL, &child));
    assert(child.y == 20.0f - 75.0f);
    fixture_close(&f);
}

static void test_text_cache_exact_keys_and_invalidation(void) {
    gishur_fixture f = fixture_open(32U, 8U, 8U, 64U, 64U);
    measure_env env = {0};
    char scratch[16] = "AAAAA";

    gishur_decl d = gishur_decl_default(gishur_id_make(42U), gishur_node_idx_invalid());
    d.rev = gishur_rev_make(1U);
    d.flags = GISHUR_DECL_HAS_TEXT;
    d.text = (gishur_text_spec){.utf8 = scratch, .len = 5U, .style_id = 0U};

    gishur_solve_config cfg = {
        .viewport_width = 1000.0f,
        .viewport_height = 400.0f,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE,
        .text_host = {.measure = weighted_measure, .user_data = &env},
    };
    gishur_frame frame = {0};
    assert(gishur_solve_decls(f.ctx, &cfg, &d, 1U, NULL, 0U, &frame) == GISHUR_OK);
    float w_first = frame.boxes[0].width;
    float h_first = frame.boxes[0].height;
    uint32_t calls_first = env.calls;
    assert(calls_first >= 1U && h_first == 20.0f);

    /* Identical key hits cache with zero extra text callbacks. */
    assert(gishur_solve_decls(f.ctx, &cfg, &d, 1U, NULL, 0U, &frame) == GISHUR_OK);
    assert(env.calls == calls_first);
    assert(gishur_cache_stats_of(gishur_ctx_cache(f.ctx)).hits >= 1U);

    /* Mutated buffer with bumped revision re-measures and updates width. */
    memcpy(scratch, "PPPPP", 5U);
    d.rev = gishur_rev_make(2U);
    assert(gishur_solve_decls(f.ctx, &cfg, &d, 1U, NULL, 0U, &frame) == GISHUR_OK);
    assert(frame.boxes[0].width != w_first);

    /* Distinct style_id selects height 32 without colliding with style_id 0. */
    d.text.style_id = 1U;
    assert(gishur_solve_decls(f.ctx, &cfg, &d, 1U, NULL, 0U, &frame) == GISHUR_OK);
    assert(frame.boxes[0].height == 32.0f);

    /* Clearing cache forces a fresh measurement on identical inputs. */
    uint32_t before_clear = env.calls;
    gishur_cache_clear(f.ctx);
    assert(gishur_solve_decls(f.ctx, &cfg, &d, 1U, NULL, 0U, &frame) == GISHUR_OK);
    assert(env.calls > before_clear);
    fixture_close(&f);
}

static void test_capacity_overflow_preserves_committed_frame(void) {
    gishur_fixture f = fixture_open(4U, 2U, 2U, 2U, 0U);
    gishur_solve_config cfg = {
        .viewport_width = 300.0f,
        .viewport_height = 300.0f,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE,
    };

    gishur_decl ok_decls[2];
    ok_decls[0] = gishur_decl_default(gishur_id_make(1U), gishur_node_idx_invalid());
    ok_decls[0].width = gishur_size_fixed(200.0f);
    ok_decls[0].height = gishur_size_fixed(80.0f);
    ok_decls[1] = gishur_decl_default(gishur_id_make(2U), gishur_node_idx_make(0U));
    ok_decls[1].width = gishur_size_fixed(50.0f);
    ok_decls[1].height = gishur_size_fixed(40.0f);

    gishur_frame frame = {0};
    assert(gishur_solve_decls(f.ctx, &cfg, ok_decls, 2U, NULL, 0U, &frame) == GISHUR_OK);
    assert(frame.sequence == 1U);

    /* Exceeding max_nodes returns GISHUR_ERR_NO_CAPACITY without corrupting frame 1. */
    gishur_decl too_many[5];
    for (uint32_t i = 0; i < 5U; i++) {
        too_many[i] = gishur_decl_default(gishur_id_make(10U + i), gishur_node_idx_invalid());
    }
    assert(gishur_solve_decls(f.ctx, &cfg, too_many, 5U, NULL, 0U, NULL) == GISHUR_ERR_NO_CAPACITY);

    /* Exceeding max_depth (2) returns GISHUR_ERR_DEPTH_LIMIT. */
    gishur_decl too_deep[3];
    too_deep[0] = gishur_decl_default(gishur_id_make(20U), gishur_node_idx_invalid());
    too_deep[1] = gishur_decl_default(gishur_id_make(21U), gishur_node_idx_make(0U));
    too_deep[2] = gishur_decl_default(gishur_id_make(22U), gishur_node_idx_make(1U));
    assert(gishur_solve_decls(f.ctx, &cfg, too_deep, 3U, NULL, 0U, NULL) == GISHUR_ERR_DEPTH_LIMIT);

    /* Committed frame remains untouched after failed solves. */
    gishur_frame kept = gishur_committed_frame(f.ctx);
    assert(kept.sequence == 1U);
    assert(kept.node_count == 2U);
    assert(kept.boxes[0].width == 200.0f && kept.boxes[1].width == 50.0f);
    fixture_close(&f);
}

static void test_popover_anchor_and_clip_min_whole(void) {
    gishur_fixture f = fixture_open(32U, 8U, 8U, 16U, 0U);
    gishur_attach attaches[2] = {
        [0] =
            {
                .kind = GISHUR_ATTACH_CLIP_SCROLL,
                .flags = GISHUR_SCROLL_CLIP_X,
                .topology = gishur_topology_empty(),
            },
        [1] =
            {
                .kind = GISHUR_ATTACH_POPOVER,
                .topology = gishur_topology_empty(),
                .data.popover =
                    {
                        .offset_x = 12.0f,
                        .offset_y = -8.0f,
                        .element_point = GISHUR_ANCHOR_LEFT_BOTTOM,
                        .target_point = GISHUR_ANCHOR_LEFT_BOTTOM,
                    },
            },
    };

    gishur_decl decls[4];
    decls[0] = gishur_decl_default(gishur_id_make(1U), gishur_node_idx_invalid());
    decls[0].width = gishur_size_fixed(200.0f);
    decls[0].height = gishur_size_fixed(60.0f);
    decls[0].attach = gishur_attach_idx_make(0U);

    /* Wide row inside horizontal clip with MIN_WHOLE_X must not compress to 200 px. */
    decls[1] = gishur_decl_default(gishur_id_make(2U), gishur_node_idx_make(0U));
    decls[1].flags = GISHUR_DECL_MIN_WHOLE_X;
    decls[2] = gishur_decl_default(gishur_id_make(3U), gishur_node_idx_make(1U));
    decls[2].width = gishur_size_fixed(450.0f);
    decls[2].height = gishur_size_fixed(40.0f);

    /* Left-bottom anchored popover offset (12, -8) from parent bottom-left (0, 60). */
    decls[3] = gishur_decl_default(gishur_id_make(4U), gishur_node_idx_make(0U));
    decls[3].width = gishur_size_fixed(120.0f);
    decls[3].height = gishur_size_fixed(4.0f);
    decls[3].attach = gishur_attach_idx_make(1U);

    gishur_solve_config cfg = {
        .viewport_width = 400.0f,
        .viewport_height = 400.0f,
        .env_rev = gishur_rev_make(1U),
        .mode_flags = GISHUR_MODE_CORE | GISHUR_MODE_POPOVER,
    };
    gishur_frame frame = {0};
    assert(gishur_solve_decls(f.ctx, &cfg, decls, 4U, attaches, 2U, &frame) == GISHUR_OK);
    assert(frame.boxes[1].width == 450.0f);
    assert(frame.attachments[0].data.scroll.content_width == 450.0f);
    assert(frame.boxes[3].x == 12.0f);
    assert(frame.boxes[3].y == 60.0f - 4.0f - 8.0f);
    fixture_close(&f);
}

int main(void) {
    test_scroll_container_capacity_above_ten();
    test_scroll_container_id_isolation_across_frames();
    test_text_cache_exact_keys_and_invalidation();
    test_capacity_overflow_preserves_committed_frame();
    test_popover_anchor_and_clip_min_whole();
    return 0;
}
