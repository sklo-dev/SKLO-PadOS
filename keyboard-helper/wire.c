/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "wire.h"
#include <string.h>

static bool literal(const char **p, const char *s) {
    size_t n = strlen(s);
    if (strncmp(*p, s, n)) return false;
    *p += n;
    return true;
}
static bool number(const char **p, uint32_t *out) {
    const char *q = *p;
    uint32_t n = 0;
    if (*q < '0' || *q > '9') return false;
    if (*q == '0' && q[1] >= '0' && q[1] <= '9') return false;
    do {
        unsigned digit = (unsigned)(*q - '0');
        if (n > (UINT32_MAX - digit) / 10) return false;
        n = n * 10 + digit;
        q++;
    } while (*q >= '0' && *q <= '9');
    *out = n;
    *p = q;
    return true;
}
static bool timestamp(const char **p, uint64_t *out) {
    const char *q = *p;
    uint64_t n = 0;
    if (*q < '1' || *q > '9') return false;
    do {
        unsigned digit = (unsigned)(*q - '0');
        if (n > (INT64_MAX - (uint64_t)digit) / 10) return false;
        n = n * 10 + digit;
        q++;
    } while (*q >= '0' && *q <= '9');
    *out = n;
    *p = q;
    return true;
}
static int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}
bool utf8_next(const char **text, uint32_t *value) {
    const unsigned char *p = (const unsigned char *)*text;
    uint32_t v = *p++;
    unsigned tails = 0;
    uint32_t minimum = 0;
    if (!v) return false;
    if (v >= 0xc2 && v <= 0xdf) { v &= 0x1f; tails = 1; minimum = 0x80; }
    else if (v >= 0xe0 && v <= 0xef) { v &= 0x0f; tails = 2; minimum = 0x800; }
    else if (v >= 0xf0 && v <= 0xf4) { v &= 0x07; tails = 3; minimum = 0x10000; }
    else if (v >= 0x80) return false;
    for (unsigned i = 0; i < tails; ++i) {
        if ((*p & 0xc0) != 0x80) return false;
        v = (v << 6) | (*p++ & 0x3f);
    }
    if (v < minimum || v > 0x10ffff || (v >= 0xd800 && v <= 0xdfff)) return false;
    *text = (const char *)p;
    *value = v;
    return true;
}
static bool hex_text(const char **p, char *out) {
    size_t n = 0;
    while (**p != '"') {
        int a = hex_digit(**p);
        if (a < 0 || n == SKLO_TEXT_MAX) return false;
        (*p)++;
        int b = hex_digit(**p);
        if (b < 0) return false;
        (*p)++;
        int byte = a * 16 + b;
        if (!byte) return false;
        out[n++] = (char)byte;
    }
    (*p)++;
    out[n] = 0;
    const char *q = out;
    while (*q) {
        uint32_t v;
        if (!utf8_next(&q, &v) || v < 0x20 || (v >= 0x7f && v < 0xa0)) return false;
    }
    return true;
}
/* Canonical JSON subset: exact field order, lowercase hex for text. No generic
 * parser, no string interpolation or shell evaluation, no extra runtime lib. */
