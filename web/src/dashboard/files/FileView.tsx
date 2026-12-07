// SPDX-License-Identifier: GPL-3.0-or-later
//
// One file, no tree: the app's own preview (FilePreview), unedited, from
// ../vendor/web/src, fed the way the app's Files tab feeds it. The same
// header (name, Copy, Download, Edit for Markdown, Reveal in Finder), the
// same previewers, the same strings.
//
// What this file does that the app's Files tab does itself: read the file
// (the same address and the same `document_preview=1` opt-in), save a
// Markdown edit (the same address, through saves.ts so the Undo id is read),
// and re-read after an Undo. Version history is not passed: the server
// answers it "unavailable" and the preview renders as it does without it.
//
// Size: the component fills its parent (`h-full`); give the parent a height.
//
// `artifact` (an absolute path) reads an artifact outside any project folder
// through the plugin's own route instead (GET /api/plugin/artifact/content:
// only a file the index lists as an artifact), read only: no Edit, no
// Reveal, links inert.
//
// An HTML file: its page, at its own address for an artifact, the note for a
// page that needs its server, Open in browser and the sandbox's sign, from
// outside the viewer (HtmlLayer.tsx).

import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '@vendor/config';
import FilePreview from '@vendor/components/FilePreview';
import { OpenPathContext } from '@vendor/components/filePreviewContext';
import { fileContentPath, revealPath } from '@vendor/hooks/useFiles';
import { canRevealInFileManager } from '@vendor/utils/clientPlatform';
import { useT } from '@vendor/i18n/useT';
import type { FileContent } from '@vendor/types';
import { artifactContentPath } from '../../shared/client';
import { saveFile, watchUndos, type FileSave } from './saves';
import HtmlLayer, { htmlInfo, isHtml, type HtmlInfo } from './HtmlLayer';

export interface FileViewProps {
  /** The setup's project id (the one in `/api/v2/projects/{id}/files`). */
  projectId: string;
  /** The file, relative to the project folder. */
  path: string;
  /** Told after every save made here, with the id Undo needs (saves.ts:
   *  `undoSave(save)`). */
  onSaved?: (save: FileSave) => void;
  /** A relative link in a Markdown file was clicked: the project-relative
   *  path it names. Without it such links stay inert, as in the app. */
  onOpenPath?: (path: string) => void;
  /** Read this artifact by its absolute path instead, read only (`projectId` and `path` are then not used to read). */
  artifact?: string;
}

export default function FileView({ projectId, path, onSaved, onOpenPath, artifact }: FileViewProps) {
  const [content, setContent] = useState<{ path: string; file: FileContent | null; html: HtmlInfo | null } | null>(null);
  const [reads, setReads] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    // An HTML file: where its page runs is asked beside its content, and the viewer is drawn once both are in, so
    // its frame loads once (HtmlLayer.tsx).
    const html = isHtml(artifact ?? path) ? htmlInfo(projectId, path, artifact) : Promise.resolve(null);
    const file = api<FileContent>(artifact ? artifactContentPath(artifact) : fileContentPath(projectId, path)).catch(() => null);
    void Promise.all([file, html]).then(([f, h]) => {
      if (!cancelled) setContent({ path, file: f, html: f?.type === 'html' ? h : null });
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, path, reads, artifact]);

  useEffect(
    () =>
      watchUndos((save) => {
        if (save.projectId === projectId && save.path === path) setReads((n) => n + 1);
      }),
    [projectId, path],
  );

  const handleSave = useCallback(
    async (filePath: string, text: string) => {
      const save = await saveFile(projectId, filePath, text);
      if (save) onSaved?.(save);
      return save !== null;
    },
    [projectId, onSaved],
  );

  const [revealFailed, setRevealFailed] = useState(false);
  useEffect(() => {
    if (!revealFailed) return;
    const timer = setTimeout(() => setRevealFailed(false), 4000);
    return () => clearTimeout(timer);
  }, [revealFailed]);
  const handleReveal = useCallback(
    (filePath: string) => {
      setRevealFailed(false);
      void revealPath(projectId, filePath).then((ok) => {
        if (!ok) setRevealFailed(true);
      });
    },
    [projectId],
  );

  // A re-read after Undo keeps the previous answer on screen until it arrives.
  const current = content?.path === path ? content : null;

  return (
    <OpenPathContext.Provider value={artifact ? null : onOpenPath ?? null}>
      <div ref={box} className="relative h-full min-h-0 overflow-y-auto">
        <FilePreview
          // A new instance after an Undo: the preview holds a just-saved
          // draft over the content it was given, which an Undo makes stale.
          key={reads}
          fileContent={current?.file ?? null}
          loading={current === null}
          selectedPath={path}
          onSave={artifact ? undefined : handleSave}
          onReveal={!artifact && canRevealInFileManager() ? handleReveal : undefined}
        />
        {current?.html && <HtmlLayer box={box} info={current.html} where={{ projectId, path, artifact }} />}
        {revealFailed && <RevealFailed />}
      </div>
    </OpenPathContext.Provider>
  );
}

function RevealFailed() {
  // The app's Files tab says this under its tree; there is no tree here.
  const t = useT();
  return (
    <div role="status" className="absolute bottom-3 left-3 right-3 px-3 py-2 bg-error/10 border border-error/30 rounded-md">
      <p className="text-xs text-error">{t('fileExplorer.revealFailed')}</p>
    </div>
  );
}
