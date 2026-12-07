// SPDX-License-Identifier: GPL-3.0-or-later
//
// Every agent has a fixed slot, colour and home direction on the picture,
// whichever agents a user has (the prototype's AGENT_SLOTS), so adding or
// hiding one never recolours or moves another. Orbit reads Claude Code,
// Codex, Cursor, Kimi Code, MiniMax Code, pi and Antigravity (which the
// prototype gives no slot or colour). An agent with no entry here is still kept:
// its name from the server (`agents_info`, see `learnAgents`), the neutral
// paint, and a slot after the known ones.
//
// This is the one place the pages name an agent; the Tree's own drawing of
// the marks is in dashboard/pictures/canopy/agents.ts.

import { getAgentIcon } from '@vendor/utils/agentIcons';

export interface AgentInfo {
  name: string;
  /** The CSS variable of its colour on the spheres. */
  paint: string;
  /** The CSS variable of its colour's opacity on the spheres (Codex's ink is softened in dark); none: 1. */
  alpha?: string;
  /** Home direction on a ring, in radians. */
  home: number;
  slot: number;
  /** The folder name the app's skill catalog gives this agent's own skills (`~/.claude/skills` is "claude"). */
  skills?: string;
}

const deg = (d: number) => (d * Math.PI) / 180;

export const AGENT_INFO: Record<string, AgentInfo> = {
  'claude-code': { name: 'Claude Code', paint: '--cc', home: deg(-45), slot: 1, skills: 'claude' },
  codex: { name: 'Codex', paint: '--cx', alpha: '--cx-a', home: deg(135), slot: 2, skills: 'codex' },
  // The prototype's slots, colours and homes (orbit-switch, AGENT_SLOTS).
  cursor: { name: 'Cursor', paint: '--cu', home: deg(168), slot: 3 },
  'kimi-code': { name: 'Kimi Code', paint: '--ki', home: deg(194), slot: 4 },
  'minimax-code': { name: 'MiniMax Code', paint: '--mm', home: deg(216), slot: 5 },
  pi: { name: 'Pi', paint: '--pi', home: deg(256), slot: 7 },
  // The prototype's slot and home; its colour (--ds) is not in the pages' palette yet, so the neutral one.
  dsh: { name: 'DeepSeek Harness', paint: '--other', home: deg(274), slot: 8 },
};

/** The slot every agent with no entry here shares: after the known ones. */
export const OTHER_SLOT = Math.max(...Object.values(AGENT_INFO).map((a) => a.slot)) + 1;

// The server's names of the agents with no entry here.
const learned: Record<string, string> = {};

/** Remember the server's names (`agents_info`) of agents this file has no entry for. */
export function learnAgents(info: { slug: string; name: string }[] | undefined | null): void {
  for (const a of info ?? []) if (!AGENT_INFO[a.slug] && a.name) learned[a.slug] = a.name;
}

export const agentName = (a: string): string => AGENT_INFO[a]?.name ?? learned[a] ?? a;

/** The agent's slot; every agent with no entry here comes after the known ones. */
export const slotOf = (a: string): number => AGENT_INFO[a]?.slot ?? OTHER_SLOT;

/** The agents, once each, in slot order; those with no entry after, by slug (stable). */
export const inSlotOrder = (agents: Iterable<string>): string[] =>
  [...new Set(agents)].sort((x, y) => slotOf(x) - slotOf(y) || (x < y ? -1 : x > y ? 1 : 0));

/** The agent whose own skill folder the catalog calls `source` (a source named as an agent is that agent). */
export const agentOfSkills = (source: string): string =>
  Object.keys(AGENT_INFO).find((a) => AGENT_INFO[a].skills === source) ?? source;

// ---------------------------------------------------------------- marks

// Every mark is fitted to one optical box by its file's viewBox (tools/fit_marks.mjs: the glyph's outline measured,
// its centre and the area of its convex hull, the shapes untouched): a page fills one square with a file and every
// mark comes out at one optical size, centred both ways. `MARK_FIT` is that square's share of a tile, the one size
// every tile in the launcher draws its glyph at. A new file here is fitted by running the tool
// (`node tools/fit_marks.mjs --check` fails until it is; tools/marks_check.mjs measures the pages).
export const MARK_FIT = 0.625;

// The marks of the agents (lobe-icons, see vendor/web/public/agents/README.md),
// keyed by the app's file name, so `getAgentIcon` still decides which mark an
// agent has. claude-code.svg and codex.svg are the app's own two, copied here
// to be fitted with the rest (the app's files stay as they are).
const OWN_MARKS = import.meta.glob('./marks/*.svg', { eager: true, query: '?url', import: 'default' }) as Record<string, string>;
const OWN = Object.fromEntries(Object.entries(OWN_MARKS).map(([p, u]) => [p.slice(p.lastIndexOf('/') + 1), u]));
const RAW_MARKS = import.meta.glob('./marks/*.svg', { eager: true, query: '?raw', import: 'default' }) as Record<string, string>;
const RAW = Object.fromEntries(Object.entries(RAW_MARKS).map(([p, s]) => [p.slice(p.lastIndexOf('/') + 1), s]));

