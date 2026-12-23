"""A stand-in for Claude Code (`claude -p ... --output-format stream-json`) and Codex (`codex exec --json`) in the
brains' tests: it names a session, starts one step, says a few words, then works for a long time (or, with
FAKE_FINISH=1, answers at once). Which one it plays comes from FAKE_KIND (claude, codex). A message with
[[say:words]] in it is answered with those words, and one with [[fail:words]] ends with that error. Codex with a
[[picture]] in its message first leaves a picture where the real one does. FAKE_LOG: a file for each command line."""
import json, os, re, sys, time


def out(m):
    print(json.dumps(m), flush=True)


kind = os.environ.get("FAKE_KIND", "claude")
finish, words, wrong = os.environ.get("FAKE_FINISH") == "1", "All done.", False
told = re.findall(r"(?s)\[\[(say|fail):(.*?)\]\]", " ".join(sys.argv[1:]))
if told: finish, words, wrong = True, told[-1][1], told[-1][0] == "fail"
if os.environ.get("FAKE_LOG"):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f: f.write(json.dumps(sys.argv[1:]) + "\n")
if kind == "claude":
    out({"type": "system", "subtype": "init", "session_id": "sess-1"})
    out({"type": "assistant", "session_id": "sess-1", "message": {"content": [
        {"type": "text", "text": "Scenes 1 to 4 are done."},
        {"type": "tool_use", "name": "mcp__app__command_run", "input": {}}]}})
    if finish:
        out({"type": "result", "session_id": "sess-1", "is_error": wrong, "result": words, "usage": {}})
        sys.exit(0)
else:
    out({"type": "thread.started", "thread_id": "thread-1"})
    if "[[picture]]" in sys.argv[-1] and "cut off" not in sys.argv[-1]:
        import fake_codex
        fake_codex.picture("thread-1", str(time.time_ns()), os.urandom(3))
        out({"type": "item.started", "item": {"type": "tool_call", "tool": "image_generation"}})
    out({"type": "item.started", "item": {"type": "command_execution", "command": "render"}})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": "Scenes 1 to 4 are done."}})
    if finish:
        if wrong: out({"type": "error", "message": words}); sys.exit(1)
        args = sys.argv
        if "-o" in args:
            with open(args[args.index("-o") + 1], "w", encoding="utf-8") as f: f.write(words)
        out({"type": "turn.completed"})
        sys.exit(0)
time.sleep(float(os.environ.get("FAKE_WORK_SECS", "120")))   # the long work the test cuts off