static bool parse_focus(const char **p, struct focus *f) {
    char app[SKLO_TEXT_MAX + 1];
    if (!literal(p, ",\"generation\":") || !number(p, &f->generation)
        || !f->generation || !literal(p, ",\"con\":") || !number(p, &f->con)
        || !literal(p, ",\"pid\":") || !number(p, &f->pid)
        || !literal(p, ",\"app\":\"") || !hex_text(p, app)
        || strlen(app) >= sizeof(f->app)) return false;
    if (!f->con && (f->pid || app[0])) return false;
    memcpy(f->app, app, strlen(app)+1);
    return true;
}
bool focus_equal(const struct focus *a, const struct focus *b) {
    return a->generation == b->generation && a->con == b->con
        && a->pid == b->pid && !strcmp(a->app, b->app);
}
bool focus_update(struct focus *current, const struct focus *next) {
    if (next->generation <= current->generation) return false;
    *current = *next;
    return true;
}
static bool vertical(const char *key) {
    return !strcmp(key, "↑") || !strcmp(key, "↓");
}
static bool arrow(const char *key) {
    return vertical(key) || !strcmp(key, "←") || !strcmp(key, "→");
}
bool parse_command(const char *p, struct command *out) {
    struct command c = {.repeat = 1};
    uint32_t active = 0;
    if (!literal(&p, "{\"v\":3,\"op\":\"")) return false;
    if (literal(&p, "focus\"")) {
        c.op = OP_FOCUS;
        if (!parse_focus(&p, &c.focus)) return false;
    } else {
        if (literal(&p, "allow\"")) c.op = OP_ALLOW;
        else if (literal(&p, "text\"")) c.op = OP_TEXT;
        else if (literal(&p, "key\"")) c.op = OP_KEY;
        else if (literal(&p, "preedit\"")) c.op = OP_PREEDIT;
        else if (literal(&p, "delete\"")) c.op = OP_DELETE;
        else return false;
        if (!literal(&p, ",\"ticket\":") || !number(&p, &c.ticket) || !c.ticket
            || !literal(&p, ",\"epoch\":") || !number(&p, &c.epoch)
            || !literal(&p, ",\"serial\":") || !number(&p, &c.serial)
            || !literal(&p, ",\"active\":") || !number(&p, &active) || active > 1
            || !parse_focus(&p, &c.focus) || !c.focus.con) return false;
        c.active = active != 0;
        if (c.op == OP_DELETE) {
            if (!literal(&p, ",\"before\":") || !number(&p, &c.before)
                || !literal(&p, ",\"after\":") || !number(&p, &c.after)
                || c.before > 4000 || c.after > 4000) return false;
        } else if (c.op == OP_ALLOW) {
            if (!literal(&p, ",\"checked_ns\":") || !timestamp(&p, &c.checked_ns)) return false;
        } else {
            if (!literal(&p, ",\"hex\":\"") || !hex_text(&p, c.text)
                || !literal(&p, ",\"mods\":") || !number(&p, &c.mods)
                || c.mods > 3 || (c.op == OP_PREEDIT && c.mods)
                || (c.op != OP_PREEDIT && !c.text[0])) return false;
            if (literal(&p, ",\"repeat\":")) {
                if (c.op != OP_KEY || c.mods || !arrow(c.text)
                    || !number(&p, &c.repeat) || !c.repeat || c.repeat > 32) return false;
            }
        }
    }
    if (strcmp(p, "}")) return false;
    *out = c;
    return true;
}
/* Line limit includes LF; embedded NUL, CR and non-ASCII wire bytes fail. */
int frame_byte(struct frame *f, unsigned char byte) {
    if (byte == '\n') {
        f->data[f->used] = 0;
        f->used = 0;
        return 1;
    }
    if (byte < 0x20 || byte > 0x7e || f->used == SKLO_LINE_MAX - 1) return -1;
    f->data[f->used++] = (char)byte;
    return 0;
}
void ime_activate(struct ime_state *s) {
    s->pending = (struct context){.active = true};
    s->changed = true;
}
void ime_deactivate(struct ime_state *s) {
    s->pending = (struct context){0};
    s->changed = true;
}
static bool boundary_at(const struct context *c, uint32_t offset) {
    return offset <= 4000 && (c->boundary[offset / 8] & (1u << (offset % 8)));
}
void ime_invalidate_surrounding(struct context *c) {
    c->surrounding = false;
    c->length = c->cursor = c->anchor = c->backspace_bytes = 0;
    memset(c->boundary, 0, sizeof(c->boundary));
}
/* Conservative set of single-code-point letters/characters on our layouts.
 * Leave combining sequences, emoji, controls and other complex scripts
 * to the application's normal Backspace grapheme/selection semantics. */
