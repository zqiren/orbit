// SPDX-License-Identifier: GPL-3.0-or-later
//
// The app's file viewer, for the project page (ProjectFiles: the Files tab)
// and the file page (FileView: one file). See docs/build/pages-viewer-report.md.
//
// Import from here. The viewer is loaded on first use, in its own chunk (about
// 400 kB before compression: the Markdown renderer, the app's types and
// strings for the viewer, the history and annotation code it imports), so a
// page that never shows a file does not pay for it. Each document previewer
// (PDF, Word, Excel/CSV) is a further chunk, loaded when such a file is opened.
// Until the chunk arrives the component renders nothing.

import { lazy, Suspense, useEffect, useState } from 'react';
import type { ProjectFilesProps } from './ProjectFiles';
import type { FileViewProps } from './FileView';

export type { ProjectFilesProps, FileViewProps };
export { undoSave, type FileSave, type UndoResult } from './saves';

const ProjectFilesChunk = lazy(() => import('./ProjectFiles'));

// FileView is not drawn through `lazy` and Suspense: a boundary that suspended waits out React's throttle before it
// shows what arrived (React 19's FALLBACK_THROTTLE_MS, 300 ms after its fallback showed), which the file page paid on
// most opens (docs/build/html-artifact-report.md). The file page asks for the chunk as it opens (`preloadFileView`),
// beside its own data; FileView draws nothing until the module is in, then draws it (a state update, no throttle).
type FileViewModule = typeof import('./FileView');
let fileViewModule: FileViewModule | null = null;
let fileViewLoad: Promise<FileViewModule> | null = null;
const loadFileView = () =>
  (fileViewLoad ??= import('./FileView').then((m) => (fileViewModule = m)).catch((e) => {
    fileViewLoad = null;
    throw e;
  }));
export function preloadFileView(): void {
  void loadFileView().catch(() => {});
}

export function ProjectFiles(props: ProjectFilesProps) {
  return (
    <Suspense fallback={null}>
      <ProjectFilesChunk {...props} />
    </Suspense>
  );
}

export function FileView(props: FileViewProps) {
  const [mod, setMod] = useState(fileViewModule);
  useEffect(() => {
    if (mod) return;
    let gone = false;
    loadFileView().then((m) => { if (!gone) setMod(m); }, () => {});
    return () => { gone = true; };
  }, [mod]);
  const Loaded = mod?.default;
  return Loaded ? <Loaded {...props} /> : null;
}
