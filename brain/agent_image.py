#!/usr/bin/env python3
"""agent_image: pictures the editor asked the Agent to generate, made with their own ChatGPT plan (Codex's image tool).

- ChatGPT makes them with its own tool. Codex leaves each in CODEX_HOME/generated_images/<thread>/, where nobody finds
  it: the `pictures` MCP server here gives it `save_image`, which copies it to the editor's folder and says where.
- Claude has no such tool: the same server gives it `generate_image`, which has Codex make the picture.
- In PhotoAI both also get `place_image`, which puts the saved picture into the open document (agent_place.py).
- What neither saved (a job stopped just after the picture came, a model that forgot) the brain copies itself: `collect`.

  python -I agent_image.py claude|chatgpt <ADZIM_DIR> <the folder for pictures>        the server, over stdio

ADZIM_DIR/pictures.jsonl is the message's own list, one JSON object a line: {"since"}, {"thread"} for each Codex
conversation that may make a picture, {"from", "to"} for each one saved. Lines are only added while a job runs, so the
brain and the server can both write it. "continue" goes on with the same list, so nothing is made twice."""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # the modules beside this file (python -I leaves it out)
import agent_jobs as jobs, agent_pictures as pictures, agent_place as placing
from agent_child import tie
from agent_login import NO_WINDOW, UTF8, exe, sign_in_ended

LONGEST = 15 * 60            # seconds for one picture (they take 1 to 3 minutes)
KINDS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
SHAPES = {"1:1": "square, 1:1", "16:9": "landscape, 16:9", "9:16": "portrait, 9:16", "4:5": "portrait, 4:5", "3:2": "landscape, 3:2", "2:3": "portrait, 2:3"}
SIGN_IN = ("ChatGPT is not signed in on this computer, and pictures are made with the editor's own ChatGPT plan. No picture was made. "
           "Tell the editor, in one plain sentence in their language, to choose ChatGPT in the Agent panel, log in there, and ask again. "
           "Do not make the picture in any other way.")
NO_CODEX = ("The ChatGPT helper (Codex) is not on this computer, so no picture was made. Tell the editor, in one plain sentence in "
            "their language, to install it from AI Suite, log in to ChatGPT, and ask again. Do not make the picture in any other way.")


class NoPicture(Exception): pass


