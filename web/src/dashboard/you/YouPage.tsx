// SPDX-License-Identifier: GPL-3.0-or-later
//
// "You": what the user brings to every project (the prototype's #you).
//   #you[&skills | &connectors | &instructions]   the page, scrolled to that section
//   #you&file=<instruction path>                   an agent's global instruction file, view only
//
// The head (the centre's glyph, the preferences file, the counts), then the
// sources side by side in `.yb`. Today there is one source, you; a team
// space would be a second `<Source>` with the same four sections, so the
// page is "owners of these four things", not a page of four sections.
// Preferences are edited here (Preferences.tsx); skills, connectors and
// instructions are view only. A connector is shown as its name and target
// and nothing else, whatever else the answer may carry.

import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { agentOfSkills } from '../../shared/agents';
import { Hint, Ic, Mark } from '../../shared/bits';
import * as client from '../../shared/client';
import { fmtN, shortPath } from '../../shared/format';
import { useFrontMaybe, useTheme } from '../../shared/frontData';
import PageFrame from '../../shared/PageFrame';
import { entry, goBack, open, youAt, type YouRoute } from '../../shared/router';
import { FROM_SEARCH } from '../../shared/Search';
import { paintYou, prepare, readColours } from '../../shared/sphere';
import type { Connector, InstructionFile, InstructionInfo, Preferences, Skill, You } from '../../shared/types';
import { useText } from '../../shared/useText';
import { agentOrder, baseOf, dirOf, fmtSize, LitMarks, useToast, YIc } from './bits';
import { PrefsSection } from './Preferences';
import './you.css';

const Markdown = lazy(() => import('./Markdown'));

export default function YouPage({ route }: { route: YouRoute }) {
  return route.file ? <InstructionPage route={route} file={route.file} /> : <YouMain route={route} />;
}

function YouMain({ route }: { route: YouRoute }) {
  const t = useText();
  return (
    <PageFrame<You> load={client.you} deps={[]} title={() => t('you.title')} here={() => t('you.title')}>
      {(d) => <Body route={route} data={d} />}
    </PageFrame>
  );
}

