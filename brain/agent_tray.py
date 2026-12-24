#!/usr/bin/env python3
"""The Agent's pill on the taskbar (Windows): the running time while it works, then how it ended.

  agent_tray.py --app <title> --pid <the app's pid> [--secs <seconds so far>]

The panel (adzim-agent/src/alert.rs) starts one for each run and keeps its input open; the contract is section 3 of
adzim/SUITE-FORMAT.md in filmcraft-adzim. One line comes when the run ends: {"end": "done"|"failed"|"question",
"text": "Done in 1:24"}. The input closing means the pill must go: Stop, the next run, or the app closed or killed.

The end stays until the app is in front, or the pill is clicked (which brings the app there); when the app is in front
already, for SEEN seconds.

The pill is a small window of our own over the free part of the taskbar, just before the notification area. It never takes
the keys, and nothing of it runs inside Explorer: where the taskbar's parts are is read from Windows (their windows, and
UI Automation for the buttons), a few times a second or less. Where there is no room for it, or no telling where, the time
and the end are an icon in the notification area instead. Everything is drawn here, for any size and both taskbar colours.
Standard library only; it never bothers the editor: what goes wrong is written to ADZIM_DIR/alert.log, or nowhere. On the
Mac it does nothing."""
import argparse, json, math, os, re, struct, sys, threading, time
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))      # python -I leaves this folder out
import agent_alert as alert

SEEN = 5
ENDS = ("done", "failed", "question")
SAYS = {"done": "Done", "failed": "Failed", "question": "Asks you"}
SCAN, NEAR = 6, 1.5    # seconds between two looks at the taskbar's buttons: with much room beside the pill, and with little
LOST = 3              # seconds without a place on the taskbar before the icon stands in


# ---------------------------------------------------------------- the pictures
# strokes in a box 1 wide and 1 high, from its top left corner
GLYPHS = {
    "0": [[(.3, 0), (.7, 0), (1, .2), (1, .8), (.7, 1), (.3, 1), (0, .8), (0, .2), (.3, 0)]],
    "1": [[(.1, .22), (.55, 0), (.55, 1)]],
    "2": [[(0, .18), (.3, 0), (.7, 0), (1, .2), (1, .4), (0, 1), (1, 1)]],
    "3": [[(0, 0), (1, 0), (.45, .4), (.75, .4), (1, .6), (1, .82), (.7, 1), (.3, 1), (0, .85)]],
    "4": [[(.75, 1), (.75, 0), (0, .7), (1, .7)]],
    "5": [[(1, 0), (.05, 0), (0, .45), (.65, .4), (1, .58), (1, .82), (.7, 1), (.3, 1), (0, .87)]],
    "6": [[(.85, 0), (.3, .15), (0, .5), (0, .8), (.3, 1), (.7, 1), (1, .8), (1, .62), (.7, .45), (.3, .45), (0, .62)]],
    "7": [[(0, 0), (1, 0), (.35, 1)]],
    "8": [[(.3, 0), (.7, 0), (1, .15), (1, .33), (.7, .47), (.3, .47), (0, .33), (0, .15), (.3, 0)],
          [(.3, .47), (0, .63), (0, .83), (.3, 1), (.7, 1), (1, .83), (1, .63), (.7, .47)]],
    "9": [[(.15, 1), (.7, .85), (1, .5), (1, .2), (.7, 0), (.3, 0), (0, .2), (0, .38), (.3, .55), (.7, .55), (1, .38)]],
    "s": [[(1, .08), (.7, 0), (.25, 0), (0, .2), (.2, .45), (.8, .55), (1, .8), (.75, 1), (.3, 1), (0, .92)]],
    "m": [[(0, 1), (0, 0)], [(0, .2), (.2, 0), (.4, .05), (.5, .25), (.5, 1)], [(.5, .25), (.65, 0), (.9, .05), (1, .25), (1, 1)]],
    "h": [[(0, 1), (0, -.55)], [(0, .25), (.35, 0), (.75, .02), (1, .3), (1, 1)]],
}
GREEN, AMBER, RED, WHITE, INK = (0x1f, 0xa8, 0x5b), (0xe0, 0x8a, 0x00), (0xdc, 0x35, 0x45), (255, 255, 255), (0x1b, 0x1b, 0x1f)


