// SPDX-License-Identifier: GPL-3.0-or-later
//
// An instruction file, rendered as the prototype's `.md` (still 43). Loaded
// on first use (YouPage lazy-imports it), so the You page itself does not
// carry the Markdown renderer. HTML comments (the app's `<!-- orbital:… -->`
// markers) are hidden, as the app's file preview hides them (spec 088): a
// comment inside code stays. Links: http(s) opens a new tab, `#` and mailto
// stay; anything else is inert text with its target as the title.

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

const components: Components = {
  a({ href, children }) {
    if (href && /^(?:https?:)?\/\//i.test(href)) return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
    if (href && (href.startsWith('#') || href.toLowerCase().startsWith('mailto:'))) return <a href={href}>{children}</a>;
    return <span title={href}>{children}</span>;
  },
};

export default function Markdown({ text }: { text: string }) {
  return (
    <div className="md" data-testid="you-md">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkHideHtmlComments]} components={components}>{text}</ReactMarkdown>
    </div>
  );
}
