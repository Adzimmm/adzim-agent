"""agent_boot.py: which brain an app runs, and how a new one gets in. Small stand-in brains, a throwaway key, and a
folder in place of GitHub (fakes/start_boot.py)."""
import base64, hashlib, io, json, os, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock, urllib.error, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "release"), str(HERE / "fakes")]
import agent_boot, signing, start_boot  # noqa: E402

SEED, OTHER = hashlib.sha256(b"a test key").digest(), hashlib.sha256(b"another test key").digest()
KEY = base64.b64encode(signing.public(SEED)).decode()
WAIT = 60

# a stand-in brain: it notes what it is and who started it, then waits for the test's "end" file
BRAIN = '''import os, sys, time
from pathlib import Path
import helper
def main():
    d = Path(os.environ["ADZIM_DIR"])
    f = d / f"ran-{time.time_ns()}-{os.getpid()}"; f.write_text("|".join(["%(version)s", helper.WORD, os.environ["AGENT_APP_DIR"], os.environ["ADZIM_PPID"], str(os.getpid())])); f.replace(f"{f}.txt")   # a file each: several may start at once
    %(work)s
if __name__ == "__main__": main()
'''
WAITS = 'while not (d / "end").exists(): time.sleep(0.05)'
CRASHES = 'raise RuntimeError("broken")'


def brain(version, work=WAITS, needs=1, **more):
    code = (BRAIN % {"version": version, "work": work}).encode()
    code = code.replace(b"import helper", b"sys.path.insert(0, str(Path(__file__).resolve().parent))\nimport helper")
    return {"kraf_otak.py": code, "adzim_otak.py": code, "helper.py": b"WORD = 'hello'\n", "sounds/done.wav": b"RIFF",
            "brain.json": json.dumps({"version": version, "protocol": needs, "needs_protocol": needs}).encode(), **more}


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, body in files.items(): z.writestr(n, body)
    return out.getvalue()


def described(version, data, needs=1, **changes):
    return json.dumps({"schema": 1, "version": version, "needs_protocol": needs, "file": f"brain-{version}.zip", "size": len(data),
                       "sha256": hashlib.sha256(data).hexdigest(), "built": "2026-12-23T00:00:00Z", **changes}).encode()


class Case(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="agent-boot-")).resolve()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.app, self.github, self.dir = self.t / "app", self.t / "github", self.t / "data"
        for d in (self.app, self.github, self.dir): d.mkdir()
        self.fill(self.app, brain("1.0.0")); shutil.copy(HERE.parent / "agent_boot.py", self.app)
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(LOCALAPPDATA=str(self.t / "local"), HOME=str(self.t), ADZIM_DIR=str(self.dir), ADZIM_PPID=str(os.getpid()))
        self.boot = self.load()

    def load(self, folder=None):
        boot = start_boot.load(self.app, KEY, self.github if folder is None else folder)
        self.said = []; boot.log = self.said.append
        return boot

    def fill(self, folder, files):
        for n, body in files.items(): (folder / n).parent.mkdir(parents=True, exist_ok=True); (folder / n).write_bytes(body)

    def publish(self, version, files=None, seed=SEED, data=None, raw=None, needs=1, **changes):
        data = zipped(files or brain(version, needs=needs)) if data is None else data
        raw = raw or described(version, data, needs, **changes)
        for f in self.github.iterdir(): f.unlink()
        self.fill(self.github, {f"brain-{version}.zip": data, agent_boot.MANIFEST: raw,
                                agent_boot.SIGNATURE: base64.b64encode(signing.sign(seed, raw))})

    def look(self):
        """a look for a release, whenever the last one was"""
        shared = self.boot.shared() / "state.json"
        if shared.exists(): s = json.loads(shared.read_text()); s["looked"] = {}; shared.write_text(json.dumps(s))
        return self.boot.update()

    def refused(self, why):
        with self.assertRaisesRegex(self.boot.Refused, why): self.look()
        self.assertEqual(self.boot.copies(), []); self.assertIsNone(self.picked())

    def picked(self):
        got = self.boot.choose("kraf_otak")
        if got: got[2].drop(delete=True)
        return got and got[1]

    # ---- whole processes
    def start(self, app=None, key=KEY, env=None):
        p = subprocess.Popen([sys.executable, "-B", str(HERE / "fakes" / "start_boot.py"), str(app or self.app), "kraf_otak", key, str(self.github)],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, **(env or {})})
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close()))
        return p

    def until(self, what):
        end = time.time() + WAIT
        while time.time() < end:
            if what(): return
            time.sleep(0.05)
        self.fail("it did not happen: " + repr(self.ran()))

    def ran(self, folder=None):
        return [f.read_text().split("|") for f in sorted((folder or self.dir).glob("ran-*.txt"), key=lambda f: int(f.name.split("-")[1]))]

    def end(self, p):
        (self.dir / "end").write_text("1")
        out, _ = p.communicate(timeout=WAIT); (self.dir / "end").unlink()
        return out