// The marks of agents the app has no icon for, by agent: the same source and
// treatment as the app's (lobehub/lobe-icons, MIT, packages/static-svg/icons/,
// fetched 2026-11-26; the root fill pinned to the vendor's colour and the
// size to 24, the geometry untouched, the viewBox fitted): opencode.svg, kilocode.svg,
// openclaw.svg, hermesagent.svg as hermes.svg, doubao.svg, qwen.svg,
// workbuddy.svg, and the GitHub Copilot mark as copilot.svg. An agent with
// none here, no launcher logo (LOGOS, below) and none in the app's table wears
// its two letters (Goose, Aider, Continue CLI).
const MARK_OF: Record<string, string> = {
  opencode: 'opencode.svg', 'kilo-code': 'kilocode.svg', openclaw: 'openclaw.svg', hermes: 'hermes.svg',
  doubao: 'doubao.svg', 'doubao-work': 'doubao.svg', qwenwork: 'qwen.svg', workbuddy: 'workbuddy.svg',
  'copilot-cli': 'copilot.svg',
};

/* the file name of the agent's mark, when it has one here */
function markFile(a: string): string | undefined {
  if (MARK_OF[a] && OWN[MARK_OF[a]]) return MARK_OF[a];
  const src = getAgentIcon(a).src, f = src?.slice(src.lastIndexOf('/') + 1);
  return f && OWN[f] ? f : undefined;
}

/** The agent's mark as an image address: its file here; else the launcher's logo for it (`logoSrc`: Antigravity,
 *  Cline), so the pages draw the mark the launcher draws; undefined: it has none (draw its monogram). */
export function markSrc(a: string): string | undefined {
  const f = markFile(a);
  return f ? OWN[f] : logoSrc(a) ?? getAgentIcon(a).src;
}

// The ink of a logo drawn in the page's ink (`LOGO_INK`) when it is an image, which cannot read the page's colours:
// the light theme's (vendor index.css --color-primary). The pages draw an image mark on a light tile in both themes
// (dashboard.css --tile, setup's dark:bg-logo-tile), so it stays legible in dark too.
const IMAGE_INK = '#18181B';
const LOGO_SRC = new Map<string, string | undefined>();

/* the launcher's logo for `a` as one image (an SVG data address), painted as launcher/marks.ts paints it, in its
   fitted square (the box every mark file has, so the pages fill their square with it as with a file); undefined:
   the launcher has no logo for it */
function logoSrc(a: string): string | undefined {
  if (LOGO_SRC.has(a)) return LOGO_SRC.get(a);
  const L = LOGOS[a], G = L ? GLYPHS[L.g] : undefined;
  let out: string | undefined;
  if (L && G) {
    const id = a.replace(/[^\w-]/g, '_');
    let defs = '', paint: string;
    if (L.grad) {
      const [dir, stops] = L.grad;
      defs = `<defs><linearGradient id="${id}-g" x1="0" y1="0" x2="${dir === 'h' ? 1 : 0}" y2="${dir === 'v' ? 1 : 0}">`
        + stops.map(([o, c]) => `<stop offset="${o}" stop-color="${c}"/>`).join('') + '</linearGradient></defs>';
      paint = `url(#${id}-g)`;
    } else paint = !L.c || L.c === LOGO_INK ? IMAGE_INK : L.c;
    let gl = G.inner.replace(/__ID__/g, id).replace(/stroke="currentColor"/g, `style="stroke:${paint}"`);
    if (L.dot) gl = gl.replace('<path ', `<path style="fill:${L.dot}" `);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${G.box.join(' ')}">${defs}`
      + `<g style="fill:${paint}"${G.rule ? ` fill-rule="${G.rule}"` : ''}>${gl}</g></svg>`;
    out = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  }
  LOGO_SRC.set(a, out);
  return out;
}

/** A fitted glyph: its inner markup, its fitted viewBox, and what its root says (its paint and fill rule). */
export interface Glyph { inner: string; box: [number, number, number, number]; fill?: string; rule?: string }

