// SPDX-License-Identifier: GPL-3.0-or-later
//
// What the server answers, route by route (docs/build/backend-api.md; the
// front page: src/orbital_plugin/dashboard/front.py; the search:
// dashboard/search_routes.py). The client is shared/client.ts.
//
// Times are ISO strings in UTC; token figures of a session are what the
// agent recorded (null when it recorded none); every other token figure is
// the app's estimate (characters ÷ 4) and is shown with "≈".

/** Per agent slug. */
export type AgentCounts = Record<string, number>;

/** Every route that reads the history answers this until it is read; poll again. */
export interface Scanning { status: 'scanning' }

// ---------------------------------------------------------------- agents

export interface Capabilities {
  sessions: boolean;
  tokens: boolean;
  conversation: boolean;
  load: boolean;
  record: boolean;
  tools: boolean;
  dispatch_to: boolean;
  /** "Start" can open it. */
  start: boolean;
  /** "Continue in" can open a session in it: Orbit lands the session there or is plugged into it. */
  continue_into: boolean;
}

export interface AgentInfo { slug: string; name: string; capabilities: Capabilities }

// ---------------------------------------------------------------- GET /api/plugin/front

export interface FrontProject {
  /** The setup's id: what every project address carries. */
  id: string;
  /** The folder's identity; also what places the sphere on its orbit. */
  key: string;
  name: string;
  workspace: string;
  tokens: AgentCounts;
  sessions: AgentCounts;
  decisions: number;
  lessons: number;
  first_at: string | null;
  last_at: string | null;
  /** Tokens per agent since the last visit; null with no visit to compare. */
  growth: AgentCounts | null;
  new_sessions: number | null;
  new_learnings: number | null;
  /** Sessions in the last eight weeks (the list's order). */
  recent: number;
}

export interface FrontSession {
  /** The session ref, `<agent>:<native id>`. */
  id: string;
  agent: string;
  /** The project's id. */
  project: string;
  title: string;
  /** null: the agent recorded no usage for this session. */
  tokens: number | null;
  at: string | null;
  unfinished: boolean;
  files: number;
  /** Started by an agent, not the person (core/origin.py): after the person's own sessions. */
  by_agent?: boolean;
  /** The session that started it, when known. */
  parent?: string | null;
  /** Listed right under the session that started it. */
  sub?: boolean;
}

/** One of the front page's latest three: a session of the person's, with the newest of its files. */
export interface FrontLatest extends FrontSession { file: { path: string; rel: string | null } | null }

export interface FrontArtifact {
  path: string;
  /** Relative to its project's folder, when inside it. */
  rel: string | null;
  /** The project's id. */
  project: string;
  agents: AgentCounts;
  sessions: number;
  at: string | null;
  /** When the earliest session that wrote it began (the Tree's "new since the last visit"). */
  first_at: string | null;
}

export interface FrontSince {
  /** The visit compared with, as its local date (YYYY-MM-DD). */
  date: string;
  tokens: AgentCounts;
  sessions: number;
  learnings: number;
  projects: number;
}

export interface FrontReady {
  status: 'ready';
  now: string;
  home: string;
  agents: string[];
  /** Each shown agent's name and what it can do (the server's, core/agents). */
  agents_info: AgentInfo[];
  first_at: string | null;
  totals: {
    /** Agents with no token reader are absent (no figure, never zero). */
    tokens: AgentCounts;
    sessions: AgentCounts;
    decisions: number;
    lessons: number;
    projects: number;
  };
  since: FrontSince | null;
  projects: FrontProject[];
  sessions: FrontSession[];
  /** The person's last three sessions across projects (absent on the page while the first read runs). */
  latest?: FrontLatest[];
  artifacts: FrontArtifact[];
}

/** The front page while the first read runs (dashboard/routes.py): the same
 * figures by the same rules, only ever growing toward the complete page's;
 * no sessions list; the files only when asked (`?artifacts=1`). */
export interface FrontPartial extends Omit<FrontReady, 'status'> { status: 'partial' }

