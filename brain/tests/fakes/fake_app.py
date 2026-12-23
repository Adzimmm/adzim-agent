"""A stand-in for an app's MCP command line, for agent_place.py. Its documents live in the JSON file named by the first
argument: {"front", "docs": [{"name", "width", "height", "layers": [...]}], "refuse": a command that fails, "folder"}.
The calls it gets are noted there in "calls"."""
import json, sys
from pathlib import Path

FILE = Path(sys.argv[1])


def answer(name, a, s):
    docs, cmd, p = s["docs"], a.get("id") or a.get("method") or name, a.get("params") or {}
    s.setdefault("calls", []).append(cmd)
    if cmd == s.get("refuse"): raise ValueError(f"{cmd} is refused")
    if cmd == "agent_folders": return {"read_folder": s["folder"], "write_folder": s["folder"]}
    if cmd == "ui.menu.list": return {"menus": [{"id": f"window.document.{i}", "label": f"{i + 1} {d['name']}"} for i, d in enumerate(docs)]}
    if cmd == "doc_inspect": return docs[s["front"]]
    new = lambda n, w, h: {"id": 100 + len(s["calls"]), "name": n, "bounds": [0, 0, w, h]}
    if cmd == "doc_open": docs.append({"name": Path(a["path"]).name, "width": 2000, "height": 1000, "layers": [new("Background", 2000, 1000)]}); s["front"] = len(docs) - 1; return {}
    here = docs[s["front"]]
    if cmd == "image.imageSize": here.update(width=p["width"], height=p["height"])
    if cmd == "layer.copyToDocument": docs[p["document"]]["layers"].insert(0, new(p["name"], here["width"], here["height"])); s["front"] = p["document"]
    if cmd == "layer.duplicate": docs.append({"name": p["documentName"], "width": here["width"], "height": here["height"], "layers": [new(p["name"], here["width"], here["height"])]}); s["front"] = len(docs) - 1
    if cmd == "document.activate": s["front"] = p["document"]
    if cmd == "file.close":
        docs.pop(p["document"])
        if s["front"] >= p["document"]: s["front"] = max(0, s["front"] - 1)
    return True


for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    r = {}
    if m["method"] == "tools/call":
        s = json.loads(FILE.read_text(encoding="utf-8"))
        try: r = {"content": [{"type": "text", "text": json.dumps(answer(m["params"]["name"], m["params"]["arguments"], s))}]}
        except ValueError as e: r = {"content": [{"type": "text", "text": json.dumps({"error": str(e)})}], "isError": True}
        FILE.write_text(json.dumps(s), encoding="utf-8")
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
