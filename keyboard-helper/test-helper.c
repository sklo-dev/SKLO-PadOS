/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Exercise the actual helper's deferred IPC path without a live Wayland
 * session. No vk/im objects: executing a stale key is a test failure/crash. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/socket.h>
#include <wayland-client.h>
#include "virtual-keyboard-unstable-v1-client.h"

/* Intercept only the Wayland boundary, not the helper's real state
 * machine, IPC, ticket checks, execution or acknowledgement. */
static int test_peer, flush_error, flush_calls, key_calls;
static uint32_t expected_key;
static void test_key(struct zwp_virtual_keyboard_v1 *vk, uint32_t time,
                     uint32_t key, uint32_t state) {
    (void)vk; (void)time;
    assert(key > 0);
    if (expected_key) assert(key == expected_key);
    assert(state == (key_calls % 2 == 0 ? WL_KEYBOARD_KEY_STATE_PRESSED : WL_KEYBOARD_KEY_STATE_RELEASED));
    assert(flush_calls == key_calls / 2);
    key_calls++;
}
static int test_flush(struct wl_display *display) {
    (void)display;
    char c;
    assert(key_calls == 2 * (flush_calls + 1));
    assert(recv(test_peer, &c, 1, MSG_DONTWAIT) < 0 && errno == EAGAIN);
    flush_calls++;
    if (flush_error) { errno = flush_error; return -1; }
    return 0;
}
#define zwp_virtual_keyboard_v1_key test_key
#define wl_display_flush test_flush
#define main sklo_helper_main
#include "sklo-keyboard-helper.c"
#undef main
#undef wl_display_flush
#undef zwp_virtual_keyboard_v1_key

static void expect_ticket(int fd, const char *type, uint32_t ticket) {
    char expected[96], actual[96] = {0};
    int n = snprintf(expected, sizeof(expected),
                     "{\"v\":3,\"type\":\"%s\",\"ticket\":%u}\n", type, ticket);
    assert(n > 0 && (size_t)n < sizeof(expected));
    ssize_t got = recv(fd, actual, sizeof(actual), MSG_DONTWAIT);
    assert(got == n && !memcmp(actual, expected, (size_t)n));
}
static void expect_empty(int fd) {
    char b;
    assert(recv(fd, &b, 1, MSG_DONTWAIT) < 0 && errno == EAGAIN);
}
static void write_all(int fd, const char *line) {
    size_t n = strlen(line);
    assert(send(fd, line, n, MSG_NOSIGNAL) == (ssize_t)n);
}
static void expect_zero_frame(const struct helper *h) {
    assert(h->frame.used == 0);
    for (size_t i = 0; i < sizeof(h->frame.data); ++i)
        assert(h->frame.data[i] == 0);
}
static void test_receive_cleanup(void) {
    for (unsigned scenario = 0; scenario < 4; ++scenario) {
        int fds[2];
        assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == 0);
        struct helper h = {.ipc = fds[0]};
        write_all(fds[1], "{\"v\":3,\"op\":");
        assert(receive_commands(&h));
        assert(h.frame.used != 0); /* successful EAGAIN retains partial frame */
        if (scenario == 0) {
            write_all(fds[1], "\"focus\",\"generation\":1,\"con\":0,\"pid\":0,\"app\":\"\"}\n");
            assert(receive_commands(&h));
            assert(h.focus.generation == 1);
        } else if (scenario == 1) {
            const char invalid[] = {1};
            assert(send(fds[1], invalid, sizeof(invalid), MSG_NOSIGNAL) == 1);
            assert(!receive_commands(&h));
        } else if (scenario == 2) {
            write_all(fds[1], "\"invalid\"}\n");
            assert(!receive_commands(&h));
        } else {
            assert(shutdown(fds[1], SHUT_WR) == 0);
            assert(!receive_commands(&h));
        }
        expect_zero_frame(&h);
        close(fds[1]); close(fds[0]);
    }
}
static void expect_state(int fd, const struct helper *h, bool active) {
    char actual[320] = {0}, prefix[100], stamp[64];
    ssize_t got = recv(fd, actual, sizeof(actual)-1, MSG_DONTWAIT);
    assert(got > 0 && actual[got-1] == '\n');
    snprintf(prefix, sizeof(prefix), "{\"v\":3,\"type\":\"state\",\"serial\":%u,\"epoch\":%u,\"active\":%s,",
             h->state.serial, h->state.epoch, active ? "true" : "false");
    snprintf(stamp, sizeof(stamp), "\"activation_ns\":%llu}\n",
             (unsigned long long)(active ? h->activation_ns : 0));
    assert(!strncmp(actual, prefix, strlen(prefix)) && strstr(actual, stamp));
}

