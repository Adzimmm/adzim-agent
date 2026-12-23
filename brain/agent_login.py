"""agent_login: Claude's and ChatGPT's sign-ins for every brain (PremiereAI's adzim_otak.py and the other apps'
kraf_otak.py), without a terminal.

The panel drops a flag file in the Agent's folder (login, logout: its text names the brain; login_cancel) and reads
login.json {brain: {"state": "in"|"out"|"waiting"|"error", "detail", "url", "t"}}. Here:

- Claude Code is installed first, with Anthropic's own installer, on a computer that has none (Codex comes with the apps);
- `claude auth login` / `codex login` run with no window and open the sign-in page in the browser. The editor allows it
  there and is signed in; there is never a code to copy;
- Log in pressed while one is waiting starts it over: the old one ends, and the tool opens a fresh page;
- after a sign-in the brain is asked for one word: when the service refuses it after all, it is signed out again;
- a sign-in or sign-out made elsewhere (AI Suite, another app, a terminal) shows here within seconds;
- a sign-in the service no longer takes (expired, taken back) counts as signed out until a new one is made;
- a sign-in still waiting for the browser ends with the brain: left alone it would hold its port, and the next one fails."""
import atexit, json, os, queue, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

from agent_child import tie

WIN = os.name == "nt"
NO_WINDOW = {"creationflags": 0x08000000} if WIN else {}   # CREATE_NO_WINDOW: no console flashing up
UTF8 = {"text": True, "encoding": "utf-8", "errors": "replace"}
BRAINS = ("claude", "chatgpt")
LABEL = {"claude": "Claude", "chatgpt": "ChatGPT"}
NOT_HERE = {"claude": "Claude Code is not on this computer yet. Logging in installs it first (about 330 MB, a few minutes).",
            "chatgpt": "Codex (the ChatGPT helper) is not on this computer. Open AI Suite and click Install beside ChatGPT, then log in."}
# what the editor does while a sign-in waits
WAITING = {"claude": "Press Authorize in your browser. This signs in by itself.",
           "chatgpt": "Sign in to ChatGPT in your browser. The rest happens by itself."}
LOGIN_MAX = 600       # seconds for the editor to finish in the browser
INSTALL_MAX = 1800    # seconds for Claude Code's download (about 330 MB)
# the progress bar makes Windows PowerShell 5's downloads many times slower; TLS 1.2 is off by default in old ones
# by its full path: the PATH need not have it
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
INSTALL = ([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
            "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = "
            "[Net.ServicePointManager]::SecurityProtocol -bor 3072; irm https://claude.ai/install.ps1 | iex"] if WIN
           else ["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"])


def exe(name):
    """a tool's full path: from the PATH (the apps' own tools folder is first there), else where Claude Code's installer
    puts it, which may not be on the PATH. On Windows an npm `claude.cmd` does not count: cmd.exe cuts a prompt at its
    first line break"""
    local = Path.home() / ".local/bin" / (name + (".exe" if WIN else ""))
    found = shutil.which(name)
    if found and WIN and name == "claude" and not found.lower().endswith(".exe"): found = None
    return found or (str(local) if local.exists() else name)


def here(name): return os.path.isabs(exe(name)) or bool(shutil.which(exe(name)))


def sign_in_ended(err):
    """an error that means the service no longer takes this computer's sign-in"""
    e = str(err).lower()
    return any(w in e for w in ("not logged in", "/login", "401", "unauthorized", "invalid authentication", "token has expired",
                                "token expired", "refresh token", "session expired", "log in again", "sign in again"))


def credentials(brain):
    """what changes when a brain's sign-in does: its credentials file (Claude's is in the Keychain on the Mac: None)"""
    if brain == "claude": f = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / ".credentials.json"
    else: f = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    try: s = f.stat(); return (s.st_mtime_ns, s.st_size)
    except OSError: return None


def last_line(text):
    lines = [l.strip() for l in str(text or "").splitlines() if l.strip()]
    return lines[-1][-200:] if lines else ""


def ask(brain):
    """one tiny request ("ok"): "" when the brain answers, else why it does not"""
    prompt = "Reply with just: ok"
    if brain == "claude":
        cmd = [exe("claude"), "-p", prompt, "--model", "haiku", "--output-format", "json", "--strict-mcp-config",
               "--settings", '{"disableAllHooks":true}', "--disable-slash-commands"]
    else:
        cmd = [exe("codex"), "exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "-c", 'model_reasoning_effort="low"', prompt]
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, cwd=tempfile.gettempdir(), **UTF8, **NO_WINDOW)
    except subprocess.TimeoutExpired: return "no answer within two minutes"
    except OSError as e: return str(e)[:200]
    if r.returncode == 0: return ""
    why = ""
    for line in r.stdout.splitlines():
        try: m = json.loads(line)
        except ValueError: continue
        if not isinstance(m, dict): continue
        e = m.get("error")
        why = m.get("result") or (e.get("message") if isinstance(e, dict) else e) or (m.get("message") if m.get("type") == "error" else "") or why
    return str(why or last_line(r.stderr) or f"exit code {r.returncode}")[:300]


