// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stills only (tools/launcher_stills.mjs): the launcher's panel with the states, the room left and the number of
// agents the invented home cannot produce (its sessions have no live state, no agent records a limit, and only
// Claude Code and Codex can start). The page is the real build on the real server; only the answers of
// GET /api/plugin/launcher/* are rewritten in the browser before the page reads them, the way
// tools/agents_fanout.js does for the dashboard. No request is changed and nothing is written: a start or a
// reveal goes to the server as it is (the page sends them as dry runs outside the launcher's window).
//
//   window.__shotVars = { agents: 3 | 8 | 10, states: 'mixed' | 'plain', quota: 'mixed' | 'none',
//                         apps: { <slug>: 'cli' | 'app' }, rows: N, filling: true, terminal: 'Ghostty',
//                         names: { <slug>: 'a long name' } }
//
// agents 3: Claude Code, Codex and Cursor.
// agents 8: Claude Code, Codex, Cursor, Antigravity, Kimi Code, MiniMax Code, Cline, pi, every one startable,
//           the sessions handed round them by ref (the same session is the same agent on every load);
// agents 10: those and Gemini CLI and CodeBuddy (agents the page has no glyph for: they wear their marks).
// agents 'all': the twenty-three agents the owner's machine lists (FULL below) at their true levels: every one
//           startable (CodeBuddy CN on its app at the folder; DeepSeek Harness, WorkBuddy, 千问办公, 豆包工作 and Grok
//           Bot only their apps, with no folder), three a session can be continued in; the sessions are the agents
//           Orbit reads.
// apps: the desktop app named as it is on the owner's Mac (Claude, ChatGPT), opening at the folder and on a session.
// terminal: the terminal's name the feed gives (the other-place control's tooltip names it).
// old: the feed of the build before (tools/launcher_stills.mjs --before): no line for an app with no way to a folder.
// states mixed: the eight newest rows carry the prototype's MIXED set (needs you on the selected row, done,
//           error on a nearly-out tile, running, error, needs you on a full tile, needs you on a nearly-out tile,
//           error on a full tile), and three rows further down are done and not looked at.
// quota mixed: the prototype's "mixed" figures (QSETS.mixed), against the answer's own clock.
// rows N: each list has its first N rows only (a short panel: a narrowed list); filling: the index is still being
// built (`complete` false), as in the seconds after the host starts.
(() => {
  const v = window.__shotVars || {};
  if (!v.agents && !v.states && !v.quota && !v.apps && !v.rows) return;
  const EIGHT = [['claude-code', 'Claude Code'], ['codex', 'Codex'], ['cursor', 'Cursor'], ['antigravity', 'Antigravity'],
    ['kimi-code', 'Kimi Code'], ['minimax-code', 'MiniMax Code'], ['cline', 'Cline'], ['pi', 'pi']];
  // agents 'all': every agent found on the owner's machine at its true level (core/agents, 2026-11-26), in the
  // order the feed gives (used first): [slug, name, receives (a session can be continued in it), places]
  const FULL = [['claude-code', 'Claude Code', true, ['cli', 'app']], ['codex', 'Codex', true, ['cli', 'app']],
    ['minimax-code', 'MiniMax Code', true], ['cursor', 'Cursor'], ['kimi-code', 'Kimi Code'], ['antigravity', 'Antigravity'],
    ['pi', 'Pi'], ['opencode', 'OpenCode'], ['kilo-code', 'Kilo Code'], ['openclaw', 'OpenClaw'], ['hermes', 'Hermes Agent'],
    ['doubao', '豆包 CLI'], ['gemini-cli', 'Gemini CLI'], ['copilot-cli', 'GitHub Copilot CLI'], ['codebuddy', 'CodeBuddy'],
    ['cline', 'Cline CLI'], ['codebuddy-cn', 'CodeBuddy CN', false, ['app']], ['dsh', 'DeepSeek Harness', false, ['app']],
    ['workbuddy', 'WorkBuddy', false, ['app']], ['qwenwork', '千问办公', false, ['app']], ['doubao-work', '豆包工作', false, ['app']],
    ['grok-bot', 'Grok Bot', false, ['app']]];
  // each desktop app as the feed names it: [its name, how it opens, whether it opens a session]
  const APP = { 'claude-code': ['Claude', 'folder', true], codex: ['ChatGPT', 'folder', true], 'codebuddy-cn': ['CodeBuddy CN', 'folder', false],
    dsh: ['DeepSeek Harness', 'only', false], workbuddy: ['WorkBuddy', 'only', false], qwenwork: ['QwenWorkCN', 'only', false],
    'doubao-work': ['DoubaoWork', 'only', false], 'grok-bot': ['Grok Bot', 'only', false] };
  const appOf = (slug) => (APP[slug] ? { app: { name: APP[slug][0], opens: APP[slug][1], sessions: APP[slug][2] } } : {});
  const READ = ['claude-code', 'codex', 'minimax-code', 'cursor', 'kimi-code', 'antigravity', 'pi'];
  const ALL = v.agents === 'all' ? EIGHT.filter(([s]) => READ.includes(s))
    : v.agents === 10 ? [...EIGHT, ['gemini-cli', 'Gemini CLI'], ['codebuddy', 'CodeBuddy']]
    : v.agents === 3 ? EIGHT.slice(0, 3) : EIGHT;
  const hash = (s) => { let h = 2166136261; for (const ch of String(s)) h = Math.imul(h ^ ch.codePointAt(0), 16777619); return (h >>> 0) / 4294967296; };
  const agentOf = (ref, a) => (v.agents ? ALL[Math.floor(hash('s:' + ref) * ALL.length) % ALL.length][0] : a);
  const MIXED = [['needs', null, 'Can I clear test_payments before running the refund retry group?'],
    ['unread'], ['error', 'pi', 'Error: the request timed out after 600 seconds'], ['running', null, 'Moving the theme script to the top of head'],
    ['error', 'claude-code', 'API Error: 529 Overloaded'], ['needs', 'minimax-code', 'Can I mark the two comments in 3.2 as resolved?'],
    ['needs', 'pi', '有 12 张照片没有拍摄日期，改用文件的修改日期可以吗？'], ['error', 'minimax-code', '认证失败：API Key 无效或已过期']];
  const UNREAD_AT = [11, 15, 22];
  const iso = (base, min) => new Date(Date.parse(base) + min * 60000).toISOString();
  // [window, % used, resets in minutes from now], recorded `rec` minutes ago (the prototype's mixed set, NOW 14:32)
  const QSET = {
    'claude-code': { rec: 26, win: [['five_hour', 34, 158], ['weekly', 41, 4 * 1440 - 332]] },
    codex: { rec: 4, win: [['five_hour', 88, 68], ['weekly', 70, 3 * 1440 - 212]] },
    antigravity: { rec: 1167, win: [['weekly', 63, 5 * 1440 - 392]] },
    'kimi-code': { rec: 102, win: [['weekly', 64, 3 * 1440 - 272]] },
    'minimax-code': { rec: 21, win: [['five_hour', 100, 40], ['weekly', 30, 4 * 1440 - 872]] },
    pi: { rec: 52, win: [['five_hour', 62, 208], ['weekly', 83, 5 * 1440 - 332]] },
  };
  const roomOf = (slug, now) => {
    const q = v.quota === 'mixed' && QSET[slug];
    if (!q) return null;
    const obs = iso(now, -q.rec);
    const windows = q.win.map(([kind, used, at]) => ({ kind, used_pct: used, left_pct: 100 - used, resets_at: iso(now, at), reset_passed: false, observed_at: obs, source: 'sessions' }));
    const out = windows.some((w) => w.used_pct >= 100);
    return { windows, left_pct: Math.min(...windows.map((w) => w.left_pct)), out,
      back_at: out ? windows.filter((w) => w.used_pct >= 100).map((w) => w.resets_at).sort().pop() : null, observed_at: obs };
  };

  function sessions(d) {
    d.sessions.forEach((s, i) => {
      s.agent = agentOf(s.ref, s.agent);
      if (v.states !== 'mixed') return;
      const n = d.offset + i, m = MIXED[n];
      if (m) { s.state = m[0]; if (m[1]) s.agent = m[1]; if (m[2]) s.reply = m[2]; }
      else s.state = UNREAD_AT.includes(n) ? 'unread' : null;
    });
    return d;
  }
  function artifacts(d) { d.artifacts.forEach((a) => { a.agents = [...new Set(a.agents.map((x) => agentOf(a.path + x, x)))]; }); return d; }
  function projects(d) {
    if (v.agents) d.projects.forEach((p) => { p.agents = [...new Set([...p.agents.map((a) => agentOf(p.id + a, a)), ...ALL.map((a) => a[0]).filter((a) => hash(p.id + a) < .3)])].slice(0, 3); });
    return d;
  }
  function agents(d) {
    if (v.terminal) d.terminal = v.terminal;
    const named = (a) => (v.names?.[a.slug] ? { ...a, name: v.names[a.slug] } : a);
    if (v.agents === 'all') {
      // old: the feed as it was before every app was listed (an app with no way to a folder had no line)
      d.agents = FULL.map(([slug, name, receives = false, pl = ['cli']]) => [slug, name, receives,
        v.old && APP[slug]?.[1] === 'only' ? [] : pl]).map(([slug, name, receives, places]) => named({
        slug, name, reads: READ.includes(slug) || slug === 'dsh', starts: places.length > 0, receives,
        room: roomOf(slug, d.now), ...(places.length ? { places, place: v.apps?.[slug] ?? places[0] } : {}),
        ...(places.includes('app') ? appOf(slug) : {}) }));
      return d;
    }
    const base = v.agents ? ALL.map(([slug, name]) => d.agents.find((a) => a.slug === slug) ?? { slug, name, reads: true, starts: true, room: null }) : d.agents;
    d.agents = base.map((a) => ({ ...a, starts: v.agents ? true : a.starts, receives: v.agents ? true : a.receives,
      room: roomOf(a.slug, d.now) ?? a.room,
      /* apps: { slug: place }: that agent has its desktop app here too, a new session landing at `place` */
      ...(v.apps?.[a.slug] ? { places: ['cli', 'app'], place: v.apps[a.slug], ...appOf(a.slug) } : {}) })).map(named);
    return d;
  }
  const ROUTES = [[/\/api\/plugin\/launcher\/sessions$/, sessions], [/\/api\/plugin\/launcher\/artifacts$/, artifacts],
    [/\/api\/plugin\/launcher\/projects$/, projects], [/\/api\/plugin\/launcher\/agents$/, agents]];
  const real = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const res = await real(input, init);
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = (init?.method || (typeof input === 'object' && input.method) || 'GET').toUpperCase();
    const route = method === 'GET' && res.ok && ROUTES.find(([re]) => re.test(url.pathname));
    if (!route) return res;
    let body = route[1](await res.clone().json());
    const key = url.pathname.split('/').pop();
    if (v.rows && Array.isArray(body[key]) && key !== 'agents') {
      body = { ...body, [key]: (body.offset ?? 0) < v.rows ? body[key].slice(0, v.rows - (body.offset ?? 0)) : [], total: v.rows,
        complete: !v.filling };
    }
    return new Response(JSON.stringify(body), { status: res.status, statusText: res.statusText, headers: res.headers });
  };
})();
