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
bool parse_command(const char *p, struct command *out) {
    struct command c = {0};
    if (!literal(&p, "{\"v\":1,\"epoch\":") || !number(&p, &c.epoch)
        || !literal(&p, ",\"op\":\"")) return false;
    if (literal(&p, "text\"")) c.op = OP_TEXT;
    else if (literal(&p, "key\"")) c.op = OP_KEY;
    else if (literal(&p, "preedit\"")) c.op = OP_PREEDIT;
    else if (literal(&p, "delete\"")) c.op = OP_DELETE;
    else return false;
    if (c.op == OP_DELETE) {
        if (!literal(&p, ",\"serial\":") || !number(&p, &c.serial)
            || !literal(&p, ",\"before\":") || !number(&p, &c.before)
            || !literal(&p, ",\"after\":") || !number(&p, &c.after)
            || c.before > 4000 || c.after > 4000) return false;
    } else {
        if (!literal(&p, ",\"hex\":\"") || !hex_text(&p, c.text)
            || !literal(&p, ",\"mods\":") || !number(&p, &c.mods)
            || c.mods > 3 || (c.op == OP_PREEDIT && c.mods)
            || (c.op != OP_PREEDIT && !c.text[0])) return false;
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
void ime_surrounding(struct context *c, const char *text, uint32_t cursor, uint32_t anchor) {
    c->surrounding = false;
    c->length = c->cursor = c->anchor = 0;
    memset(c->boundary, 0, sizeof(c->boundary));
    if (!text) return;
    size_t n = strlen(text);
    if (n > 4000 || cursor > n || anchor > n) return;
    const char *p = text;
    c->boundary[0] = 1;
    while (*p) {
        uint32_t value;
        if (!utf8_next(&p, &value)) return;
        size_t offset = (size_t)(p - text);
        c->boundary[offset / 8] |= (unsigned char)(1u << (offset % 8));
    }
    if (!boundary_at(c, cursor) || !boundary_at(c, anchor)) return;
    c->surrounding = true;
    c->length = (uint32_t)n; c->cursor = cursor; c->anchor = anchor;
}
void ime_done(struct ime_state *s) {
    s->serial++;
    if (s->changed) s->epoch++;
    if (ime_sensitive(&s->pending)) {
        s->pending.surrounding = false;
        s->pending.length = s->pending.cursor = s->pending.anchor = 0;
        memset(s->pending.boundary, 0, sizeof(s->pending.boundary));
    }
    s->current = s->pending;
    s->changed = false;
    /* The XML defines surrounding_text pending state as reset after done. */
    s->pending.surrounding = false;
    s->pending.length = s->pending.cursor = s->pending.anchor = 0;
    memset(s->pending.boundary, 0, sizeof(s->pending.boundary));
}
bool ime_sensitive(const struct context *c) {
    return c->purpose == 8 || c->purpose == 9 || (c->hint & 0xc0) != 0;
}
bool ime_accept(const struct ime_state *s, const struct command *c) {
    if (s->changed || c->epoch != s->epoch) return false;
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