# ---------------------------------------------------------------- the message's list
def listed(folder):
    out = []
    try: lines = (Path(folder) / "pictures.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError: lines = []
    for l in lines:
        try: v = json.loads(l)
        except ValueError: continue
        if isinstance(v, dict): out.append(v)
    return out


def add(folder, **line):
    try:
        with open(Path(folder) / "pictures.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(line) + "\n")
    except OSError: pass


def begin(folder):
    """a new message: an empty list"""
    try: (Path(folder) / "pictures.jsonl").unlink()
    except OSError: pass
    add(folder, since=time.time())


def note_thread(folder, thread):
    if thread and not any(l.get("thread") == thread for l in listed(folder)): add(folder, thread=thread)


def already(folder):
    """for "continue": the pictures the cut-off job made, so that they are used and not made again ("": none)"""
    made = [l["to"] for l in listed(folder) if l.get("to")]
    return ("Pictures already generated for this request (use these files; do not generate them again):\n" + "\n".join(f"- {p}" for p in made)) if made else ""


# ---------------------------------------------------------------- from Codex's folder to the editor's
def generated():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "generated_images"


def whole(f):
    """whether a picture is completely written (one cut off in the middle is no picture)"""
    try:
        with open(f, "rb") as h:
            head = h.read(8)
            if head != b"\x89PNG\r\n\x1a\n": return len(head) == 8
            h.seek(-12, 2); return h.read(12)[4:8] == b"IEND"
    except OSError: return False


def waiting(folder, thread=None):
    """the pictures made for this message (by one conversation) and not saved yet, oldest first"""
    lines = listed(folder)
    since = next((l["since"] for l in lines if "since" in l), None)
    if since is None: return []
    done, out = {l.get("from") for l in lines}, []
    for t in ([thread] if thread else [l["thread"] for l in lines if l.get("thread")]):
        if not re.fullmatch(r"[\w-]+", str(t)): continue
        for f in (generated() / t).glob("*"):
            try:
                if f.suffix.lower() in KINDS and str(f) not in done and f.stat().st_mtime >= since and whole(f): out.append((f.stat().st_mtime, f))
            except OSError: pass
    return [f for _, f in sorted(out)]


def plain(name):
    """a name that is a good file name on every computer"""
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", str(name or ""))
    n = re.sub(r"(?i)\.(png|jpe?g|webp|gif)$", "", " ".join(n.split())).strip(" .")[:80].strip(" .")
    return "Picture" if not n or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", n) else n


def twin(src, to):
    """the same picture in the folder already (the model copied it itself), or None"""
    try:
        size, body = src.stat().st_size, None
        for f in to.iterdir():
            if f.suffix.lower() in KINDS and f.is_file() and f.stat().st_size == size:
                body = body or src.read_bytes()
                if f.read_bytes() == body: return f
    except OSError: pass
    return None


def save(folder, src, to, name):
    """copies a picture into the editor's folder, never over another file; and notes it"""
    to = Path(to); to.mkdir(parents=True, exist_ok=True)
    out = twin(src, to)
    body, n = b"" if out else src.read_bytes(), 1
    while not out:
        f = to / f"{plain(name)}{'' if n == 1 else f' {n}'}{src.suffix.lower()}"
        try:
            with open(f, "xb") as h: h.write(body)
            out = f
        except FileExistsError: n += 1
    add(folder, **{"from": str(src), "to": str(out)})
    return out


def collect(folder, to):
    """at a message's end, however it ended: saves what was made and nobody saved. The files"""
    out = []
    for f in waiting(folder):
        try: out.append(save(folder, f, to, "Picture"))
        except OSError: pass
    return out


def measure(f):
    """" (1254 x 1254 pixels)" for a PNG, "" for anything else"""
    try:
        with open(f, "rb") as h: b = h.read(24)
    except OSError: return ""
    return f" ({int.from_bytes(b[16:20], 'big')} x {int.from_bytes(b[20:24], 'big')} pixels)" if b[:4] == b"\x89PNG" and len(b) == 24 else ""


def saved_line(files):
    return ("\n\nPicture saved: " if len(files) == 1 else "\n\nPictures saved: ") + ", ".join(map(str, files)) if files else ""


# ---------------------------------------------------------------- the two tools
RUNNING = set()
LOCK = threading.Lock()


def generate(folder, to, a):
    """a picture made by Codex for Claude"""
    prompt = " ".join(str(a.get("prompt") or "").split())[:6000]       # one line: a `codex.cmd` cuts a message at a line break
    if not prompt: raise NoPicture("`prompt` is empty.")
    try: signed = subprocess.run([exe("codex"), "login", "status"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, **NO_WINDOW).returncode == 0
    except FileNotFoundError: raise NoPicture(NO_CODEX)
    except (OSError, subprocess.TimeoutExpired) as e: raise NoPicture(f"ChatGPT's sign-in could not be checked ({type(e).__name__}). No picture was made.")
    if not signed: raise NoPicture(SIGN_IN)
    work = tempfile.mkdtemp(prefix="agent-picture-")
    try:
        refs = []
        for n, f in enumerate(a.get("references") or [], 1):
            pic = pictures.look_at(f, Path(work), f"reference-{n}") if Path(str(f)).is_file() else None
            if not pic: raise NoPicture(f"The reference picture cannot be opened: {f}")
            refs.append(f"--image={pic}")
        shape = SHAPES.get(str(a.get("shape") or ""), "")
        ask = (f"Use your built-in image generation tool to make exactly one picture{f' ({shape})' if shape else ''}. Do not write files, do not use an "
               f"API key or a script{', and look at the attached reference pictures' if refs else ''}. The picture: {prompt} -- Then answer with one short sentence.")
        cmd = [exe("codex"), "exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox",
               "-C", work, "-c", 'approval_policy="never"', *refs, ask]
        p = subprocess.Popen(cmd, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **UTF8, **NO_WINDOW)
        tie(p)
        with LOCK: RUNNING.add(p)
        late = threading.Timer(LONGEST, jobs.kill_tree, (p,)); late.daemon = True; late.start()
        thread, said = None, ""
        try:
            for line in p.stdout:
                try: m = json.loads(line)
                except ValueError: said = line.strip() or said; continue
                if not isinstance(m, dict): continue
                if m.get("thread_id"): thread = m["thread_id"]; note_thread(folder, thread)
                item = m.get("item") or {}
                if m.get("type") == "item.completed" and item.get("type") == "agent_message": said = item.get("text") or said
                if m.get("type") in ("error", "turn.failed"): said = str(m.get("message") or (m.get("error") or {}).get("message") or m)
            p.wait()
        finally:
            late.cancel()
            with LOCK: RUNNING.discard(p)
    finally: shutil.rmtree(work, ignore_errors=True)
    made = waiting(folder, thread) if thread else []
    if made: return [save(folder, f, to, a.get("name")) for f in made]          # also when Codex failed after it
    if sign_in_ended(said): raise NoPicture(SIGN_IN)
    raise NoPicture("ChatGPT made no picture. It said: " + (jobs.short(said, 400) or "nothing") + " Tell the editor so; do not make it in any other way.")


def keep(folder, to, a):
    """ChatGPT's own pictures, saved"""
    for _ in range(12):
        made = waiting(folder)
        if made: return [save(folder, f, to, a.get("name")) for f in made]
        time.sleep(0.25)
    raise NoPicture("There is no new picture to save. Make it first with your image generation tool; if that failed, tell the editor why.")


NAME = {"type": "string", "description": "A short file name for it, in the editor's words, without an extension"}
TOOLS = {
    "claude": ("generate_image", generate, {
        "description": "Generate a picture with the editor's own ChatGPT plan and save it in their folder. Only when the editor asks for a picture to be "
                       "generated. It takes 1 to 3 minutes; call it once per picture. Returns the saved file.",
        "inputSchema": {"type": "object", "required": ["prompt", "name"], "properties": {
            "prompt": {"type": "string", "description": "The whole picture in English: subject, style, light, framing, colours, any words in it exactly; say \"transparent background\" when it needs one"},
            "name": NAME, "shape": {"type": "string", "enum": list(SHAPES)},
            "references": {"type": "array", "items": {"type": "string"}, "description": "Full paths of pictures it must follow or change"}}}}),
    "chatgpt": ("save_image", keep, {
        "description": "Save the picture or pictures you have just made with your image generation tool in the editor's folder. Call it right after making "
                       "them. Returns the saved files: use those paths from then on.",
        "inputSchema": {"type": "object", "required": ["name"], "properties": {"name": NAME}}}),
}


def put_in(folder, to, a):
    """a saved picture, into PhotoAI's open document"""
    f = str(a.get("path") or "") or next((l["to"] for l in reversed(listed(folder)) if l.get("to")), "")
    try: return placing.place(f, plain(a.get("name") or Path(f).stem))
    except (placing.NotPlaced, OSError, KeyError, TypeError, ValueError) as e:
        raise NoPicture(f"The picture is not in the document: {e}. Tell the editor plainly that it could not be placed, and that it is saved as {f}.")


PLACE = {"description": "Put a saved picture into the open PhotoAI document as one new layer that fits the canvas (one undo removes it; no other layer "
                        "changes), or into a new document of its size when none is open. The only way to place a file in PhotoAI. Call it once per picture.",
         "inputSchema": {"type": "object", "required": ["path", "name"], "properties": {
             "path": {"type": "string", "description": "The saved file, as the tool that saved it said"}, "name": {"type": "string", "description": "The layer's name"}}}}


def tools(brain):
    """the tools of this brain in this app: name -> (function, what the model is told)"""
    name, call, about = TOOLS[brain]
    return {name: (call, about), **({"place_image": (put_in, PLACE)} if placing.reach().get("app") == "FotoKraf" else {})}


def server(brain, folder, to):
    """the `pictures` server's command and arguments, for the brain's MCP settings"""
    return sys.executable, ["-I", "-B", str(Path(__file__).resolve()), brain, str(folder), str(to)]


def codex_settings(folder, to, timeout, app=None):
    """the same for `codex exec -c`; `app` = placing.settings(…)"""
    cmd, args = server("chatgpt", folder, to)
    env = {"CODEX_HOME": str(generated().parent), **(app or {})}   # Codex gives its servers a short environment, without these
    return ["-c", f"mcp_servers.pictures.command={json.dumps(cmd)}", "-c", f"mcp_servers.pictures.args={json.dumps(args)}",
            "-c", f"mcp_servers.pictures.env={{ {', '.join(f'{k} = {json.dumps(v)}' for k, v in env.items())} }}",
            "-c", 'mcp_servers.pictures.default_tools_approval_mode="approve"', "-c", f"mcp_servers.pictures.tool_timeout_sec={timeout}"]


def guide(brain, to, app=""):
    """the guide's part on pictures, for each brain"""
    how = (f"Call the `pictures` tool `generate_image` with the whole picture described in English. It has ChatGPT make it, on the editor's own ChatGPT "
           "plan, and saves it. If it answers that ChatGPT is not signed in or could not make it, tell the editor that in one sentence and stop." if brain == "claude" else
           "Make it with your built-in image generation tool, never with a script or an API key. Then call the `pictures` tool `save_image` at once: it "
           "saves the picture and returns its path. To change a picture of the editor's, look at that file first.")
    return ("\n\n## Pictures you generate\n"
            "- You can generate pictures. Do it only when the editor asks for a picture to be generated, made or drawn by AI; one picture unless they ask for more.\n"
            f"- {how}\n"
            f"- It takes 1 to 3 minutes. The file goes to {to} under a new name; no file is written over.\n"
            "- Then put the saved file into the app yourself, at once, " + ("with the `pictures` tool `place_image`: a new layer in the open document, or "
            "a new document when none is open" if app == "FotoKraf" else "with the app's own commands") + ". The editor never has to import it. Leave everything that is "
            "there already as it is. Only when they ask for just a file, or this app cannot hold a picture, saving it is enough.\n"
            "- Before you say it is in, look: it must be in the app's own list (layers, objects, items) and to be seen in a render of the document. If it "
            "could not be put in, say so plainly, and that the picture itself is saved.\n"
            "- Your answer names the saved file. Never draw a stand-in in code, and never say there is a picture when there is none.\n"
            "- No other AI picture service, and nothing that costs money beyond the editor's own ChatGPT plan.\n")


def main(brain, folder, to):
    """MCP over stdio. When the brain ends (Stop, the app closing), its end of the pipe closes: a picture being made ends too"""
    sys.stdin.reconfigure(encoding="utf-8", errors="replace"); sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    mine = tools(brain)

    def send(mid, **what):
        with LOCK: sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, **what}, ensure_ascii=False) + "\n"); sys.stdout.flush()

    def work(mid, params):
        try:
            if params.get("name") not in mine: raise NoPicture("unknown tool")
            done, bad = mine[params["name"]][0](folder, to, params.get("arguments") or {}), False
            text = done if isinstance(done, str) else "\n".join(filter(None, ("Saved: " + "; ".join(f"{f}{measure(f)}" for f in done), placing.within_reach(done))))
        except NoPicture as e: text, bad = str(e), True
        except Exception as e: text, bad = f"No picture: {type(e).__name__}: {e}", True
        send(mid, result={"content": [{"type": "text", "text": text}], "isError": bad})
    for line in sys.stdin:
        try: m = json.loads(line); mid, method, params = m.get("id"), m.get("method"), m.get("params") or {}
        except (ValueError, AttributeError): continue
        if mid is None: continue                               # a notification
        if method == "initialize":
            send(mid, result={"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}}, "serverInfo": {"name": "pictures", "version": "1.0"}})
        elif method == "tools/list": send(mid, result={"tools": [{"name": n, **about} for n, (_, about) in mine.items()]})
        elif method == "tools/call": threading.Thread(target=work, args=(mid, params), daemon=True).start()
        elif method == "ping": send(mid, result={})
        else: send(mid, error={"code": -32601, "message": "method not found"})
    with LOCK: left = list(RUNNING)
    for p in left: jobs.kill_tree(p)
    os._exit(0)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in TOOLS: sys.exit("agent_image.py claude|chatgpt <ADZIM_DIR> <folder>")
    main(*sys.argv[1:])
