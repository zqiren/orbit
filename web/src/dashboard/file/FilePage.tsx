// SPDX-License-Identifier: GPL-3.0-or-later
//
// One file of a project, #project=<id>&file=<path>[&lineage]: a reading
// page with one header. The file gets the window: the app's own viewer
// (web/src/dashboard/files: FileView, unedited) fills the page's wide column
// and the height under the header. The header is the viewer's own bar with
// one line laid over its left (the bar's name is hidden from outside, so the
// name shows once): the way back with where it goes (the one back control on
// the page; there is no top bar), the file's name as the crumb's last part,
// its folder (muted, the first to give way), and the lineage folded to one
// control that opens its rows over the content (Lineage.tsx), with Continue
// in for the newest session beside it. The viewer's own Edit, Copy and Reveal
// stay at the right of that bar, drawn as icons with their words as
// tooltips. The search is out of sight (PageFrame's `ownHeader`): `/` or ⌘K
// opens it over the header. The path is relative to the project, or absolute
// for an artifact written outside the folder.
//
// The honest cases: a file no session wrote has no lineage; an artifact
// outside the project folder is shown read only (the viewer's own routes
// read inside the folder only, so its content comes through the plugin's
// artifact route, which shows only a file the index lists as an artifact),
// with the same header; a file no longer on disk keeps the header and its
// lineage's rows and says so. Neither on disk nor written by a session: not
// found (the frame's).
//
// An artifact in no project (#file=<absolute path>, `project` ''): the
// same page, read only, its way back the front page's Artifacts, no lineage
// (its sessions have no project page to open); gone, it says so.
//
// The line fits the window: the file's name gets the room. When the name,
// the way back's words and the start of the folder do not fit beside the
// lineage, the way back folds to its chevron (the path in its tooltip,
// Back.tsx); when the whole name still does not fit, the folder goes, and
// only then is the name cut (its whole path in its tooltip).

import { useCallback, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import * as client from '../../shared/client';
import { shortPath } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import PageFrame from '../../shared/PageFrame';
import { fileAt, front, open, projectAt, replace, type FileRoute } from '../../shared/router';
import type { ArtifactResponse } from '../../shared/types';
import { useText } from '../../shared/useText';
import { FileView, preloadFileView, undoSave, type FileSave } from '../files';
import { useToast } from '../session/Toast';
import Back, { BackMeasure, useBackPath } from './Back';
import Lineage, { Rows } from './Lineage';
import './file.css';

export default function FilePage({ route }: { route: FileRoute }) {
  // the viewer's chunk beside the page's data, so the viewer draws without a wait (files/index.tsx)
  preloadFileView();
  return (
    <PageFrame<ArtifactResponse> project={route.project || null} wide ownHeader
      load={() => (route.project ? client.artifact(route.project, route.file) : client.looseArtifact(route.file))}
      deps={[route.project, route.file]} notFound={(d) => !d.exists && !d.is_artifact}
      title={(d) => d.name} here={(d) => d.name}>
      {(d) => <Body route={route} data={d} />}
    </PageFrame>
  );
}

function undoMessage(detail: unknown): string | null {
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message);
  return typeof detail === 'string' && detail ? detail : null;
}

/** The least of the folder the line keeps before the way back folds (px). */
const DIR_KEEP = 96;

/** Whether the way back folds to its chevron (its words, the whole name, the start of the folder and the lineage do not
 *  fit the line), and whether the folder goes too (the chevron, the whole name and the lineage do not fit). Measured
 *  before paint, and again whenever the line or what is in it changes size. */
function useBare(key: string) {
  const ref = useRef<HTMLDivElement>(null);
  const [st, setSt] = useState<{ on: boolean; noDir: boolean }>({ on: false, noDir: false });
  const dirSeen = useRef(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    dirSeen.current = 0;
    const fit = () => {
      const q = (s: string) => el.querySelector<HTMLElement>(s);
      const cs = getComputedStyle(el);
      const gap = parseFloat(cs.columnGap) || 0;
      const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      const chev = q('.fback .ib')?.offsetWidth ?? 30;
      const words = q('.fmeasure')?.offsetWidth ?? 0;
      const name = q('.fname')?.scrollWidth ?? 0;
      const dir = q('.fdir');
      // Hidden (it gave way), the folder keeps the width it had when shown, so the line does not flip back and forth.
      if (dir && dir.offsetParent) dirSeen.current = dir.textContent ? Math.min(dir.scrollWidth, DIR_KEEP) : 0;
      const dirW = dirSeen.current ? dirSeen.current + gap : 0;
      const lin = q('.lin');
      const linW = lin ? lin.offsetWidth + gap + parseFloat(getComputedStyle(lin).marginLeft || '0') : 0;
      const on = chev + (words ? words + 2 : 0) + gap + name + dirW + linW > room + 0.5;
      const noDir = on && chev + gap + name + dirW + linW > room + 0.5;
      setSt((o) => (o.on === on && o.noDir === noDir ? o : { on, noDir }));
    };
    fit();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null;
    ro?.observe(el);
    el.querySelectorAll('.fname, .fdir, .lin').forEach((c) => ro?.observe(c));
    void document.fonts?.ready.then(fit);
    return () => ro?.disconnect();
  }, [key]);
  return { ref, ...st };
}

