// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's panel, its own page (web/launcher.html): what the launcher's window shows
// (src/orbital_plugin/launcher.py). Its language is the system's (?lang=), its theme the system's.

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './launcher.css';
import { inShell } from './bridge';
import Panel from './Panel';
import { pickLang, textFor, type LKey } from './strings';

const lang = pickLang(location.search, navigator.language);
document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
if (inShell()) document.documentElement.classList.add('shell');
const t = textFor(lang);
const days = [0, 1, 2, 3, 4, 5, 6].map((d) => t(`launcher.day.${d}` as LKey));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Panel t={t} days={days} />
  </StrictMode>,
);
