# adzim-agent

The Agent of the AI Suite apps: one copy of the panel and the brain, instead of a copy in each app. PremiereAI and
PhotoAI have panels of their own, and use the brain here.

| Path | What |
|---|---|
| `src/lib.rs` | The Agent panel (Rust, egui): the chat, the brain and model pickers, sign-in, usage. Each app adds `adzim-agent = { path = "../../../adzim-agent" }` and calls `adzim_agent::show(ctx, "<App>")` each frame. |
| `brain/agent_boot.py` | What the apps start (`agent_boot.py kraf_otak`, or `adzim_otak` in PremiereAI): it runs the newest signed brain this computer has, or the app's own copy, and looks for new releases. |
| `brain/brain.json` | The brain's version, and which apps it works with. |
| `brain/kraf_otak.py` | The brain of every app except PremiereAI: it runs Claude Code or Codex with the editor's own account, with the app's MCP server. |
| `brain/adzim_otak.py` | PremiereAI's brain. Its guides and tools stay in PremiereAI's repo (`filmcraft-adzim/adzim`). |
| `brain/agent_jobs.py` | Long jobs, for both brains: the progress line (time and steps), what a job cut off by Stop, the 5-hour limit or the app closing keeps, so that "continue" carries on from where it stopped, and how an answer ended (done, failed, a question, stopped). |
| `brain/agent_login.py`, `brain/agent_pictures.py` | The sign-ins without a terminal; the pictures and documents attached to a message. |
| `brain/agent_image.py`, `brain/agent_place.py`, `brain/agent_child.py` | Pictures made through ChatGPT and put into PhotoAI; programs that end together with the brain. |
| `brain/agent_alert.py`, `brain/agent_tray.py`, `brain/sounds/` | The sounds, the notification, and the timer on the taskbar with the time and the result. |
| `release/`, `.github/workflows/release-brain.yml` | How the owner signs and releases the brain: [release/RELEASING.md](release/RELEASING.md). |

The apps' build scripts copy all of `brain/` except `tests/` into each app. How the parts fit together is in
`filmcraft-adzim/adzim/SUITE-FORMAT.md`.

The repos sit side by side: `Developer/filmcraft-adzim`, `vektorkraf-adzim`, `wordkraf-adzim`, `effectkraf-adzim`,
`adzim-agent`. The Windows setup (`filmcraft-adzim/adzim/build-windows.ps1`) and the Mac builds
(`adzim/make_app.sh` in each repo, or `filmcraft-adzim/adzim/update-mac.sh` for all of them) take the panel and brain
from here.

## Tests

```
cargo test
python -m unittest discover -s brain/tests
```

The brain tests use a stand-in for Claude Code and Codex (`brain/tests/fakes/fake_brain.py`), so they need no account
and no network. PremiereAI's brain test (`filmcraft-adzim/adzim/tests`) uses the same stand-in. Set `APPDATA`,
`LOCALAPPDATA`, `USERPROFILE` and `HOME` to an empty folder first to keep them away from your own files.
