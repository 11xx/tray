#ifdef __clang__
#pragma STDC FP_CONTRACT OFF
#endif

#ifdef __FAST_MATH__
#error "gishur requires IEEE-754 floating-point arithmetic; disable -ffast-math"
#endif

#include "src/gishur_private.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

static const float GISHUR_EPS = 1e-4f;

typedef struct solve_state {
    gishur_ctx *ctx;
    const gishur_solve_config *config;
    const gishur_decl *decls;
    uint32_t decl_count;
    const gishur_attach *attachments;
    uint32_t attach_count;
    gishur_output_slot *dst;
    uint32_t eval_count;
    uint32_t text_calls;
} solve_state;

typedef struct dist_view {
    float *sizes;
    const float *min_sizes;
    uint8_t *reasons;
    bool is_x;
} dist_view;

static bool f_is_finite(float v) {
    return (v - v) == 0.0f;
}

static float f_max(float a, float b) {
    return (a > b) ? a : b;
}

static float f_min(float a, float b) {
    return (a < b) ? a : b;
}

static bool eval_tick(solve_state *st) {
    if (st->eval_count >= st->ctx->limits.max_evals) {
        return false;
    }
    st->eval_count++;
    return true;
}

static const gishur_axis_sizing *axis_sizing_of(const gishur_decl *d, bool is_x) {
    return is_x ? &d->width : &d->height;
}

static float axis_pad_of(const gishur_decl *d, bool is_x) {
    return is_x ? (d->padding.left + d->padding.right) : (d->padding.top + d->padding.bottom);
}

static float effective_max(const gishur_axis_sizing *s) {
    float lo = (s->min > 0.0f) ? s->min : 0.0f;
    return (s->max < lo) ? lo : s->max;
}

static float clamp_with_reason(float raw, const gishur_axis_sizing *s, uint8_t base_reason, uint8_t *out_reason) {
    float val = (raw > 0.0f) ? raw : 0.0f;
    uint8_t reason = base_reason;
    float lo = (s->min > 0.0f) ? s->min : 0.0f;
    if (s->max > 0.0f && val > s->max) {
        val = s->max;
        reason = (uint8_t)GISHUR_REASON_CLAMP_MAX;
    }
    if (val < lo) {
        val = lo;
        reason = (uint8_t)GISHUR_REASON_CLAMP_MIN;
    }
    *out_reason = reason;
    return val;
}

static bool node_is_popover(const solve_state *st, uint32_t idx) {
    gishur_attach_idx ai = st->decls[idx].attach;
    if (!gishur_attach_idx_is_valid(ai) || ai.value >= st->attach_count) {
        return false;
    }
    return st->attachments[ai.value].kind == GISHUR_ATTACH_POPOVER;
}

static bool node_clips_axis(const solve_state *st, uint32_t idx, bool is_x) {
    gishur_attach_idx ai = st->decls[idx].attach;
    if (!gishur_attach_idx_is_valid(ai) || ai.value >= st->attach_count) {
        return false;
    }
    const gishur_attach *att = &st->attachments[ai.value];
    if (att->kind != GISHUR_ATTACH_CLIP_SCROLL) {
        return false;
    }
    uint32_t mask = att->flags & (GISHUR_SCROLL_CLIP_X | GISHUR_SCROLL_CLIP_Y);
    if (mask == 0U) {
        return true;
    }
    return (mask & (is_x ? GISHUR_SCROLL_CLIP_X : GISHUR_SCROLL_CLIP_Y)) != 0U;
}

static bool algo_is_supported(gishur_algo algo) {
    return algo == GISHUR_ALGO_CORE || algo == GISHUR_ALGO_TRACKS || algo == GISHUR_ALGO_SLIVER ||
           algo == GISHUR_ALGO_POPOVER;
}

static uint32_t algo_to_mode_flag(gishur_algo algo) {
    switch (algo) {
    case GISHUR_ALGO_CORE:
        return GISHUR_MODE_CORE;
    case GISHUR_ALGO_TRACKS:
        return GISHUR_MODE_TRACKS;
    case GISHUR_ALGO_GRID:
        return GISHUR_MODE_GRID;
    case GISHUR_ALGO_SLIVER:
        return GISHUR_MODE_SLIVER;
    case GISHUR_ALGO_POPOVER:
        return GISHUR_MODE_POPOVER;
    case GISHUR_ALGO_CUSTOM:
        return GISHUR_MODE_CUSTOM;
    }
    return 0U;
}

static bool validate_sizing(const gishur_axis_sizing *s) {
    if (!f_is_finite(s->value) || !f_is_finite(s->min) || !f_is_finite(s->max) || !f_is_finite(s->weight)) {
        return false;
    }
    if (s->min < 0.0f || s->max < 0.0f || s->weight < 0.0f) {
        return false;
    }
    if ((s->kind == GISHUR_SIZE_FIXED || s->kind == GISHUR_SIZE_PERCENT) && s->value < 0.0f) {
        return false;
    }
    return true;
}

static gishur_status validate_inputs(const solve_state *st) {
    if (!f_is_finite(st->config->viewport_width) || !f_is_finite(st->config->viewport_height) ||
        st->config->viewport_width < 0.0f || st->config->viewport_height < 0.0f) {
        return GISHUR_ERR_INVALID_ARG;
    }
    if (st->decl_count > st->ctx->limits.max_nodes || st->attach_count > st->ctx->limits.max_attachments) {
        return GISHUR_ERR_NO_CAPACITY;
    }
    if (st->attach_count > 0U && st->attachments == NULL) {
        return GISHUR_ERR_INVALID_ARG;
    }

    for (uint32_t i = 0U; i < st->decl_count; i++) {
        const gishur_decl *d = &st->decls[i];
        uint32_t req_flag = algo_to_mode_flag(d->algo);
        if (req_flag == 0U || (st->config->mode_flags & req_flag) == 0U || !algo_is_supported(d->algo)) {
            return GISHUR_ERR_INVALID_ARG;
        }
        if (!validate_sizing(&d->width) || !validate_sizing(&d->height)) {
            return GISHUR_ERR_INVALID_ARG;
        }
        if (!f_is_finite(d->gap) || d->gap < 0.0f || !f_is_finite(d->padding.left) || !f_is_finite(d->padding.right) ||
            !f_is_finite(d->padding.top) || !f_is_finite(d->padding.bottom) || d->padding.left < 0.0f ||
            d->padding.right < 0.0f || d->padding.top < 0.0f || d->padding.bottom < 0.0f) {
            return GISHUR_ERR_INVALID_ARG;
        }
        if (gishur_attach_idx_is_valid(d->attach) && d->attach.value >= st->attach_count) {
            return GISHUR_ERR_INVALID_TREE;
        }
        if ((d->flags & GISHUR_DECL_HAS_TEXT) != 0U) {
            if (d->text.len > 0U && d->text.utf8 == NULL) {
                return GISHUR_ERR_INVALID_ARG;
            }
            if (!SUHUSH_SYM(utf8_validate)(d->text.utf8, (size_t)d->text.len)) {
                return GISHUR_ERR_INVALID_ARG;
            }
        }
    }
    return GISHUR_OK;
}

