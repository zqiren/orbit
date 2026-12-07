// SPDX-License-Identifier: GPL-3.0-or-later
//
// Preferences: one row per line of the user file, with the project it came
// from and the day; add, edit and remove by hand, each saved as the whole
// file (prefsFile.ts changes one line and leaves every other byte), each
// with Undo in the toast.
//
// A save that meets someone else's change (409 conflict: an agent filed a
// fact meanwhile) reads the file again and makes the same change on the new
// text, once; when the line it was changing is gone or changed, the user's
// text stays in the editor. The caps' refusal (413) is shown in the server's
// words and the text stays. Switched off (`enabled: false`): the rows are
// shown, nothing can be changed.

import { useLayoutEffect, useRef, useState } from 'react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import type { Locale } from '@vendor/i18n/locales';
import { Ic } from '../../shared/bits';
import * as client from '../../shared/client';
import { ApiError, conflictOf } from '../../shared/client';
import { fmtIsoDate, fmtN } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import { open, projectAt } from '../../shared/router';
import type { PreferenceLine, Preferences as Prefs } from '../../shared/types';
import { useText } from '../../shared/useText';
import { isoDay, YIc } from './bits';
import { addLine, editLine, find, lineAt, oneLine, removeLine } from './prefsFile';

type Editing = null | { kind: 'new' } | { kind: 'line'; line: number; raw: string };
type Op =
  | { kind: 'add'; fact: string }
  | { kind: 'edit'; line: number; raw: string; fact: string }
  | { kind: 'remove'; line: number; raw: string };

/** The op on `content`, or null when the line it names is no longer there. */
function apply(op: Op, content: string, day: string): string | null {
  if (op.kind === 'add') return addLine(content, op.fact, day);
  const i = find(content, op.raw, op.line);
  if (i < 0) return null;
  return op.kind === 'edit' ? editLine(content, i, op.fact) : removeLine(content, i);
}

export const isFull = (p: Prefs) => p.lines >= p.max_lines || p.chars >= p.max_chars;

