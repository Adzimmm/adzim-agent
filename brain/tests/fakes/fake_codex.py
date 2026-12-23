"""A stand-in for `codex` as agent_image.py uses it: signed in while CODEX_HOME/signed-in exists; `exec` notes its command
line in CODEX_HOME/asked.jsonl and does what CODEX_HOME/does says: "picture", "refuse", "signed-out" or "work" (a long time)."""
import json, os, struct, sys, time, zlib
from pathlib import Path

HOME = Path(os.environ.get("CODEX_HOME") or ".")


def png(colour):
    piece = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + piece(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + piece(b"IDAT", zlib.compress(b"\0" + colour)) + piece(b"IEND", b"")


def picture(thread, name, colour=b"\xff\0\0"):
    d = HOME / "generated_images" / thread; d.mkdir(parents=True, exist_ok=True); (d / f"exec-{name}.png").write_bytes(png(colour))


if __name__ == "__main__":
    if sys.argv[1:3] == ["login", "status"]: sys.exit(0 if (HOME / "signed-in").exists() else 1)
    with open(HOME / "asked.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(sys.argv[1:]) + "\n")
    out = lambda **m: print(json.dumps(m), flush=True)
    does, thread = (HOME / "does").read_text(), f"thread-{os.getpid()}"
    out(type="thread.started", thread_id=thread)
    if does == "work": (HOME / "pid").write_text(str(os.getpid())); time.sleep(120)
    if does == "signed-out": out(type="turn.failed", error={"message": "unexpected status 401 Unauthorized"}); sys.exit(1)
    if does == "refuse": out(type="item.completed", item={"type": "agent_message", "text": "I can't make that picture."}); sys.exit(0)
    out(type="item.started", item={"type": "tool_call", "tool": "image_generation"})
    picture(thread, "1", os.urandom(3))
    out(type="turn.completed")