static bool valid_opt_node(gishur_node_idx idx, uint32_t decl_count) {
    return !gishur_node_idx_is_valid(idx) || idx.value < decl_count;
}

static gishur_status validate_attachments(const solve_state *st) {
    for (uint32_t i = 0U; i < st->attach_count; i++) {
        const gishur_attach *att = &st->attachments[i];
        const gishur_topology *t = &att->topology;
        if (!valid_opt_node(t->coord_space, st->decl_count) || !valid_opt_node(t->clip_parent, st->decl_count) ||
            !valid_opt_node(t->anchor_target, st->decl_count) || !valid_opt_node(t->sticky_region, st->decl_count) ||
            !valid_opt_node(t->collision_boundary, st->decl_count)) {
            return GISHUR_ERR_INVALID_TREE;
        }
        if (att->kind == GISHUR_ATTACH_POPOVER) {
            const gishur_popover_attach *pa = &att->data.popover;
            if (!f_is_finite(pa->offset_x) || !f_is_finite(pa->offset_y) || !f_is_finite(pa->expand_x) ||
                !f_is_finite(pa->expand_y)) {
                return GISHUR_ERR_INVALID_ARG;
            }
        }
    }

    for (uint32_t i = 0U; i < st->decl_count; i++) {
        uint32_t cur = i;
        uint32_t steps = 0U;
        while (steps <= st->decl_count) {
            gishur_attach_idx ai = st->decls[cur].attach;
            if (!gishur_attach_idx_is_valid(ai)) {
                break;
            }
            gishur_node_idx target = st->attachments[ai.value].topology.anchor_target;
            if (!gishur_node_idx_is_valid(target)) {
                break;
            }
            cur = target.value;
            steps++;
            if (cur == i || steps > st->decl_count) {
                return GISHUR_ERR_CYCLE;
            }
        }
    }
    return GISHUR_OK;
}

static gishur_status build_topology(solve_state *st) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t n = st->decl_count;
    for (uint32_t i = 0U; i < n; i++) {
        sc->first_child[i] = GISHUR_INVALID_NODE_VALUE;
        sc->last_child[i] = GISHUR_INVALID_NODE_VALUE;
        sc->next_sibling[i] = GISHUR_INVALID_NODE_VALUE;
        sc->child_count[i] = 0U;
        sc->depth[i] = 0U;
        sc->visited[i] = 0U;
        sc->box_flags[i] = 0U;
        sc->para_index[i] = UINT32_MAX;
    }

    uint32_t tail = 0U;
    for (uint32_t i = 0U; i < n; i++) {
        gishur_node_idx p = st->decls[i].parent;
        if (!gishur_node_idx_is_valid(p)) {
            sc->visited[i] = 1U;
            sc->depth[i] = 1U;
            sc->topo_order[tail++] = i;
            continue;
        }
        if (p.value >= n) {
            return GISHUR_ERR_INVALID_TREE;
        }
        if (p.value == i) {
            return GISHUR_ERR_CYCLE;
        }
        if (sc->first_child[p.value] == GISHUR_INVALID_NODE_VALUE) {
            sc->first_child[p.value] = i;
            sc->last_child[p.value] = i;
        } else {
            sc->next_sibling[sc->last_child[p.value]] = i;
            sc->last_child[p.value] = i;
        }
        sc->child_count[p.value]++;
    }

    for (uint32_t head = 0U; head < tail; head++) {
        uint32_t u = sc->topo_order[head];
        if (sc->depth[u] > st->ctx->limits.max_depth) {
            return GISHUR_ERR_DEPTH_LIMIT;
        }
        for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
            if (sc->visited[c] != 0U) {
                return GISHUR_ERR_CYCLE;
            }
            sc->visited[c] = 1U;
            sc->depth[c] = sc->depth[u] + 1U;
            sc->topo_order[tail++] = c;
        }
    }

    if (tail != n) {
        return GISHUR_ERR_CYCLE;
    }
    return GISHUR_OK;
}

static gishur_status measure_node_text(solve_state *st, uint32_t node_idx, float max_width, float max_height,
                                       bool record_paragraph, gishur_paragraph_result *out_result) {
    const gishur_decl *d = &st->decls[node_idx];
    float norm_w = (max_width > 0.0f) ? max_width : 0.0f;
    float norm_h = (max_height > 0.0f) ? max_height : 0.0f;
    gishur_cache_key key = {
        .id = d->id,
        .decl_rev = d->rev,
        .env_rev = st->config->env_rev,
        .max_w_bits = SUHUSH_SYM(float_to_bits)(norm_w),
        .max_h_bits = SUHUSH_SYM(float_to_bits)(norm_h),
        .style_id = d->text.style_id,
        .flags = d->text.flags,
    };

    gishur_paragraph_result res;
    SUHUSH_SYM(zero)(&res, sizeof res);
    if (!gishur_internal_cache_lookup(&st->ctx->cache, &key, &res)) {
        if (st->config->text_host.measure == NULL) {
            return GISHUR_ERR_TEXT_MEASURE;
        }
        if (st->text_calls >= st->ctx->limits.max_text_calls) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        st->text_calls++;

        gishur_text_constraint constraint = {
            .max_width = norm_w,
            .max_height = norm_h,
            .env_rev = st->config->env_rev,
            .flags = d->text.flags,
        };
        gishur_status status =
            st->config->text_host.measure(st->config->text_host.user_data, d->id, &d->text, &constraint, &res);
        if (status != GISHUR_OK) {
            return (status == GISHUR_ERR_TEXT_MEASURE) ? status : GISHUR_ERR_TEXT_MEASURE;
        }
        if (!f_is_finite(res.width) || !f_is_finite(res.height) || res.width < 0.0f || res.height < 0.0f) {
            return GISHUR_ERR_TEXT_MEASURE;
        }
        gishur_internal_cache_store(&st->ctx->cache, &key, &res);
    }

    if (record_paragraph) {
        uint32_t slot_idx = st->ctx->scratch.para_index[node_idx];
        if (slot_idx == UINT32_MAX) {
            if (st->dst->paragraph_count >= st->ctx->limits.max_nodes) {
                return GISHUR_ERR_NO_CAPACITY;
            }
            slot_idx = st->dst->paragraph_count++;
            st->ctx->scratch.para_index[node_idx] = slot_idx;
        }
        st->dst->paragraphs[slot_idx].node = gishur_node_idx_make(node_idx);
        st->dst->paragraphs[slot_idx].reserved = 0U;
        SUHUSH_SYM(copy)(&st->dst->paragraphs[slot_idx].result, &res, sizeof res);
    }

    SUHUSH_SYM(copy)(out_result, &res, sizeof res);
    return GISHUR_OK;
}

