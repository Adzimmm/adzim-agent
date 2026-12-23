"""The shared sign-ins (agent_login.py), with Claude Code and Codex played by fakes/fake_login.py."""
import json, os, signal, socket, subprocess, sys, tempfile, threading, time, types, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import agent_login as al  # noqa: E402

FAKE = str(HERE / "fakes" / "fake_login.py")
REAL = {k: getattr(al, k) for k in ("exe", "here", "credentials", "subprocess", "INSTALL")}


class SignIns(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="adzim-login-"))
        self.tools = {"claude", "codex"}          # what this computer has
        os.environ["FAKE_HOME"] = str(self.home)
        for k in [k for k in os.environ if k.startswith("FAKE_") and k != "FAKE_HOME"]: del os.environ[k]
        sub = REAL["subprocess"]
        real = lambda cmd: [sys.executable, FAKE, *cmd] if cmd[0] in ("claude", "codex") else cmd
        al.subprocess = types.SimpleNamespace(**{k: getattr(sub, k) for k in dir(sub) if not k.startswith("__")})
        al.subprocess.run = lambda cmd, **kw: sub.run(real(cmd), **kw)
        al.subprocess.Popen = lambda cmd, **kw: sub.Popen(real(cmd), **kw)
        al.exe, al.here = (lambda n: n), (lambda n: n in self.tools)
        def credentials(b):
            f = self.home / ("claude" if b == "claude" else "codex")
            return f.stat().st_mtime_ns if f.exists() else None
        al.credentials = credentials
        self.notes, self.signed = [], []
        self.l = al.Logins(self.home, lambda m: None, self.signed.append, self.notes.append)

    def tearDown(self):
        for k, v in REAL.items(): setattr(al, k, v)

    def state(self, brain="claude"): return json.loads((self.home / "login.json").read_text(encoding="utf-8"))[brain]

    def until(self, what, secs=15):
        end = time.time() + secs
        while time.time() < end:
            try:
                if what(): return
            except (OSError, ValueError, KeyError): pass
            time.sleep(0.05)
        self.fail("it did not happen")

    def starts(self):
        try: return (self.home / "starts").read_text().split("\n")[:-1]
        except OSError: return []

    def recorded(self):
        """every state written from here on"""
        out, write = [], self.l.state
        def state(b, s, detail="", url=""): out.append((b, s, detail, url)); write(b, s, detail, url)
        self.l.state = state; return out

    def held(self, port):
        try: socket.create_connection(("127.0.0.1", port), 0.5).close(); return True
        except OSError: return False

    def free_port(self):
        with socket.create_server(("127.0.0.1", 0)) as s: return s.getsockname()[1]

    def test_the_page_that_ends_in_a_code_is_never_given_out(self):
        for b, given in (("claude", False), ("chatgpt", True)):
            seen = self.recorded(); self.l.login(b)
            self.assertEqual(any(url for *_, url in seen), given); self.assertIn(al.WAITING[b], [d for _, _, d, _ in seen])

    def test_log_in_pressed_again_starts_over(self):
        """the old one is gone (its port is free) before the new one starts, and nothing else shows in between"""
        port = self.free_port(); os.environ.update(FAKE_LOGIN_SECS="60", FAKE_PORT=str(port)); self.l.start()
        self.until(lambda: self.state("chatgpt")["state"] == "out"); seen = self.recorded()
        for b in ("claude", "chatgpt"):                       # the second one also: another brain than the one that waits
            for n in (1, 2, 3):
                was = len(self.starts()); (self.home / "login").write_text(b)
                self.until(lambda: len(self.starts()) == was + 1 and self.held(port))
        self.assertEqual({s for b, s, *_ in seen if b == "chatgpt"}, {"waiting"}); self.assertEqual([s for b, s, *_ in seen if b == "claude"][-1], "out")
        self.assertEqual([s for b, s, *_ in seen if b == "claude"].count("out"), 1)
        (self.home / "login_cancel").write_text("1"); self.until(lambda: self.state("chatgpt")["state"] == "out" and not self.held(port))
        time.sleep(1); self.assertEqual(len(self.starts()), 6); self.assertFalse(self.held(port))

    def test_log_in_and_cancel_count_in_the_order_they_were_pressed(self):
        os.environ["FAKE_LOGIN_SECS"] = "60"
        (self.home / "login_cancel").write_text("1"); time.sleep(0.05); (self.home / "login").write_text("claude"); self.l.flags()
        self.until(lambda: self.starts()); (self.home / "login").write_text("claude"); time.sleep(0.05); (self.home / "login_cancel").write_text("1"); self.l.flags()
        self.until(lambda: self.state()["state"] == "out" and not self.l.worker); self.assertIsNone(self.l.proc)

    def test_log_in_pressed_again_does_not_stop_an_install(self):
        self.tools.discard("claude"); go = self.home / "go"
        al.INSTALL = [sys.executable, "-c", f"import os, time\nwhile not os.path.exists({str(go)!r}): time.sleep(0.05)"]
        run, ran = self.l.run, []
        def installing(brain, cmd, *a):
            ran.append(cmd); r = run(brain, cmd, *a)
            if cmd is al.INSTALL: self.tools.add("claude")
            return r
        self.l.run = installing; self.l.press("claude"); self.until(lambda: self.l.proc)
        self.l.press("claude"); go.write_text(""); self.until(lambda: self.state()["state"] == "in" and not self.l.worker)
        self.assertEqual(len(ran), 2); self.assertEqual(len(self.starts()), 1)      # the sign-in followed by itself

    def test_a_sign_in_counts_at_once_also_when_the_tool_goes_on_waiting(self):
        for stays in ("told", "silent"):
            (self.home / "claude").unlink(missing_ok=True); os.environ["FAKE_STAYS"] = stays; self.l.login("claude")
            self.assertEqual(self.state()["state"], "in", stays)

    def test_a_sign_in_that_another_one_ended_or_blocks_says_so(self):
        for words, told in (("Error logging in: Login cancelled", "took over"), ("Error: Port 127.0.0.1:1455 is already in use", "still waiting")):
            os.environ["FAKE_ENDS"] = words; self.l.login("chatgpt")
            self.assertEqual(self.state("chatgpt")["state"], "out"); self.assertIn(told, self.state("chatgpt")["detail"])

    def test_cancel_leaves_the_browser_open(self):
        os.environ.update(FAKE_LOGIN_SECS="60", FAKE_BROWSER="1"); self.l.press("claude"); self.until(lambda: (self.home / "browser").read_text() and self.l.proc)
        browser = int((self.home / "browser").read_text()); self.l.cancel(); self.until(lambda: not self.l.worker, 8)
        self.assertEqual(self.state()["state"], "out"); os.kill(browser, 9 if os.name != "nt" else signal.SIGTERM)       # it was there to be ended

    def test_signing_in_and_out_of_each_brain(self):
        for b in al.BRAINS:
            self.assertFalse(self.l.check(b)); self.assertEqual(self.state(b)["state"], "out")
            self.l.login(b); self.assertEqual(self.state(b)["state"], "in")
            self.l.logout(b); self.assertEqual(self.state(b)["state"], "out")
        self.assertEqual((self.signed, self.notes), (list(al.BRAINS), []))

    def test_a_computer_without_claude_code_says_so_and_logging_in_installs_it(self):
        self.tools.discard("claude")
        self.l.check("claude")
        self.assertEqual(self.state()["state"], "out"); self.assertIn("not on this computer", self.state()["detail"])
        al.INSTALL = [sys.executable, "-c", "print('installed')"]
        run = self.l.run
        def installing(brain, cmd, *a):
            if cmd is al.INSTALL: self.tools.add("claude")
            return run(brain, cmd, *a)
        self.l.run = installing
        self.l.login("claude")
        self.assertEqual(self.state()["state"], "in")

    def test_an_install_that_fails_says_why(self):
        self.tools.discard("claude")
        al.INSTALL = [sys.executable, "-c", "import sys; sys.exit('no such host')"]
        self.l.login("claude")
        self.assertEqual(self.state()["state"], "error"); self.assertIn("no such host", self.state()["detail"])

    def test_cancel_ends_a_waiting_sign_in_and_the_next_one_works(self):
        os.environ["FAKE_LOGIN_SECS"] = "60"
        self.l.start(); (self.home / "login").write_text("claude")
        self.until(lambda: self.starts())
        (self.home / "login_cancel").write_text("1")
        self.until(lambda: self.state()["state"] == "out")
        os.environ["FAKE_LOGIN_SECS"] = "0.2"
        self.until(lambda: not self.l.busy.locked())
        (self.home / "login").write_text("claude")
        self.until(lambda: self.state()["state"] == "in")

    def test_a_waiting_sign_in_ends_with_the_brain_and_on_cancel(self):
        """in a brain of its own: its port is free again after Cancel, when the brain ends, and when it is killed"""
        port = self.free_port(); held = lambda: self.held(port)
        code = ("import sys, time, subprocess; sys.path.insert(0, sys.argv[1]); import agent_login as al\nfrom pathlib import Path\n"
                "al.exe = lambda n: sys.executable; al.here = lambda n: True; al.credentials = lambda b: None; real = subprocess.Popen\n"
                "def popen(cmd, **kw): return real([cmd[0], sys.argv[2], 'codex', *cmd[1:]] if cmd[0] == sys.executable else cmd, **kw)\n"
                "subprocess.Popen = popen; d = Path(sys.argv[3]); al.Logins(d, print).start()\n"
                "while not (d / 'end').exists(): time.sleep(0.05)")
        for how in ("cancel", "end", "kill") if os.name == "nt" else ("cancel", "end"):
            for f in ("end", "login"): (self.home / f).unlink(missing_ok=True)
            p = subprocess.Popen([sys.executable, "-c", code, str(HERE.parent), FAKE, str(self.home)], stdout=subprocess.DEVNULL,
                                 env={**os.environ, "FAKE_PORT": str(port), "FAKE_LOGIN_SECS": "100"})
            try:
                time.sleep(1); (self.home / "login").write_text("chatgpt"); self.until(held)
                if how == "cancel": (self.home / "login_cancel").write_text("1")
                elif how == "end": (self.home / "end").write_text("1")
                else: p.kill()
                self.until(lambda: not held())
            finally: p.kill(); p.wait()

    def test_a_sign_out_or_sign_in_made_elsewhere_shows(self):
        self.l.start(); self.until(lambda: self.state()["state"] == "out")
        (self.home / "claude").write_text("x"); self.until(lambda: self.state()["state"] == "in")
        (self.home / "claude").unlink(); self.until(lambda: self.state()["state"] == "out")

    def test_a_sign_in_the_service_refuses_is_signed_out_until_a_new_one(self):
        (self.home / "claude").write_text("old"); self.assertTrue(self.l.check("claude"))
        self.l.refuse("claude")
        self.assertEqual(self.state()["state"], "out"); self.assertFalse(self.l.check("claude"))
        self.l.login("claude"); self.assertEqual(self.state()["state"], "in")

    def test_signed_in_but_not_answering_is_told(self):
        os.environ["FAKE_ANSWER"] = "Your plan does not include Claude Code"
        self.l.login("claude")
        self.assertEqual(self.state()["state"], "in"); self.assertIn("does not include", self.notes[0])
        os.environ["FAKE_ANSWER"] = "OAuth token has expired (401)"
        self.l.login("claude")
        self.assertEqual(self.state()["state"], "out")


if __name__ == "__main__":
    unittest.main()
