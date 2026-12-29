/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include "input-method-unstable-v2-client.h"
#include "virtual-keyboard-unstable-v1-client.h"
#include "wire.h"
#include "keymap.h"

struct helper {
    int ipc, status;
    bool ready;
    struct wl_display *display;
    struct wl_registry *registry;
    struct wl_seat *seat;
    uint32_t seat_id, im_id, vk_id;
    bool multiple_seats;
    struct zwp_input_method_manager_v2 *im_manager;
    struct zwp_virtual_keyboard_manager_v1 *vk_manager;
    struct zwp_input_method_v2 *im;
    struct zwp_virtual_keyboard_v1 *vk;
    struct xkb_keymap *keymap;
    struct ime_state state;
    uint64_t activation_ns;
    struct frame frame;
    struct focus focus;
    struct command pending;
    uint32_t last_ticket;
    uint64_t deadline_ns, checked_ns;
    bool waiting, authorized;
};
/* Do not let libwayland/xkb diagnostics accidentally print client payloads. */
static void quiet_wayland(const char *fmt, va_list args) { (void)fmt; (void)args; }
static void quiet_xkb(struct xkb_context *ctx, enum xkb_log_level level,
                      const char *fmt, va_list args) {
    (void)ctx; (void)level; (void)fmt; (void)args;
}
static bool send_line(struct helper *h, const char *line) {
    size_t n = strlen(line);
    if (n > SKLO_LINE_MAX || send(h->ipc, line, n, MSG_NOSIGNAL) != (ssize_t)n) {
        h->status = 3;
        return false;
    }
    return true;
}
static void state_line(struct helper *h) {
    if (!h->ready || h->status) return;
    const struct context *c = &h->state.current;
    bool surrounding = c->active && c->surrounding && !ime_sensitive(c);
    char line[320];
    int n = snprintf(line, sizeof(line),
        "{\"v\":3,\"type\":\"state\",\"serial\":%u,\"epoch\":%u,\"active\":%s,"
        "\"purpose\":%u,\"hint\":%u,\"surrounding\":%s,\"length\":%u,\"cursor\":%u,\"anchor\":%u,\"activation_ns\":%llu}\n",
        h->state.serial, h->state.epoch, c->active ? "true" : "false",
        c->purpose, c->hint, surrounding ? "true" : "false",
        surrounding ? c->length : 0, surrounding ? c->cursor : 0, surrounding ? c->anchor : 0,
        (unsigned long long)(c->active ? h->activation_ns : 0));
    if (n < 0 || (size_t)n >= sizeof(line)) h->status = 3;
    else (void)send_line(h, line);
}
static void clear_pending(struct helper *h) {
    explicit_bzero(&h->pending, sizeof(h->pending));
    h->waiting = h->authorized = false;
    h->deadline_ns = h->checked_ns = 0;
}
static void activate(void *data, struct zwp_input_method_v2 *im) {
    (void)im;
    struct helper *h = data;
    struct timespec ts;
    h->activation_ns = clock_gettime(CLOCK_BOOTTIME, &ts) == 0
        ? (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec : 0;
    clear_pending(h);
    ime_activate(&h->state);
}
static void deactivate(void *data, struct zwp_input_method_v2 *im) {
    (void)im;
    struct helper *h = data;
    h->activation_ns = 0;
    clear_pending(h);
    ime_deactivate(&h->state);
}
static void surrounding(void *data, struct zwp_input_method_v2 *im,
                        const char *text, uint32_t cursor, uint32_t anchor) {
    (void)im;
    struct context *c = &((struct helper *)data)->state.pending;
    ime_surrounding(c, text, cursor, anchor);
}
static void change_cause(void *data, struct zwp_input_method_v2 *im, uint32_t cause) {
    (void)data; (void)im; (void)cause;
}
static void content_type(void *data, struct zwp_input_method_v2 *im,
                         uint32_t hint, uint32_t purpose) {
    (void)im;
    struct context *c = &((struct helper *)data)->state.pending;
    c->hint = hint; c->purpose = purpose;
}
static void done(void *data, struct zwp_input_method_v2 *im) {
    (void)im;
    struct helper *h = data;
    clear_pending(h);
    ime_done(&h->state);
    state_line(h);
}
static void unavailable(void *data, struct zwp_input_method_v2 *im) {
    (void)im; ((struct helper *)data)->status = 42;
}
static const struct zwp_input_method_v2_listener im_listener = {
    .activate = activate, .deactivate = deactivate, .surrounding_text = surrounding,
    .text_change_cause = change_cause, .content_type = content_type, .done = done,
    .unavailable = unavailable
};
static void capabilities(void *data, struct wl_seat *seat, uint32_t caps) {
    (void)data; (void)seat; (void)caps;
}
static void seat_name(void *data, struct wl_seat *seat, const char *name) {
    (void)data; (void)seat; (void)name;
}
static const struct wl_seat_listener seat_listener = {
    .capabilities = capabilities, .name = seat_name
};
static void global(void *data, struct wl_registry *registry, uint32_t id,
                   const char *interface, uint32_t version) {
    struct helper *h = data;
    if (version < 1) return;
    if (!strcmp(interface, wl_seat_interface.name)) {
        if (h->seat) { h->multiple_seats = true; return; }
        h->seat = wl_registry_bind(registry, id, &wl_seat_interface, 1);
        h->seat_id = id;
        if (!h->seat || wl_seat_add_listener(h->seat, &seat_listener, h)) h->status = 4;
    } else if (!strcmp(interface, zwp_input_method_manager_v2_interface.name) && !h->im_manager) {
        h->im_manager = wl_registry_bind(registry, id, &zwp_input_method_manager_v2_interface, 1);
        h->im_id = id;
    } else if (!strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name) && !h->vk_manager) {
        h->vk_manager = wl_registry_bind(registry, id, &zwp_virtual_keyboard_manager_v1_interface, 1);
        h->vk_id = id;
    }
}
static void global_remove(void *data, struct wl_registry *registry, uint32_t id) {
    (void)registry;
    struct helper *h = data;
    if (id == h->seat_id || id == h->im_id || id == h->vk_id) h->status = 4;
}
static const struct wl_registry_listener registry_listener = {
    .global = global, .global_remove = global_remove
};
static bool install_keymap(struct helper *h) {
    struct xkb_context *ctx = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    if (!ctx) return false;
    xkb_context_set_log_fn(ctx, quiet_xkb);
    h->keymap = sklo_keymap(ctx);
    xkb_context_unref(ctx);
    if (!h->keymap) return false;
    char *text = xkb_keymap_get_as_string(h->keymap, XKB_KEYMAP_FORMAT_TEXT_V1);
    if (!text) return false;
    size_t length = strlen(text) + 1;
    int fd = memfd_create("sklo-keymap", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    bool ok = false;
    if (fd >= 0 && length <= UINT32_MAX) {
        size_t used = 0;
        while (used < length) {
            ssize_t n = write(fd, text + used, length - used);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) break;
            used += (size_t)n;
        }
        if (used == length && lseek(fd, 0, SEEK_SET) == 0 &&
            fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE | F_SEAL_SEAL) == 0) {
            zwp_virtual_keyboard_v1_keymap(h->vk, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)length);
            ok = true;
        }
    }
    if (fd >= 0) close(fd);
    free(text);
    return ok;
}
static uint32_t millis(void) {
    struct timespec ts = {0};
    (void)clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)((uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000);
}
static void virtual_key(struct helper *h, uint32_t code, uint32_t mods) {
    uint32_t mask = sklo_modifiers(h->keymap, mods);
    if (mask) zwp_virtual_keyboard_v1_modifiers(h->vk, mask, 0, 0, 0);
    uint32_t now = millis();
    zwp_virtual_keyboard_v1_key(h->vk, now, code - 8, WL_KEYBOARD_KEY_STATE_PRESSED);
    zwp_virtual_keyboard_v1_key(h->vk, now, code - 8, WL_KEYBOARD_KEY_STATE_RELEASED);
    if (mask) zwp_virtual_keyboard_v1_modifiers(h->vk, 0, 0, 0, 0);
}
static bool execute(struct helper *h, const struct command *c) {
    if (!ime_accept(&h->state, c, &h->focus)) return false;
    if (c->op == OP_KEY) {
        uint32_t code = sklo_special_code(c->text);
        if (!code || !strcmp(c->text, "Ctrl") || !strcmp(c->text, "Alt")) return false;
        uint32_t before = ime_backspace_bytes(&h->state, c, &h->focus);
        if (before) {
            zwp_input_method_v2_delete_surrounding_text(h->im, before, 0);
            zwp_input_method_v2_commit(h->im, h->state.serial);
        } else {
            virtual_key(h, code, c->mods);
        }
    } else if (c->op == OP_TEXT && (!h->state.current.active || c->mods ||
                                   h->state.current.purpose == 13)) {
        /* Validate the entire string before sending a single virtual key. */
        const char *p = c->text;
        uint32_t codes[SKLO_TEXT_MAX], v;
        size_t n = 0;
        while (*p) {
            if (!utf8_next(&p, &v) || !(codes[n] = sklo_text_code(v))) return false;
            n++;
        }
        if (c->mods && n != 1) return false;
        for (size_t i = 0; i < n; ++i) virtual_key(h, codes[i], c->mods);
    } else {
        if (c->op == OP_TEXT) zwp_input_method_v2_commit_string(h->im, c->text);
        else if (c->op == OP_DELETE) zwp_input_method_v2_delete_surrounding_text(h->im, c->before, c->after);
        else if (c->op == OP_PREEDIT) {
            int32_t end = (int32_t)strlen(c->text);
            zwp_input_method_v2_set_preedit_string(h->im, c->text, end, end);
        }
        zwp_input_method_v2_commit(h->im, h->state.serial);
    }
    /* Every edit/key may change cursor/selection. Never reuse byte metadata
     * for a repeat until the client supplies fresh surrounding_text + done. */
    ime_invalidate_surrounding(&h->state.current);
    return true;
}
static uint64_t boot_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_BOOTTIME, &ts)) return 0;
    return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}