/** `read`: the share of bytes read, per pass (h: history, t: tokens). */
export interface FrontScanning { status: 'scanning'; partial?: FrontPartial; read?: { h: number; t: number } }

export type FrontResponse = FrontReady | FrontScanning;

// ---------------------------------------------------------------- the project page

export interface Project {
  id: string;
  key: string;
  name: string;
  /** The absolute folder. */
  workspace: string;
  /** The folder is there. */
  exists: boolean;
  /** The agents shown, in the setup's order. */
  agents: string[];
  agents_info: AgentInfo[];
}

export type StopCause = 'usage_limit' | 'model_unavailable' | 'network_auth' | 'interrupted' | 'no_reply';

export interface Stop {
  cause: StopCause;
  /** A usage limit still in the future: when it resets. */
  resets_at: string | null;
}

export interface Session {
  /** The ref, `<agent>:<native id>`, used everywhere. */
  id: string;
  agent: string;
  title: string;
  started_at: string | null;
  ended_at: string | null;
  /** Turns with the user's own words (not all messages). */
  turns: number;
  /** Recorded tokens, or null. */
  tokens: number | null;
  /** Files outside orbital/ this session wrote. */
  artifacts: number;
  branch: string | null;
  /** The app's "didn't finish" pick: show the dot. */
  unfinished: boolean;
  /** The reader's verdict that the last turn did not end in an answer; gives the dot's cause. */
  stop: Stop | null;
  /** Started by an agent (after the person's sessions); `sub`: right under the session that started it. */
  by_agent?: boolean;
  parent?: string | null;
  sub?: boolean;
}

export interface LineageRow {
  /** The session's ref. */
  session: string;
  agent: string;
  title: string;
  at: string | null;
  /** Times written, at least 1. */
  edits: number;
  /** This session created the file. */
  created: boolean;
  /** The agents "Continue in" opens this session in with one click (the artifact page only). */
  continue_in?: string[];
}

export interface Artifact {
  /** Absolute, as the session recorded it. */
  path: string;
  /** Relative to the project folder, or null outside it (the viewer cannot open those). */
  rel: string | null;
  name: string;
  /** rel's folder ("" at the top), null outside. */
  dir: string | null;
  exists: boolean;
  /** Newest first. */
  lineage: LineageRow[];
  agents: AgentCounts;
  edits: number;
  sessions: number;
  first_at: string | null;
  at: string | null;
  /** The earliest session that created it. */
  created_by: string | null;
}

export type MemoryKey = 'goals' | 'state' | 'decisions' | 'lessons';
/** The files that hold entries (goals is one text). */
export type EntryFile = 'state' | 'decisions' | 'lessons';

export interface Entry {
  /** The app's id; null when the app has not stamped it yet. */
  id: string | null;
  /** What a write names it by: the id, else `@<index>` (then send `revision`). */
  ref: string;
  text: string;
  /** The indented lines under it, "" when none. */
  detail: string;
  section: string | null;
  created: string | null;
  touched: string | null;
  /** The agent that added it; null with `edited` means "by you". */
  by: string | null;
  /** The session it came from. */
  session: string | null;
  /** YYYY-MM-DD the user last edited it in the dashboard. */
  edited: string | null;
  pinned: boolean;
  tokens: number;
}

export interface MemoryFile {
  key: MemoryKey;
  /** Relative to the project folder. */
  path: string;
  exists: boolean;
  size: number;
  /** Send back with a write; null when the file is absent. */
  revision: string | null;
  tokens: number;
  /** ≈ what a new session loads of it. */
  loads: number;
  budget: { soft: number; hard: number } | null;
  budget_tokens: number | null;
  over_soft: boolean;
  over_hard: boolean;
  entries: Entry[];
  /** goals only: the whole file. */
  text?: string;
}

export interface Memory {
  /** orbital/ is there. */
  exists: boolean;
  /** ≈ tokens a new session loads. */
  loads: number;
  /** Always goals, state, decisions, lessons, in that order. */
  files: MemoryFile[];
}

/** `tokens`: null for an agent with no token reader (no figure, never zero). */
export interface AgentTally { sessions: number; tokens: number | null; artifacts: number; edits: number; entries: number }

