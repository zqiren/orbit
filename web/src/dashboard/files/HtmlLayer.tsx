// SPDX-License-Identifier: GPL-3.0-or-later
//
// An HTML file in the app's viewer, from outside it (FilePreview is the app's, unedited). The viewer draws the file
// as a copy of its text in a sandboxed frame (`srcdoc`), so nothing beside it loads. Here, around it:
//
// - For an artifact the server gives an address (`GET /api/plugin/html`: `frame`, dashboard/html.py), the file's
//   own page is drawn at that address in a frame of the same sandbox (`sandbox="allow-scripts"`), in the place of
//   the app's frame, whose copy comes off (`srcdoc`: it is left empty, out of sight). The server's answer carries the
//   page's own policy (the same sandbox, loads only from its own folder), so what sits beside the file loads and
//   nothing else can.
// - A page whose script cannot run from its file (`needs`: a dev server's module, or a script at a server's root)
//   is said to be one, over the frame, with its source and the browser beside it, instead of a blank frame.
// - The app's line over the frame ("Untrusted HTML — sandboxed") is hidden; what it means sits behind a small sign
//   in the viewer's actions, with Open in browser (FilePage draws them as icons, their words in the tooltip).
//
// What the viewer draws is found as FilePage finds its bar: by its shape (the frame, the line before it, the bar's
// last group), watched for as it changes (Rendered and Source make a new frame).

import { useCallback, useEffect, useLayoutEffect, useState, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Globe, Server, ShieldCheck } from 'lucide-react';
import { api } from '@vendor/config';
import { useText } from '../../shared/useText';
import './html.css';

export interface HtmlInfo {
  /** The frame's address (an artifact the index lists), else null: the viewer's copy stays. */
  frame: string | null;
  /** The page's script cannot run from its file. */
  needs: { kind: 'dev-server' | 'server'; script: string } | null;
}

export const isHtml = (path: string) => /\.html?$/i.test(path);

const q = (o: Record<string, string>) => '?' + new URLSearchParams(o).toString();

/** What the server says of this HTML file; never fails (no frame, nothing needed). */
export function htmlInfo(projectId: string, path: string, artifact?: string): Promise<HtmlInfo> {
  const ask = artifact ? q({ path: artifact }) : q({ project: projectId, path });
  return api<HtmlInfo>('/api/plugin/html' + ask).catch(() => ({ frame: null, needs: null }));
}

interface Where { projectId: string; path: string; artifact?: string }

export default function HtmlLayer({ box, info, where }: { box: RefObject<HTMLDivElement | null>; info: HtmlInfo; where: Where }) {
  const t = useText();
  const [dom, setDom] = useState<{ acts: HTMLElement | null; host: HTMLElement | null }>({ acts: null, host: null });
  const [failed, setFailed] = useState(false);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const apply = () => {
      const frame = el.querySelector<HTMLIFrameElement>('iframe:not([data-oframe])');
      let host: HTMLElement | null = null;
      if (frame) {
        const line = frame.previousElementSibling as HTMLElement | null;
        if (line?.tagName === 'P' && line.dataset.ohint == null) line.dataset.ohint = '';
        host = frame.parentElement;
        if (host && host.dataset.ohost == null) host.dataset.ohost = '';
        if (info.frame && frame.hasAttribute('srcdoc')) {
          // its copy is not drawn (the frame is left empty, out of sight); the file's own page is, beside it
          frame.removeAttribute('srcdoc');
          frame.dataset.oswap = '';
        }
      }
      const acts = el.querySelector<HTMLElement>(':scope > div > div:first-child > div:last-child');
      setDom((d) => (d.acts === acts && d.host === host ? d : { acts, host }));
    };
    apply();
    const mo = new MutationObserver(apply);
    // a new frame (Rendered after Source), or the viewer writing its copy back over the address
    mo.observe(el, { subtree: true, childList: true, attributes: true, attributeFilter: ['srcdoc'] });
    return () => mo.disconnect();
  }, [box, info]);

  useEffect(() => {
    if (!failed) return;
    const timer = setTimeout(() => setFailed(false), 4000);
    return () => clearTimeout(timer);
  }, [failed]);

  const openInBrowser = useCallback(() => {
    setFailed(false);
    const body = where.artifact ? { path: where.artifact } : { project: where.projectId, path: where.path };
    void api('/api/plugin/html/open', { method: 'POST', body: JSON.stringify(body) }).catch(() => setFailed(true));
  }, [where]);

  const source = useCallback(() => {
    // the viewer's own Source (the toggle's button that is not pressed)
    box.current?.querySelector<HTMLButtonElement>(':scope > div > div:first-child button[aria-pressed="false"]')?.click();
  }, [box]);

  return (
    <>
      {dom.acts && createPortal(
        <>
          <button type="button" onClick={openInBrowser} data-testid="html-browser"
            className="flex items-center gap-1 shrink-0 whitespace-nowrap text-xs text-secondary hover:text-primary transition-colors">
            <Globe size={14} aria-hidden />{t('file.html.browser')}
          </button>
          {dom.host && (
            <span className="ofsafe" data-testid="html-sandbox" data-tt={t('file.html.sandbox')} aria-label={t('file.html.sandbox')} tabIndex={0}>
              <ShieldCheck size={14} aria-hidden />
            </span>
          )}
        </>,
        dom.acts,
      )}
      {dom.host && info.frame && createPortal(
        // The same sandbox the app's viewer sets, at the file's own address. A new frame rather than the app's one
        // re-pointed: a frame that began as a copy (srcdoc) does not draw a page loaded into it later (Chrome).
        <iframe key={info.frame} src={info.frame} sandbox="allow-scripts" referrerPolicy="no-referrer"
          className="oframe" data-oframe="" data-testid="html-frame" title={where.path.split('/').pop()} />,
        dom.host,
      )}
      {dom.host && info.needs && createPortal(
        <div className="ofnote" data-testid="html-note" data-kind={info.needs.kind} role="status">
          <Server size={22} strokeWidth={1.6} aria-hidden />
          <p className="ofnote-t">{t(info.needs.kind === 'dev-server' ? 'file.html.devServer' : 'file.html.server')}</p>
          <code className="ofnote-s" title={info.needs.script}>{info.needs.script}</code>
          <div className="ofnote-a">
            <button type="button" onClick={source}>{t('file.html.source')}</button>
            <button type="button" onClick={openInBrowser}>{t('file.html.browser')}</button>
          </div>
        </div>,
        dom.host,
      )}
      {failed && (
        <div role="status" className="absolute bottom-3 left-3 right-3 px-3 py-2 bg-error/10 border border-error/30 rounded-md">
          <p className="text-xs text-error">{t('file.html.openFailed')}</p>
        </div>
      )}
    </>
  );
}
