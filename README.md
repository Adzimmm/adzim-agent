# adzim-agent

The Agent that VectorAI, WordAI and EffectAI share: one copy of the panel and the brain, instead of a copy in each app.
PremiereAI has its own panel and brain, and shares the long-job module.

| Path | What |
|---|---|
| `src/lib.rs` | The Agent panel (Rust, egui): the chat, the brain and model pickers, sign-in, usage. Each app adds `adzim-agent = { path = "../../../adzim-agent" }` and calls `adzim_agent::show(ctx, "<App>")` each frame. |
| `brain/kraf_otak.py` | The brain the panel starts: it runs Claude Code or Codex with the editor's own account, with the app's MCP server. The apps' build scripts copy it into each app. |
| `brain/agent_jobs.py` | Long jobs, for all four brains (PremiereAI's too): the progress line (time and steps), and what a job cut off by Stop, the 5-hour limit or the app closing keeps, so that "continue" carries on from where it stopped. |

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
and no network. PremiereAI's brain test (`filmcraft-adzim/adzim/tests`) uses the same stand-in.
