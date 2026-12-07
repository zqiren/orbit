# SPDX-License-Identifier: GPL-3.0-or-later
"""Write plugin/ from the adapters: each agent's package and the two
marketplace files (``core/agents/package.py``). tests/test_agent_install.py
holds plugin/ equal to what this writes."""

import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "src"), os.path.join(REPO, "vendor")]

from orbital_plugin.core.agents import package  # noqa: E402

for path in package.render_all(os.path.join(REPO, "plugin")):
    print(os.path.relpath(path, REPO))