static void finalize_axis_intrinsic(const solve_state *st, uint32_t u, bool is_x, float content_fit, float content_min,
                                    float pad, uint8_t base_fit_reason, float *out_size, float *out_min,
                                    uint8_t *out_reason) {
    const gishur_decl *d = &st->decls[u];
    const gishur_axis_sizing *s = axis_sizing_of(d, is_x);
    bool clips = node_clips_axis(st, u, is_x);
    uint8_t dummy_reason = 0U;

    switch (s->kind) {
    case GISHUR_SIZE_FIXED:
        *out_size = clamp_with_reason(s->value, s, (uint8_t)GISHUR_REASON_FIXED, out_reason);
        *out_min = *out_size;
        break;
    case GISHUR_SIZE_FIT:
    case GISHUR_SIZE_GROW:
        *out_size = clamp_with_reason(content_fit + pad, s, base_fit_reason, out_reason);
        if (clips) {
            *out_min = (s->min > 0.0f) ? s->min : 0.0f;
        } else {
            *out_min = clamp_with_reason(content_min + pad, s, base_fit_reason, &dummy_reason);
        }
        break;
    case GISHUR_SIZE_PERCENT:
        *out_size = (s->min > 0.0f) ? s->min : 0.0f;
        *out_min = *out_size;
        *out_reason = (uint8_t)GISHUR_REASON_PERCENT;
        break;
    }

    uint32_t whole_flag = is_x ? GISHUR_DECL_MIN_WHOLE_X : GISHUR_DECL_MIN_WHOLE_Y;
    uint32_t zero_flag = is_x ? GISHUR_DECL_MIN_ZERO_X : GISHUR_DECL_MIN_ZERO_Y;
    if ((d->flags & whole_flag) != 0U) {
        *out_min = *out_size;
    } else if ((d->flags & zero_flag) != 0U) {
        *out_min = 0.0f;
    }
}

static gishur_status pass_intrinsic_width(solve_state *st) {
    gishur_scratch *sc = &st->ctx->scratch;
    for (uint32_t pos = st->decl_count; pos-- > 0U;) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        uint32_t u = sc->topo_order[pos];
        const gishur_decl *d = &st->decls[u];
        float pad_x = axis_pad_of(d, true);

        float child_fit = 0.0f;
        float child_min = 0.0f;
        uint32_t flow_children = 0U;
        for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
            if (node_is_popover(st, c)) {
                continue;
            }
            flow_children++;
            if (d->axis == GISHUR_AXIS_HORIZONTAL) {
                child_fit += sc->width[c];
                child_min += sc->min_width[c];
            } else {
                child_fit = f_max(child_fit, sc->width[c]);
                child_min = f_max(child_min, sc->min_width[c]);
            }
        }
        if (d->axis == GISHUR_AXIS_HORIZONTAL && flow_children > 1U) {
            float gaps = d->gap * (float)(flow_children - 1U);
            child_fit += gaps;
            child_min += gaps;
        }

        bool has_text = (d->flags & GISHUR_DECL_HAS_TEXT) != 0U;
        float text_fit = 0.0f;
        float text_min = 0.0f;
        if (has_text) {
            float max_w = 0.0f;
            if (d->width.kind == GISHUR_SIZE_FIXED) {
                max_w = f_max(0.0f, d->width.value - pad_x);
            } else if (d->width.max > 0.0f) {
                max_w = f_max(0.0f, d->width.max - pad_x);
            }
            gishur_paragraph_result pr;
            gishur_status status = measure_node_text(st, u, max_w, 0.0f, false, &pr);
            if (status != GISHUR_OK) {
                return status;
            }
            text_fit = pr.width;
            text_min = (pr.min_content_width > 0.0f) ? pr.min_content_width : pr.width;
            sc->box_flags[u] |= GISHUR_BOX_HAS_TEXT;
        }

        float content_fit = f_max(child_fit, text_fit);
        float content_min = f_max(child_min, text_min);
        uint8_t base_fit_reason =
            (uint8_t)((has_text && text_fit >= child_fit) ? GISHUR_REASON_FIT_TEXT : GISHUR_REASON_FIT_CONTENT);
        finalize_axis_intrinsic(st, u, true, content_fit, content_min, pad_x, base_fit_reason, &sc->width[u],
                                &sc->min_width[u], &sc->reason_x[u]);
    }
    return GISHUR_OK;
}

static uint32_t mark_grow_candidates(solve_state *st, const dist_view *view, uint32_t count) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active = 0U;
    for (uint32_t i = 0U; i < count; i++) {
        uint32_t c = sc->work_children[i];
        const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
        bool can_grow =
            (s->kind == GISHUR_SIZE_GROW) && (s->max <= 0.0f || view->sizes[c] < effective_max(s) - GISHUR_EPS);
        sc->work_active[i] = can_grow ? (uint8_t)1U : (uint8_t)0U;
        if (can_grow) {
            active++;
        }
    }
    return active;
}

static uint32_t mark_shrink_candidates(solve_state *st, const dist_view *view, uint32_t count) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active = 0U;
    for (uint32_t i = 0U; i < count; i++) {
        uint32_t c = sc->work_children[i];
        const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
        bool shrinkable = (s->kind == GISHUR_SIZE_FIT || s->kind == GISHUR_SIZE_GROW) &&
                          (view->sizes[c] > view->min_sizes[c] + GISHUR_EPS);
        sc->work_active[i] = shrinkable ? (uint8_t)1U : (uint8_t)0U;
        if (shrinkable) {
            active++;
        }
    }
    return active;
}

