"""The shared sign-ins (agent_login.py), with Claude Code and Codex played by fakes/fake_login.py."""
import json, os, sys, tempfile, threading, time, types, unittest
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
        for k in ("FAKE_LOGIN_SECS", "FAKE_ANSWER"): os.environ.pop(k, None)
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
        self.until(lambda: self.state()["url"])
        (self.home / "login_cancel").write_text("1")
        self.until(lambda: self.state()["state"] == "out")
        os.environ["FAKE_LOGIN_SECS"] = "0.2"
        self.until(lambda: not self.l.busy.locked())
        (self.home / "login").write_text("claude")
        self.until(lambda: self.state()["state"] == "in")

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
