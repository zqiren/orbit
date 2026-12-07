# SPDX-License-Identifier: GPL-3.0-or-later
"""The centre page: what the user brings to every project.

* **Preferences**: the app's user file (``user_memory.md``; the path its
  settings name, else ``~/orbital/user_memory.md``), each line with the origin
  the app's ``remember_about_user`` writes after it, the tool's caps, and
  what it costs a session (the app's "About the User" block, characters ÷ 4).
  Saved whole, as the app's Settings save it (``core/memory``). Respects the
  app's ``user_memory_enabled`` (absent means on, the app's default).
* **Skills** shared across projects: the app's ``SkillCatalog``, user-level
  sources only. View only.
* **Connectors** and **instructions**, per agent, from each agent's own
  settings, through its adapter (``connectors``, ``global_instructions``).
  View only; a connector is a name and a safe target, never a key.
"""

from __future__ import annotations

import json
import os

from orbital_plugin.core import agents, memory, paths
from orbital_plugin.dashboard.files import MAX_PREVIEW_BYTES, read_text_capped
from orbital_plugin.server import HTTPError


def app_settings() -> dict:
    """The app's ``settings.json``, read only; {} when it is missing or
    unreadable."""
    try:
        with open(os.path.join(paths.app_data_dir(), "settings.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def preferences_file() -> tuple[str, bool]:
    """``(path, enabled)`` the way the app resolves them
    (``agent_manager.py`` ``user_memory_path``, ``settings_store.py``)."""
    s = app_settings()
    configured = s.get("user_memory_path")
    path = paths.user_memory_path(configured if isinstance(configured, str) and configured else None)
    return path, s.get("user_memory_enabled", True) is not False


def _project_ids(dash) -> dict[str, str]:
    out = {}
    try:
        projects = dash.projects()
    except HTTPError:
        return out
    for p in projects:
        for name in (p.get("agent_name"), p.get("name")):
            if isinstance(name, str) and name:
                out.setdefault(name, p.get("project_id"))
    return out


def preferences(dash) -> dict:
    path, enabled = preferences_file()
    out = memory.read_preferences(path, enabled=enabled)
    ids = _project_ids(dash)
    for e in out["entries"]:
        e["project_id"] = ids.get(e["project"]) if e["project"] else None
    return out


def skills(home: str) -> list[dict]:
    """User-level skills (``~/.agents/skills``, and each agent's own
    folder the catalog knows), as the app's catalog lists them."""
    from agent_os.agent.skill_catalog import SkillCatalog
    return [{"name": k["name"], "description": k["description"], "source": k["source"],
             "path": k["path"]}
            for k in SkillCatalog("", home=home).scan()
            if k["source"] not in ("project", "workspace")]


def _file_info(path: str | None) -> dict:
    if not path:
        return {"path": None, "exists": False, "size": 0, "tokens": 0}
    try:
        st = os.stat(path)
        exists = os.path.isfile(path)
    except OSError:
        return {"path": path, "exists": False, "size": 0, "tokens": 0}
    size = st.st_size if exists else 0
    return {"path": path, "exists": exists, "size": size, "tokens": -(-size // 4) if exists else 0}


def page(dash) -> dict:
    home = paths.home()
    shown = dash.shown()
    connectors, instructions, per_agent = [], [], []
    for slug in shown:
        a = agents.get(slug)
        items = a.connectors(home)
        for c in items or []:
            connectors.append({"agent": slug, **c})
        ins = a.global_instructions(home)
        if ins is not None:
            instructions.append({"agent": slug, **_file_info(ins)})
        per_agent.append({**a.info(), "connectors": items is not None, "instructions": ins is not None})
    return {
        "preferences": preferences(dash),
        "skills": skills(home),
        "connectors": connectors,
        "instructions": instructions,
        "agents": per_agent,
    }


def instruction_file(dash, slug: str) -> dict:
    if slug not in dash.shown():
        raise HTTPError(404, "unknown agent")
    path = agents.get(slug).global_instructions(paths.home())
    if path is None:
        raise HTTPError(404, "this agent has no global instruction file")
    info = _file_info(path)
    content = ""
    if info["exists"]:
        try:
            content = read_text_capped(path)
        except (UnicodeDecodeError, ValueError, OSError):
            raise HTTPError(400, "Cannot read file")
    return {"agent": slug, **info, "content": content, "truncated": info["size"] > MAX_PREVIEW_BYTES}


def save(dash, body: dict) -> dict:
    path, enabled = preferences_file()
    try:
        out = memory.save_preferences(path, body.get("content"), revision_=body.get("revision"),
                                      enabled=enabled, state=dash.state)
    except memory.MemoryError as e:
        raise HTTPError(e.status, e.detail)
    out["preferences"] = preferences(dash)
    return out