static gishur_status waterfill_grow(solve_state *st, dist_view *view, uint32_t count, float remaining) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active_count = mark_grow_candidates(st, view, count);

    while (remaining > GISHUR_EPS && active_count > 0U) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        float smallest = 0.0f;
        bool has_smallest = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            float v = view->sizes[sc->work_children[i]];
            if (!has_smallest || v < smallest) {
                smallest = v;
                has_smallest = true;
            }
        }

        float second = 0.0f;
        bool has_second = false;
        uint32_t group_count = 0U;
        float tight_cap = 0.0f;
        bool has_cap = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            float v = view->sizes[c];
            if (v <= smallest + GISHUR_EPS) {
                group_count++;
                const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
                if (s->max > 0.0f) {
                    float room = f_max(0.0f, effective_max(s) - v);
                    if (!has_cap || room < tight_cap) {
                        tight_cap = room;
                        has_cap = true;
                    }
                }
            } else if (!has_second || v < second) {
                second = v;
                has_second = true;
            }
        }
        if (group_count == 0U) {
            break;
        }

        float step = remaining / (float)group_count;
        if (has_second && (second - smallest) < step) {
            step = second - smallest;
        }
        if (has_cap && tight_cap < step) {
            step = tight_cap;
        }

        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            if (view->sizes[c] > smallest + GISHUR_EPS) {
                continue;
            }
            view->sizes[c] += step;
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
            if (s->max > 0.0f && view->sizes[c] >= effective_max(s) - GISHUR_EPS) {
                view->sizes[c] = effective_max(s);
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MAX;
                sc->work_active[i] = 0U;
                active_count--;
            } else {
                view->reasons[c] = (uint8_t)GISHUR_REASON_GROW_WATERFILL;
            }
        }
        remaining -= step * (float)group_count;
    }
    return GISHUR_OK;
}

static gishur_status proportional_grow(solve_state *st, dist_view *view, uint32_t count, float remaining) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active_count = mark_grow_candidates(st, view, count);

    while (remaining > GISHUR_EPS && active_count > 0U) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        float total_weight = 0.0f;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[sc->work_children[i]], view->is_x);
            total_weight += (s->weight > 0.0f) ? s->weight : 1.0f;
        }
        if (total_weight <= 0.0f) {
            break;
        }

        bool clamped_any = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
            float w = (s->weight > 0.0f) ? s->weight : 1.0f;
            float share = remaining * (w / total_weight);
            if (s->max > 0.0f && view->sizes[c] + share >= effective_max(s) - GISHUR_EPS) {
                float used = f_max(0.0f, effective_max(s) - view->sizes[c]);
                view->sizes[c] = effective_max(s);
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MAX;
                remaining -= used;
                sc->work_active[i] = 0U;
                active_count--;
                clamped_any = true;
            }
        }
        if (!clamped_any) {
            for (uint32_t i = 0U; i < count; i++) {
                if (sc->work_active[i] == 0U) {
                    continue;
                }
                uint32_t c = sc->work_children[i];
                const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
                float w = (s->weight > 0.0f) ? s->weight : 1.0f;
                view->sizes[c] += remaining * (w / total_weight);
                view->reasons[c] = (uint8_t)GISHUR_REASON_GROW_PROPORTIONAL;
            }
            break;
        }
    }
    return GISHUR_OK;
}

static gishur_status waterfill_shrink(solve_state *st, dist_view *view, uint32_t count, float deficit,
                                      float *out_remaining_deficit) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active_count = mark_shrink_candidates(st, view, count);

    while (deficit > GISHUR_EPS && active_count > 0U) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        float largest = 0.0f;
        bool has_largest = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            float v = view->sizes[sc->work_children[i]];
            if (!has_largest || v > largest) {
                largest = v;
                has_largest = true;
            }
        }

        float second = 0.0f;
        bool has_second = false;
        uint32_t group_count = 0U;
        float tight_room = 0.0f;
        bool has_room = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            float v = view->sizes[c];
            if (v >= largest - GISHUR_EPS) {
                group_count++;
                float room = f_max(0.0f, v - view->min_sizes[c]);
                if (!has_room || room < tight_room) {
                    tight_room = room;
                    has_room = true;
                }
            } else if (!has_second || v > second) {
                second = v;
                has_second = true;
            }
        }
        if (group_count == 0U) {
            break;
        }

        float step = deficit / (float)group_count;
        if (has_second && (largest - second) < step) {
            step = largest - second;
        }
        if (has_room && tight_room < step) {
            step = tight_room;
        }

        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            if (view->sizes[c] < largest - GISHUR_EPS) {
                continue;
            }
            view->sizes[c] -= step;
            if (view->sizes[c] <= view->min_sizes[c] + GISHUR_EPS) {
                view->sizes[c] = view->min_sizes[c];
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
                sc->work_active[i] = 0U;
                active_count--;
            } else {
                view->reasons[c] = (uint8_t)GISHUR_REASON_SHRINK_WATERFILL;
            }
        }
        deficit -= step * (float)group_count;
    }

    *out_remaining_deficit = f_max(0.0f, deficit);
    return GISHUR_OK;
}

static gishur_status proportional_shrink(solve_state *st, dist_view *view, uint32_t count, float deficit,
                                         float *out_remaining_deficit) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active_count = mark_shrink_candidates(st, view, count);

    while (deficit > GISHUR_EPS && active_count > 0U) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        float total_weight = 0.0f;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[sc->work_children[i]], view->is_x);
            total_weight += (s->weight > 0.0f) ? s->weight : 1.0f;
        }
        if (total_weight <= 0.0f) {
            break;
        }

        bool clamped_any = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
            float w = (s->weight > 0.0f) ? s->weight : 1.0f;
            float cut = deficit * (w / total_weight);
            if (view->sizes[c] - cut <= view->min_sizes[c] + GISHUR_EPS) {
                float used = f_max(0.0f, view->sizes[c] - view->min_sizes[c]);
                view->sizes[c] = view->min_sizes[c];
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
                deficit -= used;
                sc->work_active[i] = 0U;
                active_count--;
                clamped_any = true;
            }
        }
        if (!clamped_any) {
            for (uint32_t i = 0U; i < count; i++) {
                if (sc->work_active[i] == 0U) {
                    continue;
                }
                uint32_t c = sc->work_children[i];
                const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
                float w = (s->weight > 0.0f) ? s->weight : 1.0f;
                view->sizes[c] -= deficit * (w / total_weight);
                view->reasons[c] = (uint8_t)GISHUR_REASON_SHRINK_PROPORTIONAL;
            }
            deficit = 0.0f;
            break;
        }
    }

    *out_remaining_deficit = f_max(0.0f, deficit);
    return GISHUR_OK;
}