static bool ticket_line(struct helper *h, const char *type, uint32_t ticket) {
    char line[96];
    int n = snprintf(line, sizeof(line), "{\"v\":3,\"type\":\"%s\",\"ticket\":%u}\n", type, ticket);
    return n > 0 && (size_t)n < sizeof(line) && send_line(h, line);
}
static bool handle_command(struct helper *h, const struct command *c) {
    if (c->op == OP_FOCUS) {
        if (!focus_update(&h->focus, &c->focus)) return false;
        clear_pending(h);
        return true;
    }
    if (c->op == OP_ALLOW) {
        if (!h->waiting || h->authorized || c->ticket != h->pending.ticket)
            return true; /* stale permission after revoke/context change */
        if (!focus_equal(&c->focus, &h->pending.focus)
            || c->epoch != h->pending.epoch || c->serial != h->pending.serial
            || c->active != h->pending.active) {
            uint32_t ticket = h->pending.ticket;
            clear_pending(h);
            return ticket_line(h, "rejected", ticket);
        }
        h->checked_ns = c->checked_ns;
        h->authorized = true;
        return true;
    }
    if (c->ticket <= h->last_ticket || h->waiting) return false;
    h->last_ticket = c->ticket;
    uint64_t now = boot_ns();
    if (!now || !ime_accept(&h->state, c, &h->focus))
        return ticket_line(h, "rejected", c->ticket);
    h->pending = *c;
    h->waiting = true;
    h->deadline_ns = now + UINT64_C(500000000);
    return ticket_line(h, "check", c->ticket);
}
static bool receive_commands(struct helper *h) {
    /* Process all already queued revocations before any authorized edit.
     * Bounded drain: flooding is a protocol failure, not a way to starve Wayland. */
    unsigned char buf[SKLO_LINE_MAX];
    bool ok = false;
    for (unsigned batch = 0; batch < 8; ++batch) {
        ssize_t n = recv(h->ipc, buf, sizeof(buf), 0);
        if (n < 0 && errno == EAGAIN) {
            ok = true;
            goto out;
        }
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) goto out;
        for (ssize_t i = 0; i < n && !h->status; ++i) {
            int result = frame_byte(&h->frame, buf[i]);
            if (result < 0) goto out;
            if (result == 1) {
                struct command c;
                bool handled = parse_command(h->frame.data, &c) && handle_command(h, &c);
                explicit_bzero(&c, sizeof(c));
                explicit_bzero(h->frame.data, sizeof(h->frame.data));
                if (!handled) goto out;
            }
        }
        explicit_bzero(buf, sizeof(buf));
    }
