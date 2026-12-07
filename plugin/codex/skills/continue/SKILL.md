---
name: continue
description: Orbit's list of every local session (this project's first, then the other projects'), to pick one and continue it here. Use when the user types $orbit:continue (alone, with "more", or with words), or answers that list with a number or <agent>:<session id>.
---

# Continue a session from the list

1. If Orbit already added the list to this message, show it to the user exactly as it
   is. Otherwise call the `continue` tool of the `orbit` tool server with `list: true`
   (`more: true` when the user typed "more", `words` set to any other words they typed
   after the command) and show its text exactly as it is. Add nothing else.
2. Stop and wait for the answer: a number from the list, or `<agent>:<session id>`.
3. If Orbit already added that session's recap to the answer, use it. Otherwise call
   `continue` with `session` set to the answer. Then say briefly where that work stands
   and carry on.

Say "continue", never "resume".
