// Capture the current BloodOS X11 window only. No desktop or root capture fallback.
#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <limits.h>
#include <png.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <xcb/xcb.h>
#ifdef __GLIBC__
#include <malloc.h>
#endif

// The WebView bridge locates the desktop window by the current process ID and title.
extern uint32_t bos_web_named_parent(const uint8_t *title, size_t len);

int32_t bos_device_capture(const uint8_t *title, size_t len, const uint8_t *path, size_t n) {
    if (!len || !n || n >= PATH_MAX || memchr(path, 0, n)) return 0;
    xcb_window_t window = bos_web_named_parent(title, len);
    if (!window) return 0;

    xcb_connection_t *c = xcb_connect(NULL, NULL);
    xcb_get_geometry_reply_t *geo = xcb_get_geometry_reply(c, xcb_get_geometry(c, window), NULL);
    xcb_get_image_reply_t *pixels = NULL;
    int32_t saved = 0;
    if (!geo || (geo->depth != 24 && geo->depth != 32)) goto done;
    size_t count = (size_t)geo->width * geo->height;
    if (!count || count > 64 * 1024 * 1024) goto done;
    pixels = xcb_get_image_reply(c, xcb_get_image(c, XCB_IMAGE_FORMAT_Z_PIXMAP, window,
        0, 0, geo->width, geo->height, UINT32_MAX), NULL);
    if (!pixels || (size_t)xcb_get_image_data_length(pixels) != count * 4) goto done;

    // Linux x86-64 TrueColor stores BGRX. Never export unused padding bytes as alpha.
    uint8_t *bgra = xcb_get_image_data(pixels);
    for (size_t i = 3; i < count * 4; i += 4) bgra[i] = 255;
    png_image png = { .version = PNG_IMAGE_VERSION, .width = geo->width,
                      .height = geo->height, .format = PNG_FORMAT_BGRA };
    char name[PATH_MAX];
    memcpy(name, path, n);
    name[n] = '\0';
    int fd = open(name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0) goto done;
    FILE *stream = fdopen(fd, "wb");
    if (stream) {
        saved = png_image_write_to_stdio(&png, stream, 0, bgra, 0, NULL);
        if (fclose(stream)) saved = 0;
    } else {
        close(fd);
    }
    png_image_free(&png);
    if (!saved) unlink(name);
done:
    free(pixels);
    free(geo);
    xcb_disconnect(c);
    return saved;
}

int32_t bos_device_ready(int32_t fd) {
    struct pollfd p = { .fd = fd, .events = POLLIN };
    return fd >= 0 && poll(&p, 1, 0) > 0;
}

void bos_device_trim(void) {
#ifdef __GLIBC__
    malloc_trim(0);
#endif
}

static xcb_atom_t existing_atom(xcb_connection_t *c, const char *name) {
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(c,
        xcb_intern_atom(c, 1, (uint16_t)strlen(name), name), NULL);
    xcb_atom_t atom = r ? r->atom : XCB_ATOM_NONE;
    free(r);
    return atom;
}

static int has_atom(xcb_connection_t *c, xcb_window_t w, xcb_atom_t prop, xcb_atom_t atom) {
    xcb_get_property_reply_t *r = xcb_get_property_reply(c,
        xcb_get_property(c, 0, w, prop, XCB_ATOM_ATOM, 0, 4096), NULL);
    if (!r) return -1;
    int result = 0;
    if (r->type == XCB_ATOM_ATOM && r->format == 32 && !r->bytes_after) {
        const xcb_atom_t *list = xcb_get_property_value(r);
        for (uint32_t i = 0; i < r->value_len; ++i) {
            if (list[i] == atom) { result = 1; break; }
        }
    } else if (r->type != XCB_ATOM_NONE) {
        result = -1;
    }
    free(r);
    return result;
}

int32_t bos_device_fullscreen(const uint8_t *title, size_t len) {
    xcb_window_t w = bos_web_named_parent(title, len);
    if (!w) return -1;
    xcb_connection_t *c = xcb_connect(NULL, NULL);
    xcb_get_geometry_reply_t *geo = xcb_get_geometry_reply(c, xcb_get_geometry(c, w), NULL);
    xcb_atom_t supported = existing_atom(c, "_NET_SUPPORTED");
    xcb_atom_t state = existing_atom(c, "_NET_WM_STATE");
    xcb_atom_t fullscreen = existing_atom(c, "_NET_WM_STATE_FULLSCREEN");
    int32_t result = -1;
    if (geo && supported && state && fullscreen && has_atom(c, geo->root, supported, fullscreen) == 1)
        result = has_atom(c, w, state, fullscreen);
    free(geo);
    xcb_disconnect(c);
    return result;
}

static uint32_t window_property(xcb_connection_t *c, xcb_window_t w, xcb_atom_t key, xcb_atom_t type) {
    if (!key || !w) return 0;
    xcb_get_property_reply_t *r = xcb_get_property_reply(c,
        xcb_get_property(c, 0, w, key, type, 0, 1), NULL);
    uint32_t value = 0;
    if (r && r->type == type && r->format == 32 && !r->bytes_after && r->value_len == 1)
        memcpy(&value, xcb_get_property_value(r), sizeof(value));
    free(r);
    return value;
}

// The window manager retains the final focus decision. Deferred recovery
// requests may only hand off from another window of this BloodOS process.
int32_t bos_device_activate(const uint8_t *title, size_t len, int32_t peer_only) {
    xcb_window_t w = bos_web_named_parent(title, len);
    if (!w) return 0;
    xcb_connection_t *c = xcb_connect(NULL, NULL);
    xcb_get_geometry_reply_t *geo = xcb_get_geometry_reply(c, xcb_get_geometry(c, w), NULL);
    xcb_atom_t active = existing_atom(c, "_NET_ACTIVE_WINDOW");
    int32_t sent = 0;
    xcb_window_t from = XCB_WINDOW_NONE;
    if (geo && active && peer_only) {
        from = window_property(c, geo->root, active, XCB_ATOM_WINDOW);
        if (from == w || window_property(c, from, existing_atom(c, "_NET_WM_PID"),
                                        XCB_ATOM_CARDINAL) != (uint32_t)getpid())
            active = XCB_ATOM_NONE;
    }
    if (geo && active) {
        xcb_client_message_event_t request = {
            .response_type = XCB_CLIENT_MESSAGE, .window = w, .type = active, .format = 32,
            // Only explicit user navigation acts as a task switcher.
            .data.data32 = { peer_only ? 1u : 2u, XCB_CURRENT_TIME, from, 0, 0 }
        };
        xcb_void_cookie_t cookie = xcb_send_event_checked(c, 0, geo->root,
            XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT | XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY,
            (const char *)&request);
        xcb_generic_error_t *error = xcb_request_check(c, cookie);
        sent = !error && !xcb_connection_has_error(c);
        free(error);
    }
    free(geo);
    xcb_disconnect(c);
    return sent;
}
