# SPDX-License-Identifier: GPL-3.0-or-later
"""Orbit's package for DeepSeek Harness (``plugin/dsh/``): a Host-only bundle
of dsh's own plugin system (its documentation: ``dsh-doc`` skill,
``references/host-plugin.md``), rendered by ``package.py`` through
``DeepSeekHarness.package_files``.

* ``package.json``: the bundle's manifest (``dsh.bundle.patch``); no
  dependencies, no install scripts, nothing to build.
* ``cordis.patch.yml``: one plugin row, ``id: orbit``, whose config is the
  hook line (``orbit hook dsh`` in the operating system's hook form, the
  same line as the other agents' packages) and the time it is given.
* ``index.js``: the plugin (``INDEX_JS``). It runs the hook line at three
  of the harness's own extension points and does what the answer says,
  so loading and recording are not the agent's choice:

  - ``agent/created`` (a session starts, with why: startup, resume, clear,
    compact): ``SessionStart``; context goes in with ``agent.inject``, so
    it enters the first step before the model is asked anything;
  - ``agent/pre-step`` with the person's message in the batch:
    ``UserPromptSubmit``; context is added to that step's messages (the
    way the harness's own ``agent-instructions`` plugin adds its files);
  - ``agent/turn-stopping`` (the turn is about to close): ``Stop`` after a
    flush of the session log; a record step is sent with ``agent.steer``,
    which makes the harness take one more step; the second firing in the
    same turn says ``stop_hook_active`` and is never steered again.

  Added messages carry ``source.kind: orbit`` (the harness keeps any
  producer's kind), with ``form: notice`` and the one-line notice as
  ``summary`` when there is one; a notice alone goes to stderr.
* ``locale/en.json``, ``locale/zh.json``: the name and description the
  harness's Plugins page shows.

Installed by the harness's own command, ``dsh plugin --profile <profile>
add link:<this folder>`` (its bundled Node and pnpm; a ``link:`` needs no
network), which adds the dependency and the bundle to the profile.
"""

from __future__ import annotations

import json

PACKAGE_NAME = "orbit-dsh"
ROW_ID = "orbit"
MANIFEST, PATCH, INDEX = "package.json", "cordis.patch.yml", "index.js"
LOCALES = {
    "en": {"title": "Orbit",
           "description": "Carries this project's context between agents: the project's memory "
                          "loads at the start of a session, \"continue\" picks up the latest "
                          "session from any agent, and a round that changed files ends with a "
                          "record step."},
    "zh": {"title": "Orbit",
           "description": "在不同智能体之间延续项目上下文：会话开始时载入项目记忆，"
                          "输入“继续”接上任意智能体的最近一次会话，改动了文件的一轮结束时记录。"},
}