export interface ProjectReady {
  status: 'ready';
  project: Project;
  memory: Memory;
  now: string;
  /** Newest first. */
  sessions: Session[];
  /** Latest touched first. */
  artifacts: Artifact[];
  by_agent: Record<string, AgentTally>;
}

/** Before the history is read: the project and its memory only. */
export interface ProjectScanning { status: 'scanning'; project: Project; memory: Memory }

export type ProjectResponse = ProjectReady | ProjectScanning;

/** GET …/artifact?path= : one file's lineage (a file no session wrote: is_artifact false, zero counts). */
export type ArtifactResponse = Artifact & { status: 'ready' | 'scanning'; is_artifact: boolean };

// ---------------------------------------------------------------- memory writes and undo

export interface WriteAnswer {
  ok: true;
  /** The write's id, for Undo; null when nothing changed. */
  undo: string | null;
  file: MemoryFile;
  archived: string[];
  warnings: string[];
  /** add and edit: the entry as written. */
  entry?: Entry;
  /** remove: the entry as it was. */
  removed?: Entry;
}

export interface AddEntry { text: string; detail?: string; section?: string; revision?: string | null }
export interface EditEntry { text: string; detail?: string | null; revision?: string }

/** The detail of a 409. `conflict: false` is a refusal (preferences off, lock busy). */
export interface Conflict { conflict: boolean; message: string; revision?: string | null; path?: string }

export interface UndoAnswer {
  undone: string;
  kind: 'add' | 'edit' | 'remove' | 'goals' | 'file' | 'preferences';
  root: string | null;
  files: string[];
  /** The memory file key, or the viewer file's rel path (not for preferences). */
  file?: string;
  memory?: MemoryFile;
  preferences?: Preferences;
}

// ---------------------------------------------------------------- the session page

export interface Message {
  index: number;
  role: 'user' | 'agent';
  text: string;
  /** The app's note, "(tools: Edit ×3, Bash ×1)", or null. */
  tools: string | null;
  at: string | null;
}

export interface Conversation {
  total: number;
  /** The app's caps cut older messages: "earlier messages not shown". */
  truncated: boolean;
  header: string | null;
  /** Index of the first message in this page. */
  start: number;
  /** More before: ask with before=start. */
  earlier: boolean;
  /** Oldest to newest. */
  messages: Message[];
}

export interface SessionArtifact { path: string; rel: string | null; name: string; exists: boolean; edits: number; created: boolean }

export type SessionEntry = Entry & { file: EntryFile };

export interface SessionReady {
  status: 'ready';
  project: { id: string; name: string; workspace: string };
  session: Session;
  /** null: this agent's sessions cannot be converted. */
  conversation: Conversation | null;
  /** This session's artifacts (Markdown and HTML for people, core/artifacts.py), most written first. */
  artifacts: SessionArtifact[];
  /** The other files it wrote, most written first (absent from an older server). */
  touched?: SessionArtifact[];
  /** Entries whose session mark is this ref. */
  memory: SessionEntry[];
  /** Agents "Continue in" can start. */
  continue_in: string[];
}

export type SessionResponse = SessionReady | Scanning;

// ---------------------------------------------------------------- starting an agent

export type Permission = 'ask' | 'edits' | 'full';

export interface StartRequest {
  agent: string;
  /** "Continue in": a session of this project. */
  session?: string;
  /** Files that go with the session (a file page's file, its absolute path): the landed copy's opening names them. */
  artifacts?: string[];
  /** The first thing the agent is told (only the project page's Start); none: nothing is sent. */
  message?: string;
  /** None: no permission flag, the agent's own default mode. */
  permission?: Permission;
  /** Build everything, open nothing. */
  dry_run?: boolean;
}

