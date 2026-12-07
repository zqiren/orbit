// SPDX-License-Identifier: GPL-3.0-or-later
//
// An agent's reply as Markdown, drawn by the app's own chat renderer
// (vendor/web/src/components/MarkdownContent.tsx, unedited: react-markdown
// with GFM, the packages the viewer builder added). It is safe by
// construction: react-markdown builds React elements from the Markdown tree
// and drops raw HTML (no rehype-raw), so nothing in a reply is ever parsed
// as HTML or runs; the app's anchor rule keeps only http(s), "#" and
// mailto: links live (external ones open in a new window), every other href
// is inert text. Images in a reply are fetched by the browser only from the
// page's own origin or data: (the page's content security policy).
//
// The renderer comes in its own chunk, loaded on first use; until it arrives
// the text is shown as it is, so the first paint never waits for it.

import { lazy, Suspense } from 'react';

const MarkdownContent = lazy(() => import('@vendor/components/MarkdownContent'));

export default function Markdown({ text }: { text: string }) {
  return (
    <Suspense fallback={<div className="plain">{text}</div>}>
      <MarkdownContent content={text} />
    </Suspense>
  );
}
