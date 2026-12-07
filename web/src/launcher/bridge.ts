// SPDX-License-Identifier: GPL-3.0-or-later
//
// The panel and the launcher's window (launcher.py, core/hostos/macos_launcher.py). What the page asks:
//   {do: 'ready'}                 the page is drawn and takes Esc itself
//   {do: 'close', pulse?: '1', front?}
//                                 close the panel (pulse: something was started, the mark says so; front: the
//                                 application the start opened, which the launcher then brings to the front)
//   {do: 'dashboard', page?}      the dashboard in front, at an address ('/' or '/#…')
//   {do: 'size', h}               the panel's height, in points, when it changes
//   {do: 'drag', x, y}            a press on the top bar's empty part, at the pointer's screen point: the window
//                                 moves the panel and the mark with the pointer until the release
//   {do: 'count'}                 sessions were marked read: the launcher reads the count on its mark again now
// What the window tells the page: window.orbitPanel.opened() and .closed().
// Outside the window (the scratch harness, a browser) there is no bridge: what would be sent is kept in
// window.__launcher.sent, and every start and reveal is a dry run.

type Msg = { do: 'ready' } | { do: 'close'; pulse?: string; front?: string } | { do: 'dashboard'; page?: string } | { do: 'size'; h: string }
  | { do: 'drag'; x: string; y: string } | { do: 'count' };

interface Handler { postMessage: (m: Msg) => void }
const handler = (): Handler | null =>
  ((window as unknown as { webkit?: { messageHandlers?: { orbit?: Handler } } }).webkit?.messageHandlers?.orbit) ?? null;

/** Inside the launcher's window. */
export const inShell = (): boolean => handler() != null;

export interface Record_ { sent: Msg[]; actions: unknown[] }
export const log: Record_ = { sent: [], actions: [] };
(window as unknown as { __launcher: Record_ }).__launcher = log;

export function send(m: Msg): void {
  const h = handler();
  if (h) h.postMessage(m);
  else log.sent.push(m);
}