const attr = (tag: string, k: string) => new RegExp(`\\s${k}="([^"]*)"`).exec(tag)?.[1];
function glyphOfFile(s: string): Glyph {
  const tag = /<svg[^>]*>/.exec(s)?.[0] ?? '';
  const box = (attr(tag, 'viewBox') ?? '0 0 24 24').trim().split(/[\s,]+/).map(Number) as Glyph['box'];
  const inner = s.slice(tag.length + s.indexOf(tag)).replace(/<\/svg>\s*$/, '').replace(/<title>[\s\S]*?<\/title>/, '');
  return { inner, box, fill: attr(tag, 'fill'), rule: attr(tag, 'fill-rule') };
}

/** The agent's mark as a fitted glyph (its file in ./marks), for pages that draw it inline; null: it has none. */
export function markGlyph(a: string): Glyph | null {
  const f = markFile(a);
  return f && RAW[f] ? glyphOfFile(RAW[f]) : null;
}

/** A mark's own colour that is nearly black (Cursor, Kimi, pi, OpenCode, Kilo Code, Hermes, Copilot, Grok): drawn
 *  in the page's ink instead, so it stays legible on a dark tile, as the launcher's ink logos are. */
export const nearBlack = (c: string | undefined): boolean => {
  const m = /^#([0-9a-f]{6})$/i.exec(c ?? '');
  if (!m) return false;
  const n = parseInt(m[1], 16);
  return ((n >> 16) & 0xff) + ((n >> 8) & 0xff) + (n & 0xff) < 120;
};

/** Two letters for an agent with no mark (or one that did not load). */
export const monogram = (a: string): string => {
  const n = agentName(a).replace(/[^\p{L}\p{N} ]/gu, '').trim();
  const w = n.split(/\s+/);
  return (w.length > 1 ? w[0][0] + w[1][0] : n.slice(0, 2) || a.slice(0, 2)).toUpperCase();
};

// ---------------------------------------------------------------- which agents a list shows, and its filter

/** The agents a project shows (the prototype's agentsOf): with two or fewer, all; with more, those with sessions there. */
export const agentsHere = (agents: string[], sessions: (a: string) => number): string[] =>
  (agents.length <= 2 ? agents : agents.filter((a) => sessions(a) > 0));

/** A tap on an agent's mark in a filter (the prototype's rule): with two agents each toggles; with more, a tap shows
 *  only that agent and a second tap shows them all. With one there is no filter. */
export function tapAgent(agents: string[], show: Record<string, boolean>, a: string): Record<string, boolean> {
  if (agents.length <= 2) return { ...show, [a]: !show[a] };
  const solo = agents.every((x) => !!show[x] === (x === a));
  return { ...show, ...Object.fromEntries(agents.map((x) => [x, solo || x === a])) };
}

/** The agents of `agents` (slot order kept) the server says can be started ("Start"). */
export const startableOf = (agents: string[], info: { slug: string; capabilities: { start: boolean } }[] | undefined | null): string[] =>
  agents.filter((a) => info?.find((x) => x.slug === a)?.capabilities.start);

// ---------------------------------------------------------------- the launcher's colour logos

/** How the launcher draws an agent's logo on its tile (prototypes/launcher/index.html LOGOS): the glyph (a file in
 *  ./logos, the prototype's GL, fitted as the marks are), its colour or gradient, and a second colour for its first
 *  shape. Its size is the one every mark has (`MARK_FIT`), not one of its own. An agent with none here wears its
 *  mark (`markGlyph`). */
export interface Logo {
  g: string;
  c?: string;
  grad?: ['v' | 'h', [string, string][]];
  dot?: string;
}

const LOGO_INK = 'var(--ink)';
export const LOGOS: Record<string, Logo> = {
  'claude-code': { g: 'claude-code', c: '#D97757' },
  codex: { g: 'codexmark', grad: ['v', [['0', '#B1A7FF'], ['.5', '#7A9DFF'], ['1', '#3941FF']]] },
  cursor: { g: 'cursor', c: LOGO_INK },
  'kimi-code': { g: 'kimi', c: LOGO_INK, dot: '#1783FF' },
  'minimax-code': { g: 'minimax', grad: ['h', [['0', '#E2167E'], ['1', '#FE603C']]] },
  pi: { g: 'pi', c: LOGO_INK },
  // its colour glyph is masked and blurred: the file carries its arch's fit (logos/agarch.svg)
  antigravity: { g: 'agcolour' },
  cline: { g: 'cline', c: LOGO_INK },
};

const GLYPH_FILES = import.meta.glob('./logos/*.svg', { eager: true, query: '?raw', import: 'default' }) as Record<string, string>;
/** The logos as fitted glyphs, by file name. */
export const GLYPHS: Record<string, Glyph> = Object.fromEntries(Object.entries(GLYPH_FILES).map(([p, s]) => [
  p.slice(p.lastIndexOf('/') + 1, -4), glyphOfFile(s),
]));

export const logoOf = (a: string): Logo | null => LOGOS[a] ?? null;
