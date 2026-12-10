"""The shared brain (kraf_otak.py) with Claude Code and Codex played by a fake: Stop and the time limit cut a long job
off with its session and words kept (on Windows too, where a killed brain does not end with -9), and a job that
finishes answers as before."""
import os, sys, unittest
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


if __name__ == "__main__":
    unittest.main()
