# SPDX-License-Identifier: GPL-3.0-or-later
"""豆包 CLI (ByteDance's ``doubao``): found and started; not read or plugged
into.

No app manifest: the command is this module's. Found when ``doubao`` is
(``find_program``). **Started** (``starts``): the launcher opens ``doubao``
bare in the folder, its terminal screen with nothing typed (``doubao
--help`` 2.37.2: "不带命令  打开交互界面（TUI）"; its workspace is the folder
it runs in unless ``-C`` names another). Its npm launcher may ask in that
terminal whether to update first; that is 豆包's own. No reader (``--list``
and ``--export`` and a local copy of the steps exist: evidence/agents-cli-
live-2/hermes-doubao.md), no hooks to plug into, no session of another agent
continued in it (``receives`` is off). Its data folder ignores ``HOME``
(``~/Library/Application Support/doubao_cli``). The 豆包工作 desktop app is
an agent of its own (``doubao_work.py``).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import CommandLine


class Doubao(CommandLine):
    slug = "doubao"
    name = "豆包 CLI"
    command = "doubao"


ADAPTER = Doubao()
