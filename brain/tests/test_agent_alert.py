"""agent_alert.py: what it takes from the command line, when it is heard, and the three sounds. Nothing is played or shown."""
import os, sys, tempfile, unittest, wave
from array import array
from pathlib import Path
from unittest import mock

BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BRAIN))
import agent_alert as alert


class Arguments(unittest.TestCase):
    def test_words_from_the_command_line_become_one_short_line(self):
        a = alert.arguments(["done", "--app", "Word\r\nAI\x00", "--pid", "7", "--text", "a\tb\x1b[0m " + "x" * 900])
        self.assertEqual(a.app, "Word AI")
        self.assertTrue(a.text.startswith("a b") and a.text.isprintable())
        self.assertLessEqual(len(a.text), 200)

    def test_the_cut_never_splits_a_character(self):
        self.assertEqual(alert.clean("ab" + "\U0001F600" * 3, 5), "ab\U0001F600")

    def test_an_empty_name_and_a_wrong_kind(self):
        self.assertTrue(alert.arguments(["failed", "--app="]).app)
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit): alert.arguments(["stopped"])

    def test_the_macs_words_are_arguments_not_script(self):
        evil = 'x" & (do shell script "id") & "'
        with mock.patch.object(alert.subprocess, "run") as run: alert.notify_mac("AudioAI", evil)
        args = run.call_args[0][0]
        script = [args[i + 1] for i, v in enumerate(args) if v == "-e"]
        self.assertNotIn("shell", " ".join(script))
        self.assertEqual(args[-2:], ["AudioAI", evil])


    def test_windows_reads_the_words_as_words(self):
        from xml.etree import ElementTree
        words = 'a </text><action content="x"/> & "b"'
        toast = ElementTree.fromstring(alert.toast_xml("Word & AI", words))
        self.assertEqual([t.text for t in toast.iter("text")], ["Word & AI", words])
        self.assertEqual(len(list(toast.iter("action"))), 0)
        self.assertEqual(toast.find("audio").get("silent"), "true")


class WhatRuns(unittest.TestCase):
    def ran(self, *flags, recording=False, **broken):
        done = []
        note = lambda name: mock.Mock(side_effect=broken.get(name) or (lambda *a: done.append(name)))
        with mock.patch.object(alert, "recording", lambda: recording), mock.patch.object(alert, "play", note("play")), \
             mock.patch.object(alert, "notify_windows", note("notify")), mock.patch.object(alert, "notify_mac", note("notify")):
            alert.main(["done", "--app", "WordAI", "--pid", "1", *flags])
        return sorted(done)

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "Windows and the Mac only")
    def test_each_flag_does_its_own_part(self):
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.ran("--sound"), ["play"])
        self.assertEqual(self.ran("--sound", "--notify"), ["notify", "play"])
        self.assertEqual(self.ran("--sound", "--notify", recording=True), ["notify"], "AudioAI records")

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "Windows and the Mac only")
    def test_what_goes_wrong_is_only_logged(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, ADZIM_DIR=d):
            self.assertEqual(self.ran("--sound", "--notify", play=OSError("no device")), ["notify"])
            self.assertIn("no device", (Path(d) / "alert.log").read_text(encoding="utf-8"))


class Recording(unittest.TestCase):
    def test_audioais_note_counts_while_audioai_lives(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(alert, "shared_dir", lambda: Path(d)):
            self.assertFalse(alert.recording())
            note = Path(d) / "recording"
            note.write_text(str(os.getpid())); self.assertTrue(alert.recording())
            os.utime(note, (1, 1)); self.assertFalse(alert.recording(), "left by a crash long ago")
            note.write_text("0"); self.assertFalse(alert.recording())
            note.write_text("not a number"); self.assertFalse(alert.recording())


class Sounds(unittest.TestCase):
    def test_three_short_quiet_and_different_sounds(self):
        seen = set()
        for kind in alert.WORDS:
            f = BRAIN / "sounds" / f"{kind}.wav"
            with wave.open(str(f)) as w:
                self.assertEqual((w.getframerate(), w.getsampwidth(), w.getcomptype()), (44100, 2, "NONE"))
                pcm = array("h", w.readframes(w.getnframes()))
                self.assertLess(w.getnframes() / w.getframerate(), 1.2)   # a soft ting rings a little past a second
            top = max(abs(v) for v in pcm)
            self.assertTrue(1000 < top < 32767 // 2, f"{kind}: heard, quiet and not clipped ({top})")
            self.assertTrue(abs(pcm[0]) < 50 and abs(pcm[-1]) < 50, f"{kind}: no click at its ends")
            self.assertTrue(f.with_name(f.name + ".attribution").is_file())
            seen.add(pcm.tobytes())
        self.assertEqual(len(seen), 3)


if __name__ == "__main__":
    unittest.main()
