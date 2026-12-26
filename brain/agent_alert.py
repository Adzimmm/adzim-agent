#!/usr/bin/env python3
"""The Agent's alert: a short sound, and a notification that opens the app when it is clicked.

  agent_alert.py <done|failed|question> --app <title> --pid <the app's pid> [--sound] [--notify] [--text <line>]

The panel (adzim-agent/src/alert.rs) runs it when the Agent has finished; the contract is section 3 of
adzim/SUITE-FORMAT.md in filmcraft-adzim. Standard library only. It ends by itself and never bothers the editor: what
goes wrong is written to ADZIM_DIR/alert.log, or nowhere.

Windows: a notification of Windows' own list, so with Do Not Disturb on it waits there; the app's button on the taskbar
flashes too. This program stays until the click, until the app is in front again or closed, or SHOWN seconds; then the
notification goes with it. No installed package, shortcut or admin rights: only the name and picture to show are kept, in
HKCU\\Software\\Classes\\AppUserModelId\\AISuite.<app>. The click gives this program the right to bring the app to the front.
Mac: osascript shows it (macOS gives a click on it to Script Editor, not to the app)."""
import argparse, os, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = sys.platform == "win32"
WORDS = {"done": "The Agent has finished.", "failed": "The Agent could not finish.", "question": "The Agent asks you something."}
SHOWN = 180           # seconds a notification can still be clicked
RECORDING_MAX = 12 * 3600   # a note older than this was left by a crash


def log(line):
    try:
        f = Path(os.environ["ADZIM_DIR"]) / "alert.log"
        if f.is_file() and f.stat().st_size > 50_000: f.unlink()
        with open(f, "a", encoding="utf-8") as out: out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except Exception: pass


def clean(text, units):
    """text from the command line as one short line: no control characters, at most `units` UTF-16 units (Windows'
    fields are that long), and no leading "-", which osascript would read as an option"""
    line = " ".join("".join(c if c.isprintable() else " " for c in text or "").split()).lstrip("-").strip()
    cut = line.encode("utf-16-le", "ignore")[:units * 2]
    return cut.decode("utf-16-le", "ignore")


def arguments(argv):
    p = argparse.ArgumentParser(prog="agent_alert.py")
    p.add_argument("kind", choices=list(WORDS))
    p.add_argument("--app", default="AI Suite")
    p.add_argument("--pid", type=int, default=0)
    p.add_argument("--sound", action="store_true")
    p.add_argument("--notify", action="store_true")
    p.add_argument("--text", default="")
    a = p.parse_args(argv)
    a.app = clean(a.app, 60) or "AI Suite"
    a.text = clean(a.text, 200)
    return a


# ---------------------------------------------------------------- the sound
def alive(pid):
    if pid <= 0: return False
    if WIN:   # os.kill(pid, 0) would send Ctrl+C on Windows
        import ctypes
        k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h: return False
        code = ctypes.c_ulong(); h = ctypes.c_void_p(h)
        ok = k.GetExitCodeProcess(h, ctypes.byref(code)); k.CloseHandle(h)
        return bool(ok) and code.value == 259   # STILL_ACTIVE
    try: os.kill(pid, 0); return True
    except PermissionError: return True
    except OSError: return False


def shared_dir():
    base = os.environ.get("LOCALAPPDATA") if WIN else str(Path.home() / "Library" / "Application Support")
    return Path(base) / "AI Suite Data" if base else None


def recording():
    """AudioAI records on this computer (its note, `set_recording` in adzim-agent/src/lib.rs): a sound of any app of the
    suite would be in the take"""
    try:
        f = shared_dir() / "recording"
        return time.time() - f.stat().st_mtime < RECORDING_MAX and alive(int(f.read_text()))
    except Exception: return False


def sound_file(kind):
    """the suite's shared sound (AI Suite Data/agent/sounds, put there by tools/install_shared.sh: one change for every
    app), else this app's own"""
    base = shared_dir()
    shared = base / "agent" / "sounds" / f"{kind}.wav" if base else None
    return shared if shared and shared.is_file() else HERE / "sounds" / f"{kind}.wav"