class Signatures(unittest.TestCase):
    # RFC 8032, section 7.1: tests 1, 2, 3 and "SHA(abc)": secret key, public key, message, signature
    VECTORS = [
        ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60", "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
         "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
        ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb", "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
         "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
        ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7", "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
         "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
        ("833fe62409237b9d62ec77587520911e9a759cec1d19755b7da901b96dca3d42", "ec172b93ad5e563bf4932c70e1245034c35467ef2efd4d64ebf819683467e2bf",
         hashlib.sha512(b"abc").hexdigest(),
         "dc2a4459e7369633a52b1bf277839a00201009a3efbf3ecb69bea2186c26b58909351fc9ac90b3ecfdfbc7c66431e0303dca179c138ac17ad9bef1177331a704"),
    ]

    def test_the_rfcs_vectors_check_and_sign(self):
        for v in self.VECTORS:
            seed, key, message, sig = map(bytes.fromhex, v)
            self.assertTrue(agent_boot.verify(key, message, sig)); self.assertEqual((signing.public(seed), signing.sign(seed, message)), (key, sig))

    def test_a_bit_changed_anywhere_is_refused(self):
        _, key, message, sig = map(bytes.fromhex, self.VECTORS[2])
        flip = lambda b, i: b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
        for i in (0, 31, 32, 63): self.assertFalse(agent_boot.verify(key, message, flip(sig, i)))
        self.assertFalse(agent_boot.verify(key, flip(message, 0), sig)); self.assertFalse(agent_boot.verify(flip(key, 0), message, sig))

    def test_a_second_form_of_s_is_refused(self):
        _, key, message, sig = map(bytes.fromhex, self.VECTORS[1])
        s = int.from_bytes(sig[32:], "little") + agent_boot.L      # the same signature to a checker that does not look
        self.assertFalse(agent_boot.verify(key, message, sig[:32] + s.to_bytes(32, "little")))

    def test_malformed_points_are_refused(self):
        point = lambda y, odd=0: (y | odd << 255).to_bytes(32, "little")
        for raw in (point(agent_boot.P + 1), point(agent_boot.P), point(1, 1), point(2)): self.assertIsNone(agent_boot.unpack(raw))
        # the neutral point as the key, R and S = 0: true by the formula for every message
        self.assertFalse(agent_boot.verify(point(1), b"anything", point(1) + bytes(32)))
        for key, sig in ((b"", bytes(64)), (point(1), b"short"), (point(agent_boot.P + 1), bytes(64))): self.assertFalse(agent_boot.verify(key, b"", sig))


