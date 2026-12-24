"""agent_image.py: the pictures server as Claude Code and Codex use it, with Codex played by fakes/fake_codex.py."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE / "fakes")]
import agent_image as ai, fake_codex  # noqa: E402

WAIT = 60


def alive(pid):
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"] if os.name == "nt" else ["ps", "-p", str(pid)], capture_output=True, text=True)
    return str(pid) in r.stdout


class Pictures(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="agent-image-")).resolve(); self.addCleanup(shutil.rmtree, self.t, True)
        self.dir, self.to, self.codex = self.t / "data", self.t / "My pictures", self.t / "codex"
        for d in (self.dir, self.codex, self.t / "bin"): d.mkdir()
        old = dict(os.environ); self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(CODEX_HOME=str(self.codex), PATH=str(self.t / "bin") + os.pathsep + os.environ["PATH"])
        fake = HERE / "fakes" / "fake_codex.py"
        if os.name == "nt": (self.t / "bin/codex.cmd").write_text(f'@"{sys.executable}" "{fake}" %*\n')
        else:
            f = self.t / "bin/codex"; f.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n'); f.chmod(0o755)
        (self.codex / "signed-in").write_text(""); self.does("picture")
        ai.begin(self.dir)

    def does(self, what): (self.codex / "does").write_text(what)

    def asked(self):
        try: return [json.loads(l) for l in (self.codex / "asked.jsonl").read_text(encoding="utf-8").splitlines()]
        except OSError: return []

    def server(self, brain):
        cmd, args = ai.server(brain, self.dir, self.to)
        p = subprocess.Popen([cmd, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdin.closed or p.stdin.close(), p.stdout.close()))
        return p

    def send(self, p, method, mid=1, **params): p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}) + "\n"); p.stdin.flush()

    def call(self, p, tool, **a):
        self.send(p, "tools/call", name=tool, arguments=a)
        r = json.loads(p.stdout.readline())["result"]; return r["isError"], r["content"][0]["text"]

    def test_claude_gets_a_picture_saved_under_a_new_name_each_time(self):
        p = self.server("claude"); self.send(p, "tools/list")
        self.assertEqual([t["name"] for t in json.loads(p.stdout.readline())["result"]["tools"]], ["generate_image"])
        files = []
        for _ in range(2):
            bad, said = self.call(p, "generate_image", prompt="a boat\non water", name="Bot: kecil/merah.png", shape="1:1"); self.assertFalse(bad, said)
            self.assertTrue(said.endswith(" (1 x 1 pixels)"), said); files.append(Path(said[len("Saved: "):].rsplit(" (", 1)[0]))
        self.assertEqual([f.name for f in files], ["Bot kecil merah.png", "Bot kecil merah 2.png"])
        self.assertTrue(all(f.parent == self.to and f.read_bytes().startswith(b"\x89PNG") for f in files))
        self.assertIn("a boat on water", self.asked()[0][-1]); self.assertIn("square", self.asked()[0][-1])
        self.assertEqual(ai.collect(self.dir, self.to), [])                    # nothing left over: no second copy
        self.assertIn(str(files[1]), ai.already(self.dir))

    def test_a_reference_picture_goes_with_it(self):
        ref = self.t / "logo.png"; ref.write_bytes(fake_codex.png(b"abc")); p = self.server("claude")
        self.assertFalse(self.call(p, "generate_image", prompt="x", name="y", references=[str(ref)])[0])
        self.assertTrue([a for a in self.asked()[0] if a.startswith("--image=")])
        bad, said = self.call(p, "generate_image", prompt="x", name="y", references=[str(self.t / "gone.png")]); self.assertTrue(bad); self.assertIn("gone.png", said)

    def test_no_sign_in_or_a_refusal_is_said_and_makes_nothing(self):
        p = self.server("claude"); self.does("refuse")
        self.assertIn("I can't make that picture", self.call(p, "generate_image", prompt="x", name="y")[1])
        self.does("signed-out"); self.assertEqual(self.call(p, "generate_image", prompt="x", name="y"), (True, ai.SIGN_IN))
        (self.codex / "signed-in").unlink(); n = len(self.asked())
        self.assertEqual(self.call(p, "generate_image", prompt="x", name="y"), (True, ai.SIGN_IN)); self.assertEqual(len(self.asked()), n)
        self.assertFalse(self.to.exists())

    def test_a_computer_without_codex_says_so(self):
        def gone(*a, **k): raise FileNotFoundError
        old, ai.subprocess = ai.subprocess, type("S", (), {"run": staticmethod(gone), "TimeoutExpired": subprocess.TimeoutExpired, "DEVNULL": -3})
        self.addCleanup(setattr, ai, "subprocess", old)
        with self.assertRaisesRegex(ai.NoPicture, "not on this computer"): ai.generate(self.dir, self.to, {"prompt": "x", "name": "y"})

    def test_a_picture_being_made_ends_with_the_brain(self):
        for end in ("pipe", "kill") if os.name == "nt" else ("pipe",):
            self.does("work"); (self.codex / "pid").unlink(missing_ok=True); p = self.server("claude")
            self.send(p, "tools/call", name="generate_image", arguments={"prompt": "x", "name": "y"})
            stop = time.time() + WAIT
            while not (self.codex / "pid").exists() and time.time() < stop: time.sleep(0.05)
            time.sleep(0.2); pid = (self.codex / "pid").read_text(); self.assertTrue(alive(pid))
            if end == "pipe": p.stdin.close()                                   # Stop: Claude Code is gone, and its end of the pipe
            else: subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            p.wait(timeout=WAIT)
            while alive(pid) and time.time() < stop: time.sleep(0.05)
            self.assertFalse(alive(pid), end)

    def test_chatgpt_saves_its_own_picture(self):
        p = self.server("chatgpt"); ai.note_thread(self.dir, "thread-1"); fake_codex.HOME = self.codex
        bad, said = self.call(p, "save_image", name="Bot"); self.assertTrue(bad); self.assertIn("no new picture", said)
        fake_codex.picture("thread-1", "a"); fake_codex.picture("another-app", "b", b"abc")
        self.assertEqual(self.call(p, "save_image", name="Bot"), (False, f"Saved: {self.to / 'Bot.png'} (1 x 1 pixels)"))
        self.assertTrue(self.call(p, "save_image", name="Bot")[0]); self.assertEqual(len(list(self.to.iterdir())), 1)

    def test_what_was_not_saved_is_collected_once_and_only_this_messages(self):
        fake_codex.HOME = self.codex; ai.note_thread(self.dir, "t"); fake_codex.picture("t", "old"); time.sleep(0.05); ai.begin(self.dir); ai.note_thread(self.dir, "t")
        fake_codex.picture("t", "new", b"abc"); fake_codex.picture("t", "copied", b"xyz")
        self.to.mkdir(); (self.to / "mine.png").write_bytes(fake_codex.png(b"xyz"))        # the model copied that one itself
        half = self.codex / "generated_images/t/exec-half.png"; half.write_bytes(fake_codex.png(b"123")[:-6])
        self.assertEqual({f.name for f in ai.collect(self.dir, self.to)}, {"Picture.png", "mine.png"})
        self.assertEqual(ai.collect(self.dir, self.to), []); self.assertEqual({f.name for f in self.to.iterdir()}, {"Picture.png", "mine.png"})

    # ------------------------------------------------------------ into the app
    def app(self, name, **state):
        f = self.t / "app.json"; f.write_text(json.dumps({"front": 0, "docs": [], **state}), encoding="utf-8")
        os.environ.update(ai.placing.settings(name, [sys.executable, str(HERE / "fakes" / "fake_app.py"), str(f)], {}))
        self.pic = self.t / "Bot.png"; self.pic.write_bytes(fake_codex.png(b"abc"))
        return lambda: json.loads(f.read_text(encoding="utf-8"))

    def doc(self, name): return {"name": name, "width": 500, "height": 500, "layers": [{"id": 1, "name": "Mine", "bounds": [0, 0, 5, 5]}]}

    def test_photoai_gets_it_as_one_new_layer_of_the_document_in_front(self):
        state = self.app("FotoKraf", docs=[self.doc("A"), self.doc("B")], front=1); p = self.server("chatgpt")
        bad, said = self.call(p, "place_image", path=str(self.pic), name="Bot"); self.assertFalse(bad, said); self.assertIn("new layer", said)
        s = state(); self.assertEqual([d["name"] for d in s["docs"]], ["A", "B"]); self.assertEqual(s["front"], 1)
        self.assertEqual([[l["name"] for l in d["layers"]] for d in s["docs"]], [["Mine"], ["Bot", "Mine"]])
        w, h = s["docs"][1]["layers"][0]["bounds"][2:]; self.assertLessEqual(max(w, h), 500); self.assertAlmostEqual(w / h, 2)

    def test_photoai_without_a_document_gets_a_new_one_of_its_size(self):
        state = self.app("FotoKraf"); bad, said = self.call(self.server("claude"), "place_image", path=str(self.pic), name="Bot")
        self.assertFalse(bad, said); d, = state()["docs"]; self.assertEqual((d["name"], d["width"], d["height"]), ("Bot", 2000, 1000))

    def test_a_picture_that_cannot_be_placed_is_said_and_no_tab_is_lost(self):
        for refuse in ("layer.copyToDocument", "doc_open"):
            state = self.app("FotoKraf", docs=[self.doc("A"), self.doc("B")], refuse=refuse)
            bad, said = self.call(self.server("claude"), "place_image", path=str(self.pic), name="Bot")
            self.assertTrue(bad); self.assertIn("could not be placed", said); self.assertIn(str(self.pic), said)
            self.assertEqual([(d["name"], len(d["layers"])) for d in state()["docs"]], [("A", 1), ("B", 1)])

    def test_apps_with_an_agent_folder_get_a_copy_there(self):
        folder = self.t / "Agents"; folder.mkdir(); (folder / "Bot.png").write_bytes(b"theirs"); self.app("WordAI", folder=str(folder))
        bad, said = self.call(self.server("claude"), "generate_image", prompt="x", name="Bot"); self.assertFalse(bad, said)
        self.assertIn(str(folder / "Bot 2.png"), said); self.assertEqual((folder / "Bot 2.png").read_bytes(), (self.to / "Bot.png").read_bytes()); self.assertEqual((folder / "Bot.png").read_bytes(), b"theirs")


if __name__ == "__main__":
    unittest.main()