class Logins:
    """the sign-ins of one app's brain; `signed_in(brain)` is called after a sign-in, `note(text)` writes in the chat"""

    def __init__(self, folder, log, signed_in=None, note=None):
        self.dir, self.log = Path(folder), log
        self.signed_in, self.note = signed_in or (lambda b: None), note or (lambda t: None)
        self.lock = threading.Lock()          # login.json
        self.busy = threading.Lock()          # one sign-in at a time
        self.turn = threading.Lock()          # the five below: the panel's presses against the sign-in at work
        self.proc, self.brain, self.cancelled = None, "", False
        self.phase = ""                       # of that sign-in: install, page (waits for the browser), done, ask
        self.wanted, self.worker = "", False  # the brain to sign in to next; whether a thread is at it
        self.ended = {}                       # brain: its credentials when the service refused them, and when
        self.seen, self.asked = {}, {}

    # ---- login.json
    def state(self, brain, state, detail="", url=""):
        with self.lock:
            f = self.dir / "login.json"
            try: all_ = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError): all_ = {}
            if not isinstance(all_, dict) or "state" in all_: all_ = {}   # PremiereAI's old one-brain file
            all_[brain] = {"state": state, "detail": detail, "url": url, "t": time.time()}
            tmp = Path(str(f) + ".tmp"); tmp.write_text(json.dumps(all_, ensure_ascii=False), encoding="utf-8")
            for i in range(20):               # Windows: not while the panel reads it
                try: tmp.replace(f); return
                except PermissionError: time.sleep(0.05)

    def show(self):
        """has the panel read login.json again, over the "waiting" it showed when Log in was pressed"""
        try: os.utime(self.dir / "login.json")
        except OSError: pass

    def check(self, brain):
        """the brain's sign-in on this computer (exit 0 when signed in), written to login.json"""
        self.seen[brain], self.asked[brain] = self.sign(brain), time.time()
        cmd = [exe("claude"), "auth", "status", "--text"] if brain == "claude" else [exe("codex"), "login", "status"]
        if not here("claude" if brain == "claude" else "codex"):
            self.state(brain, "out" if brain == "claude" else "error", NOT_HERE[brain]); return False
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, **UTF8, **NO_WINDOW)
        except Exception as e:
            self.state(brain, "error", f"Could not check the sign-in: {str(e)[:160]}"); return False
        if r.returncode != 0: self.state(brain, "out"); return False
        if self.refused(brain): self.state(brain, "out", f"Your {LABEL[brain]} sign-in has ended. Log in again."); return False
        self.state(brain, "in"); return True

    def check_all(self):
        for b in BRAINS: self.check(b)

    # ---- a sign-in the service refused, and one made or ended elsewhere
    def refuse(self, brain):
        """the brain's own answer was that this sign-in is no good: signed out, until another one is made"""
        self.ended[brain] = (credentials(brain), time.time()); self.check(brain)

    def refused(self, brain):
        if brain not in self.ended: return False
        was, when = self.ended[brain]
        if credentials(brain) == was and (was is not None or time.time() - when < 60): return True
        del self.ended[brain]; return False

    def sign(self, brain): return (credentials(brain), here("claude" if brain == "claude" else "codex"))

    def look(self):
        """checks again a brain whose credentials changed (and every minute where they can't be seen: the Mac's Keychain)"""
        for b in BRAINS:
            if b == self.brain: continue
            if self.sign(b) != self.seen.get(b) or (not WIN and time.time() - self.asked.get(b, 0) > 60): self.check(b)

    # ---- signing in and out
    def run(self, brain, cmd, limit, line=lambda t: False, done=lambda: False):
        """a tool with no window, whose Cancel is `self.end`; `line` sees its output, `done` is asked in between, and either
        ends the wait by saying so"""
        # stdin stays open (and empty): Claude Code's login reads it, and ends when it is closed
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **UTF8, **NO_WINDOW)
        with self.turn: self.proc = p
        if cmd is not INSTALL: tie(p)          # a sign-in ends with the brain, even one that is killed
        if self.cancelled: self.end()
        # read in a thread: a browser it opened may hold on to its output after it has ended
        lines, out, late = queue.Queue(), [], time.time() + limit
        reader = threading.Thread(target=lambda: [lines.put(l) for l in p.stdout] + [lines.put(None)], daemon=True); reader.start()
        while True:
            try: l = lines.get(timeout=0.25)
            except queue.Empty:
                if p.poll() is not None or done(): break
                if time.time() > late: self.end()
                continue
            if l is None: break
            out.append(l); self.log(f"login ({brain}): " + re.sub(r"(https://[^?\s]+)\?\S+", r"\1?…", l.rstrip())[:200])   # not the page's one-time codes
            if line(l): break
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: self.end(); p.wait(timeout=30)
        with self.turn: self.proc = None
        reader.join(1); p.stdin.close()
        if not reader.is_alive(): p.stdout.close()
        return p.returncode, "".join(out)

    def end(self):
        p = self.proc
        if not p: return
        # with what it started, but not from a sign-in's own .exe: that may be the editor's browser
        if WIN and (self.phase == "install" or not str(p.args[0]).lower().endswith(".exe")):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, **NO_WINDOW)
        try: p.kill()
        except OSError: pass

    def close(self):
        """the brain ends: a sign-in still waiting ends too"""
        self.cancel()

    def cancel(self):
        with self.turn: self.wanted, self.cancelled = "", True
        self.end()

    def press(self, brain):
        """Log in: starts a sign-in. One that waits in the browser ends first, and this one follows it; a sign-in to the
        same brain that needs nothing from the editor just now (Claude Code's install, its last steps) goes on instead"""
        with self.turn:
            if self.worker and brain == self.brain and self.phase in ("", "install", "done"): self.show(); return
            self.wanted = brain
            if self.worker:
                if self.phase in ("", "install", "page"): self.cancelled = True
            else: self.worker = True; threading.Thread(target=self.work, daemon=True).start()
            over = self.cancelled
        if over: self.end()

    def work(self):
        """one sign-in after another, never two at once"""
        while True:
            with self.turn:
                brain, self.wanted = self.wanted, ""
                if not brain: self.worker = False; return
                self.brain, self.phase, self.cancelled = brain, "", False
            try: self.login(brain, True)
            except Exception as e: self.log(f"sign-in: {e}"); self.state(brain, "error", f"The sign-in failed: {str(e)[:160]}")

    def at(self, phase):
        """the sign-in's next phase; False when it was cancelled meanwhile"""
        with self.turn: self.phase = phase; return not self.cancelled

    def stopped(self, brain):
        """cancelled: its state is looked up again, unless it only starts over (then it goes on "waiting")"""
        if self.wanted != brain: self.check(brain)

    def install_claude(self):
        """Claude Code, with Anthropic's own installer (into ~/.local/bin), when this computer has none: "" or why not"""
        if here("claude"): return ""
        self.state("claude", "waiting", "Installing Claude Code (about 330 MB, the first time only)…")
        try: code, out = self.run("claude", INSTALL, INSTALL_MAX)
        except OSError as e: code, out = -1, str(e)
        if here("claude"): return ""
        return f"Claude Code could not be installed. Check the internet connection, then try again. ({last_line(out) or f'exit code {code}'})"

    def login(self, brain, pressed=False):
        """a sign-in, start to end: it opens the browser and waits until the editor finishes there"""
        if not self.busy.acquire(blocking=pressed): return
        try:
            if not pressed: self.brain, self.cancelled = brain, False
            self.state(brain, "waiting", "Opening the sign-in page in your browser…")
            if not self.at("install"): self.stopped(brain); return
            why = self.install_claude() if brain == "claude" else ("" if here("codex") else NOT_HERE["chatgpt"])
            if not self.at("page"): self.stopped(brain); return
            if why: self.log(why); self.state(brain, "error", why); return
            page, before = [], credentials(brain)
            looked = [before]
            def won():
                """signed in: the tool may still be busy or wait, the editor need not"""
                with self.turn: self.phase = "done"; self.wanted = "" if self.wanted == brain else self.wanted   # nothing to start over
                if not self.cancelled: self.state(brain, "waiting", f"Signed in. Checking that {LABEL[brain]} answers…")
                return True
            def line(l):
                # Claude Code prints another page than it opens: one that ends in a code to copy. It is never shown
                m = brain != "claude" and re.search(r"https://\S+", l)
                if m and not page: page.append(m.group(0)); self.state(brain, "waiting", WAITING[brain], page[0])
                return bool(re.search(r"(?i)login successful|successfully logged in", l)) and won()
            def done():
                """the sign-in is there, whatever the tool says; also one made in another app meanwhile"""
                c = credentials(brain)
                if c == looked[0]: return False
                looked[0] = c
                return c is not None and self.is_in(brain) and won()
            self.state(brain, "waiting", WAITING[brain])
            cmd = [exe("claude"), "auth", "login", "--claudeai"] if brain == "claude" else [exe("codex"), "login"]
            try: code, out = self.run(brain, cmd, LOGIN_MAX, line, done)
            except OSError as e: self.state(brain, "error", f"Could not start the sign-in: {str(e)[:160]}"); return
            if self.cancelled and self.phase != "done": self.stopped(brain); return
            if code == 0 or credentials(brain) != before: self.ended.pop(brain, None)   # a new sign-in
            tries = 10 if self.phase == "done" else 1      # it says so a moment before the file is there
            while not self.is_in(brain):
                tries -= 1
                if not tries: self.state(brain, "out", self.unfinished(brain, out)); return
                time.sleep(0.5)
            if self.refused(brain): self.state(brain, "out", self.unfinished(brain, out)); return   # still the old, ended one
            self.check(brain)                              # in, from here on: the question is only to be sure
            self.at("ask"); why = ask(brain)
            if self.wanted == brain: return
            if self.cancelled: why = ""
            if why and sign_in_ended(why): self.refuse(brain); return
            if why:
                self.log(f"{brain} is signed in but does not answer: {why}")
                self.note(f"{LABEL[brain]} is signed in, but it did not answer a short test: {why}")
            else: self.log(f"{LABEL[brain]}: signed in, and it answers")
            self.signed_in(brain)
        finally:
            with self.turn: self.brain, self.phase = self.wanted, ""   # `look` keeps off the one that is next
            self.busy.release()

    def unfinished(self, brain, out):
        """why a sign-in ended without one, for the editor"""
        if brain == "chatgpt" and re.search(r"(?i)cancell?ed", out):      # Codex ends another one that waits, to have its port
            return "Another ChatGPT sign-in was started, in another app or in AI Suite, and took over from this one. Finish that one, or try again here."
        if re.search(r"(?i)in use|port.*unavailable", out):
            return f"Another {LABEL[brain]} sign-in is still waiting, in another app or in AI Suite. Finish or cancel it there, then try again."
        said = [l for l in out.splitlines() if re.search(r"(?i)error|fail|denied", l)]
        return "The sign-in was not finished. Try again." + (f" ({last_line(said[-1])})" if said else "")

    def is_in(self, brain):
        cmd = [exe("claude"), "auth", "status", "--text"] if brain == "claude" else [exe("codex"), "login", "status"]
        try: return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, **NO_WINDOW).returncode == 0
        except Exception: return False

    def logout(self, brain):
        cmd = [exe("claude"), "auth", "logout"] if brain == "claude" else [exe("codex"), "logout"]
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, **UTF8, **NO_WINDOW)
            self.log(f"logout ({brain}): exit {r.returncode}")
        except Exception as e: self.log(f"logout ({brain}): {e}")
        self.ended.pop(brain, None)
        if self.check(brain): self.note(f"Could not sign out of {LABEL[brain]}. Try again, or sign out in AI Suite.")

    # ---- the panel's flag files
    def flag(self, name):
        """a flag file's brain (its text; "1" from an older panel is the first), or None when there is none"""
        f = self.dir / name
        try: t = f.read_text(encoding="utf-8", errors="replace").strip(); f.unlink(missing_ok=True)
        except OSError: return None           # not there, or still being written: next time
        return t if t in BRAINS else BRAINS[0]

    def flags(self):
        def when(name):
            try: return (self.dir / name).stat().st_mtime_ns
            except OSError: return 0
        first = when("login_cancel") < when("login")       # both there: they count in the order they were pressed
        if first and self.flag("login_cancel"): self.cancel(); self.show()
        b = self.flag("login")
        if b: self.press(b)
        if self.flag("login_cancel"): self.cancel(); self.show()
        b = self.flag("logout")
        if b: self.logout(b)

    def start(self):
        """looks at the flags and the sign-ins from now on, in a thread of its own (a long job does not hold them up)"""
        for f in ("login_cancel", "logout"): (self.dir / f).unlink(missing_ok=True)   # "login" may be the panel's, just pressed
        def loop():
            try: self.check_all()
            except Exception as e: self.log(f"sign-ins: {e}")
            while True:
                try: self.flags(); self.look()
                except Exception as e: self.log(f"sign-ins: {e}")
                time.sleep(0.4)
        atexit.register(self.close)
        threading.Thread(target=loop, daemon=True).start()
