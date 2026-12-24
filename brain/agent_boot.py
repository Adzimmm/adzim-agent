#!/usr/bin/env python3
"""agent_boot: starts an app's brain, from the newest good copy this computer has.

  python -I agent_boot.py kraf_otak        (adzim_otak in PremiereAI)

Every app has a whole brain in its own `adzim` folder: this file, brain.json, kraf_otak.py and the rest. That copy is
the fallback. A newer one, released by the owner and shared by all the apps of this computer, is in SHARED/<version>/.
This program

1. picks the newest shared copy that is newer than the app's own, works with this app (`needs_protocol`) and is exactly
   what the owner signed; anything else means the app's own copy;
2. runs it as a child and waits for it. The panel and the launchers know this program's pid (brain.pid), and ending this
   program ends the brain too. A shared brain that ends with an error soon after its start is marked bad on this
   computer, and the app's own is started in its place;
3. now and then looks for a new release in the background. It is checked and put beside the others, and used the next
   time an app starts its brain: a brain that runs is never changed.

SHARED/<version>/.release/ keeps the release as it was downloaded (the signed JSON, its signature and the zip): before
each use every file is compared with it. SHARED/state.json: {"looked": {app version: time}, "newest": version, "bad": {version: why}}.
SHARED/use/<version>@<pid>: held (locked) while that version runs, so nobody deletes it.

Only Python's standard library, for 3.9 and later (the Mac's python3)."""
import base64, contextlib, hashlib, http.client, io, json, os, re, shutil, signal, stat, subprocess, sys, threading, time
import urllib.error, urllib.request, zipfile
from pathlib import Path

# ---------------------------------------------------------------- the owner's public key, here and nowhere else
# What release/make_key.py prints (44 characters of base64). More than one may be listed while a key is being replaced
# (release/RELEASING.md). With no real key here every downloaded brain is refused, and each app uses its own.
KEYS = ("YAgt8QMX3FBT27BaVKBsjtsbf7AZ+e/VgjkXYOxpGQk=",)

RELEASES = "https://github.com/Adzimmm/adzim-agent/releases/latest/download/"
MANIFEST, SIGNATURE = "brain-release.json", "brain-release.json.sig"

WIN = os.name == "nt"
NO_WINDOW = {"creationflags": 0x08000000} if WIN else {}   # CREATE_NO_WINDOW: no console flashing up
APP = Path(__file__).resolve().parent     # the app's own `adzim` folder
BRAINS = ("kraf_otak", "adzim_otak")      # what every release must have
FIRST_LOOK = 20                 # seconds after the start before the first look for a release
EVERY = 6 * 60 * 60             # seconds between two looks, over all the apps
SOON = 60                       # an error this soon after the start means the brain does not work here
GRACE = 2                       # seconds: was the brain ended together with this program, or by itself?
TIMEOUT = 20                    # seconds the server may stay silent
LONGEST = 10 * 60               # seconds for one whole download
MAX_JSON, MAX_ZIP, MAX_UNPACKED, MAX_FILES = 16 * 1024, 32 << 20, 64 << 20, 500
VERSION = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
LITTER = {".DS_Store", "desktop.ini", "Thumbs.db"}         # what the system itself drops into folders


class Refused(Exception):
    """a release or a shared copy that must not be used; the text says why"""


def log(msg): print(time.strftime("%H:%M:%S"), msg, flush=True)


