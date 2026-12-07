// SPDX-License-Identifier: GPL-3.0-or-later
//
// One memory file, read whole (what was the project page's Memory tab, the
// prototype's tabMem, entHtml, editHtml, saveEdit, removeEntry, now for one
// file at a time). Goals is one text, rendered as Markdown and edited whole
// as plain text; Now, Decisions and Lessons are entries, each with the mark
// of the agent that added it (or "by you"), its detail behind the chevron,
// and the session it came from once chosen. Every write goes to the server
// with the revision the page read and offers Undo; when an agent wrote the
// file meanwhile (409) the file is read again, the editor keeps the user's
// words, and Save tries again on the new revision. A refusal shows the
// server's own words and keeps what was typed.
//
// What is being edited is kept across the four files, so moving to another
// file and back finds the editor as it was.
//
// Reading (shape.ts): the file's own `## ` headings are section titles with
// their entries under them; an entry's words and its detail lines are inline
// Markdown (Markdown.tsx); a leading date sits beside the entry, quiet; a
// long entry shows its first lines and opens in place when chosen; detail
// lines are notes under it, a `supersedes:` line shown as the old wording.
// A new entry is written where it will land: the end of its section, chosen
// in the editor or from the section title's own +.

import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { Ic, Mark } from '../../shared/bits';
import { agentName } from '../../shared/agents';
import * as client from '../../shared/client';
import { fmtIsoDate } from '../../shared/format';
import { open, replace, sessionAt, type MemoryRoute } from '../../shared/router';
import type { Entry, EntryFile, Memory, MemoryFile, MemoryKey, Session, WriteAnswer } from '../../shared/types';
import { useText, type TextKey } from '../../shared/useText';
import { PIc, useToast } from '../project/bits';
import Menu from './Menu';
import { groupsOf, hasMarks, leadDate, notesOf, quietDate, weight, wholeBold } from './shape';

const Markdown = lazy(() => import('./Markdown'));
const InlineMd = lazy(() => import('./Markdown').then((m) => ({ default: m.Inline })));

/** An entry folds when its words would take more than CLAMP + HIDE_MIN - 1 lines: it then shows CLAMP lines.
 * Only entries this wide (CJK counts two) are measured at all. */
const CLAMP = 2, HIDE_MIN = 2, FOLD_MIN = 150;

/** A line of the file as inline Markdown; plain text when it has no marks (most lines: nothing to parse). */
export function Words({ text }: { text: string }) {
  if (!hasMarks(text)) return <>{text}</>;
  return <Suspense fallback={text}><InlineMd text={text} /></Suspense>;
}

export const MEM_NAME: Record<MemoryKey, TextKey> = {
  goals: 'project.mem.goals', state: 'project.mem.state', decisions: 'project.mem.decisions', lessons: 'project.mem.lessons',
};

/** What is being edited: an entry (`ref`), a new one (`ref: null`, with the section it goes to), or the goals. */
export interface Editing { key: MemoryKey; ref: string | null; text: string; detail: string | null; section?: string | null }

export const entryKey = (e: Entry) => e.id ?? e.ref;

/** The memory with one file replaced by the server's answer (and what a new session loads, again). */
export function withFile(m: Memory, f: MemoryFile): Memory {
  const files = m.files.map((x) => (x.key === f.key ? f : x));
  return { exists: m.exists || f.exists, loads: files.reduce((s, x) => s + x.loads, 0), files };
}

function autosize(ta: HTMLTextAreaElement | null) {
  if (!ta) return;
  ta.style.height = 'auto';
  ta.style.height = ta.scrollHeight + 'px';
}