function Body({ route, data }: { route: FileRoute; data: ArtifactResponse }) {
  const t = useText();
  const f = useFrontMaybe();
  const [toast, show] = useToast();
  const name = f?.projects.get(route.project)?.name ?? '';
  const home = f?.data.home ?? '';
  const loose = !route.project;
  const inside = data.rel != null && !loose;
  const dir = inside
    ? (data.dir ? data.dir.replace(/\/?$/, '/') : '')
    : shortPath(data.path, home).replace(/[^/\\]*$/, '');

  // A save made in the viewer: offer Undo; an Undo that the server refuses says why.
  const busy = useRef(false);
  const onSaved = useCallback((save: FileSave) => {
    if (!save.undoId) return;
    show(t('file.saved'), () => {
      if (busy.current) return;
      busy.current = true;
      void undoSave(save).then((r) => {
        busy.current = false;
        show(r.ok ? t('file.undone') : undoMessage(r.detail) ?? t('shell.failed'));
      });
    });
  }, [show, t]);
  const onOpenPath = useCallback((p: string) => open(fileAt(route.project, p)), [route.project]);
  const onLineage = useCallback((o: boolean) => replace({ ...route, lineage: o }), [route]);

  // The viewer's own bar: how tall it is and how much of its right its actions take, so the line lies over the rest.
  const view = useRef<HTMLDivElement>(null);
  const [geo, setGeo] = useState<{ h: number; acts: number } | null>(null);
  // inside the project folder: the viewer as the app has it; outside it (or in no project): read only, by its path
  const showsView = data.exists && (inside || data.is_artifact);
  useLayoutEffect(() => {
    const el = view.current;
    if (!el) return;
    const measure = () => {
      const h3 = el.querySelector<HTMLElement>(':scope > div > div > div:first-child > h3:first-child');
      const head = h3?.parentElement;
      if (!h3 || !head) { setGeo((g) => (g ? null : g)); return; }
      iconActions(head);
      const hr = head.getBoundingClientRect();
      const last = head.lastElementChild !== h3 ? head.lastElementChild : null;
      const n = { h: Math.round(hr.height), acts: last ? Math.ceil(hr.right - last.getBoundingClientRect().left) + 14 : 16 };
      setGeo((g) => (g && g.h === n.h && g.acts === n.acts ? g : n));
    };
    measure();
    const mo = new MutationObserver(measure);
    mo.observe(el, { subtree: true, childList: true, characterData: true });
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => { mo.disconnect(); ro?.disconnect(); };
  }, [showsView]);

  const path = useBackPath({ id: route.project, name: loose ? '' : name },
    loose ? front('artifacts') : projectAt(route.project, { tab: data.is_artifact ? 'artifacts' : 'files' }),
    t(loose ? 'front.lens.artifacts' : data.is_artifact ? 'project.tab.artifacts' : 'project.tab.files'));
  const bare = useBare(path.parts.map((p) => p.label).join('/'));

  const line = (
    <div className="fline" data-testid="file-line" ref={bare.ref} data-bare={bare.on || undefined} data-nodir={bare.noDir || undefined}>
      <BackMeasure path={path} />
      <Back path={path} bare={bare.on} />
      <h1 className="fname" data-testid="page-title" title={data.rel ?? data.path}>{data.name}</h1>
      <span className="fdir" data-testid="page-counts" title={dir}>{dir}</span>
      {showsView && !loose && data.lineage.length > 0 && (
        <Lineage project={route.project} rows={data.lineage} open={route.lineage} onOpen={onLineage} show={show} file={data.path} />
      )}
    </div>
  );

  if (!showsView) {
    // gone from disk: the header alone, then its lineage's rows (a project's) and what happened to it
    return (
      <section className="mid fpg plain" data-testid="file-page">
        {line}
        {data.lineage.length > 0 && <Rows project={route.project} rows={data.lineage} show={show} file={data.exists ? data.path : undefined} />}
        {!data.exists && <div className="blank fgone" data-testid="file-gone"><span>{t('file.gone')}</span></div>}
        {toast}
      </section>
    );
  }
  // One header: the line lies over the viewer's own bar, whose actions (as icons) stay at its right. Inside the
  // folder the viewer as the app has it; outside it, or in no project, read only by its path.
  return (
    <section className="mid fpg" data-testid="file-page">
      <div className="fbody" data-merged={geo ? 'true' : 'false'} data-testid="file-view" data-readonly={inside ? undefined : 'true'}
        style={{ '--fh': `${geo?.h ?? 45}px`, '--acts': `${geo?.acts ?? 16}px` } as CSSProperties}>
        {line}
        <div className="fview" ref={view}>
          {inside
            ? <FileView projectId={route.project} path={data.rel!} onSaved={onSaved} onOpenPath={onOpenPath} />
            : <FileView projectId={route.project} path={data.path} artifact={data.path} />}
        </div>
      </div>
      {toast}
    </section>
  );
}

/** The viewer's own actions in its bar (Edit, Copy, Download, Reveal: the app's buttons, unedited) drawn as icons, each
 *  with its words as its tooltip (`data-tt`, read again as Copy turns to Copied). The buttons that are words only (the
 *  editor's Write, Preview, Cancel, Save; Rendered and Source) keep their words. */
function iconActions(head: HTMLElement) {
  head.dataset.fhead = '';
  head.querySelectorAll<HTMLButtonElement>('button').forEach((b) => {
    const words = (b.textContent ?? '').trim();
    if (b.querySelector(':scope > svg') && words) {
      if (b.dataset.tt !== words) b.dataset.tt = words;
      if (b.dataset.ficon == null) b.dataset.ficon = '';
    } else if (b.dataset.ficon != null) {
      // React keeps a button element when the bar changes (Edit becomes the editor's Cancel): it is words again
      delete b.dataset.ficon;
      delete b.dataset.tt;
    }
  });
}