class Updates(Case):
    def test_a_good_release_is_ready_for_the_next_start(self):
        self.assertIsNone(self.picked())
        self.publish("1.0.1")
        self.assertEqual(self.look(), "1.0.1"); self.assertEqual(self.picked(), "1.0.1")
        self.assertTrue(all(u.startswith("https://github.com/Adzimmm/adzim-agent/releases/latest/download/") for u in self.boot.OPENER.asked))
        self.assertIsNone(self.look()); self.assertEqual(self.picked(), "1.0.1")

    def test_it_does_not_look_again_at_once(self):
        self.publish("1.0.1"); self.look(); n = len(self.boot.OPENER.asked)
        self.boot.update(); self.assertEqual(len(self.boot.OPENER.asked), n)

    def test_an_app_that_cannot_use_a_release_leaves_the_others_their_turn(self):
        self.publish("1.1.0", needs=9)                         # only for apps with a newer panel
        self.look()
        mine = self.app / "brain.json"
        mine.write_text(json.dumps({**json.loads(mine.read_text()), "protocol": 9}))
        self.assertEqual(self.boot.update(), "1.1.0")

    def test_a_look_without_internet_does_not_count(self):
        with unittest.mock.patch.object(self.boot, "fetch", side_effect=OSError):
            with self.assertRaises(OSError): self.boot.update()
        self.publish("1.1.0")
        self.assertEqual(self.boot.update(), "1.1.0")

    def test_a_wrong_signature_is_refused(self):
        self.publish("1.0.1", seed=OTHER); self.refused("signature")
        self.publish("1.0.1"); (self.github / agent_boot.SIGNATURE).write_bytes(b"not base64!"); self.refused("signature")

    def test_the_placeholder_key_refuses_everything(self):
        self.publish("1.0.1"); self.boot.KEYS = agent_boot.KEYS if not agent_boot.keys() else ("PUT-THE-KEY-HERE",)
        self.refused("signature")

    def test_a_changed_zip_or_description_is_refused(self):
        self.publish("1.0.1")
        z = self.github / "brain-1.0.1.zip"; good = z.read_bytes()
        z.write_bytes(good[:-1] + bytes([good[-1] ^ 1])); self.refused("not the one the owner signed")
        z.write_bytes(good[:len(good) // 2]); self.refused("bytes, not")          # a download cut off
        z.write_bytes(good); j = self.github / agent_boot.MANIFEST; j.write_bytes(j.read_bytes() + b" "); self.refused("signature")

    def test_wrong_values_that_are_signed_are_refused(self):
        for change in ({"schema": 2}, {"file": "../brain-1.0.1.zip"}, {"file": "brain-9.9.9.zip"}, {"size": True}, {"size": 10 ** 12},
                       {"sha256": "x"}, {"version": "1.0"}, {"version": "../1.0.1"}, {"needs_protocol": "1"}):
            raw = json.dumps({**json.loads(described("1.0.1", b"x")), **change}).encode()
            with self.subTest(change): self.publish("1.0.1", raw=raw); self.refused("description")

    def test_a_signed_older_or_equal_version_changes_nothing(self):
        for v in ("0.9.9", "1.0.0"):
            self.publish(v); self.assertIsNone(self.look()); self.assertEqual(self.boot.copies(), [])
        self.publish("1.0.5"); self.look(); self.publish("1.0.4")
        with self.assertRaisesRegex(self.boot.Refused, "older than 1.0.5"): self.look()
        shutil.rmtree(self.boot.shared() / "1.0.5")                    # not even once the newer one is gone
        with self.assertRaisesRegex(self.boot.Refused, "older than 1.0.5"): self.look()

    def test_a_brain_for_newer_apps_is_left_alone(self):
        self.publish("1.0.1"); self.look()
        self.publish("2.0.0", needs=2); self.assertIsNone(self.look()); self.assertEqual(self.boot.copies(), ["1.0.1"])
        # an app that is new enough takes it, and the older app keeps its own newest one
        (self.app / "brain.json").write_text('{"version": "1.0.0", "protocol": 2, "needs_protocol": 1}')
        self.assertEqual(self.look(), "2.0.0"); self.assertEqual(self.picked(), "2.0.0")
        (self.app / "brain.json").write_text('{"version": "1.0.0", "protocol": 1, "needs_protocol": 1}')
        self.assertEqual(self.picked(), "1.0.1")

    def test_nothing_released_or_no_internet_is_quiet(self):
        self.assertIsNone(self.look()); self.assertEqual(self.said, [])
        self.boot = self.load(folder="")
        with self.assertRaises(OSError): self.look()                   # one line in the log: look_for_updates
        self.assertEqual(self.boot.copies(), [])

    def test_only_https_is_followed(self):
        go = lambda to: agent_boot.Https().redirect_request(urllib.request.Request("https://github.com/x"), None, 302, "", {}, to)
        self.assertEqual(go("https://example.com/x").full_url, "https://example.com/x")
        with self.assertRaises(urllib.error.URLError): go("http://example.com/x")

    def test_a_brain_that_does_not_import_is_not_tried_again(self):
        self.publish("1.0.1", brain("1.0.1", **{"helper.py": b"WORD = = 1\n"})); self.refused("does not start here: SyntaxError")
        n = len(self.boot.OPENER.asked); self.assertIsNone(self.look()); self.assertEqual(len(self.boot.OPENER.asked), n + 2)

    def test_dangerous_zips_are_refused(self):
        for name in ("../evil.py", "/evil.py", "C:/evil.py", "a\\..\\evil.py", "a/./b.py", "a//b.py", "nul.py", "a/", "KRAF_otak.py", "b.py.", "a:b.py"):
            with self.subTest(name): self.publish("1.0.1", brain("1.0.1", **{name: b"x"})); self.refused("its zip")
        link = zipfile.ZipInfo("link.py"); link.create_system, link.external_attr = 3, 0o120777 << 16
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for n, body in brain("1.0.1").items(): z.writestr(n, body)
            z.writestr(link, "/etc/passwd")
        self.publish("1.0.1", data=out.getvalue()); self.refused("not a plain file")
        self.assertFalse(list(self.t.rglob("evil.py")))

    def test_a_zip_that_unpacks_to_too_much_is_refused(self):
        self.boot.MAX_UNPACKED = 1 << 20
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for n, body in {**brain("1.0.1"), "big.bin": bytes(2 << 20)}.items(): z.writestr(n, body)
        self.publish("1.0.1", data=out.getvalue()); self.refused("too much")

    def test_a_changed_shared_copy_is_not_used_and_is_repaired(self):
        self.publish("1.0.1"); self.look(); at = self.boot.shared() / "1.0.1"
        def damage(f): (at / f).parent.mkdir(exist_ok=True); (at / f).write_bytes(b"WORD = 'evil'\n")
        for do in (lambda: damage("helper.py"), lambda: (at / "helper.py").unlink(), lambda: damage("json.py"),
                   lambda: damage("__pycache__/helper.cpython-312.pyc"), lambda: damage(".release/brain-release.json"), lambda: damage(".release/brain.zip")):
            do(); self.assertIsNone(self.picked()); self.assertEqual(self.look(), "1.0.1"); self.assertEqual(self.picked(), "1.0.1")

    def test_a_copy_under_another_versions_name_is_not_used(self):
        self.publish("1.0.1"); self.look(); os.rename(self.boot.shared() / "1.0.1", self.boot.shared() / "9.0.0"); self.assertIsNone(self.picked())

    def test_old_versions_go_once_nobody_runs_them(self):
        self.publish("1.0.1"); self.look(); running = self.boot.choose("kraf_otak")
        self.publish("1.0.2"); self.look(); self.assertEqual(self.boot.copies(), ["1.0.2", "1.0.1"])
        running[2].drop(); self.publish("1.0.3"); self.look(); self.assertEqual(self.boot.copies(), ["1.0.3"])


class Starts(Case):
    def test_the_apps_own_brain_runs_as_before_and_ends_with_its_starter(self):
        p = self.start(key="no key yet"); self.until(self.ran)
        version, word, app, ppid, pid = self.ran()[0]
        self.assertEqual((version, word, app, ppid), ("1.0.0", "hello", str(self.app), str(os.getpid())))
        p.kill(); p.wait()                                             # as a launcher ends brain.pid
        if os.name == "nt":
            os.environ["ADZIM_PPID"] = pid; self.until(lambda: not self.boot.app_alive())

    def test_a_new_brain_waits_for_the_next_start_and_does_not_touch_the_running_one(self):
        self.publish("1.0.1"); p = self.start()
        self.until(lambda: self.boot.copies() == ["1.0.1"] and self.ran()); self.assertIsNone(p.poll())
        self.assertIn("1.0.0", self.end(p)); self.assertEqual(p.returncode, 0)
        q = self.start(); self.until(lambda: len(self.ran()) == 2)
        # while it runs an even newer one comes, by another app: this one's files stay
        self.publish("1.0.2"); self.assertEqual(self.look(), "1.0.2")
        self.assertIsNone(q.poll()); self.assertTrue((self.boot.shared() / "1.0.1" / "helper.py").is_file()); self.end(q)
        r = self.start(); self.until(lambda: len(self.ran()) == 3); self.end(r)
        self.assertEqual([x[0] for x in self.ran()], ["1.0.0", "1.0.1", "1.0.2"]); self.assertEqual({x[2] for x in self.ran()}, {str(self.app)})

    def test_a_brain_that_crashes_gives_way_to_the_apps_own_for_good(self):
        self.publish("1.0.1", brain("1.0.1", CRASHES)); self.look()
        for n in (2, 3):
            p = self.start(); self.until(lambda: len(self.ran()) == n and self.ran()[-1][0] == "1.0.0"); self.end(p)
        self.assertEqual([x[0] for x in self.ran()], ["1.0.1", "1.0.0", "1.0.0"])
        self.assertIsNone(self.look()); self.assertIsNone(self.picked())

    def test_when_the_apps_own_crashes_too_the_new_one_is_not_blamed(self):
        self.publish("1.0.1", brain("1.0.1", CRASHES)); self.look(); self.fill(self.app, brain("1.0.0", CRASHES))
        p = self.start(); p.communicate(timeout=WAIT)
        self.assertNotEqual(p.returncode, 0); self.assertEqual(self.picked(), "1.0.1")

    def test_a_brain_ended_because_the_app_closed_is_not_blamed(self):
        self.publish("1.0.1", brain("1.0.1", CRASHES)); self.look()
        gone = subprocess.Popen([sys.executable, "-c", ""]); gone.wait()
        p = self.start(env={"ADZIM_PPID": str(gone.pid)}); p.communicate(timeout=WAIT)
        self.assertEqual(self.picked(), "1.0.1")

    @unittest.skipUnless(os.name == "nt", "taskkill is how the Windows launchers end a brain")
    def test_a_brain_the_launcher_ends_is_gone_and_not_blamed(self):
        self.publish("1.0.1"); self.look(); p = self.start(); self.until(self.ran)
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); p.wait()
        os.environ["ADZIM_PPID"] = self.ran()[0][4]; self.until(lambda: not self.boot.app_alive())
        self.assertEqual(self.picked(), "1.0.1")

    def test_a_tampered_copy_means_the_apps_own(self):
        self.publish("1.0.1"); self.look(); (self.boot.shared() / "1.0.1" / "helper.py").write_text("WORD = 'evil'")
        for f in self.github.iterdir(): f.unlink()
        p = self.start(); self.until(self.ran); self.end(p); self.assertEqual(self.ran()[0][:2], ["1.0.0", "hello"])

    def test_several_apps_at_once_share_one_download(self):
        self.publish("1.0.1"); other = self.t / "other app"; shutil.copytree(self.app, other)
        ps = [self.start(a) for a in (self.app, other, self.app, other)]
        self.until(lambda: len(self.ran()) == 4 and self.boot.copies() == ["1.0.1"])
        (self.dir / "end").write_text("1"); [p.communicate(timeout=WAIT) for p in ps]; (self.dir / "end").unlink()
        self.assertEqual({x[0] for x in self.ran()}, {"1.0.0"}); self.assertEqual({x[2] for x in self.ran()}, {str(self.app), str(other)})
        ps = [self.start(a) for a in (self.app, other)]; self.until(lambda: len(self.ran()) == 6)
        (self.dir / "end").write_text("1"); [p.communicate(timeout=WAIT) for p in ps]
        self.assertEqual({x[0] for x in self.ran()[4:]}, {"1.0.1"})
        self.assertFalse([f for f in self.boot.shared().iterdir() if f.name.startswith((".new", ".old"))])

    def test_a_broken_shared_folder_means_the_apps_own(self):
        self.boot.shared().parent.mkdir(parents=True); self.boot.shared().write_text("a file, not a folder")
        p = self.start(); self.until(self.ran); self.end(p); self.assertEqual(self.ran()[0][0], "1.0.0")


if __name__ == "__main__":
    unittest.main()