/** The centre's glyph, as on the front page. */
export function YouGlyph({ size = 64 }: { size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useTheme();
  useEffect(() => {
    const cv = ref.current, root = cv?.closest('.of');
    if (!cv || !root) return;
    const s = cv.clientWidth || size;
    paintYou(prepare(cv, s, s), s / 2, s / 2, s / 2 - 3, readColours(root, []));
  }, [size, theme]);
  return <canvas ref={ref} aria-hidden="true" />;
}

const useHome = () => useFrontMaybe()?.data.home ?? '';
const short = (p: string, home: string) => (home ? shortPath(p, home) : p);

/** What an instruction file is addressed by: `~/…` when the home folder is known. */
const instrAddress = (p: string, home: string) => short(p, home);
const instrMatches = (x: InstructionInfo, file: string) =>
  !!x.path && (x.path === file || (file.startsWith('~/') && x.path.endsWith(file.slice(1))));

function Body({ route, data }: { route: YouRoute; data: You }) {
  const t = useText();
  const home = useHome();
  const [prefs, setPrefs] = useState<Preferences>(data.preferences);
  const [toast, say] = useToast(t('you.undo'));
  const agents = agentOrder(data.agents.map((a) => a.slug));

  // &skills, &connectors, &instructions: scrolled there (not when Back brings the page back where it was).
  useEffect(() => {
    if (!route.section || typeof entry().y === 'number') return;
    document.getElementById('ys-' + route.section)?.scrollIntoView({ block: 'start' });
  }, [route.section]);

  const skills = data.skills;
  const conns = connectorRows(data.connectors);
  const n = prefs.entries.length;
  return (
    <section className="yp" data-testid="you-page">
      <header className="pp-head">
        <YouGlyph />
        <div className="pp-id">
          <h1 data-testid="page-title">{t('you.title')}</h1>
          <div className="path" title={prefs.path}><span data-testid="you-path">{short(prefs.path, home)}</span></div>
          <div className="pp-meta" data-testid="page-counts">
            <span>{t(n === 1 ? 'you.n.preferences.one' : 'you.n.preferences.other', { n: fmtN(n) })}</span>
            <span>{t(skills.length === 1 ? 'you.n.skills.one' : 'you.n.skills.other', { n: fmtN(skills.length) })}</span>
            <span>{t(conns.length === 1 ? 'you.n.connectors.one' : 'you.n.connectors.other', { n: fmtN(conns.length) })}</span>
            {prefs.enabled
              ? <span className="loads" data-tt={t('you.perSession.tt')} data-testid="you-per-session">{t('you.perSession', { n: fmtN(prefs.tokens) })}</span>
              : <span className="loads" data-testid="you-off">{t('you.off')}<Hint tip={t('you.off.hint')} /></span>}
          </div>
        </div>
      </header>
      <div className="yb">
        <Source id="you" prefs={prefs} setPrefs={setPrefs} say={say} skills={skills} conns={conns}
          instructions={data.instructions} agents={agents} home={home} />
      </div>
      {toast}
    </section>
  );
}

interface ConnRow { name: string; target: string; has: string[] }

/** One row per connector name and target, with the agents it is set up in. Nothing else is read. */
function connectorRows(cs: Connector[]): ConnRow[] {
  const by = new Map<string, ConnRow>();
  for (const c of cs) {
    const target = c.target ?? '';
    const k = c.name + '\0' + target;
    const row = by.get(k) ?? { name: c.name, target, has: [] };
    if (!row.has.includes(c.agent)) row.has.push(c.agent);
    by.set(k, row);
  }
  return [...by.values()];
}

/** The agents a skill's source is read by: the shared folder by all; an agent's own folder by that agent. */
const skillAgents = (k: Skill, agents: string[]) =>
  (k.source === 'agents' ? agents : agents.filter((a) => a === agentOfSkills(k.source)));

/** One owner's four sections (you today; a team space would be another). */
function Source({ id, prefs, setPrefs, say, skills, conns, instructions, agents, home }: {
  id: string; prefs: Preferences; setPrefs: (p: Preferences) => void; say: (text: string, undo?: () => void) => void;
  skills: Skill[]; conns: ConnRow[]; instructions: InstructionInfo[]; agents: string[]; home: string;
}) {
  const t = useText();
  const files = instructions.filter((x) => x.path);
  return (
    <div className="src" data-source={id} data-off={!prefs.enabled}>
      <PrefsSection prefs={prefs} setPrefs={setPrefs} say={say} />

      <section className="msec" id="ys-skills" data-testid="you-skills">
        <div className="msec-h"><h3>{t('you.skills')}</h3><span className="n">{fmtN(skills.length)}</span></div>
        <div>
          {skills.map((k) => (
            <div className="skl" key={k.source + ':' + k.name} data-tt={short(dirOf(k.path).replace(/\/$/, ''), home)} data-testid="skill-row">
              <span className="sn">{k.name}</span>
              <span className="sd">{k.description}</span>
              <LitMarks agents={agents} has={skillAgents(k, agents)} />
            </div>
          ))}
          {!skills.length && <div className="none">—</div>}
        </div>
      </section>

      <section className="msec" id="ys-connectors" data-testid="you-connectors">
        <div className="msec-h"><h3>{t('you.connectors')}</h3><span className="n">{fmtN(conns.length)}</span></div>
        <div>
          {conns.map((c) => (
            <div className="skl" key={c.name + '\0' + c.target} data-testid="connector-row">
              <span className="sn">{c.name}</span>
              <span className="sd tg">{c.target}</span>
              <LitMarks agents={agents} has={c.has} />
            </div>
          ))}
          {!conns.length && <div className="none">—</div>}
        </div>
      </section>

      <section className="msec" id="ys-instructions" data-testid="you-instructions">
        <div className="msec-h"><h3>{t('you.instructions')}</h3><span className="n">{fmtN(files.filter((x) => x.exists).length)}</span></div>
        <div>
          {files.map((x) => (
            <button type="button" className="ins" key={x.agent} data-missing={!x.exists} data-testid="instruction-row"
              onClick={() => open(youAt(instrAddress(x.path!, home)))}>
              <Mark a={x.agent} />
              <span className="ip">{short(x.path!, home)}</span>
              <span className="lc">
                {x.exists
                  ? <><span>{fmtSize(x.size)}</span><span data-tt={t('you.tokens.tt')}>{t('you.tokens', { n: fmtN(x.tokens) })}</span></>
                  : <span>{t('you.notCreated')}</span>}
              </span>
            </button>
          ))}
          {!files.length && <div className="none">—</div>}
        </div>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- an instruction file

interface FileAnswer { file: InstructionFile | null }

function InstructionPage({ file }: { route: YouRoute; file: string }) {
  const load = async (): Promise<FileAnswer> => {
    const y = await client.you();
    const x = y.instructions.find((i) => instrMatches(i, file));
    return { file: x ? await client.instructions(x.agent) : null };
  };
  return (
    <PageFrame<FileAnswer> load={load} deps={[file]} notFound={(d) => !d.file}
      title={(d) => baseOf(d.file!.path ?? '')} here={(d) => baseOf(d.file!.path ?? '')}>
      {(d) => <FileBody f={d.file!} />}
    </PageFrame>
  );
}

function FileBody({ f }: { f: InstructionFile }) {
  const t = useText();
  const home = useHome();
  const [toast, say] = useToast(t('you.undo'));
  const raw = entry().from;
  const from = raw === FROM_SEARCH ? t('shell.from.search') : raw || t('you.title');
  const path = f.path ?? '';
  const md = /\.(md|markdown|mdx)$/i.test(path);
  const copy = () => {
    navigator.clipboard?.writeText(f.content).then(() => say(t('you.copied')), () => {});
  };
  return (
    <section className="yp" data-testid="you-file">
      <div className="pp-body"><div className="mid">
        <nav className="crumb" aria-label={t('shell.back')}>
          <button type="button" className="ib" aria-label={t('shell.backTo', { to: from })} data-tt={t('shell.back')}
            onClick={() => goBack(youAt())} data-testid="crumb-back"><Ic n="chevL" s={16} w={2} /></button>
          <button type="button" className="cr" title={from} onClick={() => goBack(youAt())}>{from}</button>
        </nav>
        <div className="fv-h">
          <h2 title={baseOf(path)} data-testid="page-title">{baseOf(path)}</h2>
          {f.exists && <span className="sz">{fmtSize(f.size)} · {t('you.tokens', { n: fmtN(f.tokens) })}</span>}
          <span className="ib ag"><Mark a={f.agent} /></span>
          {f.exists && (
            <button type="button" className="ib" aria-label={t('you.copy')} data-tt={t('you.copy')} onClick={copy} data-testid="you-copy">
              <YIc n="copy" s={15} />
            </button>
          )}
        </div>
        <div className="fdir">{short(dirOf(path), home)}</div>
        <div className="fbody">
          {!f.exists
            ? <div className="blank" data-testid="you-missing"><Ic n="file" s={22} w={1.4} /><span>{t('you.notCreated')}</span></div>
            : md
              ? <Suspense fallback={null}><Markdown text={f.content} /></Suspense>
              : <pre className="code" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', font: '12.5px/1.75 var(--mono)', margin: 0 }}>{f.content}</pre>}
          {f.truncated && <div className="cut" data-testid="you-truncated">{t('fileExplorer.truncated')}</div>}
        </div>
      </div></div>
      {toast}
    </section>
  );
}