def number(version):
    """"1.2.3" as (1, 2, 3), or None when it is not a version"""
    m = VERSION.fullmatch(version) if isinstance(version, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


# ---------------------------------------------------------------- Ed25519: checking a signature (RFC 8032, section 5.1)
P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
ROOT = pow(2, (P - 1) // 4, P)            # a square root of -1
ZERO = (0, 1, 1, 0)                       # points are (X, Y, Z, T), with x = X/Z, y = Y/Z, xy = T/Z


def add(a, b):
    e, f = (a[1] - a[0]) * (b[1] - b[0]) % P, (a[1] + a[0]) * (b[1] + b[0]) % P
    g, h = 2 * a[3] * b[3] * D % P, 2 * a[2] * b[2] % P
    e, f, g, h = f - e, h - g, h + g, f + e
    return e * f % P, g * h % P, f * g % P, e * h % P


def times(n, a):
    out = ZERO
    while n:
        if n & 1: out = add(out, a)
        a, n = add(a, a), n >> 1
    return out


def pack(a):
    z = pow(a[2], P - 2, P)
    x, y = a[0] * z % P, a[1] * z % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def unpack(raw):
    """the point 32 bytes stand for, or None: off the curve, or not written the one right way"""
    y = int.from_bytes(raw, "little")
    odd, y = y >> 255, y & (1 << 255) - 1
    if y >= P: return None
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    x = u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P) % P
    if (v * x * x - u) % P: x = x * ROOT % P
    if (v * x * x - u) % P or (x == 0 and odd): return None
    if x & 1 != odd: x = P - x
    return x, y, 1, x * y % P


BASE = unpack((4 * pow(5, P - 2, P) % P).to_bytes(32, "little"))


def verify(key, message, signature):
    """whether `signature` (64 bytes) is `key`'s (32 bytes) for `message`"""
    if len(key) != 32 or len(signature) != 64: return False
    a, s = unpack(key), int.from_bytes(signature[32:], "little")
    if a is None or s >= L: return False                       # S has one right form: a second one is a forgery's
    if pack(times(8, a)) == pack(ZERO): return False           # a key of small order "signs" anything
    k = int.from_bytes(hashlib.sha512(signature[:32] + key + message).digest(), "little") % L
    minus = (-a[0] % P, a[1], a[2], -a[3] % P)
    return pack(add(times(s, BASE), times(k, minus))) == signature[:32]   # R compared as bytes: only its right form fits


def keys():
    """the real keys in KEYS, as bytes"""
    out = []
    for k in KEYS:
        with contextlib.suppress(ValueError):
            raw = base64.b64decode(k, validate=True)
            if len(raw) == 32: out.append(raw)
    return out


# ---------------------------------------------------------------- a release: its JSON and its zip
def read_manifest(raw, sig):
    """brain-release.json, once its signature is found good"""
    try: signature = base64.b64decode(bytes(sig).strip(), validate=True)
    except ValueError: raise Refused("its signature cannot be read")
    if not any(verify(k, raw, signature) for k in keys()): raise Refused("its signature is not the owner's")
    try: m = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError): raise Refused("its description is not JSON")
    whole = lambda v: type(v) is int and v > 0
    if not isinstance(m, dict) or type(m.get("schema")) is not int or m["schema"] != 1:
        raise Refused("its description is in a form this app does not know")
    if not number(m.get("version")) or not whole(m.get("needs_protocol")) or not whole(m.get("size")) or m["size"] > MAX_ZIP \
            or m.get("file") != f"brain-{m['version']}.zip" or not re.fullmatch("[0-9a-f]{64}", str(m.get("sha256"))):
        raise Refused("its description has a missing or wrong value")
    return m


NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?<!\.)")
RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?")


def unzip(data):
    """{name: bytes} of a brain's zip, in memory. Names are plain ones with "/" between them: nothing absolute, no "..",
    no drive letters, no links, no two that differ in case only; and it can only unpack to so much"""
    files, seen, left = {}, set(), MAX_UNPACKED
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = z.infolist()
            if len(members) > MAX_FILES: raise Refused("its zip has too many files")
            for m in members:
                parts = m.orig_filename.split("/")
                if m.filename != m.orig_filename or len(parts) > 5 or not all(NAME.fullmatch(p) and not RESERVED.fullmatch(p) for p in parts):
                    raise Refused(f"its zip has a file name that is not allowed: {m.orig_filename[:80]!r}")
                kind = stat.S_IFMT(m.external_attr >> 16)
                if kind not in (0, stat.S_IFREG) or m.flag_bits & 1 or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise Refused(f"its zip has something that is not a plain file: {m.filename[:80]!r}")
                if m.filename.lower() in seen: raise Refused("its zip has the same file twice")
                seen.add(m.filename.lower())
                with z.open(m) as f: body = f.read(left + 1)   # what really comes out, whatever the zip says its size is
                left -= len(body)
                if left < 0: raise Refused("its zip unpacks to too much")
                files[m.filename] = body
    except Refused: raise
    except Exception as e: raise Refused(f"its zip cannot be read ({type(e).__name__})")
    return files