static gishur_status distribute_tracks_main_axis(solve_state *st, uint32_t parent_idx, dist_view *view, uint32_t count,
                                                 float avail) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t active = 0U;
    for (uint32_t i = 0U; i < count; i++) {
        uint32_t c = sc->work_children[i];
        const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
        bool is_grow = (s->kind == GISHUR_SIZE_GROW);
        sc->work_active[i] = is_grow ? (uint8_t)1U : (uint8_t)0U;
        if (is_grow) {
            active++;
        }
    }

    for (uint32_t iter = 0U; iter <= count && active > 0U; iter++) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        float locked_sum = 0.0f;
        float total_weight = 0.0f;
        for (uint32_t i = 0U; i < count; i++) {
            uint32_t c = sc->work_children[i];
            if (sc->work_active[i] == 0U) {
                locked_sum += view->sizes[c];
            } else {
                const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
                total_weight += (s->weight > 0.0f) ? s->weight : 1.0f;
            }
        }
        float rem = avail - locked_sum;
        if (rem <= 0.0f || total_weight <= 0.0f) {
            for (uint32_t i = 0U; i < count; i++) {
                if (sc->work_active[i] != 0U) {
                    uint32_t c = sc->work_children[i];
                    view->sizes[c] = view->min_sizes[c];
                    view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
                    sc->work_active[i] = 0U;
                }
            }
            break;
        }

        bool saturated = false;
        for (uint32_t i = 0U; i < count; i++) {
            if (sc->work_active[i] == 0U) {
                continue;
            }
            uint32_t c = sc->work_children[i];
            const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
            float w = (s->weight > 0.0f) ? s->weight : 1.0f;
            float share = rem * (w / total_weight);
            float lo = view->min_sizes[c];
            if (share < lo) {
                view->sizes[c] = lo;
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
                sc->work_active[i] = 0U;
                active--;
                saturated = true;
            } else if (s->max > 0.0f && share > effective_max(s)) {
                view->sizes[c] = effective_max(s);
                view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MAX;
                sc->work_active[i] = 0U;
                active--;
                saturated = true;
            } else {
                view->sizes[c] = share;
                view->reasons[c] = (uint8_t)GISHUR_REASON_GROW_PROPORTIONAL;
            }
        }
        if (!saturated) {
            break;
        }
    }

    float final_sum = 0.0f;
    for (uint32_t i = 0U; i < count; i++) {
        final_sum += view->sizes[sc->work_children[i]];
    }
    if (final_sum > avail + GISHUR_EPS) {
        sc->box_flags[parent_idx] |= view->is_x ? GISHUR_BOX_OVERFLOW_X : GISHUR_BOX_OVERFLOW_Y;
    }
    return GISHUR_OK;
}

static gishur_status distribute_main_axis(solve_state *st, uint32_t parent_idx, dist_view *view) {
    gishur_scratch *sc = &st->ctx->scratch;
    const gishur_decl *p = &st->decls[parent_idx];
    uint32_t count = 0U;
    for (uint32_t c = sc->first_child[parent_idx]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
        if (!node_is_popover(st, c)) {
            sc->work_children[count++] = c;
        }
    }
    if (count == 0U) {
        return GISHUR_OK;
    }

    float gaps = (count > 1U) ? (p->gap * (float)(count - 1U)) : 0.0f;
    float avail = f_max(0.0f, view->sizes[parent_idx] - axis_pad_of(p, view->is_x) - gaps);
    float sum = 0.0f;

    for (uint32_t i = 0U; i < count; i++) {
        uint32_t c = sc->work_children[i];
        const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
        if (s->kind == GISHUR_SIZE_PERCENT) {
            view->sizes[c] = clamp_with_reason(avail * s->value, s, (uint8_t)GISHUR_REASON_PERCENT, &view->reasons[c]);
        }
        sum += view->sizes[c];
    }
    if (p->algo == GISHUR_ALGO_TRACKS) {
        return distribute_tracks_main_axis(st, parent_idx, view, count, avail);
    }

    float remaining = avail - sum;
    if (remaining > GISHUR_EPS) {
        if (p->distribute == GISHUR_DISTRIBUTE_PROPORTIONAL) {
            return proportional_grow(st, view, count, remaining);
        }
        return waterfill_grow(st, view, count, remaining);
    }
    if (remaining < -GISHUR_EPS) {
        float rem_deficit = 0.0f;
        gishur_status status = GISHUR_OK;
        if (p->distribute == GISHUR_DISTRIBUTE_PROPORTIONAL) {
            status = proportional_shrink(st, view, count, -remaining, &rem_deficit);
        } else {
            status = waterfill_shrink(st, view, count, -remaining, &rem_deficit);
        }
        if (status != GISHUR_OK) {
            return status;
        }
        if (rem_deficit > GISHUR_EPS) {
            sc->box_flags[parent_idx] |= view->is_x ? GISHUR_BOX_OVERFLOW_X : GISHUR_BOX_OVERFLOW_Y;
        }
    }
    return GISHUR_OK;
}

static void resolve_cross_axis(solve_state *st, uint32_t parent_idx, dist_view *view) {
    gishur_scratch *sc = &st->ctx->scratch;
    const gishur_decl *p = &st->decls[parent_idx];
    float inner = f_max(0.0f, view->sizes[parent_idx] - axis_pad_of(p, view->is_x));
    uint8_t grow_reason = (uint8_t)((p->distribute == GISHUR_DISTRIBUTE_PROPORTIONAL) ? GISHUR_REASON_GROW_PROPORTIONAL
                                                                                      : GISHUR_REASON_GROW_WATERFILL);

    for (uint32_t c = sc->first_child[parent_idx]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
        if (node_is_popover(st, c)) {
            continue;
        }
        const gishur_axis_sizing *s = axis_sizing_of(&st->decls[c], view->is_x);
        if (s->kind == GISHUR_SIZE_PERCENT) {
            view->sizes[c] = clamp_with_reason(inner * s->value, s, (uint8_t)GISHUR_REASON_PERCENT, &view->reasons[c]);
        } else if (s->kind == GISHUR_SIZE_GROW) {
            float target = f_max(inner, view->min_sizes[c]);
            uint8_t base_r = (target > inner + GISHUR_EPS) ? (uint8_t)GISHUR_REASON_CLAMP_MIN : grow_reason;
            view->sizes[c] = clamp_with_reason(target, s, base_r, &view->reasons[c]);
        } else if (s->kind == GISHUR_SIZE_FIT) {
            if (p->cross_align == GISHUR_ALIGN_STRETCH) {
                view->sizes[c] = clamp_with_reason(inner, s, (uint8_t)GISHUR_REASON_STRETCH, &view->reasons[c]);
            } else if (view->sizes[c] > inner + GISHUR_EPS) {
                if (inner <= view->min_sizes[c] + GISHUR_EPS) {
                    view->sizes[c] = view->min_sizes[c];
                    view->reasons[c] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
                } else {
                    view->sizes[c] = inner;
                    view->reasons[c] = (uint8_t)GISHUR_REASON_SHRINK_WATERFILL;
                }
            }
        }
        if (view->sizes[c] > inner + GISHUR_EPS) {
            sc->box_flags[parent_idx] |= view->is_x ? GISHUR_BOX_OVERFLOW_X : GISHUR_BOX_OVERFLOW_Y;
        }
    }
}

