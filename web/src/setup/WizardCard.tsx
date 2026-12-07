// SPDX-License-Identifier: GPL-3.0-or-later
//
// The app's wizard card (SetupWizard WizardCard and StepIndicator), with the
// plugin's two steps and no intro line.

import type { ReactNode } from 'react';
import LocaleToggle from '../shared/LocaleToggle';
import { useText, type TextKey } from '../shared/useText';

export type Step = 'agents' | 'projects';

const STEPS: Array<[Step, TextKey]> = [
  ['agents', 'wizard.steps.agents'],
  ['projects', 'wizard.steps.projects'],
];

function StepIndicator({ current }: { current: Step }) {
  const t = useText();
  return (
    <ol className="mb-4 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-secondary" data-testid="setup-steps">
      {STEPS.map(([s, label], i) => (
        <li key={s} className="inline-flex items-center gap-2">
          {i > 0 && <span aria-hidden="true" className="text-secondary/50">·</span>}
          <span aria-current={s === current ? 'step' : undefined} className={s === current ? 'font-medium text-primary' : undefined}>
            <span className="font-mono">{i + 1}</span> {t(label)}
          </span>
        </li>
      ))}
    </ol>
  );
}

export default function WizardCard({ step, title, action, children }: {
  step: Step;
  title: string;
  /** Beside the language switch, in the header row. */
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="surface-float-static p-8 max-md:p-5">
      <StepIndicator current={step} />
      <div className="mb-6 flex items-start justify-between gap-4">
        <h1 className="min-w-0 text-2xl font-semibold text-primary">{title}</h1>
        <div className="flex shrink-0 items-center gap-3">
          {action}
          <LocaleToggle />
        </div>
      </div>
      {children}
    </div>
  );
}
