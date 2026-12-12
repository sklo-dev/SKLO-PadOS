/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "wire.h"
#include "keymap.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <xkbcommon/xkbcommon-keysyms.h>
#include <linux/input-event-codes.h>
int main(void) {
    struct command c;
    assert(parse_command("{\"v\":1,\"epoch\":2,\"op\":\"text\",\"hex\":\"d197\",\"mods\":0}", &c));
    assert(c.epoch == 2 && c.op == OP_TEXT && !strcmp(c.text, "ї"));
    const char *bad[] = {
        "", "{}", "{\"v\":1,\"epoch\":4294967296,\"op\":\"key\",\"hex\":\"61\",\"mods\":0}",
        "{\"v\":1,\"epoch\":01,\"op\":\"key\",\"hex\":\"61\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"c080\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"00\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"0a\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"d1\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"a\",\"mods\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"61\",\"mods\":4}",
        "{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"61\",\"mods\":0,\"x\":0}",
        "{\"v\":1,\"epoch\":1,\"op\":\"delete\",\"serial\":1,\"before\":4001,\"after\":0}",
    };
    for (size_t i = 0; i < sizeof(bad)/sizeof(*bad); ++i) assert(!parse_command(bad[i], &c));
    struct frame frame = {0};
    for (unsigned i = 0; i < SKLO_LINE_MAX-1; ++i) assert(frame_byte(&frame, 'a') == 0);
    assert(frame_byte(&frame, 'a') < 0);
    assert(frame_byte(&frame, '\n') == 1 && strlen(frame.data) == SKLO_LINE_MAX-1);
    assert(frame_byte(&frame, 0) < 0);
    assert(frame_byte(&frame, '\r') < 0);
    struct ime_state state = {0};
    ime_activate(&state);
    assert(!state.current.active && state.serial == 0);
    ime_done(&state);
    assert(state.current.active && state.serial == 1 && state.epoch == 1);
    ime_done(&state);
    assert(state.serial == 2 && state.epoch == 1);
    assert(parse_command("{\"v\":1,\"epoch\":1,\"op\":\"text\",\"hex\":\"61\",\"mods\":0}", &c));
    assert(ime_accept(&state, &c));
    ime_deactivate(&state);
    assert(!ime_accept(&state, &c));
    ime_done(&state);
    assert(!state.current.active && state.serial == 3 && state.epoch == 2);
    assert(!ime_accept(&state, &c));
    ime_activate(&state); state.pending.purpose = 8; ime_done(&state);
    assert(ime_sensitive(&state.current));
    assert(parse_command("{\"v\":1,\"epoch\":3,\"op\":\"preedit\",\"hex\":\"61\",\"mods\":0}", &c));
    assert(!ime_accept(&state, &c));
    ime_activate(&state);
    ime_surrounding(&state.pending, "abcde", 3, 3);
    ime_done(&state);
    assert(parse_command("{\"v\":1,\"epoch\":4,\"op\":\"delete\",\"serial\":5,\"before\":1,\"after\":2}", &c));
    assert(ime_accept(&state, &c));
    ime_done(&state);
    assert(!ime_accept(&state, &c));
    ime_surrounding(&state.pending, "аbї", 3, 3);
    ime_done(&state);
    assert(!ime_accept(&state, &c)); /* stale serial in the same context */
    c.serial = state.serial;
    assert(ime_accept(&state, &c));
    c.after = 1;
    assert(!ime_accept(&state, &c)); /* cannot split the two-byte ї */
    struct command back = {.op = OP_KEY, .epoch = state.epoch, .text = "Backspace"};
    assert(ime_backspace_bytes(&state, &back) == 1); /* b before cursor */
    ime_surrounding(&state.pending, "aї", 3, 3); ime_done(&state);
    assert(ime_backspace_bytes(&state, &back) == 2);
    ime_invalidate_surrounding(&state.current);
    assert(!ime_backspace_bytes(&state, &back));
    ime_surrounding(&state.pending, "abc", 3, 1); ime_done(&state);
    assert(!ime_backspace_bytes(&state, &back)); /* selection */
    ime_surrounding(&state.pending, "á", 3, 3); ime_done(&state);
    assert(!ime_backspace_bytes(&state, &back)); /* combining mark */
    ime_surrounding(&state.pending, "a", 1, 1); ime_done(&state);
    back.mods = 1; assert(!ime_backspace_bytes(&state, &back)); back.mods = 0;
    state.current.purpose = 13; assert(!ime_backspace_bytes(&state, &back));
    state.current.purpose = 8; assert(!ime_backspace_bytes(&state, &back));
    state.current.purpose = 0; back.epoch--; assert(!ime_backspace_bytes(&state, &back));
    struct xkb_context *ctx = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    assert(ctx);
    struct xkb_keymap *map = sklo_keymap(ctx);
    assert(map);
    struct xkb_state *keys = xkb_state_new(map);
    assert(keys);
    for (uint32_t v = 0x20; v <= 0x7e; v++)
        assert(xkb_state_key_get_utf32(keys, sklo_text_code(v)) == v);
    for (uint32_t v = 0x410; v <= 0x44f; v++)
        assert(xkb_state_key_get_utf32(keys, sklo_text_code(v)) == v);
    assert(xkb_state_key_get_utf32(keys, sklo_text_code(0x457)) == 0x457);
    assert(xkb_state_key_get_utf32(keys, sklo_text_code(0x491)) == 0x491);
    assert(sklo_special_code("Backspace") == KEY_BACKSPACE + 8);
    assert(sklo_text_code('a') == KEY_A + 8);
    assert(xkb_state_key_get_one_sym(keys, sklo_special_code("Backspace")) == XKB_KEY_BackSpace);
    assert(xkb_state_key_get_one_sym(keys, sklo_special_code("←")) == XKB_KEY_Left);
    assert(sklo_text_code(0x1f600) == 0 && sklo_special_code("unknown") == 0);
    uint32_t ctrl = sklo_modifiers(map, 1), alt = sklo_modifiers(map, 2);
    assert(ctrl && alt && !(ctrl & alt));
    xkb_state_update_mask(keys, ctrl, 0, 0, 0, 0, 0);
    assert(xkb_state_mod_name_is_active(keys, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE));
    xkb_state_unref(keys); xkb_keymap_unref(map); xkb_context_unref(ctx);
    puts("wire/state/keymap tests passed");
    return 0;
}
