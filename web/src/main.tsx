// SPDX-License-Identifier: GPL-3.0-or-later
//
// /setup is setup; everything else is the dashboard, one page at a time, by
// the address's hash (shared/router.ts). Each page renders its own frame:
// the front page its own, every other page shared/PageFrame.tsx.

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import { LocaleProvider } from '@vendor/i18n/LocaleContext';
import { usePage } from './shared/navigate';
import { pageKey, useRoute } from './shared/router';
import SetupApp from './setup/SetupApp';
import FrontPage from './dashboard/front/FrontPage';
import ProjectPage from './dashboard/project/ProjectPage';
import MemoryPage from './dashboard/memory/MemoryPage';
import SessionPage from './dashboard/session/SessionPage';
import FilePage from './dashboard/file/FilePage';
import YouPage from './dashboard/you/YouPage';

function Dashboard() {
  const { route } = useRoute();
  // A page of its own for each project, memory file reader, session, file: keyed, so moving between two starts fresh.
  const key = pageKey(route);
  switch (route.page) {
    case 'front': return <FrontPage key={key} />;
    case 'project': return <ProjectPage key={key} route={route} />;
    case 'memory': return <MemoryPage key={key} route={route} />;
    case 'session': return <SessionPage key={key} route={route} />;
    case 'file': return <FilePage key={key} route={route} />;
    case 'you': return <YouPage key={key} route={route} />;
  }
}

function Root() {
  const page = usePage();
  return page === '/setup' ? <SetupApp /> : <Dashboard />;
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LocaleProvider>
      <Root />
    </LocaleProvider>
  </StrictMode>,
);
