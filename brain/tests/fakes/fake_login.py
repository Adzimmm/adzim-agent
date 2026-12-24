"""A stand-in for `claude` and `codex` in the sign-in tests: signed in while FAKE_HOME/<tool> exists. The first argument
is the tool. FAKE_LOGIN_SECS: how long its sign-in page waits; FAKE_ANSWER: what a request fails with ("" = it answers);
FAKE_PORT: a port it holds; FAKE_ENDS: words it ends with, not signed in; FAKE_STAYS: after the sign-in it goes on waiting,
with ("told") or without ("silent") saying so; FAKE_BROWSER: it opens one, which outlives it and keeps its output open.
Every start of a sign-in is a line in FAKE_HOME/starts."""
import json, os, subprocess, sys, time
from pathlib import Path

tool, args = sys.argv[1], sys.argv[2:]
cred = Path(os.environ["FAKE_HOME"]) / tool
if "logout" in args: cred.unlink(missing_ok=True)
elif "status" in args: sys.exit(0 if cred.exists() else 1)
elif "login" in args:
    with open(cred.parent / "starts", "a") as f: f.write(f"{tool} {os.getpid()}\n")
    if os.environ.get("FAKE_ENDS"): sys.exit(os.environ["FAKE_ENDS"])
    if os.environ.get("FAKE_BROWSER"): (cred.parent / "browser").write_text(str(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]).pid))
    print("If your browser did not open, visit: https://example.test/sign-in?code=1", flush=True)
    if os.environ.get("FAKE_PORT"):       # as the real ones: it holds a port for the browser's return
        import socket
        s = socket.create_server(("127.0.0.1", int(os.environ["FAKE_PORT"])))
    time.sleep(float(os.environ.get("FAKE_LOGIN_SECS", "0.2")))
    cred.write_text(str(time.time()))
    stays = os.environ.get("FAKE_STAYS")
    if stays != "silent": print("Login successful.", flush=True)
    if stays: sys.stdin.read()
else:
    why = os.environ.get("FAKE_ANSWER", "")
    print(json.dumps({"type": "result", "is_error": bool(why), "result": why or "ok"}))
    sys.exit(1 if why else 0)