export default function Reader({ projectId, route, file, memory, update, sessions, now, popped, editing, setEditing }: {
  projectId: string;
  /** The address, with the file resolved. */
  route: MemoryRoute & { memory: MemoryKey };
  file: MemoryFile;
  memory: Memory;
  update: (f: (m: Memory) => Memory) => void;
  /** The project's sessions by ref; null while the history is still read. */
  sessions: Map<string, Session> | null;
  now: number;
  /** The page was reached by Back or Forward (its scroll is restored, not the entry's). */
  popped: boolean;
  editing: Editing | null;
  setEditing: (f: Editing | null | ((x: Editing | null) => Editing | null)) => void;
}) {
  const t = useText();
  const { locale } = useLocale();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(route.entry ? [route.entry] : []));
  const root = useRef<HTMLDivElement>(null);
  const day = (d: string | null) => (d ? fmtIsoDate(d.slice(0, 10), now, locale) : '');
  const k = file.key;
  /** While the page settles (the Markdown arriving, entries folding), keep the &entry= entry where it was put. */
  const settle = useRef<(() => void) | null>(null);

  // Which long entries fold: measured, so it follows the width (a CJK line holds half the letters).
  // Set on the element itself (React never renders data-fold), after every render and on any resize.
  const measure = () => {
    const els = root.current?.querySelectorAll<HTMLElement>('.tx[data-c]');
    if (!els?.length) return;
    const lh = parseFloat(getComputedStyle(els[0]).lineHeight) || 24;
    for (const el of els) {
      const f = el.scrollHeight > lh * (CLAMP + HIDE_MIN - 0.5) ? '1' : '0';
      if (el.dataset.fold !== f) el.dataset.fold = f;
    }
  };
  useLayoutEffect(measure);
  useEffect(() => {
    const el = root.current; if (!el) return;
    let raf = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { measure(); settle.current?.(); });
    });
    ro.observe(el);
    void import('./Markdown');
    return () => { ro.disconnect(); cancelAnimationFrame(raf); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // &entry=: scroll there (centred), opened and marked, once, unless Back brought us here.
  useEffect(() => {
    if (popped || !route.entry) return;
    const go = () => root.current?.querySelector(`.ent[data-eid="${CSS.escape(route.entry!)}"]`)?.scrollIntoView({ block: 'center' });
    go();
    settle.current = go;
    const stop = () => { settle.current = null; };
    const timer = setTimeout(stop, 1500);
    const evs = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;
    evs.forEach((n) => addEventListener(n, stop, { passive: true, once: true }));
    return () => { clearTimeout(timer); evs.forEach((n) => removeEventListener(n, stop)); stop(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ------------------------------------------------------------ writing

  const reread = async () => {
    try { const m = await client.memory(projectId); update(() => m); } catch { /* the toast already says it changed */ }
  };

  const undo = async (id: string) => {
    try {
      const a = await client.undo(id);
      if (a.memory) update((m) => withFile(m, a.memory!));
      toast({ body: t('project.toast.undone') });
    } catch (err) {
      if (client.conflictOf(err)) { toast({ body: t('project.toast.cantUndo') }); void reread(); }
      else toast({ body: t('project.toast.failed', { detail: err instanceof client.ApiError ? err.detail : String(err) }) });
    }
  };

  /** Run one write; its answer when it went through. A conflict re-reads the file and keeps the editor as it is. */
  const write = async (run: () => Promise<WriteAnswer>, label: TextKey): Promise<WriteAnswer | null> => {
    if (busy) return null;
    setBusy(true);
    try {
      const a = await run();
      update((m) => withFile(m, a.file));
      const id = a.undo;
      toast(id ? { body: t(label), undo: () => void undo(id) } : { body: t(label) });
      return a;
    } catch (err) {
      const c = client.conflictOf(err);
      if (c?.conflict) { toast({ body: t('project.toast.conflict') }); await reread(); }
      else toast({ body: t('project.toast.failed', { detail: err instanceof client.ApiError ? err.detail : String(err) }) });
      return null;
    } finally {
      setBusy(false);
    }
  };

  const fileOf = (key: MemoryKey) => memory.files.find((f) => f.key === key)!;
  const rev = (key: MemoryKey) => fileOf(key).revision ?? undefined;

  const save = async () => {
    const ed = editing; if (!ed) return;
    if (ed.key === 'goals') {
      const f = fileOf('goals');
      if (ed.text === (f.text ?? '')) { setEditing(null); return; }
      if (await write(() => client.saveGoals(projectId, ed.text, f.revision), 'project.toast.saved')) setEditing(null);
      return;
    }
    const key = ed.key as EntryFile;
    const text = ed.text.trim().replace(/\s*\n\s*/g, ' ');
    if (ed.ref == null) {
      if (!text) { setEditing(null); return; }
      // The end of the file is the end of its last section: name a section only when it is another one,
      // so an add there writes what it always wrote.
      const groups = groupsOf(fileOf(key).entries);
      const last = groups.length ? groups[groups.length - 1].section : null;
      const section = ed.section != null && ed.section !== last ? ed.section : undefined;
      if (await write(() => client.addEntry(projectId, key, { text, section, revision: rev(key) }), 'project.toast.added')) setEditing(null);
      return;
    }
    const e = fileOf(key).entries.find((x) => x.ref === ed.ref);
    if (!text || (e && text === e.text && (ed.detail == null || ed.detail.trim() === e.detail))) { setEditing(null); return; }
    const detail = ed.detail == null ? undefined : ed.detail.trim();
    const a = await write(() => client.editEntry(projectId, key, ed.ref!, { text, detail, revision: rev(key) }), 'project.toast.saved');
    if (!a) return;
    setEditing(null);
    // A reworded state line comes back with a new id: keep it chosen.
    if (e && route.entry === entryKey(e) && a.entry && entryKey(a.entry) !== route.entry) replace({ ...route, entry: entryKey(a.entry) });
  };

  const remove = async (key: EntryFile, e: Entry) => {
    const a = await write(() => client.removeEntry(projectId, key, e.ref, fileOf(key).revision), 'project.toast.removed');
    if (a && route.entry === entryKey(e)) replace({ ...route, entry: null });
  };

  const choose = (e: Entry) => {
    const id = entryKey(e);
    const next = new Set(expanded);
    if (route.entry === id) { next.delete(id); replace({ ...route, entry: null }); }
    else { next.add(id); replace({ ...route, entry: id }); }
    setExpanded(next);
  };

  // ------------------------------------------------------------ drawing

  const who = (e: Entry): ReactNode => {
    const ed = e.edited ? t('project.mem.edited', { date: day(e.edited) }) : '';
    if (e.by) {
      const tip = `${agentName(e.by)}${e.created ? ' · ' + day(e.created) : ''}${ed ? '\n' + ed : ''}`;
      return <><Mark a={e.by} tt={tip} />{e.edited && <span className="ed"><Ic n="person" s={9} w={2.4} /></span>}</>;
    }
    if (e.edited) return <span className="me" data-tt={ed} role="img" aria-label={t('project.mem.byYou')}><Ic n="person" s={14} w={1.9} /></span>;
    return null;
  };

  const editor = (mark: ReactNode, multiline: boolean, label: TextKey, extra?: ReactNode) => (
    <Editor key={`${editing!.key}:${editing!.ref ?? 'new'}`} who={mark} multiline={multiline} label={t(label)} extra={extra}
      text={editing!.text} detail={editing!.detail} busy={busy}
      onText={(text) => setEditing((x) => x && { ...x, text })} onDetail={(detail) => setEditing((x) => x && { ...x, detail })}
      onSave={() => void save()} onCancel={() => setEditing(null)} t={t} />
  );

  const entryRow = (key: EntryFile, e: Entry) => {
    const id = entryKey(e);
    if (editing && editing.key === key && editing.ref === e.ref) return editor(who(e), false, 'project.mem.editEntry');
    const sel = route.entry === id, opened = expanded.has(id);
    const s = sel && e.session ? sessions?.get(e.session) : undefined;
    const stop = (ev: MouseEvent) => ev.stopPropagation();
    const ld = leadDate(e.text);
    const words = ld ? ld.rest : e.text;
    const click = (ev: MouseEvent<HTMLDivElement>) => {
      if ((ev.target as HTMLElement).closest('a')) return;            // a link in the words opens, nothing else
      const pick = getSelection();
      if (pick && !pick.isCollapsed && ev.currentTarget.contains(pick.anchorNode)) return;   // selecting words to copy
      choose(e);
    };
    return (
      <div key={e.ref} className="ent" data-eid={id} data-k={key} aria-selected={sel} data-open={opened} tabIndex={0}
        data-testid="entry" onClick={click}
        onKeyDown={(ev) => { if (ev.key === 'Enter' && ev.target === ev.currentTarget) { ev.preventDefault(); choose(e); } }}>
        <span className="who">{who(e)}</span>
        <div className="txt">
          <div className="tx" data-c={weight(words) > FOLD_MIN ? '1' : undefined} data-wb={wholeBold(words) ? '1' : undefined}>
            <Words text={words} />
            {e.detail && <>{'\u2060'}<span className="dch"><Ic n="chevR" s={10} w={2.4} /></span></>}
          </div>
          {e.detail && opened && <Notes detail={e.detail} t={t} />}
          {s && (
            <button type="button" className="src" data-testid="entry-session" onClick={(ev) => { stop(ev); open(sessionAt(projectId, s.id)); }}>
              <Ic n="chat" s={12} w={1.9} /><span>{s.title || '—'}</span>
            </button>
          )}
        </div>
        {ld && <span className="dt" data-testid="entry-date" data-tt={ld.date}>{quietDate(ld.date, now, locale === 'zh')}</span>}
        <span className="acts" onClick={stop}>
          <button type="button" data-act="edit" aria-label={t('project.mem.edit')} data-tt={t('project.mem.edit')}
            onClick={() => setEditing({ key, ref: e.ref, text: e.text, detail: e.detail ? e.detail : null })}><PIc n="pencil" /></button>
          <button type="button" data-act="remove" aria-label={t('project.mem.remove')} data-tt={t('project.mem.remove')} disabled={busy}
            onClick={() => void remove(key, e)}><PIc n="trash" /></button>
        </span>
      </div>
    );
  };

  const addButton = (key: MemoryKey) => (
    <button type="button" className="addp" data-act="add" data-k={key}
      onClick={() => setEditing({ key, ref: null, text: key === 'goals' ? fileOf('goals').text ?? '' : '', detail: null })}>
      <PIc n="plus" s={14} w={2} />{t('project.mem.add')}</button>
  );

  const me = <span className="me"><Ic n="person" s={14} w={1.9} /></span>;

  let body: ReactNode;
  if (k === 'goals') {
    const text = file.text ?? '';
    if (editing?.key === 'goals') body = <div className="ents">{editor(null, true, 'project.mem.goals')}</div>;
    else if (!text.trim()) body = <><div className="ents"><div className="none">—</div></div>{addButton('goals')}</>;
    else {
      body = (
        <div className="ents">
          <div className="ent goal" data-k="goals" data-testid="goals">
            <div className="txt">
              <Suspense fallback={<div className="plain">{text.trim()}</div>}><Markdown text={text} /></Suspense>
            </div>
            <span className="acts">
              <button type="button" data-act="edit" aria-label={t('project.mem.edit')} data-tt={t('project.mem.edit')}
                onClick={() => setEditing({ key: 'goals', ref: null, text, detail: null })}><PIc n="pencil" /></button>
            </span>
          </div>
        </div>
      );
    }
  } else {
    const key = k as EntryFile;
    const adding = editing?.key === key && editing.ref == null;
    const groups = groupsOf(file.entries);
    const names = [...new Set(groups.map((g) => g.section).filter((x): x is string => x != null))];
    const last = groups.length ? groups[groups.length - 1].section : null;
    // Where the new entry stands: the end of its section (the last group of that name), else the end of the file.
    const want = adding ? editing!.section ?? last : null;
    let at = -1;
    if (adding) for (let i = groups.length - 1; i >= 0; i--) if (groups[i].section === want) { at = i; break; }
    if (adding && at < 0) at = groups.length - 1;
    const chooser = names.length > 0 && want != null ? (
      <Menu className="esec" label={t('project.mem.section')} testid="editor-section"
        button={() => <><PIc n="toc" s={13} w={1.9} /><span className="jl"><Words text={want} /></span><PIc n="chevD" s={13} w={2} /></>}
        items={names.map((n) => ({ key: n, label: <Words text={n} />, current: n === want, testid: 'section-option', data: { sec: n } }))}
        onPick={(n) => setEditing((x) => x && { ...x, section: n })} />
    ) : undefined;
    const newEditor = () => editor(me, false, 'project.mem.newEntry', chooser);
    body = (
      <>
        <div className="ents">
          {groups.map((g, i) => {
            const rows = <>{g.entries.map((e) => entryRow(key, e))}{adding && at === i && newEditor()}</>;
            if (g.section == null) return <div key={`g${i}`} className="sec lead">{rows}</div>;
            return (
              <section key={`g${i}`} className="sec" data-sec={g.section}>
                <div className="sh" data-si={g.si}>
                  <h2><Words text={g.section} /></h2>
                  <button type="button" data-act="add" aria-label={t('project.mem.addTo', { section: g.section })}
                    data-tt={t('project.mem.addTo', { section: g.section })}
                    onClick={() => setEditing({ key, ref: null, text: '', detail: null, section: g.section })}><PIc n="plus" s={14} w={2} /></button>
                </div>
                {rows}
              </section>
            );
          })}
          {!file.entries.length && !adding && <div className="none">—</div>}
          {adding && !groups.length && newEditor()}
        </div>
        {!adding && addButton(key)}
      </>
    );
  }

  return (
    <div className="mem" ref={root} data-testid="memory" data-k={k} data-over={file.over_soft ? 'true' : undefined}
      style={{ '--clamp': CLAMP } as CSSProperties}>
      {body}
    </div>
  );
}

/** An entry (or the goals) being written: its words, its detail when it has one, Cancel and Save. */
function Editor({ who, multiline, label, text, detail, busy, onText, onDetail, onSave, onCancel, t, extra }: {
  who: ReactNode; multiline: boolean; label: string; text: string; detail: string | null; busy: boolean; extra?: ReactNode;
  onText: (s: string) => void; onDetail: (s: string) => void; onSave: () => void; onCancel: () => void;
  t: ReturnType<typeof useText>;
}) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const td = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    autosize(ta.current); autosize(td.current);
    const el = ta.current; if (!el) return;
    el.focus({ preventScroll: true }); el.setSelectionRange(el.value.length, el.value.length);
    const r = el.getBoundingClientRect();
    if (r.bottom > innerHeight - 60 || r.top < 120) el.scrollIntoView({ block: 'center' });
  }, []);
  useEffect(() => { autosize(ta.current); }, [text]);
  useEffect(() => { autosize(td.current); }, [detail]);
  const keys = (single: boolean) => (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); onCancel(); return; }
    if (e.key === 'Enter' && ((single && !e.shiftKey) || e.metaKey || e.ctrlKey)) { e.preventDefault(); onSave(); }
  };
  return (
    <div className={`ent editing${multiline ? ' goal' : ''}`} data-testid="editor">
      {!multiline && <span className="who">{who}</span>}
      <div className="txt">
        <textarea ref={ta} rows={1} aria-label={label} value={text} data-testid="editor-text"
          className={multiline ? 'goal' : undefined} onChange={(e) => onText(e.target.value)} onKeyDown={keys(!multiline)} />
        {detail != null && (
          <textarea ref={td} rows={1} className="d" aria-label={t('project.mem.editDetail')} value={detail} data-testid="editor-detail"
            onChange={(e) => onDetail(e.target.value)} onKeyDown={keys(false)} />
        )}
        <div className="ebar">
          {extra}
          <button type="button" className="btn-q" data-act="cancel" onClick={onCancel}>{t('project.mem.cancel')}</button>
          <button type="button" className="btn-p" data-act="save" disabled={busy} onClick={onSave}>{t('project.mem.save')}</button>
        </div>
      </div>
    </div>
  );
}

/** The detail lines under an opened entry: a small list of notes, each line's Markdown drawn. */
function Notes({ detail, t }: { detail: string; t: ReturnType<typeof useText> }) {
  return (
    <ul className="notes" data-testid="entry-notes">
      {notesOf(detail).map((n, i) => (
        <li key={i} className={n.kind} style={n.depth ? { marginLeft: n.depth * 16 } : undefined}>
          {n.kind === 'num' && <span className="nn">{n.num}</span>}
          {n.kind === 'sup' && <span className="sl" data-testid="supersedes">{t('project.mem.supersedes')}</span>}
          <span className="nt"><Words text={n.text} /></span>
        </li>
      ))}
    </ul>
  );
}
