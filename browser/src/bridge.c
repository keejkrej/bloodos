// The Blood UI and GTK each own a main loop. Start the latter on demand with
// a private message socket. No debugging or automation port is exposed.
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <xcb/xcb.h>

extern char **environ;
static int channel = -1;
static pid_t helper;
static uint64_t commands;
typedef struct Bounds {
    struct Bounds *next;
    uint64_t id;
    int x, y, w, h;
    uint32_t parent;
    size_t title_len;
    uint8_t title[128];
} Bounds;
static Bounds *placed;

void bos_web_forget(uint64_t id) {
    for (Bounds **link = &placed; *link; link = &(*link)->next) {
        if ((*link)->id != id) continue;
        Bounds *old = *link;
        *link = old->next;
        free(old);
        return;
    }
}

static int matches_title(xcb_connection_t *c, xcb_window_t w, xcb_atom_t atom,
                         const uint8_t *title, size_t len) {
    if (!atom) return 0;
    xcb_get_property_reply_t *name = xcb_get_property_reply(c,
        xcb_get_property(c, 0, w, atom, XCB_ATOM_ANY, 0, 33), NULL);
    int match = name && xcb_get_property_value_length(name) == (int)len &&
                !memcmp(xcb_get_property_value(name), title, len);
    free(name);
    return match;
}

// Blood currently exposes a shell token, not an XID. Locate the native window
// by this process's EWMH PID. A window manager may put it inside a frame.
static xcb_window_t find_parent(xcb_connection_t *c, xcb_window_t root,
                                xcb_atom_t pid, xcb_atom_t utf8, int depth,
                                const uint8_t *title, size_t len) {
    xcb_query_tree_reply_t *r = xcb_query_tree_reply(c, xcb_query_tree(c, root), NULL);
    if (!r) return 0;
    xcb_window_t *windows = xcb_query_tree_children(r);
    int count = xcb_query_tree_children_length(r);
    xcb_window_t found = 0;
    for (int i = count - 1; i >= 0; --i) {
        xcb_window_t match = 0;
        xcb_get_property_reply_t *owner = xcb_get_property_reply(c,
            xcb_get_property(c, 0, windows[i], pid, XCB_ATOM_CARDINAL, 0, 1), NULL);
        if (!owner) continue;
        if (xcb_get_property_value_length(owner) == 4 &&
            *(uint32_t *)xcb_get_property_value(owner) == (uint32_t)getpid()) {
            if (!len) {
                xcb_get_window_attributes_reply_t *a = xcb_get_window_attributes_reply(
                    c, xcb_get_window_attributes(c, windows[i]), NULL);
                if (a && a->map_state == XCB_MAP_STATE_VIEWABLE) match = windows[i];
                free(a);
            } else if (matches_title(c, windows[i], utf8, title, len) ||
                       matches_title(c, windows[i], XCB_ATOM_WM_NAME, title, len))
                match = windows[i];
        } else if (depth && owner->type == XCB_ATOM_NONE)
            match = find_parent(c, windows[i], pid, utf8, depth - 1, title, len);
        free(owner);
        if (!match) continue;
        if (found || match == UINT32_MAX) {
            found = UINT32_MAX; // Ambiguous named host.
            break;
        }
        found = match;
        if (!len) break;
    }
    free(r);
    return found;
}

static uint32_t lookup_parent(const uint8_t *title, size_t len) {
    if (!getenv("DISPLAY")) return 0;
    int screen;
    xcb_connection_t *c = xcb_connect(NULL, &screen);
    xcb_window_t parent = 0;
    if (!xcb_connection_has_error(c)) {
        xcb_screen_iterator_t it = xcb_setup_roots_iterator(xcb_get_setup(c));
        while (screen-- > 0) xcb_screen_next(&it);
        xcb_intern_atom_reply_t *pid = xcb_intern_atom_reply(c,
            xcb_intern_atom(c, 1, 11, "_NET_WM_PID"), NULL);
        xcb_intern_atom_reply_t *utf8 = xcb_intern_atom_reply(c,
            xcb_intern_atom(c, 1, 12, "_NET_WM_NAME"), NULL);
        if (pid && pid->atom && it.rem)
            parent = find_parent(c, it.data->root, pid->atom, utf8 ? utf8->atom : 0, 2, title, len);
        free(utf8);
        free(pid);
    }
    xcb_disconnect(c);
    return parent == UINT32_MAX ? 0 : parent;
}

uint32_t bos_web_parent_window(void) {
    return lookup_parent(NULL, 0);
}

uint32_t bos_web_named_parent(const uint8_t *title, size_t len) {
    if (!title || !len || len > sizeof(placed->title)) return 0;
    return lookup_parent(title, len);
}

