/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "keymap.h"
#include <stdio.h>
#include <stdbool.h>
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon-keysyms.h>
/* Each character is a single level. Virtual keyboard uses XKB code - 8.
 * Special and common ASCII keys preserve physical evdev codes; other
 * characters use spare codes in our private keymap. */
static const uint32_t extra[] = {
    0x401,0x451,0x404,0x454,0x406,0x456,0x407,0x457,0x490,0x491,0x2bc,
    0xc4,0xe4,0xd6,0xf6,0xdc,0xfc,0xdf,0x1e9e,0x20ac,0xa3
};
static const struct { const char *name; xkb_keysym_t sym; } special[] = {
    {"Enter", XKB_KEY_Return}, {"Backspace",XKB_KEY_BackSpace},
    {"Esc",XKB_KEY_Escape},{"Tab",XKB_KEY_Tab},{"←",XKB_KEY_Left},
    {"→",XKB_KEY_Right},{"↑",XKB_KEY_Up},{"↓",XKB_KEY_Down},
    {"Home",XKB_KEY_Home},{"End",XKB_KEY_End},{"PageUp",XKB_KEY_Page_Up},
    {"PageDown",XKB_KEY_Page_Down},{"Insert",XKB_KEY_Insert},{"Delete",XKB_KEY_Delete},
    {"F1",XKB_KEY_F1},{"F2",XKB_KEY_F2},{"F3",XKB_KEY_F3},{"F4",XKB_KEY_F4},
    {"F5",XKB_KEY_F5},{"F6",XKB_KEY_F6},{"F7",XKB_KEY_F7},{"F8",XKB_KEY_F8},
    {"F9",XKB_KEY_F9},{"F10",XKB_KEY_F10},{"F11",XKB_KEY_F11},{"F12",XKB_KEY_F12},
    {"Ctrl",XKB_KEY_Control_L},{"Alt",XKB_KEY_Alt_L}
};
#define N_EXTRA (sizeof(extra)/sizeof(extra[0]))
#define N_SPECIAL (sizeof(special)/sizeof(special[0]))
#define N_TEXT (95u + 64u + N_EXTRA)
_Static_assert(N_TEXT + N_SPECIAL <= 247, "XKB keycode range");
static const uint32_t special_codes[] = {
    KEY_ENTER, KEY_BACKSPACE, KEY_ESC, KEY_TAB, KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN,
    KEY_HOME, KEY_END, KEY_PAGEUP, KEY_PAGEDOWN, KEY_INSERT, KEY_DELETE,
    KEY_F1, KEY_F2, KEY_F3, KEY_F4, KEY_F5, KEY_F6, KEY_F7, KEY_F8, KEY_F9, KEY_F10,
    KEY_F11, KEY_F12, KEY_LEFTCTRL, KEY_LEFTALT
};
_Static_assert(sizeof(special_codes)/sizeof(special_codes[0]) == N_SPECIAL, "special table");
static uint32_t codes[N_TEXT];
static xkb_keysym_t symbols[256];
static bool initialized;
static uint32_t value_at(size_t i) {
    if (i < 95) return (uint32_t)i + 0x20;
    if (i < 159) return (uint32_t)i - 95 + 0x410;
    return extra[i - 159];
}
static uint32_t physical(uint32_t v) {
    static const uint32_t letters[] = {KEY_A,KEY_B,KEY_C,KEY_D,KEY_E,KEY_F,KEY_G,KEY_H,
        KEY_I,KEY_J,KEY_K,KEY_L,KEY_M,KEY_N,KEY_O,KEY_P,KEY_Q,KEY_R,KEY_S,KEY_T,
        KEY_U,KEY_V,KEY_W,KEY_X,KEY_Y,KEY_Z};
    static const uint32_t digits[] = {KEY_0,KEY_1,KEY_2,KEY_3,KEY_4,KEY_5,KEY_6,KEY_7,KEY_8,KEY_9};
    if (v >= 'a' && v <= 'z') return letters[v - 'a'];
    if (v >= '0' && v <= '9') return digits[v - '0'];
    switch (v) {
    case ' ': return KEY_SPACE;
    case '-': return KEY_MINUS;
    case '=': return KEY_EQUAL;
    case '[': return KEY_LEFTBRACE;
    case ']': return KEY_RIGHTBRACE;
    case ';': return KEY_SEMICOLON;
    case 39: return KEY_APOSTROPHE;
    case 96: return KEY_GRAVE;
    case 92: return KEY_BACKSLASH;
    case ',': return KEY_COMMA;
    case '.': return KEY_DOT;
    case '/': return KEY_SLASH;
    default: return 0;
    }
}
static void initialize(void) {
    if (initialized) return;
    for (size_t i = 0; i < N_SPECIAL; ++i)
        symbols[special_codes[i] + 8] = special[i].sym;
    for (size_t i = 0; i < N_TEXT; ++i) {
        uint32_t code = physical(value_at(i));
        if (code) {
            codes[i] = code + 8;
            symbols[codes[i]] = xkb_utf32_to_keysym(value_at(i));
        }
    }
    unsigned code = 9;
    for (size_t i = 0; i < N_TEXT; ++i) {
        if (codes[i]) continue;
        while (code < 256 && symbols[code]) code++;
        if (code == 256) abort();
        codes[i] = code;
        symbols[code] = xkb_utf32_to_keysym(value_at(i));
    }
    initialized = true;
}
uint32_t sklo_text_code(uint32_t v) {
    initialize();
    for (size_t i = 0; i < N_TEXT; ++i)
        if (value_at(i) == v) return codes[i];
    return 0;
}
uint32_t sklo_special_code(const char *name) {
    for (size_t i = 0; i < N_SPECIAL; ++i)
        if (!strcmp(name, special[i].name)) return special_codes[i] + 8;
    return 0;
}
struct xkb_keymap *sklo_keymap(struct xkb_context *ctx) {
    initialize();
    char *text = NULL;
    size_t size = 0;
    FILE *f = open_memstream(&text, &size);
    if (!f) return NULL;
    fputs("xkb_keymap { xkb_keycodes \"sklo\" { minimum=8; maximum=255;\n", f);
    for (unsigned code = 9; code < 256; ++code)
        if (symbols[code]) fprintf(f, "<K%03u> = %u;\n", code, code);
    fputs("}; xkb_types \"sklo\" { type \"ONE_LEVEL\" { modifiers=None; map[None]=Level1; level_name[Level1]=\"Any\"; }; };"
          "xkb_compatibility \"sklo\" { interpret Any+AnyOf(all) { action=SetMods(modifiers=modMapMods); }; };"
          "xkb_symbols \"sklo\" { name[Group1]=\"SKLO\";\n", f);
    for (unsigned code = 9; code < 256; ++code)
        if (symbols[code]) fprintf(f, "key <K%03u> { type=\"ONE_LEVEL\", [ 0x%08x ] };\n", code, symbols[code]);
    fprintf(f, "modifier_map Control { <K%03u> }; modifier_map Mod1 { <K%03u> }; }; };\n",
            sklo_special_code("Ctrl"), sklo_special_code("Alt"));
    if (fclose(f)) { free(text); return NULL; }
    struct xkb_keymap *map = xkb_keymap_new_from_string(ctx, text, XKB_KEYMAP_FORMAT_TEXT_V1,
                                                     XKB_KEYMAP_COMPILE_NO_FLAGS);
    free(text);
    return map;
}
uint32_t sklo_modifiers(struct xkb_keymap *map, uint32_t mods) {
    uint32_t result = 0;
    xkb_mod_index_t index;
    if (mods & 1) {
        index = xkb_keymap_mod_get_index(map, XKB_MOD_NAME_CTRL);
        if (index < 32) result |= UINT32_C(1) << index;
    }
    if (mods & 2) {
        index = xkb_keymap_mod_get_index(map, XKB_MOD_NAME_ALT);
        if (index < 32) result |= UINT32_C(1) << index;
    }
    return result;
}