static void test_revoke_reactivate_and_cursor(void) {
    int sockets[2];
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, sockets) == 0);
    struct helper h = {.ipc=sockets[0], .ready=true};
    int peer=sockets[1];
    struct command grant={.op=OP_FOCUS,.focus={.generation=1,.con=11,.pid=101,.app="a"}};
    assert(handle_command(&h,&grant));
    activate(&h,NULL); done(&h,NULL);
    assert(h.activation_ns && h.state.epoch==1);
    expect_state(peer,&h,true);
    uint64_t first=h.activation_ns;
    struct command revoke={.op=OP_FOCUS,.focus={.generation=2}};
    assert(handle_command(&h,&revoke));
    assert(!h.focus.con && h.state.current.active && h.state.epoch==1);
    expect_empty(peer);
    deactivate(&h,NULL); done(&h,NULL);
    assert(!h.activation_ns && h.state.epoch==2);
    expect_state(peer,&h,false);
    activate(&h,NULL); h.state.pending.purpose=8; done(&h,NULL);
    assert(h.activation_ns>=first && h.state.epoch==3 && !h.focus.con);
    expect_state(peer,&h,true); /* IM state continues even with con=0 */
    grant.focus.generation=3;
    assert(handle_command(&h,&grant));
    test_peer=peer;
    flush_error=0;
    for (unsigned i=0;i<2;++i) {
        if (i) {
            deactivate(&h,NULL); done(&h,NULL); expect_state(peer,&h,false);
            activate(&h,NULL); h.state.pending.purpose=9; done(&h,NULL); expect_state(peer,&h,true);
        }
        struct command key={.op=OP_KEY,.ticket=i+1,.epoch=h.state.epoch,
                            .serial=h.state.serial,.active=true,.focus=grant.focus};
        key.repeat=32;
        strcpy(key.text,"↓");
        assert(!ime_accept(&h.state,&key,&h.focus));
        strcpy(key.text,i?"←":"→");
        expected_key=sklo_special_code(key.text)-8;
        key_calls=flush_calls=0;
        assert(handle_command(&h,&key)); expect_ticket(peer,"check",key.ticket);
        struct command allow=key;allow.op=OP_ALLOW;allow.checked_ns=boot_ns();
        assert(handle_command(&h,&allow));
        for (unsigned j=0;j<32;j++) {
            assert(finish_pending(&h));
            if (j<31) expect_empty(peer);
        }
        assert(key_calls==64 && flush_calls==32 && !h.waiting);
        expect_ticket(peer,"accepted",key.ticket);
    }
    expected_key=0;
    close(peer);close(h.ipc);
}
static void test_cancel_batch(void) {
    for (unsigned scenario = 0; scenario < 4; ++scenario) {
        int fds[2];
        assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == 0);
        struct helper h = {.ipc=fds[0], .focus={.generation=1, .con=11}};
        test_peer = fds[1];
        key_calls = flush_calls = flush_error = 0;
        activate(&h, NULL);
        done(&h, NULL);
        struct command key = {.op=OP_KEY, .ticket=1, .active=true, .epoch=h.state.epoch,
                              .serial=h.state.serial, .focus=h.focus, .text="→", .repeat=3};
        assert(handle_command(&h, &key));
        expect_ticket(test_peer, "check", 1);
        struct command allow = key;
        allow.op = OP_ALLOW;
        allow.checked_ns = boot_ns();
        assert(handle_command(&h, &allow));
        assert(finish_pending(&h) && h.waiting && h.pending.repeat == 2);
        expect_empty(test_peer);
        if (scenario == 0) done(&h, NULL);
        if (scenario == 1) deactivate(&h, NULL);
        if (scenario == 2) {
            struct command revoke = {.op=OP_FOCUS, .focus={.generation=2}};
            assert(handle_command(&h, &revoke));
        }
        if (scenario == 3) h.checked_ns = 1;
        assert(finish_pending(&h) && !h.waiting);
        if (scenario == 3) expect_ticket(test_peer, "rejected", 1);
        expect_empty(test_peer);
        assert(key_calls == 2 && flush_calls == 1);
        close(test_peer);
        close(h.ipc);
    }
}
int main(void) {
    test_cancel_batch();
    test_receive_cleanup();
    test_revoke_reactivate_and_cursor();
    int sockets[2];
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, sockets) == 0);
    struct helper h = {.ipc = sockets[0]};
    int peer = sockets[1];
    struct command grant = {.op = OP_FOCUS, .focus = {.generation=1, .con=11, .pid=101, .app="a"}};
    assert(handle_command(&h, &grant));
    /* A key delayed in the socket: helper may ask, but cannot execute until
     * the shell has checked the actual compositor focus. */
    struct command key = {.op=OP_TEXT, .ticket=1, .focus=grant.focus, .text="x"};
    assert(handle_command(&h, &key));
    expect_ticket(peer, "check", 1);
    assert(h.waiting && !h.authorized);
    assert(finish_pending(&h));
    expect_empty(peer);
    /* Even if authorization was queued before a newer revoke, both frames
     * must be drained before finish_pending can emit anything to Wayland. */
    write_all(peer, "{\"v\":3,\"op\":\"allow\",\"ticket\":1,\"epoch\":0,\"serial\":0,\"active\":0,\"generation\":1,\"con\":11,\"pid\":101,\"app\":\"61\",\"checked_ns\":1}\n"
                    "{\"v\":3,\"op\":\"focus\",\"generation\":2,\"con\":0,\"pid\":0,\"app\":\"\"}\n");
    assert(receive_commands(&h));
    assert(!h.waiting && !h.authorized && h.focus.generation == 2);
    assert(finish_pending(&h));
    expect_empty(peer);
    grant.focus = (struct focus){.generation=3, .con=12, .pid=102, .app="b"};
    assert(handle_command(&h, &grant));
    key.ticket = 2;  /* stale A even though B has no input-method either */
    assert(handle_command(&h, &key));
    expect_ticket(peer, "rejected", 2);
    assert(!h.waiting);
    /* Context changes between a pending command and its authorization. */
    ime_activate(&h.state); ime_done(&h.state);
    key = (struct command){.op=OP_TEXT, .ticket=3, .epoch=h.state.epoch,
                           .serial=h.state.serial, .active=true, .focus=grant.focus, .text="y"};
    assert(handle_command(&h, &key));
    expect_ticket(peer, "check", 3);
    struct command allow = key; allow.op=OP_ALLOW; allow.checked_ns=boot_ns();
    assert(handle_command(&h, &allow));
    /* Simulate a serial advance even if the caller failed to clear pending. */
    ime_done(&h.state);
    assert(finish_pending(&h));
    expect_ticket(peer, "rejected", 3);
    key.ticket=4; key.serial=h.state.serial;
    assert(handle_command(&h, &key));
    expect_ticket(peer, "check", 4);
    deactivate(&h, NULL); /* the real callback drops the pending command */
    done(&h, NULL);
    allow = key; allow.op=OP_ALLOW; allow.checked_ns=boot_ns();
    assert(handle_command(&h, &allow));
    assert(!h.waiting && finish_pending(&h));
    expect_empty(peer);
    /* A delayed allow cannot resurrect expired input. */
    key = (struct command){.op=OP_KEY, .ticket=5, .epoch=h.state.epoch,
                           .serial=h.state.serial, .focus=grant.focus, .text="Backspace"};
    assert(handle_command(&h, &key));
    expect_ticket(peer, "check", 5);
    allow = key; allow.op=OP_ALLOW; allow.checked_ns=1;
    assert(handle_command(&h, &allow));
    assert(finish_pending(&h));
    expect_ticket(peer, "rejected", 5);
    /* Successful virtual key: the actual execute() sends press/release;
     * flush must run before any accepted frame reaches the shell. */
    test_peer = peer;
    h.state.current.active = false;
    h.state.inactive_blocked = false;
    h.state.changed = false;
    for (unsigned i = 0; i < 3; i++) {
        key_calls = flush_calls = 0;
        flush_error = i == 0 ? 0 : i == 1 ? EAGAIN : EPIPE;
        h.status = 0;
        key = (struct command){.op=OP_TEXT, .ticket=6+i, .epoch=h.state.epoch,
                               .serial=h.state.serial, .focus=grant.focus, .text="x"};
        assert(handle_command(&h, &key));
        expect_ticket(peer, "check", key.ticket);
        allow = key; allow.op=OP_ALLOW; allow.checked_ns=boot_ns();
        assert(handle_command(&h, &allow));
        assert(finish_pending(&h) == (i == 0));
        assert(key_calls == 2 && flush_calls == 1 && !h.waiting);
        if (i == 0) {
            assert(!h.status);
            expect_ticket(peer, "accepted", key.ticket);
        } else {
            assert(h.status == 4);
            expect_empty(peer);
        }
        assert(finish_pending(&h)); /* no replay of uncertain delivery */
        assert(key_calls == 2 && flush_calls == 1);
    }
    close(peer); close(h.ipc);
    puts("deferred helper IPC tests passed");
    return 0;
}