out:
    explicit_bzero(buf, sizeof(buf));
    /* Only a successful nonblocking drain may retain an incomplete frame
     * for the next read. On every failure discard it as well. */
    if (!ok || !h->frame.used) {
        explicit_bzero(h->frame.data, sizeof(h->frame.data));
        h->frame.used = 0;
    }
    return ok;
}
static bool finish_pending(struct helper *h) {
    if (!h->waiting) return true;
    uint64_t now = boot_ns();
    bool expired = !now || now >= h->deadline_ns;
    if (!expired && (!h->authorized || h->frame.used)) return true;
    uint32_t ticket = h->pending.ticket;
    bool fresh = h->checked_ns && now >= h->checked_ns
        && now - h->checked_ns <= UINT64_C(100000000);
    bool ok = !expired && fresh && execute(h, &h->pending);
    /* Flush the edit to Wayland before acknowledging it over IPC.
     * EAGAIN may mean a partial write: fail closed, do not claim delivery
     * or retry an uncertain edit. Disconnect drops the shell FIFO. */
    if (ok && wl_display_flush(h->display) < 0) {
        clear_pending(h);
        h->status = 4;
        return false;
    }
    /* One press/release per nonblocking poll turn. Drain Wayland and IPC
     * revocations before the next pair, keeping the original grant/deadline. */
    if (ok && h->pending.repeat > 1) {
        h->pending.repeat--;
        return true;
    }
    clear_pending(h);
    return ticket_line(h, ok ? "accepted" : "rejected", ticket);
}
static int connect_ipc(const char *path) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    size_t n = strlen(path);
    if (n >= sizeof(address.sun_path) || strncmp(path, "/run/sklo-shell/", 16)) return -1;
    struct stat st;
    if (lstat("/run/sklo-shell", &st) || !S_ISDIR(st.st_mode) ||
        st.st_uid != geteuid() || (st.st_mode & 0777) != 0700) return -1;
    memcpy(address.sun_path, path, n + 1);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    struct ucred peer;
    socklen_t len = sizeof(peer);
    if (connect(fd, (struct sockaddr *)&address, sizeof(address)) ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &len) ||
        len != sizeof(peer) || peer.uid != geteuid() ||
        fcntl(fd, F_SETFL, O_NONBLOCK) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}