def play(kind):
    f = sound_file(kind)
    if not f.is_file(): raise FileNotFoundError(f)
    if WIN:
        import winsound
        winsound.PlaySound(str(f), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
    elif sys.platform == "darwin":
        subprocess.run(["/usr/bin/afplay", str(f)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


# ---------------------------------------------------------------- the notification
def notify_mac(title, text):
    # the words are arguments of the script, never part of it
    script = ["on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run"]
    subprocess.run(["/usr/bin/osascript", *[w for line in script for w in ("-e", line)], title, text],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


class Windows:
    """the app's windows, through user32"""

    def __init__(self, pid):
        import ctypes
        from ctypes import wintypes as w
        self.pid, self.c, self.w = pid, ctypes, w
        self.EACH = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        user = ctypes.WinDLL("user32")
        for name, result, *args in (
                ("GetForegroundWindow", w.HWND), ("SetForegroundWindow", w.BOOL, w.HWND), ("EnumWindows", w.BOOL, self.EACH, w.LPARAM),
                ("GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)), ("GetWindow", w.HWND, w.HWND, w.UINT),
                ("IsWindowVisible", w.BOOL, w.HWND), ("IsWindowEnabled", w.BOOL, w.HWND), ("IsIconic", w.BOOL, w.HWND),
                ("ShowWindow", w.BOOL, w.HWND, ctypes.c_int), ("GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)),
                ("GetLastActivePopup", w.HWND, w.HWND), ("FlashWindowEx", w.BOOL, ctypes.c_void_p)):
            f = getattr(user, name); f.restype, f.argtypes = result, args
        self.user = user

    def pid_of(self, hwnd):
        p = self.w.DWORD(); self.user.GetWindowThreadProcessId(hwnd, self.c.byref(p))
        return p.value

    def main(self):
        """the app's main window: its largest one that belongs to no other (a minimised one counts as the largest)"""
        found = []
        def look(hwnd, _):
            if self.user.IsWindowVisible(hwnd) and not self.user.GetWindow(hwnd, 4) and self.pid_of(hwnd) == self.pid:   # GW_OWNER
                r = self.w.RECT(); self.user.GetWindowRect(hwnd, self.c.byref(r))
                size = 1 << 40 if self.user.IsIconic(hwnd) else (r.right - r.left) * (r.bottom - r.top)
                if size > 0: found.append((size, hwnd))
            return True
        self.user.EnumWindows(self.EACH(look), 0)
        return max(found)[1] if found else None

    def in_front(self):
        front = self.user.GetForegroundWindow()     # a window just minimised can still be this one
        return self.pid_of(front) == self.pid and not self.user.IsIconic(front)

    def bring_front(self):
        """Windows lets a program do this only right after the editor clicked something of its own: the notification"""
        main = self.main()
        if not main: return False
        if self.user.IsIconic(main): self.user.ShowWindow(main, 9)       # SW_RESTORE (maximised again if it was)
        target = main if self.user.IsWindowEnabled(main) else (self.user.GetLastActivePopup(main) or main)   # an open dialog has the keys
        for _ in range(10):
            self.user.SetForegroundWindow(target)
            if self.in_front(): return True
            time.sleep(0.05)
        return False

    def flash(self):
        """the app's button on the taskbar: it flashes three times and stays lit until the app is in front"""
        c, w = self.c, self.w
        class FLASH(c.Structure):
            _fields_ = [("size", w.UINT), ("hwnd", w.HWND), ("flags", w.DWORD), ("count", w.UINT), ("every", w.DWORD)]
        main = self.main()
        if main: self.user.FlashWindowEx(c.byref(FLASH(c.sizeof(FLASH), main, 0x2, 3, 0)))   # FLASHW_TRAY


def register_name(title):
    """The name and picture Windows shows on the notification, for this user only: a small key, written again only when
    it changes. Returns the notification's app id."""
    import winreg
    app_id = "AISuite." + ("".join(ch for ch in title if ch.isalnum()) or "Agent")
    icon = HERE / "icon.png"
    want = {"DisplayName": title, **({"IconUri": str(icon)} if icon.is_file() else {})}
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\AppUserModelId\\" + app_id) as key:
        for name, value in want.items():
            try: same = winreg.QueryValueEx(key, name)[0] == value
            except OSError: same = False
            if not same: winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    return app_id


def toast_xml(title, text):
    """the notification as Windows reads it; the words are escaped, and it is silent (the sound is ours)"""
    from xml.sax.saxutils import escape
    return (f'<toast><visual><binding template="ToastGeneric"><text>{escape(title)}</text><text>{escape(text)}</text>'
            '</binding></visual><audio silent="true"/></toast>')


class Toast:
    """One Windows notification (Windows.UI.Notifications), called through its COM tables: Python has no module for it."""

    def __init__(self, app_id, xml, on_click):
        import ctypes, uuid
        self.c = c = ctypes
        self.guid = lambda text: (c.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)
        self.com = com = c.WinDLL("combase")
        com.WindowsCreateString.argtypes = [c.c_wchar_p, c.c_uint32, c.POINTER(c.c_void_p)]
        com.WindowsDeleteString.argtypes = [c.c_void_p]
        com.RoActivateInstance.argtypes = [c.c_void_p, c.POINTER(c.c_void_p)]
        com.RoGetActivationFactory.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p)]
        self.check(com.RoInitialize(1))      # any thread: the click comes on one of Windows' own
        doc = c.c_void_p()
        with_name = self.string("Windows.Data.Xml.Dom.XmlDocument")
        self.check(com.RoActivateInstance(with_name, c.byref(doc)))
        self.call(self.ask(doc, "6cd0e74e-ee65-4489-9ebf-ca43e87ba637"), 6, self.string(xml))                       # IXmlDocumentIO.LoadXml
        makes = self.factory("Windows.UI.Notifications.ToastNotification", "04124b20-82c6-4229-b109-fd9ed4662b53")
        self.toast = self.result(makes, 6, self.ask(doc, "f7f3a506-1e87-42d6-bcfb-b8c809fa5494"))                    # CreateToastNotification
        manager = self.factory("Windows.UI.Notifications.ToastNotificationManager", "50ac103f-d235-4598-bbef-98fe4d1a3ad4")
        self.notifier = self.result(manager, 7, self.string(app_id))                                                 # CreateToastNotifierWithId
        token = c.c_int64()
        self.call(self.toast, 11, self.handler(on_click), c.byref(token))                                            # add_Activated
        self.call(self.notifier, 6, self.toast)                                                                      # Show

    def hide(self):
        """takes it off the screen and out of Windows' list: a click would do nothing once this program has ended"""
        self.call(self.notifier, 7, self.toast)

    def check(self, hr):
        if hr < 0: raise OSError(f"Windows refused the notification (0x{hr & 0xFFFFFFFF:08X})")

    def string(self, text):
        h = self.c.c_void_p()
        self.check(self.com.WindowsCreateString(text, len(text.encode("utf-16-le")) // 2, self.c.byref(h)))
        return h       # freed when this program ends, a moment later

    def call(self, obj, slot, *args):
        """a method of a COM object by its place in the table"""
        c = self.c
        table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
        method = c.WINFUNCTYPE(c.c_int32, c.c_void_p, *[c.c_void_p] * len(args))(table[slot])
        self.check(method(obj, *[c.cast(a, c.c_void_p) for a in args]))

    def result(self, obj, slot, *args):
        out = self.c.c_void_p(); self.call(obj, slot, *args, self.c.byref(out))
        return out

    def ask(self, obj, iid):
        return self.result(obj, 0, self.guid(iid))       # QueryInterface

    def factory(self, name, iid):
        out = self.c.c_void_p()
        self.check(self.com.RoGetActivationFactory(self.string(name), self.guid(iid), self.c.byref(out)))
        return out

    def handler(self, on_click):
        """a COM object of ours that Windows calls on a click: TypedEventHandler<ToastNotification, IInspectable>"""
        c, P = self.c, self.c.c_void_p
        known = {bytes(self.guid(i)) for i in ("00000000-0000-0000-c000-000000000046", "94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90",
                                               "ab54de2d-97d9-5528-b6ad-105afe156530")}     # IUnknown, IAgileObject, the handler
        def query(this, iid, out):
            ours = c.string_at(iid, 16) in known
            c.cast(out, c.POINTER(P))[0] = this if ours else None
            return 0 if ours else -2147467262       # E_NOINTERFACE
        def invoke(this, sender, args):
            on_click()
            return 0
        kept = [c.WINFUNCTYPE(c.c_int32, P, P, P)(query), c.WINFUNCTYPE(c.c_uint32, P)(lambda this: 1),
                c.WINFUNCTYPE(c.c_uint32, P)(lambda this: 1), c.WINFUNCTYPE(c.c_int32, P, P, P)(invoke)]
        table = (P * 4)(*[c.cast(f, P) for f in kept])
        obj = (P * 1)(c.addressof(table))
        self.kept = kept, table, obj        # it lives as long as the notification
        return obj


def notify_windows(title, text, pid, shown=SHOWN):
    """shows it and waits for its end; true when it was clicked"""
    app, clicked = Windows(pid), threading.Event()
    def click():
        if not app.bring_front(): log("Windows did not let the app's window come to the front")
        clicked.set()
    app.flash()
    toast = Toast(register_name(title), toast_xml(title, text), click)
    began = time.monotonic()
    try:
        while not clicked.wait(0.2) and time.monotonic() - began < shown and alive(pid):
            if time.monotonic() - began > 1 and app.in_front(): break       # the editor is back in the app
    finally: toast.hide()
    return clicked.is_set()


def main(argv):
    a = arguments(argv)
    sound = None
    def heard():
        try: play(a.kind)
        except Exception as e: log(f"sound: {e!r}")
    if a.sound and not recording():
        sound = threading.Thread(target=heard); sound.start()
    if a.notify:
        text = " ".join(t for t in (WORDS[a.kind], a.text) if t)
        try:
            if WIN: notify_windows(a.app, text, a.pid)
            elif sys.platform == "darwin": notify_mac(a.app, text)
        except Exception as e: log(f"notification: {e!r}")
    if sound: sound.join()


if __name__ == "__main__":
    main(sys.argv[1:])
