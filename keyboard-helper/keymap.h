/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef SKLO_KEYMAP_H
#define SKLO_KEYMAP_H
#include <stdint.h>
#include <xkbcommon/xkbcommon.h>
struct xkb_keymap *sklo_keymap(struct xkb_context *ctx);
uint32_t sklo_text_code(uint32_t value);
uint32_t sklo_special_code(const char *name);
uint32_t sklo_modifiers(struct xkb_keymap *map, uint32_t mods);
#endif
