# SPDX-License-Identifier: GPL-2.0-or-later
CC ?= cc
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
CPPFLAGS += -D_GNU_SOURCE -Ibuild
CFLAGS ?= -O2
CFLAGS += -std=c11 -Wall -Wextra -Werror
WAYLAND_CFLAGS ?= $(shell $(PKG_CONFIG) --cflags wayland-client xkbcommon)
WAYLAND_LIBS ?= $(shell $(PKG_CONFIG) --libs wayland-client xkbcommon)
PROTOCOLS := input-method-unstable-v2 virtual-keyboard-unstable-v1
HEADERS := $(addprefix build/,$(addsuffix -client.h,$(PROTOCOLS)))
SOURCES := $(addprefix build/,$(addsuffix -protocol.c,$(PROTOCOLS)))
.PHONY: all test clean
all: build/sklo-keyboard-helper
build:
	mkdir -p $@
build/%-client.h: protocol/%.xml | build
	$(WAYLAND_SCANNER) client-header $< $@
build/%-protocol.c: protocol/%.xml | build
	$(WAYLAND_SCANNER) private-code $< $@
build/sklo-keyboard-helper: sklo-keyboard-helper.c wire.c keymap.c wire.h keymap.h $(HEADERS) $(SOURCES)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WAYLAND_CFLAGS) $(LDFLAGS) sklo-keyboard-helper.c wire.c keymap.c $(SOURCES) $(WAYLAND_LIBS) -o $@
build/test-wire: test-wire.c wire.c keymap.c wire.h keymap.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WAYLAND_CFLAGS) $(LDFLAGS) test-wire.c wire.c keymap.c $(WAYLAND_LIBS) -o $@
build/test-helper: test-helper.c sklo-keyboard-helper.c wire.c keymap.c wire.h keymap.h $(HEADERS) $(SOURCES)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WAYLAND_CFLAGS) $(LDFLAGS) test-helper.c wire.c keymap.c $(SOURCES) $(WAYLAND_LIBS) -o $@
test: all build/test-wire build/test-helper
	./build/test-wire
	./build/test-helper
clean:
	rm -rf build
