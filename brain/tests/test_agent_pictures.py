"""Attached pictures (agent_pictures.py): whatever the editor picks, a brain gets a picture it can open, or is told it
can't; and Codex gets its message along with the picture. Needs ffmpeg on the PATH (skipped without it)."""
import os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_pictures as pictures  # noqa: E402
import brain_harness as h  # noqa: E402


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class Pictures(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="adzim-pics-")); self.addCleanup(shutil.rmtree, self.dir, True)

    def draw(self, name, size="320x180", color="red"):
        out = self.dir / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s={size}", "-frames:v", "1", "-update", "1", str(out)], check=True)
        return out

    def test_every_kind_becomes_one_a_brain_can_open(self):
        for name in ("a.png", "b.jpg", "c.tiff", "d.bmp", "e, with commas and ünïcode.webp", "f.tga"):
            got = pictures.look_at(self.draw(name), self.dir / "out", "picture-1")
            self.assertIsNotNone(got, name)
            self.assertIn(pictures.kind(got), ("jpg", "png", "webp"), name)
            self.assertEqual(got.suffix.lstrip("."), pictures.kind(got), name)
            self.assertNotIn(",", got.name)

    def test_a_wrong_name_and_a_huge_picture(self):
        wrong = self.dir / "photo.png"; self.draw("photo.jpg").rename(wrong)   # a JPEG saved as .png
        self.assertEqual(pictures.look_at(wrong, self.dir / "out", "p").suffix, ".jpg")
        big = pictures.look_at(self.draw("big.png", "6000x3000"), self.dir / "out", "big")
        self.assertLessEqual(pictures.size(big), pictures.SIDE_MAX)
        self.assertGreater(pictures.size(big), 0)

    def test_a_broken_file_is_none_not_an_error(self):
        bad = self.dir / "x.heic"; bad.write_bytes(b"not a picture")
        self.assertIsNone(pictures.look_at(bad, self.dir / "out", "p"))
        self.assertIsNone(pictures.look_at(self.dir / "gone.png", self.dir / "out", "p"))

    def test_word_document(self):
        doc = self.dir / "brief.docx"
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>Hook dulu</w:t></w:r></w:p><w:p><w:r><w:t>Harga</w:t></w:r></w:p></w:body></w:document>')
        self.assertTrue(pictures.document_text(doc, self.dir / "t.txt"))
        self.assertEqual((self.dir / "t.txt").read_text(encoding="utf-8").split(), ["Hook", "dulu", "Harga"])
        doc.write_bytes(b"PK no"); self.assertFalse(pictures.document_text(doc, self.dir / "t2.txt"))

    def test_codex_gets_the_message_as_well_as_the_pictures(self):
        brain, _ = h.load(Path(__file__).resolve().parents[1] / "kraf_otak.py")
        seen = []
        real = brain.subprocess.Popen
        def popen(args, *a, **k): seen.append(list(args)); return real(args, *a, **k)
        brain.subprocess.Popen = popen; self.addCleanup(setattr, brain.subprocess, "Popen", real)
        os.environ["FAKE_FINISH"] = "1"; self.addCleanup(os.environ.pop, "FAKE_FINISH", None)
        prompt, pics = brain.prompt_for([{"id": "m1", "text": "like this", "files": [str(self.draw("ref.tiff"))]}], "chatgpt", None)
        self.assertEqual(len(pics), 1); self.assertIn(str(pics[0]), prompt)
        brain.run_codex(prompt, None, pics, "", "", None)
        args = next(a for a in seen if "exec" in a)
        self.assertIn(f"--image={pics[0]}", args)
        self.assertNotIn("-i", args)      # "-i file message": Codex would take the message for a picture
        self.assertEqual(args[-1], prompt)


if __name__ == "__main__":
    unittest.main()
