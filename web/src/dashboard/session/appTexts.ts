// SPDX-License-Identifier: GPL-3.0-or-later
//
// What the Orbital app put in front of (or in place of) the user's words.
//
// When the app starts or drives a Claude Code or Codex session, the agent's
// own transcript stores what the app sent as the user's message: notes for
// the agent first, then what the user attached, then the user's words; and
// some turns are entirely the app's (the record request, a worker's result,
// a scheduled run). The page shows those blocks as one quiet line that opens
// to their original text, and the user's own words as their message.
//
// Matching is on the app's exact openings and the boundaries it writes
// (a paragraph break, a closing tag, a closing sentence), never on what text
// "looks like". A block that does not match exactly stays the user's words:
// hiding something the user typed is worse than showing a block they did
// not. The texts below are the app's, read in the Orbital app's repository
// (https://github.com/zqiren/Orbital; branch `batch/1118` for the skills note
// and the connector form of the seat note), each with the file and function
// it comes from.
//
// The order the app writes them in (daemon_v2/sub_agent_manager.py,
// `_dispatch_prompt`, "prepend what this worker has not been shown"):
//   first-turn note (jobs hint, then the seat note or the no-dispatch note,
//   then the connectors note) · skills note · recap · previous session logs ·
//   the message: <attached_files> · <use_skill> · the user's words
// each joined by a blank line. The page accepts the leading blocks in any
// order (each still needs its exact opening and boundary), so an older or
// newer app that orders them differently still reads right.

export type AppKind =
  | 'jobs' | 'agents' | 'noDispatch' | 'connectors' | 'skills' | 'recap' | 'logs'
  | 'files' | 'skill' | 'ask'
  | 'record' | 'workerDone' | 'workerFailed' | 'jobsReport' | 'trigger';

export interface AppPart {
  kind: AppKind;
  /** The block exactly as it stands in the message. */
  text: string;
  /** files: the first file's name; skill: its name; ask: the question; trigger: its name; worker*: the worker. */
  name?: string;
  /** skills: how many are listed; files: how many files. */
  n?: number;
  /** trigger: 'schedule' | 'file_watch'. */
  how?: string;
}

export interface Split {
  /** The app's blocks, in the order they stand. Empty: the whole message is the user's, `own` is it unchanged. */
  app: AppPart[];
  /** The user's own words ("" when nothing of the user's is left). */
  own: string;
}

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
/** A paragraph boundary, or the end of the message. */
const END = '(?=\\n\\n|\\s*$)';

// ---------------------------------------------------------------- the first-turn note

// daemon_v2/job_launcher.py, worker_instructions(): the Codex / Pi worker's
// paragraph about the launcher; `{launcher}` is `orbital/bin/bg "<command>"`
// (or `orbital\bin\bg.cmd "<command>"` on Windows), Windows Codex adds a sentence.
const JOBS_OPEN = 'Long-running commands: never wait on a command that can take more than ' +
  'a couple of minutes (a build, a test suite, training, a download, a ' +
  'server, a long script). Start it from the workspace root with `';
const JOBS_CLOSE = '` instead. It returns at once with a job id, the output file and the ' +
  'command that stops it. Then end your turn: Orbital sends you a message ' +
  'with the exit code and the last output lines when the job finishes, and ' +
  'checks in every 15 minutes while it runs. Do not sleep or poll for it.';
const JOBS_WINDOWS = ' The launcher cannot start a job inside your Windows sandbox ' +
  '(access denied), so run it with escalated permissions, outside ' +
  'the sandbox, on the first try.';
const JOBS = new RegExp(`^${esc(JOBS_OPEN)}[^\\n\`]+${esc(JOBS_CLOSE)}(?:${esc(JOBS_WINDOWS)})?${END}`);

// daemon_v2/dispatch_tools.py, seat_note(): "Other agents in this project:
// {agents}. When the user {when} hand it the task with the `dispatch` tool of
// the `orbital` MCP server. …". `{agents}` is `_agents_text()` (an agent with
// connectors of its own reads "codex (its own connectors: …)"); `{when}` is
// "asks for one of them," or, when any agent has its own connectors (batch
// 1118), "asks for one of them, or for a task that needs one of their own connectors,".
const SEAT = new RegExp('^Other agents in this project: ([^\\n]+?)\\. When the user ' +
  'asks for one of them,(?: or for a task that needs one of their own connectors,)? ' +
  esc('hand it the task with the `dispatch` tool of the `orbital` MCP server. Never run that agent\'s CLI from ' +
    'your shell: its reply would never reach the user.') + END);

// daemon_v2/dispatch_tools.py, no_dispatch_note() (batch 1118).
const NO_DISPATCH = new RegExp('^' + esc('You cannot hand tasks to other agents from this chat. If the user ' +
  'asks for another agent, do not try to reach it through your shell, ' +
  'a browser or computer use. Tell the user to switch this chat to ' +
  'that agent, or to Orbital, in the agent picker.') + END);

