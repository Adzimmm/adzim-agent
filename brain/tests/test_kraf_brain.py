"""The shared brain (kraf_otak.py) with Claude Code and Codex played by a fake: Stop and the time limit cut a long job
off with its session and words kept (on Windows too, where a killed brain does not end with -9), and a job that
finishes answers as before."""
import json, os, shutil, sys, tempfile, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain_harness as h  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1] / "kraf_otak.py"
WAIT = 60        # seconds: far more than a cut needs, far less than the fake's own work


class LongJobs(unittest.TestCase):
    def setUp(self):
        os.environ.pop("FAKE_FINISH", None)
        self.brain, self.dir = h.load(BRAIN)

    def cut_off(self, run, job, stop_after=None):
        if stop_after is not None: h.press_stop(self.dir, stop_after)
        th, box = h.run_in_thread(lambda: run("make it", None, (), "", "", job))
        th.join(WAIT)
        self.assertFalse(th.is_alive(), "the job was not cut off")
        self.assertIsInstance(box.get("error"), self.brain.Cut, box)
        return box["error"].job

    def test_stop_cuts_claude_off_and_keeps_its_session_and_words(self):
        job = self.brain.Job("claude", "Claude", "make it")
        cut = self.cut_off(self.brain.run_claude, job, stop_after=1.5)
        self.assertEqual(cut.cut, "stopped")
        self.assertEqual(cut.session, "sess-1")
        self.assertGreaterEqual(cut.steps, 1)
        self.assertIn("Scenes 1 to 4", cut.partial())

    def test_stop_cuts_codex_off_and_keeps_its_thread_and_words(self):
        job = self.brain.Job("chatgpt", "ChatGPT", "make it")
        cut = self.cut_off(self.brain.run_codex, job, stop_after=1.5)
        self.assertEqual(cut.cut, "stopped")
        self.assertEqual(cut.session, "thread-1")
        self.assertIn("Scenes 1 to 4", cut.partial())

    def test_the_time_limit_cuts_a_job_off_for_continue_rather_than_failing_it(self):
        job = self.brain.Job("claude", "Claude", "make it", limit=1)
        cut = self.cut_off(self.brain.run_claude, job)
        self.assertEqual(cut.cut, "too_long")
        self.assertEqual(cut.record()["session"], "sess-1")

    def test_the_session_is_known_before_the_job_ends(self):
        seen = []
        job = self.brain.Job("claude", "Claude", "make it", on_session=seen.append)
        self.cut_off(self.brain.run_claude, job, stop_after=1.5)
        self.assertEqual(seen, ["sess-1"])

    def test_a_job_that_finishes_answers(self):
        os.environ["FAKE_FINISH"] = "1"
        for run, sid in ((self.brain.run_claude, "sess-1"), (self.brain.run_codex, "thread-1")):
            text, session, _ = run("make it", None, (), "", "", None)
            self.assertEqual(text, "All done.")
            self.assertEqual(session, sid)

    def test_a_stop_pressed_after_the_job_leaves_the_next_one_alone(self):
        os.environ["FAKE_FINISH"] = "1"
        self.brain.run_claude("make it", None, (), "", "", None)
        self.assertFalse((self.dir / "stop").exists())


class Outcomes(unittest.TestCase):
    """the whole brain, with the panel played by files: how each answer ended, in state.json"""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="adzim-test-")); self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "inbox").mkdir()
        self.start()

    def start(self):
        p = self.p = h.start_main(BRAIN, self.dir, {"FAKE_FINISH": "", "FAKE_WORK_SECS": "120", "CODEX_HOME": str(self.dir / "codex"),
                                                  "USERPROFILE": str(self.dir), "HOME": str(self.dir), "FAKE_LOG": str(self.dir / "asked.jsonl")})
        self.addCleanup(lambda: (h_kill(p), p.wait()))

    def state(self):
        try: return json.loads((self.dir / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): return {}

    def until(self, what):
        end = time.time() + WAIT
        while time.time() < end:
            s = self.state()
            if what(s): return s
            time.sleep(0.05)
        self.fail(f"it did not happen: {self.state()} " + (self.dir / "log.txt").read_text(errors="replace")[-800:])

    def send(self, text):
        f = self.dir / "inbox" / "1.tmp"; f.write_text(json.dumps({"id": "1", "text": text}), encoding="utf-8"); f.replace(f.with_suffix(".json"))

    def answer(self, text, last=0):
        self.send(text)
        s = self.until(lambda s: (s.get("outcome") or {}).get("id", 0) > last)
        self.assertFalse(s["busy"]); return s["outcome"]

    def test_done_question_failed_signed_out_and_stopped(self):
        last = 0
        for brain in ("claude", "chatgpt"):
            (self.dir / "settings.json").write_text(json.dumps({"brain": brain}))
            for text, kind in (("[[say:Siap.]]", "done"), ("[[say:Siap.\n\nNak tajuk juga? 🙂]]", "question"), ("[[fail:the network is down]]", "failed"),
                               ("[[fail:Please run /login]]", "failed")):
                got = self.answer(text, last); self.assertEqual(got["kind"], kind, text); self.assertGreaterEqual(got["secs"], 0); last = got["id"]
            self.send("work for long"); self.until(lambda s: "done" in s.get("status", ""))
            (self.dir / "stop").write_text("1")
            got = self.until(lambda s: s["outcome"]["id"] > last)["outcome"]; self.assertEqual(got["kind"], "stopped"); last = got["id"]
            self.assertGreater(got["secs"], 0)

    def test_a_generated_picture_reaches_the_editors_folder_and_is_not_made_again(self):
        (self.dir / "settings.json").write_text(json.dumps({"brain": "chatgpt"}))
        self.answer("[[picture]] [[say:Siap.]]")
        there = lambda: sorted(f.name for f in (self.dir / "Adzim" / "EffectAI").glob("*.png"))
        self.assertEqual(there(), ["Picture.png"]); self.assertIn("Picture.png", self.state()["lines"][-1]["text"])
        last = self.state()["outcome"]["id"]
        self.send("[[picture]] and work for long"); self.until(lambda s: "done" in s.get("status", "")); (self.dir / "stop").write_text("1")
        s = self.until(lambda s: s["outcome"]["id"] > last); self.assertIn("Picture saved", s["lines"][-1]["text"])
        self.send("continue"); self.until(lambda s: "done" in s.get("status", ""))
        prompt = json.loads((self.dir / "asked.jsonl").read_text(encoding="utf-8").splitlines()[-1])[-1]
        self.assertIn("do not generate them again", prompt); self.assertIn(str(self.dir / "Adzim" / "EffectAI"), prompt)
        for guide, tool in (("CLAUDE.md", "generate_image"), ("AGENTS.md", "save_image")): self.assertIn(tool, (self.dir / "work" / guide).read_text(encoding="utf-8"))

    def test_a_brain_that_crashes_in_the_middle_tells_it_failed_when_it_is_back(self):
        self.send("work for long"); self.until(lambda s: "done" in s.get("status", ""))
        h_kill(self.p); self.p.wait(); self.start()
        self.assertEqual(self.until(lambda s: s.get("outcome"))["outcome"]["kind"], "failed")


def h_kill(p):
    import agent_jobs
    if p.poll() is None: agent_jobs.kill_tree(p)


if __name__ == "__main__":
    unittest.main()