static int start(void) {
    xcb_window_t parent = bos_web_parent_window();
    if (!parent) return 0;
    char path[PATH_MAX], xid[24];
    snprintf(xid, sizeof(xid), "%u", parent);
    const char *entry = getenv("BLOODOS_WEB_HELPER");
    if (!entry || !*entry) {
        ssize_t n = readlink("/proc/self/exe", path, sizeof(path) - 1);
        if (n <= 0 || n >= (ssize_t)sizeof(path) - 1) return 0;
        path[n] = 0;
        char *base = strrchr(path, '/');
        if (!base || (base + 1 - path) + sizeof("bloodos-web.py") > sizeof(path)) return 0;
        strcpy(base + 1, "bloodos-web.py");
        entry = path;
    }
    if (*entry != '/' || access(entry, R_OK)) return 0;

    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair)) return 0;
    char *args[] = {"/usr/bin/python3", "-I", (char *)entry, xid, NULL};
    posix_spawn_file_actions_t actions;
    int status = posix_spawn_file_actions_init(&actions);
    if (!status) {
        status = posix_spawn_file_actions_adddup2(&actions, pair[1], 3);
        if (!status) status = posix_spawn_file_actions_addclosefrom_np(&actions, 4);
        if (!status) status = posix_spawn(&helper, args[0], &actions, NULL, args, environ);
        posix_spawn_file_actions_destroy(&actions);
    }
    close(pair[1]);
    if (status) { close(pair[0]); return 0; }
    channel = pair[0];
    commands = 0;
    return 1;
}

int32_t bos_web_fd(void) { return channel; }

void bos_web_shutdown(void) {
    if (channel >= 0) close(channel);
    channel = -1;
    while (placed) bos_web_forget(placed->id);
    if (helper > 0) {
        // The helper has no persistent state. A stopped GTK process must not
        // hold the shell open when the desktop exits or the socket fails.
        pid_t status;
        do { status = waitpid(helper, NULL, WNOHANG); } while (status < 0 && errno == EINTR);
        if (!status) {
            kill(helper, SIGKILL);
            while (waitpid(helper, NULL, 0) < 0 && errno == EINTR) {}
        }
        helper = 0;
    }
}

int32_t bos_web_send(const uint8_t *msg, size_t n, int32_t launch) {
    if (!n || n > 65536) return 0;
    if (channel < 0 && (!launch || !start())) return 0;
    if (send(channel, msg, n, MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t)n) {
        commands++;
        return 1;
    }
    // Backpressure must never leave a visible or controllable stale child.
    shutdown(channel, SHUT_RDWR);
    return 0;
}

int32_t bos_web_place_in(uint64_t id, const uint8_t *title, size_t len,
                         float x, float y, float w, float h) {
    if (channel < 0 || !id || (len && !title) || len > sizeof(placed->title)) return 0;
    if (!(x >= 0 && y >= 0 && x <= 32767 && y <= 32767 &&
          w >= 0 && h >= 0 && w <= 32767 && h <= 32767)) return 0;
    Bounds *old = placed;
    while (old && old->id != id) old = old->next;
    if (!old) {
        old = calloc(1, sizeof(*old));
        if (!old) return 0;
        old->next = placed;
        placed = old;
        old->id = id;
        old->w = -1;
    }
    Bounds next = { .next=old->next, .id=id, .x=ceilf(x), .y=ceilf(y), .w=floorf(w), .h=floorf(h) };
    if (next.w && next.h && len) {
        next.title_len = len;
        memcpy(next.title, title, len);
        if (old->title_len == len && !memcmp(old->title, title, len))
            next.parent = old->parent;
        else
            next.parent = lookup_parent(title, len);
        if (!next.parent) return 0;
    }
    if (old->x == next.x && old->y == next.y &&
        old->w == next.w && old->h == next.h && old->parent == next.parent) return 1;
    char msg[128];
    int n = snprintf(msg, sizeof(msg),
        "{\"id\":%llu,\"kind\":\"place\",\"data\":[%u,%d,%d,%d,%d]}",
        (unsigned long long)id, next.parent, next.x, next.y, next.w, next.h);
    if (n <= 0 || n >= (int)sizeof(msg) || !bos_web_send((uint8_t *)msg, n, 0)) return 0;
    *old = next;
    return 1;
}

int32_t bos_web_place(uint64_t id, float x, float y, float w, float h) {
    return bos_web_place_in(id, NULL, 0, x, y, w, h);
}

uint64_t bos_web_poll(uint8_t *out, size_t cap) {
    if (channel < 0 || !cap) return 0;
    for (;;) {
        ssize_t n = recv(channel, out, cap, MSG_DONTWAIT | MSG_TRUNC);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) return 0;
        if (n <= 0 || (size_t)n > cap) break;
        if (out[0] != '@') return (uint64_t)n;
        // Only the shell thread can send or retire this socket. A new open
        // or park sent before this idle notice was drained cancels retirement.
        char expected[32];
        int len = snprintf(expected, sizeof(expected), "@idle/%llu", (unsigned long long)commands);
        if (n != len || memcmp(out, expected, len)) continue;
        bos_web_shutdown();
        const char idle[] = "{\"id\":0,\"kind\":\"idle\",\"data\":\"\"}";
        if (cap < sizeof(idle) - 1) return 0;
        memcpy(out, idle, sizeof(idle) - 1);
        return sizeof(idle) - 1;
    }
    bos_web_shutdown();
    const char error[] = "{\"id\":0,\"kind\":\"error\",\"data\":\"WebView disconnected\"}";
    if (cap < sizeof(error) - 1) return 0;
    memcpy(out, error, sizeof(error) - 1);
    return sizeof(error) - 1;
}
