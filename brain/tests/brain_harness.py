"""Loads a brain (kraf_otak.py or PremiereAI's adzim_otak.py) for a test, in a folder of its own, with Claude Code
and Codex played by fakes/fake_brain.py; and cuts a run off the way the panel does (its `stop` file)."""
import importlib.util, os, subprocess, sys, tempfile, threading, types
from pathlib import Path

FAKE = Path(__file__).resolve().parent / "fakes" / "fake_brain.py"


def load(path, app="EffectAI", folder=None, ppid=None):
    """the brain at `path` as a module, its ADZIM_DIR a new temporary folder (or `folder`), the fakes in place of claude and codex"""
    folder = Path(folder or tempfile.mkdtemp(prefix="adzim-test-"))
    os.environ.update({"ADZIM_APP": app, "ADZIM_DIR": str(folder), "ADZIM_PPID": str(ppid or os.getpid()), "ADZIM_CLI": sys.executable})
    spec = importlib.util.spec_from_file_location(f"brain_{Path(path).stem}_{folder.name}", path)
    brain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(brain)
    brain.exe = lambda name: str(FAKE)
    real = subprocess.Popen

    def popen(args, *a, **kw):
        # the fake is a script: run it with this Python, playing the tool the brain asked for
        if args and args[0] == str(FAKE):
            kw["env"] = {**(kw.get("env") or os.environ), "FAKE_KIND": "codex" if "exec" in args else "claude"}
            args = [sys.executable, *args]
        return real(args, *a, **kw)

    brain.subprocess = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("__")})
    brain.subprocess.Popen = popen
    (folder / "inbox").mkdir(parents=True, exist_ok=True)
    (folder / "work").mkdir(parents=True, exist_ok=True)
    return brain, folder


def press_stop(folder, after):
    """the panel's Stop, `after` seconds from now"""
    t = threading.Timer(after, lambda: (Path(folder) / "stop").write_text("1"))
    t.daemon = True
    t.start()
    return t


def start_main(path, folder, env=None):
    """a whole brain, its main() in a process of its own on `folder`, for the app that is this test"""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import brain_harness as h\n"
            "b, _ = h.load(sys.argv[2], folder=sys.argv[3], ppid=sys.argv[4])\n"
            "b.LOGINS.start = lambda: None; b.LOGINS.check = b.LOGINS.refuse = lambda brain: None\nb.main()")
    log = open(Path(folder) / "log.txt", "ab")
    with log:
        return subprocess.Popen([sys.executable, "-B", "-c", code, str(Path(__file__).resolve().parent), str(path), str(folder), str(os.getpid())],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, env={**os.environ, **(env or {})})


def run_in_thread(fn):
    """runs fn() in a thread; returns (thread, box) where box gets "result" or "error\""""
    box = {}

    def go():
        try: box["result"] = fn()
        except BaseException as e: box["error"] = e

    th = threading.Thread(target=go, daemon=True)
    th.start()
    return th, box
