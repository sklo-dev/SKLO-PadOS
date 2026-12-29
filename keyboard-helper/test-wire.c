/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "wire.h"
#include "keymap.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <xkbcommon/xkbcommon-keysyms.h>
#include <linux/input-event-codes.h>
#define HEADER "{\"v\":3,\"op\":\"text\",\"ticket\":1,\"epoch\":2,\"serial\":3,\"active\":1,\"generation\":4,\"con\":9,\"pid\":42,\"app\":\"61\","
#define KEY_HEADER "{\"v\":3,\"op\":\"key\",\"ticket\":1,\"epoch\":2,\"serial\":3,\"active\":1,\"generation\":4,\"con\":9,\"pid\":42,\"app\":\"61\","
int main(void) {
    struct command c;
    assert(parse_command(HEADER "\"hex\":\"d197\",\"mods\":0}", &c));
    assert(c.epoch == 2 && c.serial == 3 && c.active && c.op == OP_TEXT && !strcmp(c.text, "ї"));
    assert(c.focus.generation == 4 && c.focus.con == 9 && c.focus.pid == 42 && !strcmp(c.focus.app, "a"));
    assert(parse_command("{\"v\":3,\"op\":\"allow\",\"ticket\":1,\"epoch\":2,\"serial\":3,\"active\":1,\"generation\":4,\"con\":9,\"pid\":42,\"app\":\"61\",\"checked_ns\":1234567890123}", &c));
    assert(c.op == OP_ALLOW && c.checked_ns == UINT64_C(1234567890123));
    assert(parse_command(KEY_HEADER "\"hex\":\"e28692\",\"mods\":0,\"repeat\":32}", &c) && c.repeat == 32);
    const char *bad[] = {
        "{\"v\":2,\"op\":\"focus\",\"generation\":1,\"con\":9,\"pid\":42,\"app\":\"61\"}",
        KEY_HEADER "\"hex\":\"e28692\",\"mods\":0,\"repeat\":0}",
        KEY_HEADER "\"hex\":\"e28692\",\"mods\":0,\"repeat\":33}",
        KEY_HEADER "\"hex\":\"e28692\",\"mods\":0,\"repeat\":true}",
        KEY_HEADER "\"hex\":\"e28692\",\"mods\":1,\"repeat\":2}",
        KEY_HEADER "\"hex\":\"456e746572\",\"mods\":0,\"repeat\":2}",
        HEADER "\"hex\":\"e28692\",\"mods\":0,\"repeat\":2}",

        "", "{}", "{\"v\":1,\"epoch\":2,\"op\":\"text\",\"hex\":\"61\",\"mods\":0}",
        HEADER "\"hex\":\"c080\",\"mods\":0}", HEADER "\"hex\":\"00\",\"mods\":0}",
        HEADER "\"hex\":\"0a\",\"mods\":0}", HEADER "\"hex\":\"d1\",\"mods\":0}",
        HEADER "\"hex\":\"a\",\"mods\":0}", HEADER "\"hex\":\"61\",\"mods\":4}",
        HEADER "\"hex\":\"61\",\"mods\":0,\"x\":0}",
        "{\"v\":3,\"op\":\"focus\",\"generation\":0,\"con\":9,\"pid\":42,\"app\":\"61\"}",
        "{\"v\":3,\"op\":\"focus\",\"generation\":1,\"con\":0,\"pid\":42,\"app\":\"61\"}",
        "{\"v\":3,\"op\":\"focus\",\"generation\":4294967296,\"con\":0,\"pid\":0,\"app\":\"\"}",
        "{\"v\":3,\"op\":\"focus\",\"generation\":01,\"con\":0,\"pid\":0,\"app\":\"\"}",
        "{\"v\":3,\"op\":\"text\",\"ticket\":1,\"epoch\":1,\"serial\":1,\"active\":2,\"generation\":4,\"con\":9,\"pid\":42,\"app\":\"61\",\"hex\":\"61\",\"mods\":0}",
        "{\"v\":3,\"op\":\"delete\",\"ticket\":1,\"epoch\":1,\"serial\":1,\"active\":1,\"generation\":4,\"con\":9,\"pid\":42,\"app\":\"61\",\"before\":4001,\"after\":0}",
    };
    for (size_t i = 0; i < sizeof(bad)/sizeof(*bad); ++i) assert(!parse_command(bad[i], &c));
    assert(parse_command("{\"v\":3,\"op\":\"focus\",\"generation\":1,\"con\":9,\"pid\":42,\"app\":\"61\"}", &c));
    struct focus focus = {0};
    assert(focus_update(&focus, &c.focus));
    assert(!focus_update(&focus, &c.focus)); /* replay */
    struct frame frame = {0};
    for (unsigned i = 0; i < SKLO_LINE_MAX-1; ++i) assert(frame_byte(&frame, 'a') == 0);
    assert(frame_byte(&frame, 'a') < 0);
    assert(frame_byte(&frame, '\n') == 1 && strlen(frame.data) == SKLO_LINE_MAX-1);
    assert(frame_byte(&frame, 0) < 0);
    assert(frame_byte(&frame, '\r') < 0);
    struct ime_state state = {0};
    struct command input = {.op = OP_TEXT, .focus = focus, .text = "a", .ticket = 1};
    assert(ime_accept(&state, &input, &focus)); /* explicitly bound inactive fallback */
    input.focus.con++; assert(!ime_accept(&state, &input, &focus)); input.focus = focus;
    input.focus.generation--; assert(!ime_accept(&state, &input, &focus)); input.focus = focus;
    input.active = true; assert(!ime_accept(&state, &input, &focus)); input.active = false;
    ime_activate(&state);
    assert(!ime_accept(&state, &input, &focus)); /* before done */
    assert(!state.current.active && state.serial == 0);
    ime_done(&state);
    assert(state.current.active && state.serial == 1 && state.epoch == 1);
    input.active = true; input.epoch = state.epoch; input.serial = state.serial;
    assert(ime_accept(&state, &input, &focus));
    ime_done(&state);
    assert(state.serial == 2 && state.epoch == 1);
    assert(!ime_accept(&state, &input, &focus)); /* serial stale even same epoch */
    input.serial = state.serial;
    assert(ime_accept(&state, &input, &focus));
    input.op = OP_KEY; strcpy(input.text, "Backspace");
    assert(ime_accept(&state, &input, &focus));
    input.serial--; assert(!ime_accept(&state, &input, &focus)); input.serial++;
    ime_deactivate(&state);
    assert(!ime_accept(&state, &input, &focus));
    ime_done(&state);
    assert(!state.current.active && state.serial == 3 && state.epoch == 2);
    assert(!ime_accept(&state, &input, &focus));
    ime_activate(&state); state.pending.purpose = 8; ime_done(&state);
    assert(ime_sensitive(&state.current));
    input = (struct command){.op = OP_PREEDIT, .active = true, .epoch = state.epoch,
                            .serial = state.serial, .focus = focus, .text = "a"};
    assert(!ime_accept(&state, &input, &focus));
    ime_deactivate(&state); ime_done(&state);
    input.op = OP_TEXT; input.active = false; input.epoch = state.epoch; input.serial = state.serial;
    assert(!ime_accept(&state, &input, &focus)); /* no downgrade after password */
    ime_activate(&state); state.pending.purpose = 13; ime_done(&state);
    ime_deactivate(&state); ime_done(&state);
    input.epoch = state.epoch; input.serial = state.serial;
    assert(!ime_accept(&state, &input, &focus)); /* no downgrade after terminal */
    ime_activate(&state);
    ime_surrounding(&state.pending, "abcde", 3, 3);
    ime_done(&state);
    c = (struct command){.op = OP_DELETE, .active = true, .epoch = state.epoch,
                         .serial = state.serial, .focus = focus, .before = 1, .after = 2};
    assert(ime_accept(&state, &c, &focus));
    ime_done(&state);
    assert(!ime_accept(&state, &c, &focus));
    ime_surrounding(&state.pending, "аbї", 3, 3);
    ime_done(&state);
    assert(!ime_accept(&state, &c, &focus));
    c.serial = state.serial;
    assert(ime_accept(&state, &c, &focus));
    c.after = 1;
    assert(!ime_accept(&state, &c, &focus));
    struct command back = {.op = OP_KEY, .active = true, .epoch = state.epoch,
                           .serial = state.serial, .focus = focus, .text = "Backspace"};
    assert(ime_backspace_bytes(&state, &back, &focus) == 1);
    ime_surrounding(&state.pending, "aї", 3, 3); ime_done(&state); back.serial = state.serial;
    assert(ime_backspace_bytes(&state, &back, &focus) == 2);
    ime_invalidate_surrounding(&state.current);
    assert(!ime_backspace_bytes(&state, &back, &focus));
    ime_surrounding(&state.pending, "abc", 3, 1); ime_done(&state); back.serial = state.serial;
    assert(!ime_backspace_bytes(&state, &back, &focus));
    ime_surrounding(&state.pending, "á", 3, 3); ime_done(&state); back.serial = state.serial;
    assert(!ime_backspace_bytes(&state, &back, &focus));
    ime_surrounding(&state.pending, "a", 1, 1); ime_done(&state); back.serial = state.serial;
    back.mods = 1; assert(!ime_backspace_bytes(&state, &back, &focus)); back.mods = 0;
    state.current.purpose = 13; assert(!ime_backspace_bytes(&state, &back, &focus));
    state.current.purpose = 8; assert(!ime_backspace_bytes(&state, &back, &focus));
    state.current.purpose = 0; back.epoch--; assert(!ime_backspace_bytes(&state, &back, &focus));
    ime_deactivate(&state); ime_done(&state);
    input.active = false; input.epoch = state.epoch; input.serial = state.serial;
    assert(ime_accept(&state, &input, &focus));
    struct focus new_focus = {.generation=2, .con=10, .pid=43, .app="b"};
    assert(focus_update(&focus, &new_focus));
    assert(!ime_accept(&state, &input, &focus));
    input.focus = focus;
    assert(ime_accept(&state, &input, &focus));
    strcpy(focus.app, "qterminal"); input.focus = focus;
    assert(!ime_accept(&state, &input, &focus));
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
