// SPDX-License-Identifier: GPL-3.0-or-later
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