def contents(manifest, data):
    """the files of the zip a checked manifest names, once size, hash and the brain.json inside agree with it"""
    if len(data) != manifest["size"]: raise Refused(f"its zip has {len(data)} bytes, not {manifest['size']}")
    if hashlib.sha256(data).hexdigest() != manifest["sha256"]: raise Refused("its zip is not the one the owner signed")
    files = unzip(data)
    try: info = json.loads(files["brain.json"].decode("utf-8")); same = [info[k] == manifest[k] for k in ("version", "needs_protocol")]
    except (KeyError, ValueError, TypeError): same = [False]
    if not all(same): raise Refused("its brain.json does not agree with its description")
    if any(f"{b}.py" not in files for b in BRAINS): raise Refused("its zip is not a whole brain")
    return files


def check_copy(folder):
    """the manifest of the shared copy in `folder`, once every file in it is found to be the signed release's"""
    try:
        kept = folder / ".release"
        m = read_manifest((kept / MANIFEST).read_bytes(), (kept / SIGNATURE).read_bytes())
        if m["version"] != folder.name: raise Refused("it is another version than its folder says")
        files = contents(m, (kept / "brain.zip").read_bytes())
        there = set()
        for at, folders, names in os.walk(folder):
            for n in folders + names:
                f = Path(at) / n
                if f.is_symlink(): raise Refused(f"it has a link in it: {n}")
            there |= {(Path(at) / n).relative_to(folder).as_posix() for n in names if n not in LITTER}
        # nothing missing and nothing more: Python would run a planted .pyc or json.py too
        odd = there ^ (set(files) | {f".release/{n}" for n in (MANIFEST, SIGNATURE, "brain.zip")})
        if odd: raise Refused(f"a file is missing or does not belong there: {sorted(odd)[0]}")
        for n, body in files.items():
            if (folder / n).read_bytes() != body: raise Refused(f"{n} was changed")
        return m
    except OSError as e: raise Refused(f"it cannot be read ({type(e).__name__})")


# ---------------------------------------------------------------- the folder the apps share
def shared():
    if WIN: return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "AI Suite Data" / "brain"
    if sys.platform == "darwin": return Path.home() / "Library/Application Support/AI Suite Data/brain"
    return Path.home() / ".local/share/AI Suite Data/brain"


class Lock:
    """a file held by this process: the system lets go of it however the process ends"""

    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.f = path, open(path, "a+b")

    def take(self, wait=0.0):
        end = time.monotonic() + wait
        while True:
            try:
                if WIN:
                    import msvcrt
                    self.f.seek(0); msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except OSError:
                if time.monotonic() >= end: return False
                time.sleep(0.05)

    def drop(self, delete=False):
        self.f.close()                    # closing lets go of the lock
        if delete:
            with contextlib.suppress(OSError): self.path.unlink()


@contextlib.contextmanager
def alone(wait=10.0):
    """one process at a time changes the shared folder: short work only, never a download"""
    k = Lock(shared() / ".lock")
    try:
        if not k.take(wait): raise Refused("another app is changing the shared brains")
        yield
    finally: k.drop()