static void resolve_standalone_axis(solve_state *st, uint32_t idx, float viewport_extent, dist_view *view) {
    const gishur_decl *d = &st->decls[idx];
    const gishur_axis_sizing *s = axis_sizing_of(d, view->is_x);
    uint8_t grow_reason = (uint8_t)((d->distribute == GISHUR_DISTRIBUTE_PROPORTIONAL) ? GISHUR_REASON_GROW_PROPORTIONAL
                                                                                      : GISHUR_REASON_GROW_WATERFILL);
    if (s->kind == GISHUR_SIZE_PERCENT) {
        view->sizes[idx] =
            clamp_with_reason(viewport_extent * s->value, s, (uint8_t)GISHUR_REASON_PERCENT, &view->reasons[idx]);
    } else if (s->kind == GISHUR_SIZE_GROW) {
        view->sizes[idx] = clamp_with_reason(viewport_extent, s, grow_reason, &view->reasons[idx]);
    } else if (s->kind == GISHUR_SIZE_FIT && view->sizes[idx] > viewport_extent + GISHUR_EPS) {
        if (viewport_extent <= view->min_sizes[idx] + GISHUR_EPS) {
            view->sizes[idx] = view->min_sizes[idx];
            view->reasons[idx] = (uint8_t)GISHUR_REASON_CLAMP_MIN;
        } else {
            view->sizes[idx] = viewport_extent;
            view->reasons[idx] = (uint8_t)GISHUR_REASON_SHRINK_WATERFILL;
        }
    }
}

static gishur_status pass_finalize_axis(solve_state *st, bool is_x) {
    gishur_scratch *sc = &st->ctx->scratch;
    dist_view view = {
        .sizes = is_x ? sc->width : sc->height,
        .min_sizes = is_x ? sc->min_width : sc->min_height,
        .reasons = is_x ? sc->reason_x : sc->reason_y,
        .is_x = is_x,
    };
    float viewport_extent = is_x ? st->config->viewport_width : st->config->viewport_height;

    for (uint32_t pos = 0U; pos < st->decl_count; pos++) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        uint32_t u = sc->topo_order[pos];
        const gishur_decl *d = &st->decls[u];
        if (!gishur_node_idx_is_valid(d->parent) || node_is_popover(st, u)) {
            resolve_standalone_axis(st, u, viewport_extent, &view);
        }
        bool main_is_axis = (is_x && d->axis == GISHUR_AXIS_HORIZONTAL) || (!is_x && d->axis == GISHUR_AXIS_VERTICAL);
        if (main_is_axis) {
            gishur_status status = distribute_main_axis(st, u, &view);
            if (status != GISHUR_OK) {
                return status;
            }
        } else {
            resolve_cross_axis(st, u, &view);
        }
    }
    return GISHUR_OK;
}

static gishur_status pass_intrinsic_height(solve_state *st) {
    gishur_scratch *sc = &st->ctx->scratch;
    for (uint32_t pos = st->decl_count; pos-- > 0U;) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        uint32_t u = sc->topo_order[pos];
        const gishur_decl *d = &st->decls[u];
        float pad_x = axis_pad_of(d, true);
        float pad_y = axis_pad_of(d, false);

        float child_fit = 0.0f;
        float child_min = 0.0f;
        uint32_t flow_children = 0U;
        for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
            if (node_is_popover(st, c)) {
                continue;
            }
            flow_children++;
            if (d->axis == GISHUR_AXIS_VERTICAL) {
                child_fit += sc->height[c];
                child_min += sc->min_height[c];
            } else {
                child_fit = f_max(child_fit, sc->height[c]);
                child_min = f_max(child_min, sc->min_height[c]);
            }
        }
        if (d->axis == GISHUR_AXIS_VERTICAL && flow_children > 1U) {
            float gaps = d->gap * (float)(flow_children - 1U);
            child_fit += gaps;
            child_min += gaps;
        }

        bool has_text = (d->flags & GISHUR_DECL_HAS_TEXT) != 0U;
        float text_h = 0.0f;
        if (has_text) {
            float inner_w = f_max(0.0f, sc->width[u] - pad_x);
            float max_h = 0.0f;
            if (d->height.kind == GISHUR_SIZE_FIXED) {
                max_h = f_max(0.0f, d->height.value - pad_y);
            } else if (d->height.max > 0.0f) {
                max_h = f_max(0.0f, d->height.max - pad_y);
            }
            gishur_paragraph_result pr;
            gishur_status status = measure_node_text(st, u, inner_w, max_h, true, &pr);
            if (status != GISHUR_OK) {
                return status;
            }
            text_h = pr.height;
        }

        float content_fit = f_max(child_fit, text_h);
        float content_min = f_max(child_min, text_h);
        uint8_t base_fit_reason =
            (uint8_t)((has_text && text_h >= child_fit) ? GISHUR_REASON_FIT_TEXT : GISHUR_REASON_FIT_CONTENT);
        finalize_axis_intrinsic(st, u, false, content_fit, content_min, pad_y, base_fit_reason, &sc->height[u],
                                &sc->min_height[u], &sc->reason_y[u]);
    }
    return GISHUR_OK;
}

static float align_offset(gishur_align align, float container_extent, float content_extent) {
    switch (align) {
    case GISHUR_ALIGN_CENTER:
        return (container_extent - content_extent) * 0.5f;
    case GISHUR_ALIGN_END:
        return container_extent - content_extent;
    case GISHUR_ALIGN_START:
    case GISHUR_ALIGN_STRETCH:
        return 0.0f;
    }
    return 0.0f;
}

