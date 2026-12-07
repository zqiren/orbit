// SPDX-License-Identifier: GPL-3.0-or-later
//
// One memory file of a project, read whole: #project=<id>&memory=<file>
// [&entry=<id>] (the address the session page already links entries by;
// &entry= scrolls to the entry and marks it). The project page is the
// overview and the way in; reading happens here, in the page's own column
// from the first line.
//
// The top is slim and stays in view while the file scrolls: the way back to
// the project (the frame's Crumb), the four files as a switcher (the current
// one marked; moving between them rewrites this history entry, so Back still
// returns to the project page), and the current file's count and size
// against its budget. An old address with only &entry= finds the file the
// entry is in; one naming no file it knows lands on the project page.
//
// A file with two or more `## ` sections also gets the section jump in the
// top: the section being read (as the page scrolls), and a list of all of
// them to jump to. Nothing is on screen until it is asked for.

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Mark } from '../../shared/bits';
import { agentName } from '../../shared/agents';
import * as client from '../../shared/client';
import { fmtN, toTime } from '../../shared/format';
import PageFrame, { Crumb } from '../../shared/PageFrame';
import { memoryAt, projectAt, replace, useRoute, type MemoryRoute } from '../../shared/router';
import type { Entry, Memory, MemoryKey, ProjectResponse, Session } from '../../shared/types';
import { useText } from '../../shared/useText';
import { PIc, ToastHost } from '../project/bits';
import Menu from './Menu';
import Reader, { entryKey, MEM_NAME, Words, type Editing } from './Reader';
import { groupsOf } from './shape';
import { summaryOf } from './summary';
import './memory.css';

const KEYS: MemoryKey[] = ['goals', 'state', 'decisions', 'lessons'];

/** The file the address names, or the one its entry is in. */
function keyOf(route: MemoryRoute, memory: Memory): MemoryKey | null {
  if (route.memory) return route.memory;
  if (!route.entry) return null;
  return memory.files.find((f) => f.entries.some((e) => entryKey(e) === route.entry || e.ref === route.entry))?.key ?? null;
}

export default function MemoryPage({ route }: { route: MemoryRoute }) {
  const t = useText();
  const name = (d: ProjectResponse) => { const k = keyOf(route, d.memory); return k ? t(MEM_NAME[k]) : ''; };
  return (
    <PageFrame<ProjectResponse> whileScanning project={route.project} load={() => client.projectPage(route.project)} deps={[route.project]}
      title={(d) => [name(d), d.project.name].filter(Boolean).join(' · ')} here={name}>
      {(d) => <div className="pmr"><ToastHost><Body route={route} data={d} /></ToastHost></div>}
    </PageFrame>
  );
}

function Body({ route, data }: { route: MemoryRoute; data: ProjectResponse }) {
  const t = useText();
  const { popped } = useRoute();
  const p = data.project;
  const ready = data.status === 'ready' ? data : null;
  const now = ready ? toTime(ready.now) || Date.now() : Date.now();

  // The memory as the page knows it: the server's, then each write's answer.
  const [memory, setMemory] = useState<Memory>(data.memory);
  useEffect(() => { setMemory(data.memory); }, [data]);
  const update = useCallback((f: (m: Memory) => Memory) => setMemory(f), []);
  const [editing, setEditing] = useState<Editing | null>(null);

  const sessions = useMemo(() => (ready ? new Map<string, Session>(ready.sessions.map((s) => [s.id, s])) : null), [ready]);

  const k = keyOf(route, memory);
  // An entry-only address: write the file it is in; nothing it knows: the project page.
  useEffect(() => {
    if (!k) replace(projectAt(p.id));
    else if (!route.memory) replace(memoryAt(p.id, k, route.entry));
  }, [k, route.memory, route.entry, p.id]);
  if (!k) return null;

  const file = memory.files.find((f) => f.key === k)!;
  const sum = summaryOf(file);
  const tip = [file.path, t('project.mem.estimate'), file.budget ? t('project.mem.budget', { n: fmtN(file.budget.soft) }) : ''].filter(Boolean).join('\n');

  const to = (key: MemoryKey) => {
    if (key === k) return;
    replace(memoryAt(p.id, key));
    window.scrollTo(0, 0);
  };

  return (
    <div data-testid="memory-page" data-k={k}>
      <div className="mtop" data-testid="memory-top">
        <Crumb project={{ id: p.id, name: p.name }} fallback={projectAt(p.id)} fallbackLabel={p.name} />
        <nav className="msw" role="tablist" aria-label={p.name} data-testid="memory-switch">
          {KEYS.map((key) => (
            <button key={key} type="button" role="tab" aria-selected={key === k} data-k={key} onClick={() => to(key)}>
              {t(MEM_NAME[key])}
            </button>
          ))}
        </nav>
        {k !== 'goals' && <SectionJump key={k} file={file.entries} />}
        <span className="mmeta">
          {sum.agents.length > 0 && <span className="by">{sum.agents.map((a) => <Mark key={a} a={a} sm tt={agentName(a)} />)}</span>}
          {sum.count != null && sum.count > 0 && (
            <span className="cnt" data-testid="memory-count" data-tt={t(sum.count === 1 ? 'project.mem.entries.one' : 'project.mem.entries.other', { n: fmtN(sum.count) })}>
              <PIc n="list" s={13} w={1.9} />{fmtN(sum.count)}
            </span>
          )}
          {sum.size && <span className="tk" data-tt={tip} data-testid="memory-size" data-over={file.over_soft ? 'true' : undefined}>{sum.size}</span>}
        </span>
      </div>
      <Reader key={k} projectId={p.id} route={{ ...route, memory: k }} file={file} memory={memory} update={update}
        sessions={sessions} now={now} popped={popped} editing={editing} setEditing={setEditing} />
    </div>
  );
}