export function PrefsSection({ prefs, setPrefs, say }: {
  prefs: Prefs;
  setPrefs: (p: Prefs) => void;
  say: (text: string, undo?: () => void) => void;
}) {
  const t = useText();
  const { locale } = useLocale();
  const f = useFrontMaybe();
  const now = f?.now ?? Date.now();
  const [editing, setEditing] = useState<Editing>(null);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const on = prefs.enabled;

  const reread = async (): Promise<Prefs> => {
    const p = (await client.you()).preferences;
    setPrefs(p);
    return p;
  };

  const undo = async (id: string) => {
    try {
      const a = await client.undo(id);
      if (a.preferences) setPrefs(a.preferences); else await reread();
      say(t('you.undone'));
    } catch (err) {
      say(conflictOf(err) ? t('you.undo.conflict') : t('you.failed'));
      void reread().catch(() => {});
    }
  };

  const label = (op: Op) => t(op.kind === 'add' ? 'you.added' : op.kind === 'edit' ? 'you.saved' : 'you.removed');

  /** Save `op` on `base`; on a conflict, read again and make it once more on the new text. */
  const commit = async (op: Op, base: Prefs, retried = false): Promise<void> => {
    const next = apply(op, base.content, isoDay(now));
    if (next == null) {
      // The line was changed or removed by someone else: keep what the user wrote.
      if (op.kind === 'edit') { setEditing({ kind: 'new' }); setDraft(op.fact); }
      say(t('you.conflict'));
      return;
    }
    try {
      const ans = await client.savePreferences(next, base.revision);
      setPrefs(ans.preferences);
      setEditing(null);
      if (ans.undo) { const id = ans.undo; say(label(op), () => { void undo(id); }); }
    } catch (err) {
      const c = conflictOf(err);
      if (c?.conflict && !retried) {
        const fresh = await reread();
        return commit(op, fresh, true);
      }
      if (c) {
        // A second conflict, the file busy, or preferences switched off: the server's words.
        say(c.conflict ? t('you.conflict') : c.message);
        await reread().catch(() => {});
        return;
      }
      if (err instanceof ApiError && err.status === 413) {
        let msg = err.detail;
        try {
          const d = JSON.parse(err.detail);
          msg = `${d.message} · ${fmtN(d.chars)} / ${fmtN(d.max_chars)} · ${fmtN(d.lines)} / ${fmtN(d.max_lines)}`;
        } catch { /* a plain string */ }
        say(msg);
        return;
      }
      say(`${t('you.failed')} · ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const run = async (op: Op) => {
    if (busy) return;
    setBusy(true);
    try { await commit(op, prefs); } finally { setBusy(false); }
  };

  const save = () => {
    const fact = oneLine(draft);
    if (!editing) return;
    if (editing.kind === 'new') {
      if (!fact) { setEditing(null); return; }
      void run({ kind: 'add', fact });
      return;
    }
    const e = prefs.entries.find((x) => x.line === editing.line);
    if (!fact || (e && e.text === fact)) { setEditing(null); return; }
    void run({ kind: 'edit', line: editing.line, raw: editing.raw, fact });
  };

  const startEdit = (e: PreferenceLine) => {
    const raw = lineAt(prefs.content, e.line);
    if (raw == null) return;
    setEditing({ kind: 'line', line: e.line, raw });
    setDraft(e.text);
  };

  const remove = (e: PreferenceLine) => {
    const raw = lineAt(prefs.content, e.line);
    if (raw == null) return;
    setEditing(null);
    void run({ kind: 'remove', line: e.line, raw });
  };

  const editor = (key: string, aria: string) => (
    <div className="ent editing" key={key} data-testid="pref-editor">
      <div className="txt">
        <Grow value={draft} onChange={setDraft} aria={aria} onSave={save} onCancel={() => setEditing(null)} />
        <div className="ebar">
          <button type="button" className="btn-q" onClick={() => setEditing(null)}>{t('you.cancel')}</button>
          <button type="button" className="btn-p" disabled={busy} onClick={save} data-testid="pref-save">{t('you.save')}</button>
        </div>
      </div>
    </div>
  );

  const budget = t('you.budget.tt', {
    chars: fmtN(prefs.chars), maxChars: fmtN(prefs.max_chars), lines: fmtN(prefs.lines), maxLines: fmtN(prefs.max_lines),
  });

  return (
    <section className="msec" id="ys-preferences" data-testid="you-preferences">
      <div className="msec-h">
        <h3>{t('you.preferences')}</h3>
        <span className="n">{fmtN(prefs.entries.length)}</span>
        {on && <span className="tk" data-tt={budget} data-testid="pref-budget">≈ {fmtN(prefs.tokens)}</span>}
      </div>
      <div className="ents" data-edit={on}>
        {prefs.entries.map((e) => (
          editing?.kind === 'line' && editing.line === e.line ? editor('l' + e.line, t('you.edit'))
            : <Row key={'l' + e.line} e={e} on={on} now={now} locale={locale}
              onEdit={() => startEdit(e)} onRemove={() => remove(e)} />
        ))}
        {editing?.kind === 'new' && editor('new', t('you.new'))}
        {!prefs.entries.length && editing?.kind !== 'new' && <div className="none">—</div>}
      </div>
      {on && editing?.kind !== 'new' && (
        <button type="button" className="addp" disabled={isFull(prefs) || busy} data-testid="pref-add"
          onClick={() => { setEditing({ kind: 'new' }); setDraft(''); }}>
          <YIc n="plus" s={14} w={2} />{t('you.add')}
        </button>
      )}
    </section>
  );
}

function Row({ e, on, now, locale, onEdit, onRemove }: {
  e: PreferenceLine; on: boolean; now: number; locale: Locale;
  onEdit: () => void; onRemove: () => void;
}) {
  const t = useText();
  const day = e.date ? fmtIsoDate(e.date, now, locale) : null;
  const from = e.project
    ? (e.project_id
      ? <button type="button" className="pn" title={e.project} data-testid="pref-project"
        onClick={() => open(projectAt(e.project_id!))}>{e.project}</button>
      : <span className="pn" title={e.project}>{e.project}</span>)
    : <span data-tt={t('you.byYou')} style={{ display: 'inline-flex' }}><Ic n="person" s={12} w={2} /></span>;
  return (
    <div className="ent" tabIndex={0} data-testid="pref-row" data-line={e.line}>
      <div className="txt">{e.text}</div>
      <span className="org">{from}{day && <>{e.project && <span>·</span>}<span>{day}</span></>}</span>
      {on && (
        <span className="acts">
          <button type="button" aria-label={t('you.edit')} data-tt={t('you.edit')} onClick={onEdit} data-testid="pref-edit"><YIc n="pencil" /></button>
          <button type="button" aria-label={t('you.remove')} data-tt={t('you.remove')} onClick={onRemove} data-testid="pref-remove"><YIc n="trash" /></button>
        </span>
      )}
    </div>
  );
}

/** The editor: grows with its text; Enter saves, Escape cancels. */
function Grow({ value, onChange, aria, onSave, onCancel }: {
  value: string; onChange: (v: string) => void; aria: string; onSave: () => void; onCancel: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = ta.scrollHeight + 'px';
  }, [value]);
  useLayoutEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
  }, []);
  return (
    <textarea ref={ref} rows={1} aria-label={aria} value={value} data-testid="pref-text"
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); onSave(); }
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel(); }
      }} />
  );
}
