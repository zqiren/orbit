// SPDX-License-Identifier: GPL-3.0-or-later
//
// The project's four memory files as rows to click: Goals, Now, Decisions,
// Lessons, each with what helps choose (who wrote in it, how many entries,
// when it last changed, its size against its budget). Each opens that file's
// reader (dashboard/memory). A project with no memory folder yet still shows
// the four; its reader offers Add.

import { useLocale } from '@vendor/i18n/LocaleContext';
import { Ic, Mark } from '../../shared/bits';
import { agentName } from '../../shared/agents';
import { fmtIsoDate, fmtN } from '../../shared/format';
import { memoryAt, open } from '../../shared/router';
import type { Memory } from '../../shared/types';
import { useText } from '../../shared/useText';
import { MEM_NAME } from '../memory/Reader';
import { summaryOf } from '../memory/summary';
import { PIc } from './bits';

export default function MemoryRows({ projectId, projectName, memory, now }: { projectId: string; projectName: string; memory: Memory; now: number }) {
  const t = useText();
  const { locale } = useLocale();
  return (
    <div className="mrows" data-testid="memory-rows">
      {memory.files.map((f) => {
        const s = summaryOf(f);
        const tip = [f.path, t('project.mem.estimate'), f.budget ? t('project.mem.budget', { n: fmtN(f.budget.soft) }) : ''].filter(Boolean).join('\n');
        const day = s.last ? fmtIsoDate(s.last, now, locale) : '';
        return (
          <button key={f.key} type="button" className="row mrow" data-testid="memory-row" data-k={f.key} data-over={f.over_soft ? 'true' : undefined}
            onClick={() => open(memoryAt(projectId, f.key), { from: projectName })}>
            <Ic n="file" s={15} />
            <span className="t">{t(MEM_NAME[f.key])}</span>
            <span className="by">
              {s.agents.map((a) => <Mark key={a} a={a} sm tt={agentName(a)} />)}
              {s.you && <span className="me" data-tt={t('project.mem.byYou')}><Ic n="person" s={12} w={2} /></span>}
            </span>
            <span className="nf" data-tt={s.count ? t(s.count === 1 ? 'project.mem.entries.one' : 'project.mem.entries.other', { n: fmtN(s.count) }) : undefined}>
              {s.count ? <><PIc n="list" s={13} w={1.9} />{fmtN(s.count)}</> : ''}
            </span>
            <span className="when" data-tt={day ? t('project.mem.changed', { date: day }) : undefined}>{day}</span>
            <span className="tk" data-tt={tip} data-testid="memory-row-size">{s.size || '—'}</span>
          </button>
        );
      })}
    </div>
  );
}
