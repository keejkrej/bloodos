"""Measure the echo in the private Xvfb window without spawning a process per key."""

import ctypes as C
from contextlib import contextmanager
from time import monotonic_ns, sleep

from PIL import ImageChops


def _bind(library, name, result, *args):
    f = getattr(library, name)
    f.restype = result
    f.argtypes = args
    return f


@contextmanager
def calibrated(window, screen, panel, label, content_left):
    # Both libraries are dependencies of xdotool. Sample through the same X11
    # connection as the injected keys. No mirror renderer or app hooks.
    ptr, byte, integer, uint, ulong = C.c_void_p, C.c_ubyte, C.c_int, C.c_uint, C.c_ulong
    x11 = C.CDLL("libX11.so.6")
    xtst = C.CDLL("libXtst.so.6")
    open_display = _bind(x11, "XOpenDisplay", ptr, C.c_char_p)
    close_display = _bind(x11, "XCloseDisplay", integer, ptr)
    keycode = _bind(x11, "XKeysymToKeycode", byte, ptr, ulong)
    send = _bind(xtst, "XTestFakeKeyEvent", integer, ptr, uint, integer, ulong)
    read = _bind(x11, "XGetImage", ptr, ptr, ulong, integer, integer, uint, uint, ulong, integer)
    pixel = _bind(x11, "XGetPixel", ulong, ptr, integer, integer)
    release = _bind(x11, "XDestroyImage", integer, ptr)
    flush = _bind(x11, "XFlush", integer, ptr)
    sync = _bind(x11, "XSync", integer, ptr, integer)
    display = open_display(None)
    if not display:
        raise RuntimeError("The X11 echo probe needs the private test display.")

    def inject(code):
        if not send(display, code, 1, 0) or not send(display, code, 0, 0):
            raise RuntimeError("XTest could not send a key")
        flush(display)

    def sample():
        # AllPlanes, ZPixmap. XGetPixel handles row padding and byte order.
        image = read(display, int(window), x, y, width, height, -1, 2)
        if not image:
            raise RuntimeError("The X11 echo probe could not read the app window.")
        try:
            return tuple(pixel(image, col, row) for col, row in points)
        finally:
            release(image)

    def frame():
        sleep(.3)
        return screen(window).convert("L")

    try:
        type_x = keycode(display, ord("x"))
        delete_x = keycode(display, 0xFF08)  # XK_BackSpace
        assert type_x and delete_x
        # Discover pixels that change *both* on type and delete. Exclude the
        # app list and toolbar so the file's modified badge cannot end a wait.
        a = frame()
        inject(type_x)
        b = frame()
        inject(delete_x)
        c = frame()
        signal = ImageChops.darker(ImageChops.difference(a, b), ImageChops.difference(b, c))
        if content_left:
            signal.paste(0, (0, 0, content_left, signal.height))
        signal.paste(0, (0, 0, signal.width, 104))
        rect = signal.point(lambda level: 255 if level > 60 else 0).getbbox()
        assert rect, f"Could not calibrate {label} echo"
        x, y, right, bottom = rect
        # Reject the result if a lost shortcut left the previous app active.
        lo, hi = {"Editor": (100, 145), "Chat": (650, 735), "Terminal": (735, 775)}[panel]
        assert lo <= y < hi, f"Unexpected {label} echo at {rect}"
        width, height = min(96, right - x), min(24, bottom - y)
        points = [(i, j) for j in range(height) for i in range(width)
                  if signal.getpixel((x + i, y + j)) > 60]
        assert len(points) >= 3, f"Unstable {label} echo"
        before = sample()
        inject(type_x)
        sleep(.3)
        after = sample()
        inject(delete_x)
        sleep(.3)
        assert before != after and before == sample(), f"Unstable {label} echo"

        def echo(delete=False, confirm=False):
            expected = before if delete else after
            if confirm and sample() == expected:
                raise AssertionError(f"Stale {label} echo at {rect}")
            start = monotonic_ns()
            inject(delete_x if delete else type_x)
            delivered = None
            if confirm:
                # Bound when X11 processed both events on this connection.
                sync(display, 0)
                delivered = monotonic_ns()
            while sample() != expected:
                if monotonic_ns() - start > 1_000_000_000:
                    raise AssertionError(f"No {label} echo at {rect}")
                sleep(.001)
            return start, delivered, monotonic_ns()

        yield echo, width, height
    finally:
        close_display(display)


def measure(window, screen, panel, label, content_left):
    with calibrated(window, screen, panel, label, content_left) as (echo, width, height):
        samples = []
        for delete in [False, True] * 50:
            start, _, visible = echo(delete)
            samples.append((visible - start) / 1e6)
            sleep(.015)
        samples.sort()
        print(f"{label} visible echo on X11, {width}×{height} px, 100 keys, "
              f"median {samples[49]:.2f} ms, p95 {samples[94]:.2f} ms")
