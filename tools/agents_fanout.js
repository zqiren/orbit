// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stills only (tools/page_shots.mjs, a plan's "init"): the dashboard's pages
// with more agents, or fewer, than the invented home has. The pages are the
// real build on the real server; only the answers of /api/plugin/* are
// rewritten in the browser before the page reads them, so every component
// draws N agents from invented data. No request is changed and nothing is
// written: a write or a start goes to the server as it is.
//
//   window.__shotVars.fanout = 'one' | 'two' | 'three' | 'five' | 'eight'
//
// one:   only Claude Code (every session becomes its).
// two:   only Claude Code and Codex (pi's sessions become theirs; MiniMax Code,
//        found on this machine with no session, is not shown): the look the
//        owner accepted.
// three: Claude Code, Codex and pi (MiniMax Code not shown).
// five:  the home's three (Claude Code, Codex, pi) + MiniMax Code (read, no
//        token figure) + Goose (an agent the pages have no entry for, no mark).
// eight: + Cursor, Kimi Code and Gemini CLI too (no entry either; these three
//        are offered as startable, so "Start" and "Continue in" pass four).
//
// A share of Claude Code's and Codex's sessions is handed to the added agents,
// chosen by the session's ref (the same session is the same agent on every
// page); a file's writes by an agent are handed on by the file and agent, so
// a file page's lineage can name another agent than the lists for that file.
// Tokens: the added agents with a token reader take a part of each project's.
(() => {
  const mode = (window.__shotVars || {}).fanout;
  if (!mode) return;
  const ADDED = {
    five: [['minimax-code', 'MiniMax Code', 0.55, false, false], ['goose', 'Goose', 0.45, true, false]],
    eight: [['minimax-code', 'MiniMax Code', 0.26, false, false], ['cursor', 'Cursor', 0.24, true, true],
      ['kimi-code', 'Kimi Code', 0.2, true, true], ['gemini-cli', 'Gemini CLI', 0.16, true, true], ['goose', 'Goose', 0.14, true, false]],
  }[mode] || [];
  const SHARE = mode === 'eight' ? 0.5 : 0.36;
  const KEEP = { one: ['claude-code'], two: ['claude-code', 'codex'], three: ['claude-code', 'codex', 'pi'] }[mode] || null;
  const FROM = ['claude-code', 'codex'];
  const toks = new Set(ADDED.filter((a) => a[3]).map((a) => a[0]));
  const noTok = new Set(['pi', ...ADDED.filter((a) => !a[3]).map((a) => a[0])]);

  const hash = (s) => { let h = 2166136261; for (const ch of String(s)) h = Math.imul(h ^ ch.codePointAt(0), 16777619); return (h >>> 0) / 4294967296; };
  const pick = (key, agent) => {
    if (KEEP) return KEEP.includes(agent) ? agent : KEEP[Math.floor(hash(key) * KEEP.length) % KEEP.length];
    if (!FROM.includes(agent) || !ADDED.length) return agent;
    const u = hash(key);
    if (u >= SHARE) return agent;
    let acc = 0; const v = u / SHARE;
    for (const [slug, , w] of ADDED) { acc += w; if (v < acc) return slug; }
    return ADDED[ADDED.length - 1][0];
  };
  const agentOfRef = (ref, agent) => pick('s:' + ref, agent);
  const counts = (by, key) => {
    const out = {};
    for (const [a, n] of Object.entries(by || {})) { const b = pick('a:' + key + ':' + a, a); out[b] = (out[b] || 0) + n; }
    return out;
  };
  // a project's tokens: the added agents with a token reader take their part
  const tokens = (by, key) => {
    if (!by) return by;
    if (KEEP) return Object.fromEntries(Object.entries(by).filter(([a]) => KEEP.includes(a)));
    const out = { ...by };
    for (const a of FROM) {
      if (!out[a]) continue;
      let left = out[a];
      for (const [slug, , w] of ADDED) {
        if (!toks.has(slug)) continue;
        const f = hash(key + ':' + slug + ':' + a), part = f < 0.3 ? 0 : Math.round(by[a] * w * SHARE * 2 * f);
        if (part) { out[slug] = (out[slug] || 0) + part; left -= part; }
      }
      out[a] = Math.max(0, left);
    }
    return out;
  };
  const info = (base) => {
    let list = (base || []).slice();
    if (KEEP) return list.filter((x) => KEEP.includes(x.slug));
    for (const [slug, name, , tok, start] of ADDED) {
      if (list.some((x) => x.slug === slug)) continue;
      list.push({ slug, name, capabilities: { sessions: true, tokens: tok, conversation: true, load: false, record: false, tools: false, dispatch_to: false, start } });
    }
    return list;
  };
  const slugs = (base) => (KEEP ? (base || []).filter((a) => KEEP.includes(a)) : [...new Set([...(base || []), ...ADDED.map((a) => a[0])])]);
  const session = (s, refKey = 'id') => {
    if (!s || typeof s.agent !== 'string') return s;
    const a = agentOfRef(s[refKey], s.agent);
    if (a !== s.agent) { s.agent = a; if ('tokens' in s && noTok.has(a)) s.tokens = null; }
    return s;
  };
  const entries = (mem) => {
    for (const f of mem?.files || []) for (const e of f.entries || []) if (e.by && e.session) e.by = agentOfRef(e.session, e.by);
    return mem;
  };
  const artifact = (a) => {
    if (a.agents && !Array.isArray(a.agents)) a.agents = counts(a.agents, a.path);
    for (const r of a.lineage || []) session(r, 'session');
    return a;
  };

  function front(d) {
    if (d.status !== 'ready') return d;   // the first read's partial page: as it is
    (d.sessions || []).forEach((s) => session(s));
    (d.latest || []).forEach((s) => session(s));
    (d.artifacts || []).forEach(artifact);
    const per = {};
    for (const s of d.sessions || []) { const p = (per[s.project] = per[s.project] || {}); p[s.agent] = (p[s.agent] || 0) + 1; }
    for (const p of d.projects || []) {
      p.tokens = tokens(p.tokens, p.key);
      if (p.growth) p.growth = tokens(p.growth, p.key);
      const want = Object.values(p.sessions || {}).reduce((s, n) => s + n, 0);
      const got = per[p.id] || {};
      // the sessions list is the whole history here; if not, the server's figures stand
      if (Object.values(got).reduce((s, n) => s + n, 0) === want) p.sessions = got;
      else p.sessions = counts(p.sessions, p.key);
    }
    const sum = (k) => { const o = {}; for (const p of d.projects || []) for (const [a, n] of Object.entries(p[k] || {})) o[a] = (o[a] || 0) + n; return o; };
    d.totals.tokens = sum('tokens'); for (const a of noTok) delete d.totals.tokens[a];
    d.totals.sessions = sum('sessions');
    if (d.since?.tokens) d.since.tokens = tokens(d.since.tokens, 'since');
    d.agents = slugs(d.agents); d.agents_info = info(d.agents_info);
    return d;
  }

  function project(d) {
    d.project.agents = slugs(d.project.agents); d.project.agents_info = info(d.project.agents_info);
    entries(d.memory);
    if (d.status !== 'ready') return d;
    d.sessions.forEach((s) => session(s));
    d.artifacts.forEach(artifact);
    const by = {};
    const t = (a) => (by[a] = by[a] || { sessions: 0, tokens: noTok.has(a) ? null : 0, artifacts: 0, edits: 0, entries: 0 });
    for (const s of d.sessions) { const x = t(s.agent); x.sessions++; if (x.tokens != null) x.tokens += s.tokens || 0; }
    for (const a of d.artifacts) for (const [g, n] of Object.entries(a.agents)) { const x = t(g); x.artifacts++; x.edits += n; }
    for (const f of d.memory.files) for (const e of f.entries) if (e.by) t(e.by).entries++;
    d.by_agent = by;
    return d;
  }

  function sessionPage(d) {
    if (d.status !== 'ready') return d;
    session(d.session);
    entries({ files: [{ entries: d.memory || [] }] });
    const can = info([]).filter((x) => x.capabilities.start).map((x) => x.slug);
    d.continue_in = KEEP ? d.continue_in.filter((a) => KEEP.includes(a)) : [...new Set([...d.continue_in, ...can])];
    return d;
  }

  function search(d) {
    (d.sessions || []).forEach((s) => session(s, 'ref'));
    for (const a of d.artifacts || []) {
      if (a.sessions?.length) a.agents = [...new Set(a.sessions.map((r) => agentOfRef(r, r.slice(0, r.indexOf(':')))))];
      else a.agents = [...new Set(a.agents.map((g) => pick('a:' + a.path + ':' + g, g)))];
    }
    return d;
  }

  function you(d) {
    if (KEEP) { d.agents = d.agents.filter((a) => KEEP.includes(a.slug)); return d; }
    for (const x of info([])) if (!d.agents.some((a) => a.slug === x.slug)) d.agents.push({ ...x, connectors: false, instructions: false });
    return d;
  }

  const ROUTES = [
    [/^\/api\/plugin\/front$/, front],
    [/^\/api\/plugin\/projects\/[^/]+$/, project],
    [/^\/api\/plugin\/projects\/[^/]+\/memory$/, (d) => entries(d)],
    [/^\/api\/plugin\/projects\/[^/]+\/sessions\/[^/]+$/, sessionPage],
    [/^\/api\/plugin\/projects\/[^/]+\/artifact$/, (d) => artifact(d)],
    [/^\/api\/plugin\/search$/, search],
    [/^\/api\/plugin\/you$/, you],
  ];
  const real = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const res = await real(input, init);
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = (init?.method || (typeof input === 'object' && input.method) || 'GET').toUpperCase();
    const route = method === 'GET' && res.ok && ROUTES.find(([re]) => re.test(url.pathname));
    if (!route) return res;
    const body = route[1](await res.clone().json());
    return new Response(JSON.stringify(body), { status: res.status, statusText: res.statusText, headers: res.headers });
  };
})();
