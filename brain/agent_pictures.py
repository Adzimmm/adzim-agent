"""The pictures and documents an editor attaches, made readable for a brain: Claude and ChatGPT look at JPEG, PNG, GIF and
WebP, so an iPhone's HEIC, a TIFF, a PSD, an AVIF ... is converted, and a very large one made smaller. Shared by every
app's brain; works with the ffmpeg that comes with the apps (Windows) or the editor's own (Mac, which has sips too)."""
import os, shutil, subprocess, sys, zipfile
from pathlib import Path
from xml.etree import ElementTree

PICTURES = {"jpg", "jpeg", "jfif", "jpe", "png", "gif", "webp", "avif", "heic", "heif", "tif", "tiff", "bmp", "psd", "tga"}
SIDE_MAX = 2000                   # pixels on the longest side: what a brain sees of a picture anyway
BYTES_MAX = 4 * 1024 * 1024       # larger files are refused by the brains' services
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


def kind(path):
    """what the file really is (its first bytes, not its name: a saved web picture is often named wrongly)"""
    with open(path, "rb") as f: b = f.read(16)
    if b.startswith(b"\xff\xd8\xff"): return "jpg"
    if b.startswith(b"\x89PNG"): return "png"
    if b.startswith(b"GIF8"): return "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "webp"
    return ""


def run(*args):
    try: return subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True, timeout=90, **NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError): return False


def size(path):
    """the longest side in pixels (0 = can't tell)"""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=30, text=True, **NO_WINDOW)
        return max(int(n) for n in r.stdout.split()[0].strip(",").split(","))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError): return 0


def look_at(src, folder, name):
    """a copy of the picture `src` in `folder` that a brain can look at, `name` with its kind (plain letters: a comma or
    a space in the editor's own file name never reaches a command line). None when it can't be read. Never raises."""
    try:
        src, folder = Path(src), Path(folder); folder.mkdir(parents=True, exist_ok=True)
        real = kind(src)
        if real and src.stat().st_size <= BYTES_MAX and size(src) <= SIDE_MAX:
            dst = folder / f"{name}.{real}"; shutil.copyfile(src, dst)
            return dst
        # to PNG first, with no filter: an iPhone's HEIC is many tiles, which ffmpeg joins only then
        whole, dst = folder / f"{name}-whole.png", folder / f"{name}.jpg"
        try:
            ok = run("ffmpeg", "-v", "error", "-y", "-i", src, "-frames:v", "1", "-update", "1", whole) and whole.exists()
            if not ok and sys.platform == "darwin": ok = run("sips", "-s", "format", "png", src, "--out", whole) and whole.exists()
            if not ok: return None
            scale = f"scale={SIDE_MAX}:{SIDE_MAX}:force_original_aspect_ratio=decrease:force_divisible_by=1" if size(whole) > SIDE_MAX else "null"
            # over white: a transparent picture (a logo) would turn black in a JPEG
            flat = f"[0:v]{scale},format=rgba,split[a][b];[a]drawbox=c=white:t=fill:replace=1[w];[w][b]overlay=format=auto,format=yuvj444p"
            run("ffmpeg", "-v", "error", "-y", "-i", whole, "-filter_complex", flat, "-frames:v", "1", "-update", "1", "-q:v", "3", dst)
        finally:
            whole.unlink(missing_ok=True)
        return dst if dst.exists() and dst.stat().st_size else None
    except OSError:
        return None


def document_text(src, dst):
    """the words of a Word or OpenDocument file into the text file `dst`; False when it can't (the Mac also reads .doc,
    .rtf and .pages). Never raises."""
    src, ext = Path(src), Path(src).suffix.lower()
    try:
        if ext in (".docx", ".odt"):
            with zipfile.ZipFile(src) as z:
                info = z.getinfo("word/document.xml" if ext == ".docx" else "content.xml")
                if info.file_size > 50 * 1024 * 1024: return False
                xml = z.read(info)
            if b"<!DOCTYPE" in xml[:2000]: return False   # no such file has one: entities could blow up
            lines = ["".join(t for t in p.itertext()) for p in ElementTree.fromstring(xml).iter() if p.tag.rsplit("}", 1)[-1] in ("p", "h")]
            Path(dst).write_text("\n".join(lines), encoding="utf-8")
            return True
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError): return False
    return sys.platform == "darwin" and run("textutil", "-convert", "txt", src, "-output", dst) and Path(dst).exists()
