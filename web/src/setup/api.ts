// SPDX-License-Identifier: GPL-3.0-or-later
//
// The plugin's own setup endpoints (src/orbital_plugin/setup/routes.py).

export interface SetupAgent {
  slug: string;
  name: string;
  /** Has conversations in its store, or its command is on PATH. */
  installed: boolean;
}

/** GET /api/plugin/setup */
export interface SetupState {
  agents: SetupAgent[];
  /** The app's sub_agents_hidden. */
  hidden: string[];
  /** Where setup is written: the running app, or its files. */
  route: 'app' | 'file';
}
