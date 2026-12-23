"""agent_login: Claude's and ChatGPT's sign-ins for every brain (PremiereAI's adzim_otak.py and the other apps'
kraf_otak.py), without a terminal.

The panel drops a flag file in the Agent's folder (login, logout: its text names the brain; login_cancel) and reads
login.json {brain: {"state": "in"|"out"|"waiting"|"error", "detail", "url", "t"}}. Here:

- Claude Code is installed first, with Anthropic's own installer, on a computer that has none (Codex comes with the apps);
- `claude auth login` / `codex login` run with no window and open the sign-in page in the browser;
- after a sign-in the brain is asked for one word, so "signed in" also means it answers;
- a sign-in or sign-out made elsewhere (AI Suite, another app, a terminal) shows here within seconds;
- a sign-in the service no longer takes (expired, taken back) counts as signed out until a new one is made."""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

WIN = os.name == "nt"
NO_WINDOW = {"creationflags": 0x08000000} if WIN else {}   # CREATE_NO_WINDOW: no console flashing up
UTF8 = {"text": True, "encoding": "utf-8", "errors": "replace"}
BRAINS = ("claude", "chatgpt")
LABEL = {"claude": "Claude", "chatgpt": "ChatGPT"}
NOT_HERE = {"claude": "Claude Code is not on this computer yet. Logging in installs it first.",
            "chatgpt": "Codex (the ChatGPT helper) is missing. Install AI Suite again to get it back."}
LOGIN_MAX = 600       # seconds for the editor to finish in the browser
INSTALL_MAX = 1800    # seconds for Claude Code's download (about 300 MB)
# the progress bar makes Windows PowerShell 5's downloads many times slower; TLS 1.2 is off by default in old ones
INSTALL = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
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
        self.proc, self.brain, self.cancelled = None, "", False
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
    def run(self, brain, cmd, limit, line=lambda t: False):
        """a tool with no window, whose Cancel is `self.proc`; `line` sees its output and ends the wait when it says so"""
        # stdin stays open (and empty): Claude Code's login waits there for a pasted code if the browser's return fails
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **UTF8, **NO_WINDOW)
        self.proc = p
        if self.cancelled: self.end()
        timer = threading.Timer(limit, self.end); timer.start()
        out = []
        for l in p.stdout:
            out.append(l); self.log(f"login ({brain}): " + re.sub(r"(https://[^?\s]+)\?\S+", r"\1?…", l.rstrip())[:200])   # not the page's one-time codes
            if line(l): break
        timer.cancel()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: self.end()
        self.proc = None
        return p.returncode, "".join(out)

    def end(self):
        p = self.proc
        if not p: return
        if WIN: subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, **NO_WINDOW)   # with what it started
        try: p.kill()
        except OSError: pass

    def install_claude(self):
        """Claude Code, with Anthropic's own installer (into ~/.local/bin), when this computer has none: "" or why not"""
        if here("claude"): return ""
        self.state("claude", "waiting", "Installing Claude Code (about 300 MB, the first time only)…")
        try: code, out = self.run("claude", INSTALL, INSTALL_MAX)
        except OSError as e: code, out = -1, str(e)
        if here("claude"): return ""
        return f"Claude Code could not be installed. Check the internet connection, then try again. ({last_line(out) or f'exit code {code}'})"

    def login(self, brain):
        """a sign-in, start to end: it opens the browser and waits until the editor finishes there"""
        if not self.busy.acquire(blocking=False): return
        try:
            self.brain, self.cancelled = brain, False
            self.state(brain, "waiting", "Opening the sign-in page in your browser…")
            why = self.install_claude() if brain == "claude" else ("" if here("codex") else NOT_HERE["chatgpt"])
            if self.cancelled: self.check(brain); return
            if why: self.log(why); self.state(brain, "error", why); return
            page = []
            def line(l):
                m = re.search(r"https://\S+", l)
                if m and not page:
                    page.append(m.group(0)); self.state(brain, "waiting", "Finish signing in in your browser.", page[0])
                return bool(re.search(r"(?i)login successful|successfully logged in", l))
            self.state(brain, "waiting", "Finish signing in in your browser.")
            cmd = [exe("claude"), "auth", "login", "--claudeai"] if brain == "claude" else [exe("codex"), "login"]
            before = credentials(brain)
            try: code, out = self.run(brain, cmd, LOGIN_MAX, line)
            except OSError as e: self.state(brain, "error", f"Could not start the sign-in: {str(e)[:160]}"); return
            if self.cancelled: self.check(brain); return
            if code == 0 or credentials(brain) != before: self.ended.pop(brain, None)   # a new sign-in
            self.state(brain, "waiting", f"Signed in. Checking that {LABEL[brain]} answers…")
            if not self.is_in(brain):
                said = [l for l in out.splitlines() if re.search(r"(?i)error|fail|in use|denied", l)]
                self.state(brain, "out", "The sign-in was not finished. Try again." + (f" ({last_line(said[-1])})" if said else "")); return
            why = ask(brain)
            if self.cancelled: why = ""
            if why and sign_in_ended(why): self.refuse(brain); return
            self.check(brain)
            if why:
                self.log(f"{brain} is signed in but does not answer: {why}")
                self.note(f"{LABEL[brain]} is signed in, but it did not answer a short test: {why}")
            else: self.log(f"{LABEL[brain]}: signed in, and it answers")
            self.signed_in(brain)
        finally:
            self.brain = ""; self.busy.release()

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
        b = self.flag("login")
        if b: threading.Thread(target=self.login, args=(b,), daemon=True).start()
        if self.flag("login_cancel"): self.cancelled = True; self.end()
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
        threading.Thread(target=loop, daemon=True).start()
