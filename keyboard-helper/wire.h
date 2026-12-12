/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef SKLO_WIRE_H
#define SKLO_WIRE_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define SKLO_LINE_MAX 4096
#define SKLO_TEXT_MAX 1024
enum operation { OP_TEXT, OP_KEY, OP_DELETE, OP_PREEDIT };
struct command {
    enum operation op;
    uint32_t epoch, serial, mods, before, after;
    char text[SKLO_TEXT_MAX + 1];
};
struct frame {
    char data[SKLO_LINE_MAX];
    size_t used;
};
struct context {
    bool active;
    uint32_t hint, purpose;
    /* Only metadata is retained; not the surrounding string. */
    bool surrounding;
    uint32_t length, cursor, anchor;
    uint32_t backspace_bytes; /* byte count only; no characters retained */
    unsigned char boundary[501];
};
struct ime_state {
    struct context current, pending;
    uint32_t serial, epoch;
    bool changed;
};
bool parse_command(const char *line, struct command *out);
bool utf8_next(const char **text, uint32_t *value);
int frame_byte(struct frame *f, unsigned char byte);
void ime_activate(struct ime_state *s);
void ime_deactivate(struct ime_state *s);
void ime_done(struct ime_state *s);
void ime_surrounding(struct context *c, const char *text, uint32_t cursor, uint32_t anchor);
bool ime_sensitive(const struct context *c);
bool ime_accept(const struct ime_state *s, const struct command *c);
uint32_t ime_backspace_bytes(const struct ime_state *s, const struct command *c);
void ime_invalidate_surrounding(struct context *c);
#endif