/** The sections of the file, the one being read, and a jump to any of them. Shown for two sections or more. */
function SectionJump({ file }: { file: Entry[] }) {
  const t = useText();
  const secs = useMemo(() => groupsOf(file).filter((g) => g.section != null), [file]);
  const [cur, setCur] = useState(-1);

  useEffect(() => {
    if (secs.length < 2) return;
    let raf = 0;
    const read = () => {
      raf = 0;
      const top = document.querySelector('.pmr .mtop')?.getBoundingClientRect().bottom ?? 0;
      const hs = document.querySelectorAll<HTMLElement>('.pmr .sh[data-si]');
      const sh = document.documentElement.scrollHeight;
      const end = sh > innerHeight + 2 && innerHeight + scrollY >= sh - 2;
      // A file that opens with a section is in it from the first line.
      let c = secs[0] && file[0]?.section === secs[0].section ? secs[0].si : -1;
      for (const h of hs) {
        const y = h.getBoundingClientRect().top;
        // At the very end, the last title on screen is the one being read, even if it never reached the top.
        if (y <= top + 24 || (end && y < innerHeight - 40)) c = Number(h.dataset.si);
        else break;
      }
      setCur(c);
    };
    const on = () => { if (!raf) raf = requestAnimationFrame(read); };
    addEventListener('scroll', on, { passive: true });
    addEventListener('resize', on);
    // The page grows as the entries draw and fold: read again then.
    const ro = new ResizeObserver(on);
    const mem = document.querySelector('.pmr .mem');
    if (mem) ro.observe(mem);
    read();
    return () => { removeEventListener('scroll', on); removeEventListener('resize', on); ro.disconnect(); cancelAnimationFrame(raf); };
  }, [secs]);

  if (secs.length < 2) return null;
  const jump = (si: string) => {
    const h = document.querySelector<HTMLElement>(`.pmr .sh[data-si="${si}"]`);
    if (!h) return;
    const top = document.querySelector('.pmr .mtop')?.getBoundingClientRect().height ?? 0;
    scrollTo(0, Math.max(0, h.getBoundingClientRect().top + scrollY - top - 14));
  };
  const now = secs.find((g) => g.si === cur);
  return (
    <Menu className="mjump" label={t('project.mem.contents')} testid="section-jump"
      button={() => <><PIc n="toc" s={14} w={1.9} /><span className="jl" data-cur={cur}>{now ? <Words text={now.section!} /> : t('project.mem.contents')}</span><PIc n="chevD" s={13} w={2} /></>}
      items={secs.map((g) => ({ key: String(g.si), label: <Words text={g.section!} />, aside: fmtN(g.entries.length), current: g.si === cur, testid: 'section-item', data: { si: String(g.si) } }))}
      onPick={jump} />
  );
}