def short(secs):
    """the time in the icon: "24s", "3m", "2h" """
    s = max(0, int(secs))
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{min(s // 3600, 99)}h"


def clock(secs):
    s = max(0, int(secs)); h, m = s // 3600, s // 60 % 60
    return f"{h}:{m:02}:{s % 60:02}" if h else f"{m}:{s % 60:02}"


def distance(x, y, a, b):
    """from a point to a stroke's piece"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    along = ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1)
    along = min(1.0, max(0.0, along))
    return math.hypot(x - a[0] - along * dx, y - a[1] - along * dy)


class Picture:
    """`n` by `n` pixels of red, green, blue and coverage"""

    def __init__(self, n):
        self.n, self.px = n, [(0, 0, 0, 0.0)] * (n * n)

    def paint(self, colour, cover):
        """`cover(x, y)`: how much of the pixel around that point it covers, 0 to 1"""
        for i in range(self.n * self.n):
            c = min(1.0, max(0.0, cover(i % self.n + .5, i // self.n + .5)))
            if c > 0:
                r, g, b, a = self.px[i]; whole = c + a * (1 - c)
                self.px[i] = (*((new * c + old * a * (1 - c)) / whole for new, old in zip(colour, (r, g, b))), whole)

    def lines(self, colour, lines, width):
        parts = [(a, b) for line in lines for a, b in zip(line, line[1:])]
        self.paint(colour, lambda x, y: width / 2 + .5 - min(distance(x, y, a, b) for a, b in parts))

    def bgra(self):
        return b"".join(struct.pack("4B", *(round(v) for v in (b, g, r, a * 255))) for r, g, b, a in self.px)


@lru_cache(maxsize=64)
def time_icon(text, n, light):
    """the time so far: digits as large as fit, and a small unit at their foot"""
    p, digits = Picture(n), len(text) - 1
    stroke = max(1.25, n * .085)
    gap = max(1, round(n * .075)) + stroke                    # between two strokes' middles
    unit_w = round(n * (.29 if text[-1] == "m" else .21 if digits > 1 else .27))
    digit_w = min(round(n * .36), int((n - stroke - unit_w - gap * digits) / digits))
    x = (n - (digit_w * digits + unit_w + gap * digits)) / 2
    x, top, foot = math.floor(x) + .5, round(n * .16) + .5, round(n * .84) - .5
    lines = []
    for ch in text:
        unit = not ch.isdigit()
        w, y0 = (unit_w, top + round((foot - top) * .45)) if unit else (digit_w, top)
        lines += [[(x + u * w, y0 + v * (foot - y0)) for u, v in line] for line in GLYPHS[ch]]
        x += w + gap
    p.lines(INK if light else WHITE, lines, stroke)
    return p


@lru_cache(maxsize=16)
def end_icon(kind, n):
    """a tick on a green disc, a question mark on an amber square, an exclamation mark on a red triangle: told apart by
    their shape as well as their colour"""
    p, mid, at = Picture(n), n / 2, lambda *points: [(x * n, y * n) for x, y in points]
    thick = n * .13
    if kind == "done":
        p.paint(GREEN, lambda x, y: mid + .5 - math.hypot(x - mid, y - mid))
        p.lines(WHITE, [at((.27, .53), (.44, .69), (.74, .34))], thick)
    elif kind == "question":
        r, half = n * .2, mid - n * .02
        p.paint(AMBER, lambda x, y: .5 + r - math.hypot(max(0, abs(x - mid) - half + r), max(0, abs(y - mid) - half + r)))
        p.lines(WHITE, [at((.33, .35), (.37, .24), (.5, .18), (.63, .24), (.67, .36), (.6, .47), (.5, .53), (.5, .61))], thick)
        p.paint(WHITE, lambda x, y: n * .08 + .5 - math.hypot(x - mid, y - n * .8))
    else:
        corners = at((.5, .12), (.91, .87), (.09, .87)); sides = list(zip(corners, corners[1:] + corners[:1]))
        def triangle(x, y):
            inside = all((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) >= 0 for a, b in sides)
            d = min(distance(x, y, a, b) for a, b in sides)
            return n * .08 + .5 + (d if inside else -d)
        p.paint(RED, triangle)
        p.lines(WHITE, [at((.5, .34), (.5, .58))], thick)
        p.paint(WHITE, lambda x, y: n * .075 + .5 - math.hypot(x - mid, y - n * .75))
    return p


def icon_bytes(p):
    """the picture as Windows keeps one in a program: a header, the pixels from the bottom up, and an empty mask"""
    row, rows = p.n * 4, p.bgra()
    pixels = b"".join(rows[y * row:(y + 1) * row] for y in reversed(range(p.n)))
    mask = bytes((p.n + 31) // 32 * 4 * p.n)
    return struct.pack("<IiiHHIIiiII", 40, p.n, p.n * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0) + pixels + mask


# ---------------------------------------------------------------- the pill
class Look(NamedTuple):
    """the colours on a dark or a light taskbar"""
    back: tuple
    line: tuple
    name: tuple
    text: tuple
    busy: tuple


DARK = Look((0x38, 0x38, 0x3d), (0x5a, 0x5a, 0x61), (0xcf, 0xcf, 0xd6), WHITE, (0x6c, 0xb8, 0xff))
LIGHT = Look(WHITE, (0xc4, 0xc4, 0xcc), (0x4c, 0x4c, 0x55), INK, (0x00, 0x5f, 0xb8))


@lru_cache(maxsize=32)
def busy_sign(step, n, look):
    """eight dots in a ring; the strong one goes round, a step each second"""
    p, mid = Picture(n), n / 2
    for k in range(8):
        turn = math.pi * 2 * k / 8
        x, y, strong = mid + math.sin(turn) * n * .38, mid - math.cos(turn) * n * .38, 1 - (step - k) % 8 * .115
        p.paint(look.busy, lambda px, py: strong * min(1.0, max(0.0, n * .095 + .5 - math.hypot(px - x, py - y))))
    return p


@lru_cache(maxsize=16)
def pill_back(w, h, look, line):
    """the empty pill, as rows of blue, green, red (each already times its cover) and cover"""
    radius, out = min(h, w) * .24, bytearray()
    def cover(x, y, inset):
        dx, dy = max(radius - x, x - w + radius, 0), max(radius - y, y - h + radius, 0)
        d = radius - math.hypot(dx, dy) if dx and dy else min(x, y, w - x, h - y)
        return min(1.0, max(0.0, d - inset + .5))
    thick = max(1, round(h / 36))
    for y in range(h):
        for x in range(w):
            whole, inner = cover(x + .5, y + .5, 0), cover(x + .5, y + .5, thick)
            out += bytes([*(round((b * inner + l * (1 - inner)) * whole) for b, l in zip(look.back[::-1], line[::-1])), round(whole * 255)])
    return bytes(out)


@lru_cache(maxsize=32)
def on_back(picture, back):
    """a sign laid on the pill's colour, a row of bytes for each line of it"""
    rows, n = [], picture.n
    for y in range(n):
        rows.append(b"".join(bytes([*(round(c * a + k * (1 - a)) for c, k in zip((q[2], q[1], q[0]), back[::-1])), 255])
                             for q in picture.px[y * n:y * n + n] for a in (q[3],)))
    return rows


class Plan(NamedTuple):
    """where things are in the pill, in pixels; `texts` = (which text, its font size, its left, its middle)"""
    kind: str
    w: int
    h: int
    sign: int
    sign_at: tuple
    texts: tuple


def plans(thick, dpi, upright, measure):
    """the pill's shapes for a taskbar this thick, the best first: the app's name over the time, or before it on a low
    taskbar, then the sign and the time alone. `measure(text name, font size)`: the widest that text gets."""
    u = lambda v: round(v * dpi / 96)
    h = min(thick - 2 * u(4), u(40))
    if upright:                                      # a taskbar at the side of the screen: the time under the sign
        size, sign = u(12), u(18)
        w = thick - 2 * u(4)
        return [Plan("small", w, u(48), sign, ((w - sign) // 2, u(6)), (("time", size, (w - measure("time", size)) // 2, u(35)),))]
    pad, gap, out = u(9), u(7), []
    if h >= u(36):
        sign, small, big = u(20), u(11), u(14)
        x = pad + sign + gap
        out.append(Plan("full", x + max(measure("name", small), measure("state", big)) + pad + u(1), h, sign, (pad, (h - sign) // 2),
                        (("name", small, x, round(h * .30)), ("state", big, x, round(h * .68)))))
    else:
        sign, size = min(u(16), h - u(6)), min(u(13), h - u(6))
        x = pad + sign + gap
        out.append(Plan("full", x + measure("line", size) + pad, h, sign, (pad, (h - sign) // 2), (("line", size, x, h // 2),)))
    sign, size, x = min(u(18), h - u(6)), min(u(13), h - u(6)), u(7)
    out.append(Plan("small", x + sign + u(5) + measure("time", size) + u(8), h, sign, (x, (h - sign) // 2), (("time", size, x + sign + u(5), h // 2),)))
    return out


def place(bar, edge, taken, sizes, gap):
    """Where a pill goes along the taskbar: (which of `sizes`, its start), or None. `bar` = the taskbar's start and end,
    `edge` = where the notification area starts, `taken` = the parts in use as (start, end). As near to `edge` as there is
    room, and in that half of the taskbar: a free place at the other end of it would not be looked at."""
    parts = sorted(((a, b) for a, b in taken if b > a and a < edge), key=lambda t: -t[1])
    for which, size in enumerate(sizes):
        end = edge
        for a, b in [*parts, (bar[0], bar[0])]:
            if end <= (bar[0] + bar[1]) / 2: break
            if end - b >= size + 2 * gap: return which, end - gap - size
            end = min(end, a)
    return None


# ---------------------------------------------------------------- Windows
class Buttons:
    """The taskbar's own buttons, through UI Automation (its old windows no longer tell): read in a thread of its own, as
    Explorer may take its time. `found` = (the taskbar, the buttons' boxes, the notification area's boxes), or None."""

    def __init__(self):
        self.found, self.bar, self.look = None, None, threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def ask(self, bar):
        self.bar = bar; self.look.set()

    def run(self):
        try: self.start()
        except Exception as e: alert.log(f"no UI Automation: {e!r}"); return
        failed, said = 0, False
        while True:
            self.look.wait(); self.look.clear()
            bar = self.bar
            try: self.found = bar, *self.read(bar); failed = 0
            except Exception as e:
                failed += 1                      # Explorer busy or starting again, most of the time: what was read last still holds
                if failed > 2: self.found = None
                if not said: said = True; alert.log(f"the taskbar's buttons: {e!r}")

    def start(self):
        import ctypes, uuid
        from ctypes import wintypes as w
        self.c, self.w = ctypes, w
        guid = lambda text: (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)
        ole = self.ole = ctypes.OleDLL("ole32"); self.text = ctypes.OleDLL("oleaut32")
        ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, ctypes.c_void_p]
        self.text.SysFreeString.argtypes, self.text.SysFreeString.restype = [ctypes.c_void_p], None
        ole.CoInitializeEx(None, 0)
        self.uia = ctypes.c_void_p()             # CUIAutomation, IUIAutomation
        ole.CoCreateInstance(guid("ff48dba4-60ef-4201-aa87-54103eef594e"), None, 1, guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"), ctypes.byref(self.uia))

        class VARIANT(ctypes.Structure): _fields_ = [("kind", w.USHORT), ("gap", w.USHORT * 3), ("value", ctypes.c_longlong), ("more", ctypes.c_longlong)]
        self.is_button, self.wanted = ctypes.c_void_p(), ctypes.c_void_p()
        self.call(self.uia, 23, (ctypes.c_int, 30003), (VARIANT, VARIANT(3, (0, 0, 0), 50000, 0)), self.out(self.is_button))     # control type = button
        self.call(self.uia, 20, self.out(self.wanted))                                                                           # CreateCacheRequest
        for prop in (30001, 30012): self.call(self.wanted, 3, (ctypes.c_int, prop))                                              # box, class name

    def out(self, value):
        return self.c.c_void_p, self.c.addressof(value)

    def call(self, obj, slot, *args):
        """a method of a COM object by its place in the table; each argument with its type"""
        c = self.c
        table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
        hr = c.WINFUNCTYPE(c.c_int32, c.c_void_p, *[t for t, _ in args])(table[slot])(obj, *[v for _, v in args])
        if hr < 0: raise OSError(f"0x{hr & 0xFFFFFFFF:08X}")

    def read(self, bar):
        c, w, P = self.c, self.w, self.c.c_void_p
        root, found, count, buttons, tray, held = P(), P(), c.c_int(), [], [], []
        try:
            self.call(self.uia, 6, (w.HWND, bar), self.out(root)); held.append(root)                                             # ElementFromHandle
            self.call(root, 8, (c.c_int, 4), (P, self.is_button), (P, self.wanted), self.out(found)); held.append(found)         # FindAllBuildCache, descendants
            self.call(found, 3, self.out(count))
            for k in range(count.value):
                one, box, name = P(), w.RECT(), P()
                self.call(found, 4, (c.c_int, k), self.out(one)); held.append(one)
                self.call(one, 75, self.out(box)); self.call(one, 62, self.out(name))                                            # cached box and class
                kind = c.wstring_at(name) if name else ""
                self.text.SysFreeString(name)
                if box.right > box.left and box.bottom > box.top:
                    (tray if kind.startswith("SystemTray.") else buttons).append((box.left, box.top, box.right, box.bottom))
        finally:
            for obj in held:
                if obj: c.WINFUNCTYPE(c.c_uint32, P)(c.cast(obj, c.POINTER(c.POINTER(P)))[0][2])(obj)                            # Release
        if not buttons and not tray: raise OSError("no buttons")
        return buttons, tray


class Taskbar:
    """The one window of this program: the pill over the taskbar, and the icon's owner when that stands in."""
    NAME = "AISuiteAgentTray"

    def __init__(self, app, pid, on_click):
        import ctypes
        from ctypes import wintypes as w
        self.app, self.c, self.w = app, ctypes, w
        PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class CLASS(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", PROC), ("class_extra", ctypes.c_int), ("window_extra", ctypes.c_int), ("instance", w.HINSTANCE),
                        ("icon", w.HICON), ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        class DATA(ctypes.Structure):       # NOTIFYICONDATAW
            _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT), ("message", w.UINT), ("icon", w.HICON),
                        ("tip", w.WCHAR * 128), ("state", w.DWORD), ("state_mask", w.DWORD), ("info", w.WCHAR * 256), ("version", w.UINT),
                        ("info_title", w.WCHAR * 64), ("info_flags", w.DWORD), ("guid", ctypes.c_byte * 16), ("balloon", w.HICON)]

        def take(dll, functions):
            for name, result, *args in functions:
                f = getattr(dll, name); f.restype, f.argtypes = result, args
            return dll
        INT, PTR = ctypes.c_int, ctypes.c_void_p
        self.user = user = take(ctypes.WinDLL("user32"), (
            ("DefWindowProcW", ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM), ("RegisterClassW", w.ATOM, ctypes.POINTER(CLASS)),
            ("CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, INT, INT, INT, INT, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID),
            ("DestroyWindow", w.BOOL, w.HWND), ("DestroyIcon", w.BOOL, w.HICON), ("RegisterWindowMessageW", w.UINT, w.LPCWSTR), ("LoadCursorW", w.HANDLE, w.HINSTANCE, PTR),
            ("FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR), ("FindWindowExW", w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR),
            ("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM), ("SetWindowTextW", w.BOOL, w.HWND, w.LPCWSTR),
            ("PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT), ("DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(w.MSG)),
            ("MsgWaitForMultipleObjects", w.DWORD, w.DWORD, w.LPVOID, w.BOOL, w.DWORD, w.DWORD),
            ("CreateIconFromResourceEx", w.HICON, w.LPCVOID, w.DWORD, w.BOOL, w.DWORD, INT, INT, w.UINT),
            ("SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE), ("GetDpiForWindow", w.UINT, w.HWND), ("GetSystemMetricsForDpi", INT, INT, w.UINT),
            ("GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)), ("GetWindow", w.HWND, w.HWND, w.UINT), ("IsWindowVisible", w.BOOL, w.HWND),
            ("GetWindowLongPtrW", ctypes.c_ssize_t, w.HWND, INT), ("SetWindowLongPtrW", ctypes.c_ssize_t, w.HWND, INT, ctypes.c_ssize_t),
            ("SetWindowPos", w.BOOL, w.HWND, w.HWND, INT, INT, INT, INT, w.UINT), ("ShowWindow", w.BOOL, w.HWND, INT), ("GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT)),
            ("MonitorFromWindow", w.HANDLE, w.HWND, w.DWORD), ("GetMonitorInfoW", w.BOOL, w.HANDLE, PTR), ("GetDC", w.HDC, w.HWND),
            ("UpdateLayeredWindow", w.BOOL, w.HWND, w.HDC, PTR, PTR, w.HDC, PTR, w.DWORD, PTR, w.DWORD)))
        self.gdi = take(ctypes.WinDLL("gdi32"), (
            ("CreateCompatibleDC", w.HDC, w.HDC), ("CreateDIBSection", w.HBITMAP, w.HDC, PTR, w.UINT, ctypes.POINTER(PTR), w.HANDLE, w.DWORD),
            ("SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ), ("DeleteObject", w.BOOL, w.HGDIOBJ), ("SetBkMode", INT, w.HDC, INT), ("SetTextColor", w.DWORD, w.HDC, w.DWORD),
            ("CreateFontW", w.HFONT, INT, INT, INT, INT, INT, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.LPCWSTR),
            ("GetTextExtentPoint32W", w.BOOL, w.HDC, w.LPCWSTR, INT, ctypes.POINTER(w.SIZE)), ("TextOutW", w.BOOL, w.HDC, INT, INT, w.LPCWSTR, INT), ("GdiFlush", w.BOOL)))
        self.shell = take(ctypes.WinDLL("shell32"), (("Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(DATA)),))
        instance = take(ctypes.WinDLL("kernel32"), (("GetModuleHandleW", w.HMODULE, w.LPCWSTR),)).GetModuleHandleW(None)
        user.SetProcessDpiAwarenessContext(w.HANDLE(-4))       # each screen's own: sharp, not stretched
        CALLBACK, CLOSE, again = 0x8001, 0x0010, user.RegisterWindowMessageW("TaskbarCreated")
        self.closed = False

        def proc(hwnd, message, wp, lp):
            if message == 0x0021: return 3                       # WM_MOUSEACTIVATE: the click does not give us the keys
            if message == 0x0202: on_click(); return 0           # the left button let go on the pill
            if message == CALLBACK:
                if lp & 0xFFFF == 0x0202: on_click()             # and on the icon
                return 0
            if message == again: self.icon_on = False            # Explorer started again with no icons: added at the next draw
            if message == CLOSE: self.closed = True; return 0
            return user.DefWindowProcW(hwnd, message, wp, lp)
        self.proc = PROC(proc)
        # one pill for each app: an earlier run's goes first
        until = time.monotonic() + 2
        while (before := user.FindWindowW(self.NAME, str(pid))) and time.monotonic() < until:
            user.PostMessageW(before, CLOSE, 0, 0); time.sleep(.03)
        user.RegisterClassW(ctypes.byref(CLASS(proc=self.proc, instance=instance, cursor=user.LoadCursorW(None, 32649), name=self.NAME)))     # the hand
        # WS_EX_NOACTIVATE, LAYERED, TOOLWINDOW, TOPMOST; WS_POPUP: never the keys, never in Alt+Tab
        self.hwnd = user.CreateWindowExW(0x08080088, self.NAME, str(pid), 0x80000000, 0, 0, 0, 0, None, None, instance, None)
        if not self.hwnd: raise ctypes.WinError()
        self.born = time.time_ns() // 1000
        user.SetWindowLongPtrW(self.hwnd, -21, self.born)        # GWLP_USERDATA: the other apps' pills read it, the oldest is next to the edge
        self.data = DATA(size=ctypes.sizeof(DATA), hwnd=self.hwnd, id=1, flags=0x1 | 0x2 | 0x4, message=CALLBACK)    # message, icon, tip
        self.icon, self.icon_on, self.pill_on, self.no_place = None, False, False, None       # the icon's picture, what is shown, since when no place
        self.buttons, self.scanned, self.old, self.bar, self.plans, self.drawn = Buttons(), 0.0, None, None, None, None
        self.memory, self.canvas, self.fonts, self.longest = self.gdi.CreateCompatibleDC(None), None, {}, "00:00"
        self.every = NEAR
        self.gdi.SetBkMode(self.memory, 1)

    # ---- where
    def box(self, hwnd):
        r = self.w.RECT()
        return (r.left, r.top, r.right, r.bottom) if hwnd and self.user.GetWindowRect(hwnd, self.c.byref(r)) else None

    def screen(self, hwnd):
        info = (self.w.DWORD * 10)(40)
        self.user.GetMonitorInfoW(self.user.MonitorFromWindow(hwnd, 2), info)
        return tuple(self.c.c_int(v).value for v in info[1:5])

    def others(self):
        """the pills of other apps that were here first"""
        out, hwnd = [], None
        while hwnd := self.user.FindWindowExW(None, hwnd, self.NAME, None):
            if hwnd != self.hwnd and self.user.IsWindowVisible(hwnd) and (self.user.GetWindowLongPtrW(hwnd, -21), hwnd) < (self.born, self.hwnd):
                out.append(self.box(hwnd))
        return out

    def spot(self, now):
        """(the pill's plan, x, y) for this moment, "away" while the taskbar itself is, or None: no place to be found"""
        bar = self.user.FindWindowW("Shell_TrayWnd", None)
        whole = self.box(bar)
        if not whole: self.bar = None; return None
        self.bar = bar
        upright = whole[3] - whole[1] > whole[2] - whole[0]
        # Windows takes "always on top" from the taskbar while something fills its screen; one that hides itself leaves
        screen = self.screen(bar)
        out = max(screen[0] - whole[0], screen[1] - whole[1], whole[2] - screen[2], whole[3] - screen[3])
        if not (self.user.IsWindowVisible(bar) and self.user.GetWindowLongPtrW(bar, -20) & 0x8) or out > 2: return "away"
        old = whole, self.box(self.user.FindWindowExW(bar, None, "TrayNotifyWnd", None))
        if old != self.old or now - self.scanned > self.every: self.old, self.scanned = old, now; self.buttons.ask(bar)
        found = self.buttons.found
        if not found or found[0] != bar: return None
        axis, dpi = (1 if upright else 0), self.user.GetDpiForWindow(bar) or 96
        thick = whole[3 - axis] - whole[1 - axis]
        # where the notification area starts: its buttons know best, Windows 10 has it as a window
        starts = [b[axis] for b in found[2]] or ([old[1][axis]] if old[1] else [])
        starts = [v for v in starts if whole[axis] < v < whole[axis + 2]]
        if not starts: return None
        key = thick, dpi, upright, self.longest
        if self.plans is None or self.plans[0] != key: self.plans = key, plans(thick, dpi, upright, self.widest)
        ways = self.plans[1]
        taken = [(b[axis], b[axis + 2]) for b in [*found[1], *self.others()] if b]
        at = place((whole[axis], whole[axis + 2]), min(starts), taken, [p.h if upright else p.w for p in ways], round(6 * dpi / 96))
        self.every = NEAR
        if at is None: return None
        if at[1] - max((b for a, b in taken if a < at[1]), default=whole[axis]) > 200 * dpi / 96: self.every = SCAN       # four new buttons fit
        plan = ways[at[0]]
        across = whole[1 - axis] + (thick - (plan.w if upright else plan.h)) // 2
        return (plan, across, at[1]) if upright else (plan, at[1], across)

    # ---- the pill
    def font(self, size, bold):
        if (size, bold) not in self.fonts:        # Windows' own; smooth edges without colour fringes, as the taskbar's text
            self.fonts[size, bold] = self.gdi.CreateFontW(-size, 0, 0, 0, 600 if bold else 400, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
        self.gdi.SelectObject(self.memory, self.fonts[size, bold])

    def width(self, text, size, bold):
        self.font(size, bold)
        s = self.w.SIZE(); self.gdi.GetTextExtentPoint32W(self.memory, text, len(text), self.c.byref(s))
        return s.cx, s.cy

    def widest(self, name, size):
        """room for whatever this text becomes in the run: the pill keeps its size from the first second to the end"""
        may = {"name": [self.app], "time": [self.longest], "state": [f"Done {self.longest}", *SAYS.values()],
               "line": [f"{self.app} {self.longest}", f"Done {self.longest}", *SAYS.values()]}[name]
        return max(self.width(t, size, name != "name")[0] for t in may)

    def paint(self, plan, x, y, kind, secs, light):
        c, w, look = self.c, self.w, LIGHT if light else DARK
        time_text = clock(secs)
        state = time_text if not kind else f"Done {time_text}" if kind == "done" else SAYS[kind]
        texts = {"name": self.app, "time": time_text, "state": state, "line": state if kind else f"{self.app} {time_text}"}
        if self.drawn == (plan, x, y, kind, texts["time"], light): return
        self.drawn = plan, x, y, kind, texts["time"], light
        if self.canvas is None or self.canvas[:2] != (plan.w, plan.h):
            head = (c.c_byte * 40).from_buffer_copy(struct.pack("<IiiHHIIiiII", 40, plan.w, -plan.h, 1, 32, 0, 0, 0, 0, 0, 0))
            at = c.c_void_p()
            bitmap = self.gdi.CreateDIBSection(self.memory, head, 0, c.byref(at), None, 0)
            if not bitmap: raise c.WinError()
            self.gdi.SelectObject(self.memory, bitmap)
            if self.canvas: self.gdi.DeleteObject(self.canvas[2])
            self.canvas = plan.w, plan.h, bitmap, memoryview((c.c_ubyte * (plan.w * plan.h * 4)).from_address(at.value)).cast("B")
        pixels = self.canvas[3]
        back = pill_back(plan.w, plan.h, look, {"done": GREEN, "failed": RED, "question": AMBER}.get(kind, look.line))
        self.gdi.GdiFlush()
        pixels[:] = back
        sign = end_icon(kind, plan.sign) if kind else busy_sign(int(secs) % 8, plan.sign, look)
        for row, line in enumerate(on_back(sign, look.back)):
            o = ((plan.sign_at[1] + row) * plan.w + plan.sign_at[0]) * 4
            pixels[o:o + len(line)] = line
        for name, size, left, middle in plan.texts:
            colour = look.name if name == "name" else look.text
            self.gdi.SetTextColor(self.memory, colour[0] | colour[1] << 8 | colour[2] << 16)
            high = self.width(texts[name], size, name != "name")[1]
            self.gdi.TextOutW(self.memory, left, middle - high // 2, texts[name], len(texts[name]))
        self.gdi.GdiFlush()
        pixels[3::4] = back[3::4]                 # drawing text clears how solid the pixels are
        self.user.UpdateLayeredWindow(self.hwnd, None, c.byref(w.POINT(x, y)), c.byref(w.SIZE(plan.w, plan.h)), self.memory,
                                      c.byref(w.POINT(0, 0)), 0, c.byref(w.DWORD(0x01FF0000)), 2)      # each pixel's own cover

    def keep_above(self):
        """a click on the taskbar puts it over the pill: back on top, without the keys"""
        hwnd = self.bar
        for _ in range(60):
            hwnd = self.user.GetWindow(hwnd, 3)      # GW_HWNDPREV: the next one above
            if hwnd == self.hwnd: return
            if not hwnd: break
        self.user.SetWindowPos(self.hwnd, self.w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0200)      # HWND_TOPMOST; no size, move, keys, owner

    def hide(self):
        if self.pill_on: self.user.ShowWindow(self.hwnd, 0); self.pill_on = False

    def draw(self, kind, secs, light, tip):
        """the run as it is now; `kind` = how it ended, None while the Agent works"""
        now = time.monotonic()
        # room for 10 minutes and more from the start, for hours when they come
        self.longest = re.sub(r"\d", "0", clock(max(secs, 600 if secs < 3600 else 0)))
        spot = self.spot(now)
        if isinstance(spot, tuple):
            self.no_place = None
            self.paint(*spot, kind, secs, light)
            if not self.pill_on: self.user.ShowWindow(self.hwnd, 4); self.pill_on = True       # SW_SHOWNOACTIVATE
            self.keep_above()
            self.drop_icon()
            return
        self.hide()
        if spot == "away": self.no_place = None; return
        self.no_place = self.no_place or now
        if self.icon_on or now - self.no_place > LOST: self.draw_icon(kind, secs, light, tip)

    # ---- the icon that stands in for it
    def draw_icon(self, kind, secs, light, tip):
        """an icon Windows lost (Explorer started again) is added once more"""
        n = min(64, max(16, self.user.GetSystemMetricsForDpi(49, (self.user.GetDpiForWindow(self.bar) if self.bar else 0) or 96)))      # SM_CXSMICON
        picture = end_icon(kind, n) if kind else time_icon(short(secs), n, light)
        if self.icon_on and picture is self.icon and tip == self.data.tip: return
        old = None
        if picture is not self.icon:
            data = icon_bytes(picture)
            handle = self.user.CreateIconFromResourceEx(data, len(data), True, 0x30000, picture.n, picture.n, 0)
            if handle: old, self.data.icon, self.icon = self.data.icon, handle, picture
        self.data.tip = tip
        if not (self.icon_on and self.shell.Shell_NotifyIconW(1, self.c.byref(self.data))):       # NIM_MODIFY
            self.icon_on = bool(self.shell.Shell_NotifyIconW(0, self.c.byref(self.data)))         # NIM_ADD
        if old: self.user.DestroyIcon(old)

    def drop_icon(self):
        if self.icon_on: self.shell.Shell_NotifyIconW(2, self.c.byref(self.data)); self.icon_on = False      # NIM_DELETE

    # ---- the rest
    @staticmethod
    def light():
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
        except OSError: return False

    def wait(self):
        """lets Windows' messages in until it is time to look again: soon while the pointer is on the taskbar, as a click
        there covers the pill"""
        p = self.w.POINT(); self.user.GetCursorPos(self.c.byref(p))
        near = self.pill_on and self.old and self.old[0][0] <= p.x < self.old[0][2] and self.old[0][1] <= p.y < self.old[0][3]
        self.user.MsgWaitForMultipleObjects(0, None, False, 25 if near else 100, 0x04FF)      # QS_ALLINPUT
        msg = self.w.MSG()
        while self.user.PeekMessageW(self.c.byref(msg), None, 0, 0, 1): self.user.DispatchMessageW(self.c.byref(msg))

    def remove(self):
        self.drop_icon()
        self.user.DestroyWindow(self.hwnd)


# ---------------------------------------------------------------- one run
class Told:
    """what the panel says, read as it comes"""

    def __init__(self, fd=0):
        self.end, self.text, self.over = None, "", False
        threading.Thread(target=self.read, args=(fd,), daemon=True).start()

    def read(self, fd):
        rest = b""
        try:
            while piece := os.read(fd, 4096):        # not sys.stdin: its lock would hold this program's end up
                *lines, rest = (rest + piece).split(b"\n")
                for line in lines: self.take(line)
        except OSError: pass
        self.over = True

    def take(self, line):
        try:
            v = json.loads(line)
            if v["end"] in ENDS: self.text, self.end = alert.clean(str(v.get("text", "")), 60), v["end"]
        except (ValueError, KeyError, TypeError): pass


def follow(app, pid, secs, told):
    """the pill from now until it has to go"""
    windows, clicked = alert.Windows(pid), []
    def click():
        clicked.append(True)
        if not windows.bring_front(): alert.log("Windows did not let the app's window come to the front")
    bar = Taskbar(app, pid, click)
    began, ended, seen, checked, total = time.monotonic() - secs, None, False, 0.0, 0.0
    try:
        while not (told.over or bar.closed):
            now = time.monotonic()
            if now - checked > 1:
                checked = now
                if not alert.alive(pid): break
                light = bar.light()
            if told.end:
                if ended is None: ended, seen, total, clicked[:] = now, windows.in_front(), said_time(told.text, now - began), []
                if clicked or (now - ended > SEEN if seen else windows.in_front()): break
                bar.draw(told.end, total, light, f"{app}: {told.text}")
            else:
                bar.draw(None, now - began, light, f"{app}: working {clock(now - began)}")
            bar.wait()
    finally: bar.remove()


def said_time(text, otherwise):
    """the run's time as the panel counted it, from "Done in 1:24" """
    m = re.search(r"(?:(\d+):)?(\d+):(\d\d)", text)
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) if m else otherwise


def main(argv):
    p = argparse.ArgumentParser(prog="agent_tray.py")
    p.add_argument("--app", default="AI Suite"); p.add_argument("--pid", type=int, required=True); p.add_argument("--secs", type=float, default=0.0)
    a = p.parse_args(argv)
    if not alert.WIN: return
    try: follow(alert.clean(a.app, 60) or "AI Suite", a.pid, a.secs, Told())
    except Exception as e: alert.log(f"the pill on the taskbar: {e!r}")


if __name__ == "__main__":
    main(sys.argv[1:])
    os._exit(0)      # the thread that reads the input may still wait there