static int run(struct helper *h) {
    int fd = wl_display_get_fd(h->display);
    while (!h->status) {
        while (wl_display_prepare_read(h->display) != 0) {
            if (wl_display_dispatch_pending(h->display) < 0) return 4;
            if (h->status) return h->status;
        }
        struct pollfd fds[2] = {{.fd = fd, .events = POLLIN},
                                {.fd = h->ipc, .events = POLLIN}};
        int wait_ms = h->waiting ? 50 : -1;
        if (h->authorized && !h->frame.used) wait_ms = 0;
        if (wl_display_flush(h->display) < 0) {
            if (errno != EAGAIN) { wl_display_cancel_read(h->display); return 4; }
            fds[0].events |= POLLOUT;
            fds[1].events = 0;  /* bounded backpressure: stop accepting commands */
            wait_ms = 2000;
        }
        int result = poll(fds, 2, wait_ms);
        if (result == 0) {
            wl_display_cancel_read(h->display);
            if (!fds[1].events) return 4;
            if (!finish_pending(h)) return h->status ? h->status : 3;
            continue;
        }
        if (result < 0) {
            wl_display_cancel_read(h->display);
            if (errno == EINTR) continue;
            return 4;
        }
        if (fds[0].revents & POLLIN) {
            if (wl_display_read_events(h->display) < 0) return 4;
        } else wl_display_cancel_read(h->display);
        if (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL)) return 4;
        if (wl_display_dispatch_pending(h->display) < 0) return 4;
        if (h->status) break;
        if (fds[1].revents & (POLLERR | POLLHUP | POLLNVAL)) return 3;
        if ((fds[1].revents & POLLIN) && !receive_commands(h)) return 3;
        if (fds[1].events && !finish_pending(h)) return h->status ? h->status : 3;
    }
    return h->status;
}
int main(int argc, char **argv) {
    if (argc != 2 || geteuid() == 0) {
        fputs("sklo-keyboard-helper: expected unprivileged user and socket path\n", stderr);
        return 2;
    }
    unsetenv("WAYLAND_DEBUG");
    wl_log_set_handler_client(quiet_wayland);
    struct helper h = {.ipc = connect_ipc(argv[1])};
    if (h.ipc < 0) { fputs("sklo-keyboard-helper: IPC unavailable\n", stderr); return 3; }
    h.display = wl_display_connect(NULL);
    if (!h.display) { h.status = 4; goto out; }
    h.registry = wl_display_get_registry(h.display);
    if (!h.registry || wl_registry_add_listener(h.registry, &registry_listener, &h)
        || wl_display_roundtrip(h.display) < 0 || h.status || !h.seat || h.multiple_seats ||
        !h.im_manager || !h.vk_manager) { h.status = 4; goto out; }
    h.im = zwp_input_method_manager_v2_get_input_method(h.im_manager, h.seat);
    if (!h.im || zwp_input_method_v2_add_listener(h.im, &im_listener, &h) ||
        wl_display_roundtrip(h.display) < 0) { h.status = 4; goto out; }
    if (h.status) goto out;
    h.vk = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(h.vk_manager, h.seat);
    if (!h.vk || !install_keymap(&h) || wl_display_roundtrip(h.display) < 0) {
        h.status = 4; goto out;
    }
    if (h.status) goto out;
    h.ready = true;
    if (!send_line(&h, "{\"v\":3,\"type\":\"ready\"}\n")) goto out;
    state_line(&h);
    h.status = run(&h);
out:
    clear_pending(&h);
    if (h.display) {
        /* Disconnect releases server resources even on protocol failure. */
        if (h.vk) wl_proxy_destroy((struct wl_proxy *)h.vk);
        if (h.im) wl_proxy_destroy((struct wl_proxy *)h.im);
        if (h.vk_manager) wl_proxy_destroy((struct wl_proxy *)h.vk_manager);
        if (h.im_manager) wl_proxy_destroy((struct wl_proxy *)h.im_manager);
        if (h.seat) wl_proxy_destroy((struct wl_proxy *)h.seat);
        if (h.registry) wl_registry_destroy(h.registry);
        wl_display_disconnect(h.display);
    }
    if (h.keymap) xkb_keymap_unref(h.keymap);
    close(h.ipc);
    if (h.status == 42) fputs("sklo-keyboard-helper: input method unavailable (another owner or seat removed)\n", stderr);
    else if (h.status == 4) fputs("sklo-keyboard-helper: Wayland unavailable or protocol failure\n", stderr);
    else if (h.status == 3) fputs("sklo-keyboard-helper: IPC closed or invalid frame\n", stderr);
    return h.status;
}