// daemon_v2/connector_sharing.py, connectors_note() (batch 1118).
const CONNECTORS = new RegExp('^' + esc('Connected services you can use through the `orbital` MCP server: ') + '([^\\n]+?)' +
  esc('. Anything that changes something there (sending, creating, deleting) waits for the user\'s approval in ' +
    'Orbital; if they decline, do not retry it.') + END);

// ---------------------------------------------------------------- what the worker has not been shown

// agent/skills.py, worker_skills_note() (batch 1118): one line, then
// "- name: description (path)" per skill (descriptions on one line).
const SKILLS = new RegExp('^' + esc('Skills you can use (from Orbital): when your task matches one, ' +
  'read its SKILL.md first and follow it.') + `((?:\\n- [^\\n]*)*)${END}`);

// daemon_v2/recap.py, _HEADER and _FOOTER (build_recap()): the earlier
// messages of the app's chat. The block ends at the first footer after the header.
const RECAP_HEADER = 'Conversation so far (earlier messages in this chat, provided as ' +
  'context; prior replies are labeled "assistant"):\n\n';
const RECAP_FOOTER = '\n\n--- end of conversation so far ---';

// daemon_v2/recap.py, SOURCE_LOGS_HEADER and format_source_logs(): the
// header line, a blank line, then "- <label>: <path or unavailable>" lines.
const LOGS = new RegExp('^' + esc('Previous session logs — read only when you need earlier details:') +
  `\\n\\n?((?:- [^\\n]*(?:\\n|$))*)`);

// ---------------------------------------------------------------- the message's own blocks

// api/routes/_attachment_formatter.py, format_prefix(); the boundary is the
// app's own reader's (agent/session.py, _ATTACHED_BLOCK_RE). Lines are
// "- <path> (<mime>, <size>[, the user's local file, not copied])".
const FILES = /^<attached_files>\n([\s\S]*?)\n<\/attached_files>(?:\n\n?|\s*$)/;
// Uploads are named with their time first (agent/session.py, _UPLOAD_TS_RE).
const UPLOAD_TS = /^\d{4}-\d{2}-\d{2}T\d{6}-/;

// The Codex desktop app's own wrapper (not Orbital's), as the app's reader
// knows it (onboarding/sources/codex.py, _APP_FILES_HEADER and
// _APP_REQUEST_HEADING_RE): the files under a header, then the request
// under the last "## My request…:" heading.
const CODEX_FILES = '# Files mentioned by the user:';
const CODEX_REQUEST = /^## My request(?: for [^:\n]+)?:[ \t]*$/gm;

// api/routes/_skill_formatter.py, format_skill_prefix(); the boundary is
// agent/session.py, _SKILL_BLOCK_RE.
const SKILL = /^<use_skill name="([^"\n]*)"[^>\n]*>\n[\s\S]*?\n<\/use_skill>(?:\n\n?|\s*$)/;

// web/src/utils/askAnswer.ts, formatAskAnswer(): the wire form of an answer
// to an ask; the app's chat shows the question above the user's words.
const ASK = /^\[Answer to ask [0-9a-f]{6}, already closed: "([\s\S]*?)"\]\n/;

// ---------------------------------------------------------------- turns that are the app's entirely

// agent/loop.py, _WORKER_MEMORY_RECORD_TEXT (build_worker_memory_record_text(),
// also the plugin's record text, core/app_texts.py) and _MEMORY_ROW_TEXTS
// ("[MEMORY] This run is ending. …"); the app's own reader takes either
// opening as a turn that is the app's entirely (onboarding/text_clean.py,
// _INJECTED_PREFIXES).
const RECORD = /^(?:\[Orbital memory\] |\[MEMORY\] )/;

// daemon_v2/lifecycle_observer.py: what a dispatching worker is told when the
// worker it handed a task to ends (the completed hook, and _did_not_finish()).
const WORKER_DONE = new RegExp('^Your dispatched worker (\\S+) (?:' +
  esc('finished. Its reply is in the conversation above (labelled assistant). The user already sees ' +
    'it; do not repeat it. Verify or continue, then reply only with what is new.') + '|' +
  esc('finished without a reply. Check its work, then tell the user the outcome.') + ')\\s*$');
const WORKER_FAILED = /^Your dispatched worker (\S+) did not finish: [\s\S]*\. Decide what to do next\.\s*$/;

// daemon_v2/jobs.py, _compose_join() and _compose_checkin(): what a worker is
// sent when its background jobs end, or at a check-in while they run:
// "[Background jobs grp_<8 hex>] <n> background job(s) finished." (or "<f> of
// <n> background job(s) did not succeed", either with "; <m> still running"),
// or "… Check-in: <n> job(s) still running.", then the jobs and their output.
const JOBS_REPORT = /^\[Background jobs grp_[0-9a-f]{8}\] (?:(?:\d+ of \d+ background jobs? did not succeed|\d+ background jobs? finished)(?:; \d+ still running)?|Check-in: \d+ jobs? still running)\./;

// daemon_v2/trigger_manager.py, _fire_trigger(), as the app's reader matches
// it (onboarding/text_clean.py, _TRIGGER_RE): "[Triggered by schedule 'name'
// (every day at 9)]" then the automation's task. The app counts such a turn
// as an automation, not as one of the user's turns.
const TRIGGER = /^\[Triggered by (schedule|file_watch) '([^'\n]*)'[^\]\n]*\]/;

