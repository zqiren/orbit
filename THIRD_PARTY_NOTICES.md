# Third-party notices

Orbit is GPL-3.0-or-later. These are the projects outside it whose work it
draws on, with their licences.

## agentsview

- Project: `kenn-io/agentsview` (https://github.com/kenn-io/agentsview)
- Licence: MIT License, Copyright (c) 2026 Kenn Software LLC
- What Orbit takes: knowledge of agents' session formats, read from its
  parsers (`internal/parser/`) and translated into Orbit's own readers
  under `src/orbital_plugin/core/agents/`. Each such reader names the
  agentsview file it was derived from in its header. Test fixtures copied
  from it are under `tests/fixtures/agentsview/`, with its licence text
  beside them (`tests/fixtures/agentsview/LICENSE`).
- Its program is not bundled, built or run.
- Readers derived from it: `workbuddy_reader.py` (from `workbuddy.go`),
  `hermes_reader.py` (from `hermes.go`), and `opencode_reader.py` (from
  `opencode.go`, `opencode_v2.go`, `opencode_provider.go`, `kilo.go`,
  `discovery.go`, commit 9902a66). The OpenCode fixtures
  (`opencode_v2_beta.sql`, `opencode_v2_messages.json`,
  `opencode_part_text.json`, `opencode_part_tool.json`) carry a copy of the
  licence as `LICENSE.agentsview-opencode`.
