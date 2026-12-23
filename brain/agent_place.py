"""agent_place: getting a generated picture into the app that is open, for agent_image's server.

- PhotoAI's open window has no single command an agent may place a file with, only a row of them, and one closes a tab.
  `place` runs that row itself, so that it never touches another tab, and looks whether the picture is there.
- WordAI, EffectAI and GridAI only read files in their own agent folder: `within_reach` puts a copy there.

It talks to the app the way the brains do, through the app's MCP command line; AGENT_APP_TOOL (set by the brain) is
{"app", "command"}."""
import json, os, queue, shutil, subprocess, threading, time
from pathlib import Path

from agent_child import tie
from agent_login import NO_WINDOW, UTF8

FOLDERS = {"WordAI", "EffectAI", "GridAI"}      # apps that read only from their agent folder


class NotPlaced(Exception): pass


def settings(app, command, env):
    """the environment that lets the server reach the app"""
    return {**env, "AGENT_APP_TOOL": json.dumps({"app": app, "command": command})}


def reach():
    try: return json.loads(os.environ["AGENT_APP_TOOL"])
    except (KeyError, ValueError): return {}


class App:
    """the open app; every call waits for its answer"""
    def __init__(self, command):
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **UTF8, **NO_WINDOW)
        tie(self.p)
        self.n, self.lines = 0, queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(l) for l in self.p.stdout] + [self.lines.put(None)], daemon=True).start()
        try:
            self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pictures", "version": "1.0"}})
            self.tell({"method": "notifications/initialized"})
        except NotPlaced: self.close(); raise

    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    def close(self):
        try: self.p.kill()
        except OSError: pass
        self.p.wait(); self.p.stdin.close()

    def tell(self, m):
        try: self.p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n"); self.p.stdin.flush()
        except OSError: raise NotPlaced("the app does not answer")

    def ask(self, method, params, wait=90):
        self.n += 1; self.tell({"id": self.n, "method": method, "params": params}); end = time.time() + wait
        while True:
            try: line = self.lines.get(timeout=max(0.1, end - time.time()))
            except queue.Empty: raise NotPlaced("the app does not answer")
            if line is None: raise NotPlaced("the app does not answer")
            try: m = json.loads(line)
            except ValueError: continue
            if isinstance(m, dict) and m.get("id") == self.n:
                if m.get("error"): raise NotPlaced(str(m["error"].get("message") or m["error"]))
                return m.get("result") or {}

    def call(self, tool, **args):
        r = self.ask("tools/call", {"name": tool, "arguments": args})
        text = "".join(c.get("text") or "" for c in r.get("content") or [])
        try: v = json.loads(text)
        except ValueError: v = text
        if r.get("isError") or (isinstance(v, dict) and set(v) == {"error"}): raise NotPlaced(str(v["error"] if isinstance(v, dict) and "error" in v else v)[:300])
        return v

    def run(self, command, **params): return self.call("command_run", id=command, params=params)


def within_reach(files):
    """where the app can read these files: itself ("" when nothing is to be said), or a copy in its agent folder"""
    a = reach()
    if a.get("app") not in FOLDERS: return ""
    try:
        with App(a["command"]) as app: folder = Path(app.call("agent_folders")["read_folder"])
        out = []
        for f in files:
            to, n = folder / f.name, 1
            while to.exists() and to.read_bytes() != f.read_bytes(): n += 1; to = folder / f"{f.stem} {n}{f.suffix}"
            if not to.exists(): shutil.copyfile(f, to)
            out.append(str(to))
        return "To put it into the open document use this copy, the only place the app may read: " + "; ".join(out)
    except (NotPlaced, OSError, KeyError, TypeError) as e: return f"The app gave no folder it can read, so it may refuse the file ({e}). Then say plainly that it is saved but not in the document."


# ---------------------------------------------------------------- PhotoAI
def tabs(app):
    """the open documents' names, in tab order (Window's menu ends with them: "2 poster.psd")"""
    menu, out = app.call("control_call", method="ui.menu.list", params={}), {}
    def walk(v):
        if isinstance(v, dict):
            i = str(v.get("id") or "")
            if i.startswith("window.document.") and i[16:].isdigit(): out[int(i[16:])] = (str(v.get("label") or "").split(" ", 1)[-1], bool(v.get("checked")))
            for x in v.values(): walk(x)
        elif isinstance(v, list):
            for x in v: walk(x)
    walk(menu)
    return [out[i] for i in sorted(out)]


def layers(doc):
    out, todo = {}, list(doc.get("layers") or [])
    while todo:
        l = todo.pop(); out[l["id"]] = l; todo += l.get("children") or []
    return out


def place(file, name):
    """puts a picture into the open PhotoAI document as one new layer that fits the canvas, or into a new document of its
    own size when none is open. Returns what is there now, as the app itself lists it"""
    file = Path(file)
    if not file.is_file(): raise NotPlaced(f"there is no file {file}")
    with App(reach()["command"]) as app:
        before = tabs(app)
        doc = app.call("doc_inspect") if before else None
        here = next((i for i, (_, active) in enumerate(before) if active), None)
        if before and here is None:                                      # which tab is in front is not said: only one with that name will do
            same = [i for i, (n, _) in enumerate(before) if n.rstrip("*") == doc["name"]]
            if len(same) != 1: raise NotPlaced("it is not clear which document is in front")
            here = same[0]
        app.call("doc_open", path=str(file))
        mine = len(before)                                               # its tab: the last
        try:
            if len(tabs(app)) != mine + 1: raise NotPlaced("the picture did not open")
            pic = app.call("doc_inspect")
            if doc:
                scale = min(1, doc["width"] / pic["width"], doc["height"] / pic["height"])
                app.run("layer.smartObjects.convertToSmartObject")       # its full size stays inside
                if scale < 1: app.run("image.imageSize", width=max(1, round(pic["width"] * scale)), height=max(1, round(pic["height"] * scale)))
                app.run("layer.copyToDocument", source=mine, document=here, center=True, name=name)
            else: app.run("layer.duplicate", document="new", documentName=name, name=name)
        finally:
            now = tabs(app)                                              # only ever the picture's own tab
            if len(now) > mine and file.name in now[mine][0]: app.run("file.close", document=mine)
            if doc: app.run("document.activate", document=here)
        after = app.call("doc_inspect"); there = layers(after)
        new = [l for i, l in there.items() if l["name"] == name and (not doc or i not in layers(doc))]
        if len(new) != 1 or (doc and (after["name"] != doc["name"] or set(layers(doc)) - set(there))): raise NotPlaced("the layer is not in the layer list afterwards")
        x, y, w, h = new[0]["bounds"]
        return (f'In PhotoAI now: the new layer "{name}" (id {new[0]["id"]}, {w} x {h} pixels at {x}, {y}) in "{after["name"]}" ({after["width"]} x {after["height"]}'
                + ("). One undo removes it; the other layers are as they were." if doc else "), a new document made for it.") + " Look at render_preview before you say it is there.")
