// SPDX-License-Identifier: GPL-3.0-or-later
//
// The memory files as Markdown, read (editing stays plain text). The same
// renderer the session and You pages use (react-markdown with GFM, already
// in the tree), loaded on first use (Reader lazy-imports this file), so the
// reader's first paint never waits for it.
//
// Two shapes. `Markdown` is the Goals file, whole. `Inline` is one line of an
// entry (its bullet text, a detail line, a section's title): only inline
// Markdown (code, bold, emphasis, strikethrough, links), never a block. A
// line that would start a block (`# `, `> `, `- `, `1. `, a fence, a rule, a
// link definition `[x]: …`, a footnote `[^1]: …`) has that first mark
// escaped, so it is shown as the text it is, never turned into a heading or
// a list, and never dropped (a link definition would otherwise vanish).
//
// Safe by construction: react-markdown builds React elements from the
// Markdown tree and drops raw HTML (no rehype-raw), so nothing in the file is
// parsed as HTML or runs; HTML comments (the app's `<!-- orbital:… -->`
// markers) are hidden, as the app's file preview hides them. Links: only
// http(s) is live (a new window) and mailto:; everything else, `#…` included
// (it would move the dashboard's own address) and `javascript:`, is inert
// text with its target as the title. Images load only from the page's own
// origin or data: (the page's content security policy). Single tildes are
// text (`10~20` is a range, not a strikethrough); `~~x~~` strikes.

import { memo, type ReactNode } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';

interface MdNode { type: string; value?: string; children?: MdNode[] }
const COMMENT = /<!--[\s\S]*?-->/g;

function remarkHideHtmlComments() {
  const prune = (node: MdNode) => {
    if (!node.children) return;
    node.children = node.children.filter((child) => {
      if (child.type !== 'html') { prune(child); return true; }
      child.value = (child.value ?? '').replace(COMMENT, '');
      return child.value.trim() !== '';
    });
  };
  return prune;
}

const gfm: [typeof remarkGfm, { singleTilde: boolean }] = [remarkGfm, { singleTilde: false }];
const plugins = [gfm, remarkHideHtmlComments];

function link({ href, children }: { href?: string; children?: ReactNode }) {
  if (href && /^https?:\/\//i.test(href)) return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
  if (href && href.toLowerCase().startsWith('mailto:')) return <a href={href}>{children}</a>;
  return <span className="inert" title={href}>{children}</span>;
}

const components: Components = { a: link };

export default function Markdown({ text }: { text: string }) {
  return (
    <div className="md" data-testid="goals-md">
      <ReactMarkdown remarkPlugins={plugins} components={components}>{text}</ReactMarkdown>
    </div>
  );
}

// ---------------------------------------------------------------- one line

/** What would open a block at the start of a line: its first character is escaped. */
const BLOCK_START = /^(?:#{1,6}(?:\s|$)|>|[-+*](?:\s|$)|\d{1,9}[.)](?:\s|$)|`{3,}|~{3,}|(?:[-*_]\s*){3,}$|\[\^?[^\]]*\]:|=+\s*$|\|)/;

// CommonMark's rule for where `**` may open or close fails beside full-width punctuation with no space
// ("…结论。**后面", "说**「…」**"), the common case in Chinese, leaving the marks as text. A zero-width
// space between the mark and the punctuation lets it open or close as meant; nothing visible changes.
const CJK_PUNCT = '\u3000-\u303f\uff00-\uffef\u2018-\u201f\u2026\u2014';
const CLOSE_AFTER_PUNCT = new RegExp(`([${CJK_PUNCT}])(\\*\\*|__)(?=[\\p{L}\\p{N}])`, 'gu');
const OPEN_BEFORE_PUNCT = new RegExp(`([\\p{L}\\p{N}])(\\*\\*|__)(?=[${CJK_PUNCT}])`, 'gu');
const cjkFlank = (s: string) => (/[\u3000-\u303f\uff00-\uffef]/.test(s) && /\*\*|__/.test(s)
  ? s.replace(CLOSE_AFTER_PUNCT, '$1\u200b$2').replace(OPEN_BEFORE_PUNCT, '$1$2\u200b') : s);

export function guardLine(s: string): string {
  const t = cjkFlank(s.replace(/^\s+/, ''));
  if (!BLOCK_START.test(t)) return t;
  const m = /^\d{1,9}/.exec(t);
  return m ? `${m[0]}\\${t.slice(m[0].length)}` : `\\${t}`;
}

const keep = ({ children }: { children?: ReactNode }) => <>{children}</>;
// Anything block-level that still got through is drawn as its text, inline.
const flat = ({ children }: { children?: ReactNode }) => <span>{children}</span>;
const inlineComponents: Components = {
  a: link, p: keep,
  h1: flat, h2: flat, h3: flat, h4: flat, h5: flat, h6: flat, ul: flat, ol: flat, li: flat, blockquote: flat,
  pre: flat, table: flat, thead: flat, tbody: flat, tr: flat, th: flat, td: flat, hr: () => null,
  img: ({ alt, src }) => <span className="inert" title={typeof src === 'string' ? src : undefined}>{alt}</span>,
};

/** One line of an entry as inline Markdown. Memoised on its text: a re-render of the file re-parses nothing. */
export const Inline = memo(function Inline({ text }: { text: string }) {
  return <ReactMarkdown remarkPlugins={plugins} components={inlineComponents}>{guardLine(text)}</ReactMarkdown>;
});