INDEX_JS = r"""// SPDX-License-Identifier: GPL-3.0-or-later
// Orbit inside DeepSeek Harness: a Host plugin, rendered by Orbit
// (orbital_plugin/core/agents/dsh_package.py); do not edit. It runs `orbit hook dsh` at three points and
// does what the answer says:
//   agent/created       (a session starts)       -> SessionStart: the project's memory, injected before the first step
//   agent/pre-step      (the person's message)   -> UserPromptSubmit: "continue" and /orbit:continue, added to that step
//   agent/turn-stopping (the turn would close)   -> Stop: the record step, steered in as one more step
// Anything that goes wrong, a slow or missing `orbit`, gives nothing: the session goes on.
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'

export const name = 'orbit'
export const inject = ['sessions', 'sessionPersistence']

const SOURCE = 'orbit'
const SUMMARY_MAX = 120

function freeze(value) {
  if (value && typeof value === 'object') {
    for (const v of Object.values(value)) freeze(v)
    Object.freeze(value)
  }
  return value
}

function message(text, notice) {
  const source = notice
    ? { kind: SOURCE, form: 'notice', summary: notice.length <= SUMMARY_MAX ? notice : `${notice.slice(0, SUMMARY_MAX - 1)}…` }
    : { kind: SOURCE }
  return freeze({ id: randomUUID(), role: 'user', content: [{ type: 'text', text }], source })
}

function textOf(msg) {
  return (msg?.content ?? []).filter(b => b?.type === 'text' && typeof b.text === 'string').map(b => b.text).join('\n')
}

function isChild(agent) {
  const header = agent?.session?.header ?? {}
  return header.origin === 'subagent' || (header.delegationDepth ?? 0) > 0
}

export function apply(ctx, config = {}) {
  const command = config.command
  const timeoutMs = config.timeoutMs ?? 30000
  const extraEnv = config.env ?? {}
  // The turn each session was last steered in: the end hook's second firing.
  const steered = new Map()
  let profile
  try { profile = ctx.get('profileContext')?.name } catch { profile = undefined }

  function run(input) {
    if (!command) return Promise.resolve(null)
    return new Promise((resolve) => {
      let out = ''
      let done = false
      const finish = (value) => { if (!done) { done = true; clearTimeout(timer); resolve(value) } }
      let child
      try {
        child = spawn(command, { shell: true, env: { ...process.env, ...extraEnv }, stdio: ['pipe', 'pipe', 'ignore'], cwd: input.cwd || undefined })
      } catch { finish(null); return }
      const timer = setTimeout(() => { try { child.kill('SIGKILL') } catch {} finish(null) }, timeoutMs)
      child.on('error', () => finish(null))
      child.stdout.setEncoding('utf8')
      child.stdout.on('data', (chunk) => { out += chunk })
      child.on('close', () => {
        const text = out.trim()
        if (!text) { finish(null); return }
        try { const v = JSON.parse(text); finish(v && typeof v === 'object' ? v : null) } catch { finish(null) }
      })
      child.stdin.on('error', () => {})
      child.stdin.end(JSON.stringify(input))
    })
  }

  async function where(agent) {
    try { return (await ctx.sessionPersistence.stat(agent.id))?.location?.path ?? null } catch { return null }
  }

  async function base(agent, event) {
    return { hook_event_name: event, session_id: agent.id, cwd: agent.session?.header?.cwd ?? null,
             transcript_path: await where(agent), profile: profile ?? null }
  }

  function notify(text) {
    if (typeof text === 'string' && text) { try { process.stderr.write(`${text}\n`) } catch {} }
  }

  ctx.on('agent/created', async ({ agent, source }) => {
    if (isChild(agent)) return
    const answer = await run({ ...(await base(agent, 'SessionStart')), source })
    if (answer?.context) agent.inject(message(answer.context, answer.notice))
    else notify(answer?.notice)
  })

  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next()
    const { agent, messages } = payload
    if (decision.kind !== 'enter' || isChild(agent)) return decision
    const person = messages.filter(m => m?.source?.kind === 'user')
    if (person.length === 0) return decision
    let earlier = 0
    for (const e of agent.session.snapshotEvents()) {
      if (e.type === 'user/message' && e.data?.source?.kind === 'user') earlier += 1
    }
    const answer = await run({ ...(await base(agent, 'UserPromptSubmit')), prompt: textOf(person[person.length - 1]),
                               earlier_user_messages: earlier, turn: payload.turn })
    if (!answer?.context) { notify(answer?.notice); return decision }
    const last = decision.messages.findLastIndex(m => messages.includes(m))
    return { ...decision, messages: decision.messages.toSpliced(last + 1, 0, message(answer.context, answer.notice)) }
  })

  ctx.on('agent/turn-stopping', async ({ agent, turn }) => {
    if (isChild(agent)) return
    const again = steered.get(agent.id) === turn
    try { await ctx.sessions.flush(agent.session) } catch {}
    const answer = await run({ ...(await base(agent, 'Stop')), stop_hook_active: again, turn })
    if (again) steered.delete(agent.id)
    if (answer?.steer && !again) {
      steered.set(agent.id, turn)
      agent.steer(message(answer.steer))
      return
    }
    notify(answer?.notice)
  })

  ctx.on('agent/disposed', ({ agent }) => { steered.delete(agent.id) })
}
"""


def files(*, hook_line: str, timeout_ms: int, version: str, description: str,
          env: dict | None = None) -> dict[str, str]:
    """``{path relative to the package folder: text}``. ``env``: variables
    the hook runs with besides the harness's own (a scratch try-out)."""
    manifest = {
        "name": PACKAGE_NAME,
        "version": version,
        "description": description,
        "private": True,
        "license": "GPL-3.0-or-later",
        "type": "module",
        "exports": {".": "./index.js", "./locale/*.json": "./locale/*.json"},
        "files": [INDEX, PATCH, "locale/*.json"],
        "dsh": {"bundle": {"patch": "./" + PATCH}},
    }
    config = [f"        command: {json.dumps(hook_line)}",
              f"        timeoutMs: {int(timeout_ms)}"]
    if env:
        config.append(f"        env: {json.dumps(dict(env), sort_keys=True)}")
    patch = ("# Orbit's row, rendered by Orbit. The hook line is the same for every\n"
             "# agent Orbit plugs into: `orbit hook <agent>`.\n"
             "- insert:\n"
             f"    - id: {ROW_ID}\n"
             f"      name: '{PACKAGE_NAME}'\n"
             "      config:\n" + "\n".join(config) + "\n")
    out = {MANIFEST: json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
           PATCH: patch,
           INDEX: INDEX_JS}
    for lang, meta in LOCALES.items():
        out[f"locale/{lang}.json"] = json.dumps({"meta": meta}, indent=2, ensure_ascii=False) + "\n"
    return out
