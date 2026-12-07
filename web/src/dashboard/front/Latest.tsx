// SPDX-License-Identifier: GPL-3.0-or-later
//
// Under the front page's portrait: the last three sessions the person had,
// across projects (the server's `latest`, dashboard/front.py), so what they
// were working on is on the first screen. Each row: the agent's mark, the
// title, the project, the newest of the session's files, the time. The row
// opens the session; the file opens its file page.
//
// It took the place of the "since your last visit" line; FrontPage keeps
// that line behind SHOW_LATEST, so going back is one flag.

import type { KeyboardEvent, MouseEvent } from 'react';
import { fileIcon, Ic, Mark } from '../../shared/bits';
import { useFront } from '../../shared/frontData';
import { ago, shortPath, toTime } from '../../shared/format';
import { artifactName } from '../../shared/rows';
import { fileAt, open, sessionAt } from '../../shared/router';
import type { FrontLatest } from '../../shared/types';

export default function Latest({ rows }: { rows: FrontLatest[] }) {
  const f = useFront();
  if (!rows.length) return null;
  return (
    <div className="latest" data-testid="latest">
      {rows.map((r) => {
        const p = f.projects.get(r.project);
        const at = toTime(r.at);
        const go = () => open(sessionAt(r.project, r.id));
        const key = (e: KeyboardEvent) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } };
        const file = r.file;
        const openFile = (e: MouseEvent) => { e.stopPropagation(); if (file) open(fileAt(r.project, file.rel ?? file.path)); };
        return (
          <div key={r.id} className="lrow" role="link" tabIndex={0} onClick={go} onKeyDown={key} data-testid="latest-row">
            <Mark a={r.agent} />
            <span className="lt"><span className="t1">{r.title || '—'}</span>{p && <small>{p.name}</small>}</span>
            {file ? (
              <button type="button" className="lf" onClick={openFile} onKeyDown={(e) => e.stopPropagation()} data-tt={shortPath(file.path, f.data.home)}
                data-testid="latest-file"><Ic n={fileIcon(file.path)} s={14} /><span>{artifactName(file)}</span></button>
            ) : <span />}
            <span className="when">{Number.isNaN(at) ? '' : ago(at, f.now, f.locale)}</span>
          </div>
        );
      })}
    </div>
  );
}
