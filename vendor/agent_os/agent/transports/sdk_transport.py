# SPDX-License-Identifier: GPL-3.0-or-later
"""Stand-in for the app's ``agent_os/agent/transports/sdk_transport.py``,
written by ``tools/sync_from_app.py``; it is not the app's file.

The vendored ``onboarding/session_import.py`` imports ``SDKTransport`` lazily
for one static method, ``claude_project_slug`` (Claude Code's session folder
for a workspace). The app's module imports the whole transport layer
(psutil, the ACP package, the Claude SDK). The method below is the app's,
copied as it is: ``sync_from_app.py --check`` fails when the app's method at
the checked commit no longer does the same, or when a vendored file uses the
transport package for anything else.
"""

import os


class SDKTransport:
    @staticmethod
    def claude_project_slug(workspace: str) -> str:
        """Derive claude-code's per-cwd session-store directory name.

        Observed layout (confirmed against ~/.claude/projects):
        ``/Users/x/Desktop/orbital-test`` -> ``-Users-x-Desktop-orbital-test``;
        symlinked paths are stored by realpath (``/tmp`` -> ``/private/tmp``
        on macOS). Non ``[A-Za-z0-9-]`` characters become ``-``.
        """
        import re as _re
        real = os.path.realpath(workspace)
        return _re.sub(r"[^A-Za-z0-9-]", "-", real)
