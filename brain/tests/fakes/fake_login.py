"""A stand-in for `claude` and `codex` in the sign-in tests: signed in while FAKE_HOME/<tool> exists. The first argument
is the tool. FAKE_LOGIN_SECS: how long its sign-in page waits; FAKE_ANSWER: what a request fails with ("" = it answers)."""
import json, os, sys, time
from pathlib import Path

tool, args = sys.argv[1], sys.argv[2:]
cred = Path(os.environ["FAKE_HOME"]) / tool
if "logout" in args: cred.unlink(missing_ok=True)
elif "status" in args: sys.exit(0 if cred.exists() else 1)
elif "login" in args:
    print("If your browser did not open, visit: https://example.test/sign-in?code=1", flush=True)
    time.sleep(float(os.environ.get("FAKE_LOGIN_SECS", "0.2")))
    cred.write_text(str(time.time()))
    print("Login successful.", flush=True)
else:
    why = os.environ.get("FAKE_ANSWER", "")
    print(json.dumps({"type": "result", "is_error": bool(why), "result": why or "ok"}))
    sys.exit(1 if why else 0)