static bool simple_character(uint32_t v) {
    return (v >= 0x20 && v <= 0x7e) || (v >= 0xc0 && v <= 0xff)
        || (v >= 0x410 && v <= 0x44f)
        || v == 0x401 || v == 0x451 || v == 0x404 || v == 0x454
        || v == 0x406 || v == 0x456 || v == 0x407 || v == 0x457
        || v == 0x490 || v == 0x491;
}
void ime_surrounding(struct context *c, const char *text, uint32_t cursor, uint32_t anchor) {
    ime_invalidate_surrounding(c);
    if (!text) return;
    size_t n = strlen(text);
    if (n > 4000 || cursor > n || anchor > n) return;
    const char *p = text;
    uint32_t previous_bytes = 0;
    bool previous_simple = true, left_simple = false, right_simple = cursor == n;
    c->boundary[0] = 1;
    while (*p) {
        size_t begin = (size_t)(p - text);
        uint32_t value;
        if (!utf8_next(&p, &value)) return;
        size_t offset = (size_t)(p - text);
        bool simple = simple_character(value);
        if (offset == cursor) {
            previous_bytes = (uint32_t)(offset - begin);
            left_simple = simple && previous_simple;
        }
        if (begin == cursor) right_simple = simple;
        previous_simple = simple;
        c->boundary[offset / 8] |= (unsigned char)(1u << (offset % 8));
    }
    if (!boundary_at(c, cursor) || !boundary_at(c, anchor)) return;
    c->surrounding = true;
    c->length = (uint32_t)n; c->cursor = cursor; c->anchor = anchor;
    if (cursor == anchor && left_simple && right_simple)
        c->backspace_bytes = previous_bytes;
}
void ime_done(struct ime_state *s) {
    s->serial++;
    if (s->changed) s->epoch++;
    if (ime_sensitive(&s->pending)) {
        ime_invalidate_surrounding(&s->pending);
    }
    s->current = s->pending;
    if (s->current.active)
        s->inactive_blocked = ime_sensitive(&s->current) || s->current.purpose == 13;
    s->changed = false;
    /* The XML defines surrounding_text pending state as reset after done. */
    ime_invalidate_surrounding(&s->pending);
}
bool ime_sensitive(const struct context *c) {
    return c->purpose == 8 || c->purpose == 9 || (c->hint & 0xc0) != 0;
}
bool ime_accept(const struct ime_state *s, const struct command *c, const struct focus *focus) {
    if (s->changed || c->epoch != s->epoch || c->serial != s->serial
        || c->active != s->current.active || !focus->con || !focus_equal(focus, &c->focus)
        || c->op == OP_FOCUS || c->op == OP_ALLOW) return false;
    if (c->op == OP_KEY && ime_sensitive(&s->current) && vertical(c->text)) return false;
    if (!s->current.active)
        return !s->inactive_blocked && strcmp(focus->app, "qterminal")
            && !c->mods && (c->op == OP_TEXT || c->op == OP_KEY);
    if (c->mods && s->current.purpose != 13) return false;
    if (c->op == OP_PREEDIT)
        return s->current.active && !ime_sensitive(&s->current);
    if (c->op == OP_DELETE)
        return s->current.active && !ime_sensitive(&s->current)
            && c->serial == s->serial && s->current.surrounding && c->before <= s->current.cursor
            && c->after <= s->current.length - s->current.cursor
            && s->current.anchor == s->current.cursor
            && boundary_at(&s->current, s->current.cursor - c->before)
            && boundary_at(&s->current, s->current.cursor + c->after);
    return true;
}


uint32_t ime_backspace_bytes(const struct ime_state *s, const struct command *c, const struct focus *focus) {
    const struct context *ctx = &s->current;
    if (c->op != OP_KEY || c->mods || strcmp(c->text, "Backspace")
            || !ime_accept(s, c, focus) || !ctx->active || ime_sensitive(ctx)
            || ctx->purpose == 13 || !ctx->surrounding
            || ctx->anchor != ctx->cursor || !ctx->backspace_bytes
            || ctx->backspace_bytes > ctx->cursor
            || !boundary_at(ctx, ctx->cursor - ctx->backspace_bytes))
        return 0;
    return ctx->backspace_bytes;
}