def read_state():
    """state.json; anything wrong in it counts as not there"""
    try: s = json.loads((shared() / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError): s = {}
    if not isinstance(s, dict): s = {}
    bad, looked = s.get("bad"), s.get("looked")
    looked = {k: t for k, t in looked.items() if type(t) in (int, float)} if isinstance(looked, dict) else {}
    return {"looked": looked, "newest": s.get("newest") if number(s.get("newest")) else "0.0.0",
            "bad": bad if isinstance(bad, dict) else {}}


def change_state(change):
    """state.json, changed by `change(state)`; call it inside alone()"""
    s = read_state(); change(s)
    tmp = shared() / "state.json.tmp"
    tmp.write_text(json.dumps(s), encoding="utf-8"); os.replace(tmp, shared() / "state.json")


def mark(version, why):
    """marks a version bad (`why`), or good again (None)"""
    try:
        with alone(): change_state(lambda s: s["bad"].update({version: why}) if why else s["bad"].pop(version, None))
    except (OSError, Refused) as e: log(f"brain {version}: could not note that: {e}")


def copies():
    """the versions in the shared folder, newest first (not checked yet)"""
    try: names = [d.name for d in shared().iterdir() if number(d.name) and d.is_dir()]
    except OSError: names = []
    return sorted(names, key=number, reverse=True)


def in_use(version):
    """whether some app's brain runs from this version; forgets those that ended. Inside alone() only"""
    used = False
    for f in list((shared() / "use").glob(f"{version}@*")):
        try: k = Lock(f)
        except OSError: used = True; continue
        free = k.take(); k.drop(delete=free)
        used = used or not free
    return used


def clean():
    """deletes copies nobody uses or will use: older than a good one that works with every app they work with"""
    bad, best = read_state()["bad"], []
    for v in copies():
        try: needs = 0 if v in bad else check_copy(shared() / v)["needs_protocol"]
        except Refused: needs = 0                              # not good: nobody will start it
        if needs and not any(b <= needs for b in best): best.append(needs)
        elif not in_use(v): remove(shared() / v)
    for f in shared().glob(".old-*"): shutil.rmtree(f, ignore_errors=True)


def remove(folder):
    """out of the way in one step, so that no half-deleted copy is ever seen; then deleted"""
    old = folder.with_name(f".old-{folder.name}-{os.getpid()}-{time.monotonic_ns()}")
    try: os.rename(folder, old)
    except OSError: return False
    shutil.rmtree(old, ignore_errors=True); return True


# ---------------------------------------------------------------- which brain to run
def own_info():
    """(version, protocol) of the app's own copy"""
    try: i = json.loads((APP / "brain.json").read_text(encoding="utf-8")); v, p = i.get("version"), i.get("protocol")
    except (OSError, ValueError, AttributeError): v, p = None, None
    return (v if number(v) else "0.0.0"), (p if type(p) is int else 0)


def choose(name):
    """(folder, version, the lock that keeps it) of the shared copy to run, or None: the app's own"""
    version, protocol = own_info()
    if not keys() or not copies(): return None
    with alone():
        bad = read_state()["bad"]
        for v in copies():
            if number(v) <= number(version): return None
            if v in bad: continue
            try:
                m = check_copy(shared() / v)
                if m["needs_protocol"] > protocol: continue    # for newer apps; this one keeps an older brain
                hold = Lock(shared() / "use" / f"{v}@{os.getpid()}")
                if not hold.take(): hold.drop(); continue
                return shared() / v, v, hold
            except Refused as e: log(f"brain {v} is not used: {e}")
    return None


# ---------------------------------------------------------------- a new release
class Https(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"): raise urllib.error.URLError("sent on to an address that is not https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(Https)


def fetch(name, limit):
    """the bytes of one file of the latest release, at most `limit`; None when there is no such file"""
    request = urllib.request.Request(RELEASES + name, headers={"User-Agent": "AI-Suite-Agent", "Cache-Control": "no-cache"})
    end, body = time.monotonic() + LONGEST, b""
    try:
        with OPENER.open(request, timeout=TIMEOUT) as r:
            while len(body) <= limit:
                piece = r.read(min(1 << 16, limit + 1 - len(body)))
                if not piece: return body
                body += piece
                if time.monotonic() > end: raise Refused("the download took too long")
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    raise Refused(f"{name} is bigger than it may be")


def self_check(folder):
    """imports the new brain in a process of its own, away from the app's files: "" or why it does not work"""
    code = ("import sys, importlib\nsys.path.insert(0, sys.argv[1])\n"
            "for n in sys.argv[2:]:\n    if not callable(importlib.import_module(n).main): sys.exit('no main in ' + n)\nprint('ready')")
    scratch = folder.with_name(folder.name + "-check"); scratch.mkdir()
    env = {**os.environ, "ADZIM_DIR": str(scratch), "AGENT_APP_DIR": str(APP)}
    try:
        r = subprocess.run([python(), "-I", "-B", "-c", code, str(folder), *BRAINS], stdin=subprocess.DEVNULL, capture_output=True,
                           env=env, cwd=str(scratch), timeout=120, text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
    finally: shutil.rmtree(scratch, ignore_errors=True)
    if r.returncode == 0 and r.stdout.strip().endswith("ready"): return ""
    said = [l for l in (r.stderr or r.stdout).splitlines() if l.strip()]
    return said[-1].strip()[:200] if said else f"exit code {r.returncode}"


def install(manifest, raw, sig, data):
    """the checked release as SHARED/<version>, complete or not at all"""
    version, new = manifest["version"], shared() / f".new-{os.getpid()}"
    files = {**contents(manifest, data), f".release/{MANIFEST}": raw, f".release/{SIGNATURE}": sig, ".release/brain.zip": data}
    try:
        for n, body in files.items():
            f = new / n; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(body)
        why = self_check(new)
        if why:                                                # ended together with the app (the PC shuts down)? Not its fault
            time.sleep(GRACE)
            if STOP.is_set() or not app_alive(): raise Refused("its check was cut off")
        if why: mark(version, why); raise Refused(f"it does not start here: {why}")
        with alone():
            to = shared() / version
            if to.exists():                                    # a damaged copy: a good one was not downloaded again
                if in_use(version) or not remove(to): raise Refused("a damaged copy of it is still in use")
            for again in range(20):                            # Windows: a virus scanner may still be reading the files
                try: os.rename(new, to); break
                except PermissionError:
                    if again == 19: raise
                    time.sleep(0.25)
            change_state(lambda s: s.update(newest=version)); clean()
    finally: shutil.rmtree(new, ignore_errors=True)


def update():
    """looks for a release: the version now ready for the next start, or None. One app at a time, and not often"""
    one = Lock(shared() / ".update.lock")
    try:
        if not one.take(): return None                         # another app is looking
        # each app version has its own turn: one that cannot use a release must not keep the others from it
        now, mine = time.time(), "%s/%d" % own_info()
        if 0 <= now - read_state()["looked"].get(mine, 0) < EVERY: return None
        for f in shared().glob(".new-*"): shutil.rmtree(f, ignore_errors=True)   # a download an ended app left
        raw = fetch(MANIFEST, MAX_JSON)
        sig = raw and fetch(SIGNATURE, 1024)
        with alone(): change_state(lambda s: s["looked"].update({mine: now}))   # an offline look does not count
        if not raw or not sig: return None                     # nothing released
        m = read_manifest(raw, sig)
        version, state, (own, protocol) = m["version"], read_state(), own_info()
        if number(version) <= number(own) or version in state["bad"]: return None
        if number(version) < number(state["newest"]): raise Refused(f"it is older than {state['newest']}, which was here before")
        if version in copies():
            with contextlib.suppress(Refused): check_copy(shared() / version); return None   # here already, and good
        if m["needs_protocol"] > protocol: log(f"brain {version} needs a newer version of this app"); return None
        data = fetch(m["file"], m["size"])
        if data is None: raise Refused("its zip is not there")
        install(m, raw, sig, data)
        log(f"brain {version} is ready for the next start"); return version
    finally: one.drop()


def look_for_updates():
    time.sleep(FIRST_LOOK)
    while True:
        try: update()
        except Refused as e: log(f"the new brain is not used: {e}")
        except (OSError, http.client.HTTPException) as e: log(f"no news about a new brain ({type(e).__name__})")
        except Exception as e: log(f"looking for a new brain failed: {type(e).__name__}: {e}")
        time.sleep(min(EVERY, 30 * 60))


# ---------------------------------------------------------------- running a brain
STOP = threading.Event()        # this program was told to end (the Mac's launchers and `kill`)
RUNNING = {"pid": None}


def python(): return (getattr(sys, "_base_executable", None) or sys.executable) if WIN else sys.executable


def tied(child):
    """Windows: the child ends when this program does, even when that is killed. What the child starts is not tied."""
    import ctypes
    from ctypes import wintypes as w

    class Limits(ctypes.Structure):       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sizes", ctypes.c_size_t * 2), ("processes", w.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, limits = k.CreateJobObjectW(None, None), Limits()
    limits.flags = 0x2000 | 0x1000        # KILL_ON_JOB_CLOSE, SILENT_BREAKAWAY_OK
    if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) \
            or not k.AssignProcessToJobObject(job, int(child._handle)):
        log(f"the brain is not tied to its starter (error {ctypes.get_last_error()})")
    return job                            # open for as long as this program runs


def run(script, hold=None):
    """runs a brain until it ends: (exit code, seconds)"""
    if STOP.is_set(): return 0, 0.0
    # its output is this program's, handed over by name: a process without a console does not inherit it by itself
    try: out = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError): out = subprocess.DEVNULL
    keep = {} if WIN or not hold else {"pass_fds": [hold.f.fileno()]}   # Mac: a brain that outlives this program keeps its copy
    t0 = time.monotonic()
    child = subprocess.Popen([python(), "-I", "-B", str(script)], stdin=subprocess.DEVNULL, stdout=out, stderr=out, **keep, **NO_WINDOW)
    RUNNING["pid"] = child.pid
    if WIN: tied(child)
    if STOP.is_set(): child.terminate()
    code = child.wait(); RUNNING["pid"] = None
    return (0 if STOP.is_set() else code), time.monotonic() - t0


def told_to_end(*_):
    """passes the end on to the brain, which saves its chat; one that does not listen is killed"""
    STOP.set()
    def send(sig):
        if RUNNING["pid"]:
            with contextlib.suppress(OSError): os.kill(RUNNING["pid"], sig)
    send(signal.SIGTERM)
    t = threading.Timer(6, send, (getattr(signal, "SIGKILL", signal.SIGTERM),)); t.daemon = True; t.start()


def app_alive():
    try: pid = int(os.environ.get("ADZIM_PPID") or 0)
    except ValueError: return True
    if not pid: return True
    if WIN:   # os.kill(pid, 0) would send Ctrl+C on Windows
        import ctypes
        k = ctypes.WinDLL("kernel32"); k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)                  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h: return False
        code = ctypes.c_ulong(); ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code)); k.CloseHandle(ctypes.c_void_p(h))
        return bool(ok) and code.value == 259                  # STILL_ACTIVE
    try: os.kill(pid, 0); return True
    except PermissionError: return True
    except OSError: return False


