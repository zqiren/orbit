# SPDX-License-Identifier: GPL-3.0-or-later
"""The Claude Code project folder a carried session is written into is the
one Claude Code itself names for the working folder. Claude Code 2.1.332
(its ``eU``, read in the binary and run in node beside Orbit's rule on these
invented paths, 2026-11-27) replaces every UTF-16 unit that is not
``[A-Za-z0-9]`` with ``-`` (an emoji is two units, so two dashes), and cuts
a name over 200 units to 200, adding ``-`` and its 32-bit string hash in
base 36. The app's rule (``vendor/``, unchanged) does neither."""

from __future__ import annotations

import os

import pytest

from orbital_plugin.core.agents import claude_short

LONG = "/Users/x/work/" + "/".join(["a-rather-long-folder-name-%02d" % i for i in range(9)])

# Claude Code's own answers (node, the binary's function), whole or by their end.
CLAUDE = [
    ("/Users/x/work/atlas-api", "-Users-x-work-atlas-api", None),
    ("/Users/x/work/My Project", "-Users-x-work-My-Project", None),
    ("/Users/x/work/订单对账脚本", "-Users-x-work-------", None),
    ("/Users/x/work/site.v2.example.com", "-Users-x-work-site-v2-example-com", None),
    ("/Users/x/work/my_project_name", "-Users-x-work-my-project-name", None),
    ("/Users/x/work/rocket-🚀", "-Users-x-work-rocket---", None),
    ("/" + "a" * 199, "-" + "a" * 199, None),
    (LONG, None, ("er-name-05-a-rather-lon-x1uayw", 207)),
    ("/Users/x/work/" + "订单对账脚本与月度财务报表自动生成工具" * 12, None,
     ("------------------------hlfcmp", 207)),
    ("/Users/x/w/" + "🚀" * 95, None, ("------------------------ab0cqm", 207)),
]


@pytest.mark.parametrize("path,whole,end", CLAUDE)
def test_the_project_folder_is_named_as_claude_code_names_it(path, whole, end):
    name = claude_short.project_dir_name(path)
    if whole is not None:
        assert name == whole
    else:
        assert name.endswith(end[0]) and len(name) == end[1]


def test_a_carried_session_lands_in_that_folder(tmp_path):
    folder = tmp_path / "rocket-🚀"
    folder.mkdir()

    class Short:
        agent, native_id, title = "codex", "019a0000-0000-7000-8000-0000000000aa", "Invented"

        def messages(self):
            return []

    projects = tmp_path / "projects"
    _sid, path = claude_short.write_session(Short(), str(folder), str(projects))
    real = os.path.realpath(str(folder))
    assert os.path.dirname(path) == os.path.join(str(projects), claude_short.project_dir_name(real))
    assert os.path.basename(os.path.dirname(path)).endswith("rocket---")


def test_the_reading_side_finds_such_a_folder_by_the_folder_its_session_records(tmp_path):
    """The app's folder listing (``session_import._claude_dirs``) looks for
    its own name first and, when that folder is missing, at the folder each
    project folder's newest session records: a folder named by Claude Code's
    rule is still found."""
    from agent_os.onboarding import session_import as si
    folder = tmp_path / "rocket-🚀"
    folder.mkdir()

    class Short:
        agent, native_id, title = "codex", "019a0000-0000-7000-8000-0000000000ab", "Invented"

        def messages(self):
            return [("user", "Sort the invented receipts"), ("assistant", "Sorted them.")]

    projects = tmp_path / "projects"
    _sid, path = claude_short.write_session(Short(), os.path.realpath(str(folder)), str(projects))
    assert si._claude_dirs(str(folder), str(projects)) == [os.path.dirname(path)]
