// SPDX-License-Identifier: GPL-3.0-or-later
//
// Step 2: the app's own Projects step (ImportProjectsStep and its hook, from
// vendor/web, unedited), plus the one thing it lacks: Add a folder, for a
// folder the scan did not offer (the app's noise rule drops sessions Orbital
// itself started, so some real projects never appear). An added folder joins
// the list at the top, ticked, and is imported with the ticked ones.

import { useState, type Dispatch, type SetStateAction } from 'react';
import { FolderPlus } from 'lucide-react';
import ImportProjectsStep from '@vendor/components/ImportProjectsStep';
import FolderBrowserPanel from '@vendor/components/FolderBrowserPanel';
import type { OnboardingScan } from '@vendor/hooks/useOnboardingScan';
import { folderKey, type ImportCandidate, type ImportChoices } from '@vendor/utils/onboarding';
import { useText } from '../shared/useText';
import WizardCard from './WizardCard';

const trimSlash = (p: string) => (p.length > 1 ? p.replace(/[\\/]+$/, '') : p);
const basename = (p: string) => trimSlash(p).split(/[\\/]/).pop() || p;

function addedRow(path: string): ImportCandidate {
  return {
    source: 'folder', name: basename(path), path, session_count: 0, last_activity: null,
    already_imported: false, kind: 'folder', minor: false, is_git: false, by_agent: {}, notes: {},
  };
}

/** The scan as the step sees it: the folders the user added first, unless
 *  the scan already lists them. */
export function withAdded(scan: OnboardingScan, added: string[]): OnboardingScan {
  if (added.length === 0) return scan;
  const data = scan.importable;
  const listed = new Set((data?.candidates ?? []).map((c) => trimSlash(c.path)));
  const extra = added.filter((p) => !listed.has(trimSlash(p))).map(addedRow);
  return {
    ...scan,
    importable: data
      ? { ...data, candidates: [...extra, ...data.candidates] }
      : { status: 'scanning', candidates: extra, groups: [] },
  };
}

export default function ProjectsStep({ scan, choices, added, setAdded, onBack, onDone }: {
  scan: OnboardingScan;
  choices: [ImportChoices, Dispatch<SetStateAction<ImportChoices>>];
  added: string[];
  setAdded: Dispatch<SetStateAction<string[]>>;
  onBack: () => void;
  onDone: () => void;
}) {
  const t = useText();
  const [browsing, setBrowsing] = useState(false);
  const [, setChoices] = choices;

  const add = (path: string) => {
    setBrowsing(false);
    const listed = (scan.importable?.candidates ?? []).find((c) => trimSlash(c.path) === trimSlash(path));
    const key = folderKey(listed ? listed.path : path);
    if (!listed) setAdded((prev) => (prev.includes(path) ? prev : [path, ...prev]));
    // Ticked even after the user started choosing (late rows come unticked).
    setChoices((prev) => ({ ...prev, ticks: { ...prev.ticks, [key]: true } }));
  };

  const action = (
    <button
      type="button"
      onClick={() => setBrowsing((v) => !v)}
      aria-expanded={browsing}
      data-testid="setup-add-folder"
      className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-accent transition-all duration-150 hover:text-accent/80 max-md:min-h-[44px]"
    >
      <FolderPlus className="h-3.5 w-3.5" aria-hidden="true" />
      {t('plugin.addFolder')}
    </button>
  );

  return (
    <WizardCard step="projects" title={t('importProjects.title')} action={action}>
      {browsing && (
        <div className="mb-5 overflow-hidden rounded-lg border border-border" data-testid="setup-add-browser">
          <FolderBrowserPanel compact onSelect={add} />
        </div>
      )}
      <ImportProjectsStep
        scan={withAdded(scan, added)}
        choices={choices}
        onBack={onBack}
        onSkip={onDone}
        onImported={() => onDone()}
      />
    </WizardCard>
  );
}
