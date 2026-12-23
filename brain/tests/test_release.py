"""release/: the real brain made into a release in a repo of the test's own, signed with a throwaway key; and what the
tools refuse. Nothing here talks to GitHub."""
import base64, contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "release"))
import make_key, make_release, signing  # noqa: E402

SEED = os.urandom(32)
boot = signing.boot


class Releases(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="brain-release-test-")).resolve(); self.addCleanup(shutil.rmtree, self.t, True)
        self.repo, self.out = self.t / "repo", self.t / "out"
        shutil.copytree(ROOT / "brain", self.repo / "brain", ignore=shutil.ignore_patterns("__pycache__"))
        self.git("init", "-q"); self.git("config", "core.autocrlf", "false"); self.commit()
        self.version = json.loads((self.repo / "brain/brain.json").read_text())["version"]
        p = mock.patch.object(boot, "KEYS", (base64.b64encode(signing.public(SEED)).decode(),)); p.start(); self.addCleanup(p.stop)

    def git(self, *a):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *a],
                       check=True, capture_output=True)

    def commit(self): self.git("add", "-A"); self.git("commit", "-q", "-m", "x")

    def tool(self, *args, key=None):
        out = io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out):
            os.environ.pop(signing.SECRET, None)
            if key is not None: os.environ[signing.SECRET] = key
            make_release.main([*args, "--out", str(self.out)], repo=self.repo)
            self.assertNotIn(signing.SECRET, os.environ)
        return out.getvalue()

    def build(self): return self.tool("build", "--version", self.version)

    def test_the_real_brain_becomes_a_release_the_apps_take(self):
        key = base64.b64encode(SEED).decode()
        said = self.build() + self.tool("sign", key=key)
        self.assertNotIn(key, said)
        first = {f.name: f.read_bytes() for f in self.out.iterdir()}
        self.assertEqual(set(first), {f"brain-{self.version}.zip", boot.MANIFEST, boot.SIGNATURE})
        files = boot.contents(boot.read_manifest(first[boot.MANIFEST], first[boot.SIGNATURE]), first[f"brain-{self.version}.zip"])
        self.assertTrue({"agent_boot.py", "kraf_otak.py", "adzim_otak.py", "agent_jobs.py"} <= set(files))
        self.assertFalse([n for n in files if n.startswith("tests/")])
        shutil.rmtree(self.out); self.build(); self.tool("sign", key=key)
        self.assertEqual(first, {f.name: f.read_bytes() for f in self.out.iterdir()}, "the same commit gives the same bytes")

    def test_what_is_not_ready_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "says version"): self.tool("build", "--version", "9.9.9")
        (self.repo / "new.txt").write_text("x")
        with self.assertRaisesRegex(SystemExit, "not committed"): self.build()
        self.commit(); self.git("tag", f"brain-{self.version}")
        with self.assertRaisesRegex(SystemExit, "released already"): self.build()
        self.git("tag", "-d", f"brain-{self.version}")
        (self.repo / "brain/agent_jobs.py").write_text("import nothing_like_this\n"); self.commit()
        with self.assertRaisesRegex(SystemExit, "does not start"): self.build()

    def test_a_missing_or_wrong_key_signs_nothing(self):
        self.build()
        for key, why in ((None, "missing"), ("", "missing"), ("rubbish", "not a key"), (base64.b64encode(os.urandom(32)).decode(), "not in KEYS")):
            with self.assertRaisesRegex(SystemExit, why): self.tool("sign", key=key)
        self.assertFalse((self.out / boot.SIGNATURE).exists())


class Keys(unittest.TestCase):
    def run_it(self, *args, listed=""):
        calls = []

        def run(cmd, input=b"", **kw):
            calls.append((cmd, input)); return subprocess.CompletedProcess(cmd, 0, listed.encode(), b"")
        out = io.StringIO()
        with mock.patch.object(make_key.subprocess, "run", run), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try: make_key.main(list(args))
            except SystemExit as e: out.write(str(e))
        return calls, out.getvalue()

    def test_the_private_key_goes_through_the_pipe_only(self):
        calls, said = self.run_it()
        cmd, given = calls[-1]
        self.assertEqual(cmd, ["gh", "secret", "set", "BRAIN_SIGNING_KEY", "--env", "brain-release", "-R", "Adzimmm/adzim-agent"])
        seed = base64.b64decode(given, validate=True)
        self.assertIn(base64.b64encode(signing.public(seed)).decode(), said)
        self.assertNotIn(given.decode(), said); self.assertNotIn(seed.hex(), said)

    def test_a_dry_run_and_a_key_already_there_store_nothing(self):
        self.assertEqual(self.run_it("--dry-run")[0], [])
        calls, said = self.run_it(listed="BRAIN_SIGNING_KEY\t2026-12-23T00:00:00Z\n")
        self.assertEqual([c[0][2] for c in calls], ["list"]); self.assertIn("already", said)


if __name__ == "__main__":
    unittest.main()
