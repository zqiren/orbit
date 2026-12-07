---
name: init
description: Make this session's folder an Orbit project, so its memory loads at every session start and rounds that change files are recorded there. Use when the user types $orbit:init, or asks to make this folder a project or keep Orbit's memory here.
---

# Make this folder a project

Run this in the shell, in this session's folder. It writes only Orbit's own files, outside
the folder; if your sandbox blocks it, ask the user to approve running it outside the sandbox.

```
"$HOME/.local/bin/orbit" init
```

Tell the user in one line what it printed. From the next session in this folder, the project's
memory loads at the start; nothing is written into the folder until a round changes a file.
