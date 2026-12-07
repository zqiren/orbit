// SPDX-License-Identifier: GPL-3.0-or-later
//
// The project page's Files tab: the app's own Files tab (FileExplorer, tree
// plus preview), unedited, from ../vendor/web/src. Everything here is around
// it, never inside it:
//
// - the open file is reported to the page (`onOpenPath`) and can be set by it
//   (`initialPath`), through FileExplorer's own two props;
// - a relative link in a Markdown file opens that file in the tree (the app's
//   preview does this when an opener is provided; its Files tab provides none);
// - saves are reported with their Undo id (`onSaved`, see saves.ts), and after
//   an Undo the open file is read again.
//
// Upload is not offered (the app shows it only through its phone relay) and
// version history is answered "unavailable" by the server, which the viewer
// hides. Reveal in Finder is the app's own and works on this machine.
//
// Size: the component fills its parent (`h-full`); give the parent a height.

import { useCallback, useEffect, useState } from 'react';
import FileExplorer from '@vendor/components/FileExplorer';
import { OpenPathContext } from '@vendor/components/filePreviewContext';
import { watchSaves, watchUndos, type FileSave } from './saves';

export interface ProjectFilesProps {
  /** The setup's project id (the one in `/api/v2/projects/{id}/files`). */
  projectId: string;
  /** A file to open on mount, relative to the project folder; its folders are
   *  expanded. Setting it later opens that file. */
  initialPath?: string;
  /** Told the relative path of every file the user opens here (a click in the
   *  tree or a link in a Markdown file). */
  onOpenPath?: (path: string) => void;
  /** Told after every save made here, with the id Undo needs (saves.ts:
   *  `undoSave(save)`). */
  onSaved?: (save: FileSave) => void;
}

export default function ProjectFiles({ projectId, initialPath, onOpenPath, onSaved }: ProjectFilesProps) {
  // The path FileExplorer is asked to show. It reveals a path once per value
  // and ignores the one it already shows, so this follows every open.
  const [open, setOpen] = useState<string | undefined>(initialPath);
  // A remount after an Undo, so the open file is read again from disk.
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    setOpen(initialPath);
  }, [initialPath]);

  const handleSelect = useCallback(
    (path: string) => {
      setOpen(path);
      onOpenPath?.(path);
    },
    [onOpenPath],
  );

  useEffect(() => {
    if (!onSaved) return;
    return watchSaves((save) => {
      if (save.projectId === projectId) onSaved(save);
    });
  }, [projectId, onSaved]);

  useEffect(
    () =>
      watchUndos((save) => {
        if (save.projectId !== projectId) return;
        setOpen((current) => current ?? save.path);
        setGeneration((n) => n + 1);
      }),
    [projectId],
  );

  return (
    <OpenPathContext.Provider value={handleSelect}>
      <div className="h-full min-h-0">
        <FileExplorer
          key={`${projectId}:${generation}`}
          projectId={projectId}
          initialPath={open}
          onSelectFile={handleSelect}
        />
      </div>
    </OpenPathContext.Provider>
  );
}