static void position_container_children(solve_state *st, uint32_t u) {
    gishur_scratch *sc = &st->ctx->scratch;
    const gishur_decl *d = &st->decls[u];
    float inner_x = sc->pos_x[u] + d->padding.left;
    float inner_y = sc->pos_y[u] + d->padding.top;
    float inner_w = f_max(0.0f, sc->width[u] - axis_pad_of(d, true));
    float inner_h = f_max(0.0f, sc->height[u] - axis_pad_of(d, false));

    float total_main = 0.0f;
    float max_cross = 0.0f;
    uint32_t flow_count = 0U;
    for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
        if (node_is_popover(st, c)) {
            continue;
        }
        flow_count++;
        if (d->axis == GISHUR_AXIS_HORIZONTAL) {
            total_main += sc->width[c];
            max_cross = f_max(max_cross, sc->height[c]);
        } else {
            total_main += sc->height[c];
            max_cross = f_max(max_cross, sc->width[c]);
        }
    }
    if (flow_count > 1U) {
        total_main += d->gap * (float)(flow_count - 1U);
    }

    float scroll_x = 0.0f;
    float scroll_y = 0.0f;
    if (gishur_attach_idx_is_valid(d->attach) &&
        st->dst->attachments[d->attach.value].kind == GISHUR_ATTACH_CLIP_SCROLL) {
        gishur_scroll_attach *sa = &st->dst->attachments[d->attach.value].data.scroll;
        scroll_x = node_clips_axis(st, u, true) ? sa->scroll_x : 0.0f;
        scroll_y = node_clips_axis(st, u, false) ? sa->scroll_y : 0.0f;
        sa->content_width = (d->axis == GISHUR_AXIS_HORIZONTAL) ? total_main : max_cross;
        sa->content_height = (d->axis == GISHUR_AXIS_VERTICAL) ? total_main : max_cross;
        sc->box_flags[u] |= GISHUR_BOX_CLIPPED;
    }

    if (d->algo == GISHUR_ALGO_SLIVER && gishur_attach_idx_is_valid(d->attach) &&
        st->dst->attachments[d->attach.value].kind == GISHUR_ATTACH_SLIVER) {
        gishur_sliver_attach *sv = &st->dst->attachments[d->attach.value].data.sliver;
        gishur_sliver_spec sspec = {
            .total_items = sv->item_count,
            .item_extent = sv->item_extent,
            .viewport_origin = sv->viewport_origin,
            .viewport_extent = (d->axis == GISHUR_AXIS_HORIZONTAL) ? inner_w : inner_h,
            .overscan = sv->overscan,
        };
        gishur_sliver_window win = {0};
        if (gishur_sliver_compute_window(&sspec, &win) == GISHUR_OK) {
            sv->first_item = win.first_item;
            sv->last_item = win.last_item;
            sv->clamped_origin = win.clamped_origin;
            sc->box_flags[u] |= GISHUR_BOX_CLIPPED;
            uint64_t ord = 0U;
            for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
                if (node_is_popover(st, c)) {
                    continue;
                }
                float off = gishur_sliver_item_offset(win.first_item + ord, sv->item_extent, win.clamped_origin);
                if (d->axis == GISHUR_AXIS_HORIZONTAL) {
                    sc->pos_x[c] = inner_x + off;
                    sc->pos_y[c] = inner_y + align_offset(d->cross_align, inner_h, sc->height[c]);
                } else {
                    sc->pos_x[c] = inner_x + align_offset(d->cross_align, inner_w, sc->width[c]);
                    sc->pos_y[c] = inner_y + off;
                }
                ord++;
            }
            return;
        }
    }

    float main_extent = (d->axis == GISHUR_AXIS_HORIZONTAL) ? inner_w : inner_h;
    float cursor = align_offset(d->main_align, main_extent, total_main);
    for (uint32_t c = sc->first_child[u]; c != GISHUR_INVALID_NODE_VALUE; c = sc->next_sibling[c]) {
        if (node_is_popover(st, c)) {
            continue;
        }
        if (d->axis == GISHUR_AXIS_HORIZONTAL) {
            sc->pos_x[c] = inner_x + cursor - scroll_x;
            sc->pos_y[c] = inner_y + align_offset(d->cross_align, inner_h, sc->height[c]) - scroll_y;
            cursor += sc->width[c] + d->gap;
        } else {
            sc->pos_x[c] = inner_x + align_offset(d->cross_align, inner_w, sc->width[c]) - scroll_x;
            sc->pos_y[c] = inner_y + cursor - scroll_y;
            cursor += sc->height[c] + d->gap;
        }
    }
}

static float anchor_factor_x(gishur_anchor_point pt) {
    switch (pt) {
    case GISHUR_ANCHOR_CENTER_TOP:
    case GISHUR_ANCHOR_CENTER_CENTER:
    case GISHUR_ANCHOR_CENTER_BOTTOM:
        return 0.5f;
    case GISHUR_ANCHOR_RIGHT_TOP:
    case GISHUR_ANCHOR_RIGHT_CENTER:
    case GISHUR_ANCHOR_RIGHT_BOTTOM:
        return 1.0f;
    case GISHUR_ANCHOR_LEFT_TOP:
    case GISHUR_ANCHOR_LEFT_CENTER:
    case GISHUR_ANCHOR_LEFT_BOTTOM:
        return 0.0f;
    }
    return 0.0f;
}

static float anchor_factor_y(gishur_anchor_point pt) {
    switch (pt) {
    case GISHUR_ANCHOR_LEFT_CENTER:
    case GISHUR_ANCHOR_CENTER_CENTER:
    case GISHUR_ANCHOR_RIGHT_CENTER:
        return 0.5f;
    case GISHUR_ANCHOR_LEFT_BOTTOM:
    case GISHUR_ANCHOR_CENTER_BOTTOM:
    case GISHUR_ANCHOR_RIGHT_BOTTOM:
        return 1.0f;
    case GISHUR_ANCHOR_LEFT_TOP:
    case GISHUR_ANCHOR_CENTER_TOP:
    case GISHUR_ANCHOR_RIGHT_TOP:
        return 0.0f;
    }
    return 0.0f;
}

