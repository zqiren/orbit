---
name: view
description: Open the Orbit dashboard (the user's projects and the context their agents built up there), or pick up the latest session in this project from any agent. Use when the user types /orbit:view, asks to see Orbit or its dashboard, or asks how to continue work from another agent.
---

# Orbit

**Open the dashboard** (the user types `/orbit:view`). Run this in the shell, in the
background, and tell the user the window is opening (a second run brings the open window
forward):

```
"$HOME/.local/bin/orbit" view >/dev/null 2>&1 &
```

**Continue work from another agent.** In a new session in this folder, the user types
`continue` (or `继续`) as the first message, and Orbit adds a recap of the latest session
in this project, from any agent. A session can be named after the word as
`<agent>:<session id>`. In this session, the `continue` tool of the `orbit` tool server
returns the same recap. To pick from every session on this machine, the user types
`/orbit:continue`.

Say "continue", never "resume": it is a new session that starts from a recap.