// ---------------------------------------------------------------- reading a message

const baseName = (path: string) => path.split(/[\\/]/).pop()!.replace(UPLOAD_TS, '').trim();

/** One leading block of the app's at the start of `s`, and where it ends; null when none matches exactly. */
function lead(s: string): { part: AppPart; end: number } | null {
  let m: RegExpExecArray | null;
  if ((m = JOBS.exec(s))) return { part: { kind: 'jobs', text: m[0] }, end: m[0].length };
  if ((m = SEAT.exec(s))) return { part: { kind: 'agents', text: m[0] }, end: m[0].length };
  if ((m = NO_DISPATCH.exec(s))) return { part: { kind: 'noDispatch', text: m[0] }, end: m[0].length };
  if ((m = CONNECTORS.exec(s))) return { part: { kind: 'connectors', text: m[0] }, end: m[0].length };
  if ((m = SKILLS.exec(s))) {
    const n = m[1] ? m[1].split('\n').filter(Boolean).length : 0;
    return { part: { kind: 'skills', text: m[0], n }, end: m[0].length };
  }
  if (s.startsWith(RECAP_HEADER)) {
    const f = s.indexOf(RECAP_FOOTER, RECAP_HEADER.length);
    const end = f + RECAP_FOOTER.length;
    if (f >= 0 && (end === s.length || s.startsWith('\n\n', end) || !s.slice(end).trim())) {
      return { part: { kind: 'recap', text: s.slice(0, end) }, end };
    }
  }
  if ((m = LOGS.exec(s)) && m[1]) {
    const end = m[0].length;
    // The app ends the block with a blank line: the last bullet's line break, then one more.
    if (end === s.length || s[end] === '\n' || !s.slice(end).trim()) {
      return { part: { kind: 'logs', text: m[0].replace(/\n+$/, '') }, end };
    }
  }
  if ((m = FILES.exec(s))) {
    const lines = m[1].split('\n').map((l) => l.trim()).filter((l) => l.startsWith('- '));
    const first = lines[0]?.slice(2) ?? '';
    const paren = first.lastIndexOf(' (');
    return {
      part: { kind: 'files', text: m[0].replace(/\n+$/, ''), name: baseName(paren > 0 ? first.slice(0, paren) : first), n: lines.length },
      end: m[0].length,
    };
  }
  if (s.startsWith(CODEX_FILES)) {
    const heads = [...s.matchAll(CODEX_REQUEST)];
    const last = heads[heads.length - 1];
    if (last && last.index != null) {
      const end = last.index + last[0].length;
      const files = s.slice(CODEX_FILES.length, last.index).split('\n').filter((l) => /^## /.test(l))
        .map((l) => l.slice(3).replace(/:\s.*$/, '').replace(/:$/, '').trim());
      return { part: { kind: 'files', text: s.slice(0, end), name: files[0] ? baseName(files[0]) : '', n: files.length }, end };
    }
  }
  if ((m = SKILL.exec(s))) {
    const name = m[1].replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
    return { part: { kind: 'skill', text: m[0].replace(/\n+$/, ''), name }, end: m[0].length };
  }
  if ((m = ASK.exec(s))) return { part: { kind: 'ask', text: m[0].replace(/\n$/, ''), name: m[1] }, end: m[0].length };
  return null;
}

/** The rest of a message, when it is the app's entirely. */
function whole(s: string): AppPart | null {
  let m: RegExpExecArray | null;
  if (RECORD.test(s)) return { kind: 'record', text: s };
  if ((m = WORKER_DONE.exec(s))) return { kind: 'workerDone', text: s, name: m[1] };
  if ((m = WORKER_FAILED.exec(s))) return { kind: 'workerFailed', text: s, name: m[1] };
  if (JOBS_REPORT.test(s)) return { kind: 'jobsReport', text: s };
  if ((m = TRIGGER.exec(s))) return { kind: 'trigger', text: s, name: m[2], how: m[1] };
  return null;
}

const cache = new Map<string, Split>();

/** The app's blocks in a user message, and the user's own words. */
export function splitApp(text: string): Split {
  const hit = cache.get(text);
  if (hit) return hit;
  const app: AppPart[] = [];
  let rest = text;
  for (let k = 0; k < 24; k++) {
    const s = rest.replace(/^\s+/, '');
    const w = whole(s);
    if (w) { app.push(w); rest = ''; break; }
    const l = lead(s);
    if (!l) { rest = s; break; }
    app.push(l.part);
    rest = s.slice(l.end);
  }
  const out: Split = app.length ? { app, own: rest.trim() ? rest.replace(/^\s+/, '').replace(/\s+$/, '') : '' } : { app, own: text };
  if (cache.size > 2000) cache.clear();
  cache.set(text, out);
  return out;
}

/** All the app's text of a message, as it stands (what the quiet line opens to). */
export const appText = (sp: Split) => sp.app.map((p) => p.text).join('\n\n');