static bool try_position_popover(solve_state *st, uint32_t u) {
    gishur_scratch *sc = &st->ctx->scratch;
    const gishur_attach *att = &st->dst->attachments[st->decls[u].attach.value];
    const gishur_popover_attach *pa = &att->data.popover;

    float anchor_x = 0.0f;
    float anchor_y = 0.0f;
    float anchor_w = st->config->viewport_width;
    float anchor_h = st->config->viewport_height;

    if ((pa->placement_flags & GISHUR_POPOVER_ANCHOR_VIEWPORT) == 0U) {
        gishur_node_idx anchor = att->topology.anchor_target;
        if (!gishur_node_idx_is_valid(anchor)) {
            anchor = st->decls[u].parent;
        }
        if (gishur_node_idx_is_valid(anchor)) {
            if (sc->visited[anchor.value] == 0U) {
                return false;
            }
            anchor_x = sc->pos_x[anchor.value];
            anchor_y = sc->pos_y[anchor.value];
            anchor_w = sc->width[anchor.value];
            anchor_h = sc->height[anchor.value];
        }
    }

    float orig_w = sc->width[u];
    float orig_h = sc->height[u];
    float px = anchor_x + anchor_w * anchor_factor_x(pa->target_point) - orig_w * anchor_factor_x(pa->element_point) +
               pa->offset_x - pa->expand_x;
    float py = anchor_y + anchor_h * anchor_factor_y(pa->target_point) - orig_h * anchor_factor_y(pa->element_point) +
               pa->offset_y - pa->expand_y;
    sc->width[u] = f_max(0.0f, orig_w + 2.0f * pa->expand_x);
    sc->height[u] = f_max(0.0f, orig_h + 2.0f * pa->expand_y);

    gishur_node_idx bound = att->topology.collision_boundary;
    if (gishur_node_idx_is_valid(bound) && sc->visited[bound.value] != 0U) {
        float min_x = sc->pos_x[bound.value];
        float min_y = sc->pos_y[bound.value];
        float max_x = f_max(min_x, min_x + sc->width[bound.value] - sc->width[u]);
        float max_y = f_max(min_y, min_y + sc->height[bound.value] - sc->height[u]);
        px = f_min(f_max(px, min_x), max_x);
        py = f_min(f_max(py, min_y), max_y);
    }
    sc->pos_x[u] = px;
    sc->pos_y[u] = py;
    sc->visited[u] = 1U;
    position_container_children(st, u);
    return true;
}

static gishur_status resolve_popovers(solve_state *st) {
    gishur_scratch *sc = &st->ctx->scratch;
    uint32_t pending = 0U;
    for (uint32_t pos = 0U; pos < st->decl_count; pos++) {
        uint32_t u = sc->topo_order[pos];
        gishur_node_idx p = st->decls[u].parent;
        bool parent_pending = gishur_node_idx_is_valid(p) && sc->visited[p.value] == 0U;
        bool deferred = node_is_popover(st, u) || parent_pending;
        sc->visited[u] = deferred ? (uint8_t)0U : (uint8_t)1U;
        if (deferred) {
            pending++;
        }
    }

    while (pending > 0U) {
        if (!eval_tick(st)) {
            return GISHUR_ERR_BUDGET_EXCEEDED;
        }
        bool progressed = false;
        for (uint32_t pos = 0U; pos < st->decl_count; pos++) {
            uint32_t u = sc->topo_order[pos];
            if (sc->visited[u] != 0U) {
                continue;
            }
            if (!node_is_popover(st, u)) {
                gishur_node_idx p = st->decls[u].parent;
                if (gishur_node_idx_is_valid(p) && sc->visited[p.value] == 0U) {
                    continue;
                }
                sc->visited[u] = 1U;
                position_container_children(st, u);
                pending--;
                progressed = true;
                continue;
            }
            if (try_position_popover(st, u)) {
                pending--;
                progressed = true;
            }
        }
        if (!progressed) {
            return GISHUR_ERR_CYCLE;
        }
    }
    return GISHUR_OK;
}

static gishur_status pass_position_and_emit(solve_state *st) {
    gishur_scratch *sc = &st->ctx->scratch;
    for (uint32_t pos = 0U; pos < st->decl_count; pos++) {
        uint32_t u = sc->topo_order[pos];
        if (!gishur_node_idx_is_valid(st->decls[u].parent)) {
            sc->pos_x[u] = 0.0f;
            sc->pos_y[u] = 0.0f;
        }
        if (!node_is_popover(st, u)) {
            position_container_children(st, u);
        }
    }

    gishur_status status = resolve_popovers(st);
    if (status != GISHUR_OK) {
        return status;
    }

    for (uint32_t i = 0U; i < st->decl_count; i++) {
        const gishur_decl *d = &st->decls[i];
        uint32_t flags = sc->box_flags[i];
        if (gishur_attach_idx_is_valid(d->attach)) {
            flags |= GISHUR_BOX_HAS_ATTACH;
        }
        if ((d->flags & GISHUR_DECL_CLIP) != 0U) {
            flags |= GISHUR_BOX_CLIPPED;
        }
        st->dst->boxes[i] = (gishur_box){
            .x = sc->pos_x[i],
            .y = sc->pos_y[i],
            .width = sc->width[i],
            .height = sc->height[i],
            .attach = d->attach,
            .flags = flags,
        };
        st->dst->reasons[i] = (gishur_reasons){
            .x = sc->reason_x[i],
            .y = sc->reason_y[i],
        };
        st->dst->ids[i] = d->id;
    }
    return GISHUR_OK;
}

gishur_status gishur_internal_solve_tree(gishur_ctx *ctx, const gishur_solve_config *config, const gishur_decl *decls,
                                         uint32_t decl_count, const gishur_attach *attachments, uint32_t attach_count,
                                         gishur_output_slot *dst_slot) {
    solve_state st = {
        .ctx = ctx,
        .config = config,
        .decls = decls,
        .decl_count = decl_count,
        .attachments = attachments,
        .attach_count = attach_count,
        .dst = dst_slot,
        .eval_count = 0U,
        .text_calls = 0U,
    };

    gishur_status status = validate_inputs(&st);
    if (status != GISHUR_OK) {
        return status;
    }

    dst_slot->viewport_width = config->viewport_width;
    dst_slot->viewport_height = config->viewport_height;
    dst_slot->mode_flags = config->mode_flags;
    dst_slot->node_count = decl_count;
    dst_slot->attach_count = attach_count;
    dst_slot->paragraph_count = 0U;

    if (attach_count > 0U) {
        SUHUSH_SYM(copy)(dst_slot->attachments, attachments, (size_t)attach_count * sizeof *attachments);
    }
    if (decl_count == 0U) {
        return GISHUR_OK;
    }

    status = validate_attachments(&st);
    if (status == GISHUR_OK) {
        status = build_topology(&st);
    }
    if (status == GISHUR_OK) {
        status = pass_intrinsic_width(&st);
    }
    if (status == GISHUR_OK) {
        status = pass_finalize_axis(&st, true);
    }
    if (status == GISHUR_OK) {
        status = pass_intrinsic_height(&st);
    }
    if (status == GISHUR_OK) {
        status = pass_finalize_axis(&st, false);
    }
    if (status == GISHUR_OK) {
        status = pass_position_and_emit(&st);
    }
    return status;
}
