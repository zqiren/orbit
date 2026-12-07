// SPDX-License-Identifier: GPL-3.0-or-later
//
// Setup: two steps, Agents then Projects, modelled on the app's wizard
// (SetupWizard). No key step and no accounts step: the plugin has no model.
// The history scan starts when setup opens (it feeds the counts). On the
// first run (``orbital view`` with nothing set up opens /setup?first=1) the
// Projects step is passed over when nothing is found; opened by the person
// (``orbital setup``, or Import projects on the front page) it always shows,
// so Add a folder can be reached. Finishing (Import, Skip, or nothing to
// import on the first run) tells the app's wizard it is done and lands on
// the front page.

import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { api } from '@vendor/config';
import { useOnboardingScan } from '@vendor/hooks/useOnboardingScan';
import { hasImportables, NO_CHOICES, type ImportChoices } from '@vendor/utils/onboarding';
import { navigate } from '../shared/navigate';
import { useText } from '../shared/useText';
import AgentsStep from './AgentsStep';
import ProjectsStep from './ProjectsStep';
import WizardCard, { type Step } from './WizardCard';
import type { SetupState } from './api';

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));
const isFirstRun = () => new URLSearchParams(window.location.search).has('first');

export default function SetupApp() {
  const t = useText();
  const scan = useOnboardingScan();
  const [state, setState] = useState<SetupState | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [step, setStep] = useState<Step>('agents');
  const [ticks, setTicks] = useState<Record<string, boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Held here so Back to Agents and forward again keeps the user's choices.
  const choices = useState<ImportChoices>(NO_CHOICES);
  const [added, setAdded] = useState<string[]>([]);
  const finishing = useRef(false);
  const [firstRun] = useState(isFirstRun);

  useEffect(() => {
    let cancelled = false;
    setLoadFailed(false);
    api<SetupState>('/api/plugin/setup')
      .then((s) => { if (!cancelled) setState(s); })
      .catch(() => { if (!cancelled) setLoadFailed(true); });
    return () => { cancelled = true; };
  }, [attempt]);

  const shown = (state?.agents ?? []).filter((a) => a.installed);
  const checked = (slug: string) => ticks[slug] ?? !(state?.hidden ?? []).includes(slug);
  const checkedCount = shown.filter((a) => checked(a.slug)).length;
  const nothingToImport = added.length === 0 && scan.settled
    && (scan.error || !scan.importable || !hasImportables(scan.importable));

  const finish = useCallback(async () => {
    if (finishing.current) return;
    finishing.current = true;
    try {
      await api('/api/plugin/setup/finish', { method: 'POST' });
    } catch {
      finishing.current = false;
      setError(t('wizard.skipKey.failed'));
      return;
    }
    navigate('/');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleContinue = async () => {
    if (!state) return;
    setSaving(true);
    setError(null);
    let changed = false;
    try {
      const unticked = shown.filter((a) => !checked(a.slug)).map((a) => a.slug);
      const res = await api<{ hidden: string[] }>('/api/plugin/setup/agents', {
        method: 'POST',
        body: JSON.stringify({ unticked }),
      });
      changed = !sameSet(res.hidden, state.hidden);
      setState({ ...state, hidden: res.hidden });
    } catch {
      setError(t('wizard.skipKey.failed'));
      setSaving(false);
      return;
    }
    setSaving(false);
    // A hidden agent's conversations leave the list: read it again.
    if (changed) scan.retry();
    if (firstRun && nothingToImport && !changed) void finish();
    else setStep('projects');
  };

  // On the first run the scan can finish empty after the user reached the
  // Projects step.
  useEffect(() => {
    if (firstRun && step === 'projects' && nothingToImport && !scan.error) void finish();
  }, [firstRun, step, nothingToImport, scan.error, finish]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-8">
      <div className="w-full max-w-xl">
        {step === 'agents' && (
          <WizardCard step="agents" title={t('wizard.welcome')}>
            {loadFailed ? (
              <div className="text-sm text-error" role="alert" data-testid="setup-load-failed">
                {t('plugin.loadFailed')}{' '}
                <button type="button" onClick={() => setAttempt((a) => a + 1)} className="underline hover:no-underline">
                  {t('importProjects.retry')}
                </button>
              </div>
            ) : state === null ? (
              <div className="inline-flex items-center gap-2 text-sm text-secondary" data-testid="setup-agents-loading">
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                {t('wizard.agents.loading')}
              </div>
            ) : (
              <AgentsStep
                agents={shown}
                history={scan.history}
                ticks={Object.fromEntries(shown.map((a) => [a.slug, checked(a.slug)]))}
                onToggle={(slug, c) => setTicks((prev) => ({ ...prev, [slug]: c }))}
                locked={saving}
              />
            )}
            <div className="mt-6 flex flex-col items-end">
              <button
                type="button"
                onClick={handleContinue}
                disabled={state === null || saving}
                data-testid="setup-agents-continue"
                className="inline-flex items-center gap-2 rounded-lg bg-accent px-5 py-2.5 text-sm font-medium text-white transition-all duration-150 hover:bg-accent/90 disabled:opacity-50"
              >
                {saving && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {checkedCount === 0
                  ? t('wizard.agents.continueNone')
                  : t(checkedCount === 1 ? 'wizard.agents.continue.one' : 'wizard.agents.continue.other', { n: checkedCount })}
              </button>
              {error && <p className="mt-2 text-xs text-error" role="alert" data-testid="setup-error">{error}</p>}
            </div>
          </WizardCard>
        )}
        {step === 'projects' && (
          <>
            <ProjectsStep
              scan={scan}
              choices={choices}
              added={added}
              setAdded={setAdded}
              onBack={() => setStep('agents')}
              onDone={() => { void finish(); }}
            />
            {error && <p className="mt-2 text-right text-xs text-error" role="alert" data-testid="setup-error">{error}</p>}
          </>
        )}
      </div>
    </div>
  );
}
