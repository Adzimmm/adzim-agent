"""Long Agent jobs (agent_jobs.py): what "continue" accepts, the progress line, and what a cut-off job keeps.

  python -m unittest discover -s brain/tests        (from the adzim-agent folder; Python 3.10+, no packages)"""
import sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_jobs as jobs  # noqa: E402


class GoOn(unittest.TestCase):
    def test_short_go_on_words_in_english_and_malay_resume(self):
        for text in ("continue", "Continue.", "ok teruskan", "sambung", "try again please", "cuba lagi!", "carry on"):
            self.assertTrue(jobs.wants_continue(text), text)

    def test_a_new_request_is_not_taken_for_continue(self):
        for text in ("make a simple logo", "", "continued fraction", "add a title that says continue"):
            self.assertFalse(jobs.wants_continue(text), text)

    def test_a_long_message_is_a_new_request_even_with_a_go_on_word(self):
        long = "continue but first change every title on the timeline to a bigger bold font and red"
        self.assertGreater(len(long), jobs.GO_ON_MAX)
        self.assertFalse(jobs.wants_continue(long))


class Progress(unittest.TestCase):
    def test_the_line_gains_the_time_and_steps_once_the_job_runs_a_while(self):
        early = jobs.progress_line("Editing", "Claude", 2, 0)
        later = jobs.progress_line("Editing", "Claude", 600, 12)
        self.assertTrue(later.startswith(early))
        self.assertIn("12 steps", later)
        self.assertIn("min", later)

    def test_the_time_reads_in_bigger_units_as_it_grows(self):
        self.assertNotEqual(jobs.elapsed(30), jobs.elapsed(90))
        self.assertIn("h", jobs.elapsed(2 * 3600 + 5 * 60))
        self.assertNotIn("h", jobs.elapsed(59 * 60))

    def test_steps_and_time_go_on_from_the_cut_off_job(self):
        clock = [1000.0]
        shown = []
        job = jobs.Job("claude", "Claude", "make it", on_status=shown.append, before={"steps": 7, "secs": 300},
                       clock=lambda: clock[0])
        clock[0] += 60
        job.step("Editing")
        self.assertIn("8 steps", shown[-1])
        self.assertGreater(job.record()["secs"], 300)


class CutOff(unittest.TestCase):
    def test_the_session_is_kept_the_moment_the_brain_names_it(self):
        kept = []
        job = jobs.Job("chatgpt", "ChatGPT", "make it", on_session=kept.append)
        job.seen_session("thread-1")
        job.seen_session("thread-1")
        self.assertEqual(kept, ["thread-1"])
        self.assertEqual(job.record()["session"], "thread-1")

    def test_a_cut_off_job_is_kept_until_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            store = jobs.Unfinished(d)
            self.assertIsNone(store.get())
            job = jobs.Job("claude", "Claude", "render all ten scenes", session="s-9")
            job.step("Rendering"); job.said("Scenes 1 to 4 are done.")
            job.cut = "too_long"
            store.keep(job)
            again = jobs.Unfinished(d).get()            # as the next start of the brain reads it
            self.assertEqual(again["session"], "s-9")
            self.assertEqual(again["reason"], "too_long")
            self.assertIn("Scenes 1 to 4", again["last_words"])
            store.drop()
            self.assertIsNone(store.get())

    def test_continue_tells_the_brain_the_request_what_was_done_and_not_to_redo_it(self):
        rec = {"request": "render all ten scenes", "reason": "stopped", "steps": 5, "secs": 400,
               "last_words": "Scenes 1 to 4 are done."}
        prompt = jobs.resume_prompt(rec, "EffectAI", "composition")
        self.assertIn("render all ten scenes", prompt)
        self.assertIn("Scenes 1 to 4 are done.", prompt)
        self.assertIn("Do not redo", prompt)

    def test_the_note_says_how_to_go_on_for_every_reason(self):
        for reason in jobs.REASONS:
            note = jobs.cut_note({"reason": reason, "steps": 3, "secs": 120}, "WordAI")
            self.assertIn("continue", note)
            self.assertIn(jobs.REASONS[reason][0], note)


class Outcomes(unittest.TestCase):
    def test_an_answer_that_ends_by_asking_is_a_question(self):
        for t in ("Which one?", "Done.\n\nNak saya teruskan?", "**Which one?**", 'He said "which one?"', "(Shall I go on?)", "Which one? 🙂👍🏽", "Which one?!",
                  "`Which one?`\n\n", "どちらにしますか？", "أيهما تريد؟", "Ποιο θέλεις;", "¿Cuál?»", "Which one?\n\n---\n", "- Which one? ❤️", "Which one ❓"):
            self.assertTrue(jobs.asks(t), t)

    def test_any_other_answer_is_not(self):
        for t in ("Done.", "", None, "Which one? I took the first.", "Why? Because.\n\nDone!", "Is it blue?\n\nIt is. 🙂", "x = 1;", "Which:\n\n1. A\n2. B", "🙂", "---"):
            self.assertFalse(jobs.asks(t), t)

    def test_the_id_grows_across_restarts_even_when_the_file_is_lost(self):
        with tempfile.TemporaryDirectory() as d:
            a = jobs.Outcomes(d, 1).end("done", 1)["id"]; b = jobs.Outcomes(d, 1).end("failed", 1)["id"]
            (Path(d) / "outcome.json").write_text("rubbish")
            self.assertLess(a, b); self.assertGreaterEqual(jobs.Outcomes(d, 1).end("done", 1)["id"], a)

    def test_a_crash_is_told_to_the_same_app_only(self):
        with tempfile.TemporaryDirectory() as d:
            for app, kind in ((1, "failed"), (2, None)):
                jobs.Outcomes(d, 1).begin()
                got = jobs.Outcomes(d, app).crashed()
                self.assertEqual(got and got["kind"], kind); self.assertIsNone(jobs.Outcomes(d, app).crashed())


if __name__ == "__main__":
    unittest.main()