export interface StartAnswer {
  ok: true;
  agent: string;
  session: string | null;
  /** null: a new session with no project. */
  folder: string | null;
  /** On the command line: the command run (absent when a desktop app was opened). */
  argv?: string[];
  launched: boolean;
  /** Where it opened: the agent's command line in a terminal, or its desktop app. */
  place?: 'cli' | 'app';
  /** The desktop app's link, when it opened there. */
  link?: string | null;
  /** start: a new session; own: the agent's own resume; short: another agent's session landed first; recap: `continue <ref>` (with a message; with none, a new session and nothing sent). */
  how: 'start' | 'own' | 'short' | 'recap';
  /** The words sent; null: nothing. */
  sent?: string | null;
  /** null: no level asked for (the agent's own default), or the agent has none. */
  permission: Permission | null;
  /** how "short": the short session's size; native_id once landed. */
  short?: { bytes: number; original_bytes: number; turns: number; collapsed: number; native_id?: string; about?: string };
  /** dry run only */
  script?: string;
  /** A real launch: the application it opened or reused (a bundle id), brought to the front by the window. */
  front?: string | null;
}

// ---------------------------------------------------------------- the record switch (fixes builder)

/** GET and PUT /api/plugin/projects/{id}/settings */
export interface ProjectSettings { record: boolean }

// ---------------------------------------------------------------- "You"

export interface PreferenceLine {
  /** 0-based line in the file. */
  line: number;
  text: string;
  bullet: boolean;
  /** The origin name the app wrote, or null. */
  project: string | null;
  date: string | null;
  /** A setup project by that name, or null. */
  project_id: string | null;
}

export interface Preferences {
  path: string;
  exists: boolean;
  /** Off: agents get nothing from it; saving is refused. */
  enabled: boolean;
  content: string;
  revision: string | null;
  entries: PreferenceLine[];
  lines: number;
  chars: number;
  max_lines: number;
  max_chars: number;
  /** ≈ what it costs every session. */
  tokens: number;
}

export interface Skill { name: string; description: string; source: string; path: string }

export interface Connector {
  agent: string;
  name: string;
  kind: 'command' | 'url';
  /** The command's bare name or the URL's scheme://host[:port]; never arguments or keys. */
  target: string | null;
}

export interface InstructionInfo { agent: string; path: string | null; exists: boolean; size: number; tokens: number }

export interface InstructionFile extends InstructionInfo { content: string; truncated: boolean }

export interface YouAgent extends AgentInfo {
  /** The agent's connectors can be read. */
  connectors: boolean;
  /** The agent has a global instruction file. */
  instructions: boolean;
}

export interface You {
  preferences: Preferences;
  skills: Skill[];
  connectors: Connector[];
  instructions: InstructionInfo[];
  agents: YouAgent[];
}

export interface PreferencesAnswer { ok: true; undo: string | null; preferences: Preferences }

// ---------------------------------------------------------------- GET /api/plugin/search

export interface SearchSession {
  ref: string;
  agent: string;
  title: string;
  /** The project's id. */
  project: string;
  at: string | null;
  /** Around the first match in the words ("" for a title match with no words matched). */
  snippet: string;
  /** Where the best match is: the title, or a turn of the user or the agent. */
  where: { in: 'title' | 'user' | 'assistant'; turn?: number; role?: string };
  path: string;
  hits: number;
  /** The session page's index of the message that matched (null: a title match alone, or not known yet). */
  message?: number | null;
  /** Started by an agent (after the person's sessions), by `parent` when known; `sub`: right under it. */
  by_agent?: boolean;
  parent?: string | null;
  sub?: boolean;
}

export interface SearchArtifact {
  path: string; project: string; agents: string[]; sessions: string[]; at: string | null;
  /** How it matched: its name, its path, or the words of a session that wrote it. */
  match?: 'name' | 'path' | 'words';
  /** `words`: the sentence that matched, the session it is in and that message's index. */
  snippet?: string; session?: string | null; message?: number | null;
}

export interface SearchProject { id: string; name: string; workspace: string }

export interface SearchAnswer {
  sessions: SearchSession[];
  artifacts: SearchArtifact[];
  projects: SearchProject[];
  /** The index has every session yet. */
  complete: boolean;
  /** How many matched, beyond the `limit` rows sent (absent from an older server). */
  sessions_total?: number;
  artifacts_total?: number;
}