def failed(code, secs):
    """whether a brain that ended failed by itself. Ended from outside (the app closing, a kill) is not its fault: then
    this program is ended too, within moments, or the app is gone"""
    outside = {0, 0xC000013A, 0x40010004} if WIN else {0, -signal.SIGTERM, -signal.SIGKILL, -signal.SIGINT, -signal.SIGHUP}
    if code in outside or secs > SOON: return False
    STOP.wait(GRACE)
    return not STOP.is_set() and app_alive()


def main(name):
    for s in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError): s.reconfigure(encoding="utf-8", errors="replace")
    if not re.fullmatch("[a-z_]+", name or "") or not (APP / f"{name}.py").is_file():
        log(f"there is no brain {name!r} beside agent_boot.py"); return 2
    os.environ["AGENT_APP_DIR"] = str(APP)                     # never one inherited from another app's Agent
    os.environ.setdefault("ADZIM_PPID", str(os.getppid()))
    if not WIN:
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(s, told_to_end)
    picked = None
    try: picked = choose(name)
    except Exception as e: log(f"the shared brains are not used: {type(e).__name__}: {e}")
    if keys(): threading.Thread(target=look_for_updates, daemon=True).start()
    fell_back = None
    if picked:
        folder, version, hold = picked
        log(f"brain {version} (shared)")
        code, secs = run(folder / f"{name}.py", hold)
        if not failed(code, secs): return code
        log(f"brain {version} ended with an error (code {code}) after {secs:.0f} s: the app's own is used from now on")
        mark(version, f"ended with code {code}"); hold.drop(delete=True); fell_back = version
    log(f"brain {own_info()[0]} (the app's own)")
    code, secs = run(APP / f"{name}.py")
    # the app's own fails the same way: the trouble is this computer's (a full disk), not that version's
    if fell_back and failed(code, secs): mark(fell_back, None)
    return code


if __name__ == "__main__":
    try: sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
    except KeyboardInterrupt: sys.exit(0)
