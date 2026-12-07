# SPDX-License-Identifier: GPL-3.0-or-later
"""Putting a stray hidden line back under its bullet.

A DECISIONS or LESSONS entry is a bullet, its hidden ``<!--mem …-->`` line
directly under it, then optional indented detail. An agent that adds a
detail line right under the bullet, above the hidden line, leaves a shape
the app's write rules do not read as the same entry: ``normalise`` drops the
hidden line, ``stamp`` gives the bullet a fresh id, and ``conserve_ids``
puts the old block back, so every later write adds another copy (or, when
the id still matches the wording, re-dates the entry and drops its ``by``
and ``session`` marks).

``reattach_hidden_lines`` moves that one line back up, before the app's
rules see the text. PROJECT_STATE is not touched (``KEYS``): its lines are
reconciled by their words, not by the hidden line's place.
"""

from __future__ import annotations

from agent_os.agent import state_blocks

# The files the repair applies to, by the app's keys.
KEYS = ("decisions", "lessons")


def reattach_hidden_lines(text: str | None) -> str | None:
    """``text`` with, in each entry block (as the app's ``state_blocks.parse``
    sees it) that has exactly one ``<!--mem …-->`` comment, sitting alone on a
    line that is not the one directly under the bullet, that line moved up
    to sit directly under the bullet. Every other byte stays as it was; a
    block with no hidden line, several, or one that spans lines or shares
    its line with text is left alone. Running it twice changes nothing."""
    if not text or "<!--" not in text:
        return text
    lines, blocks = state_blocks.parse(text)
    changed = False
    for b in blocks:
        block = b.lines
        if len(list(state_blocks._COMMENT_RE.finditer("\n".join(block)))) != 1:
            continue
        alone = [k for k, ln in enumerate(block)
                 if ln.strip() and state_blocks._COMMENT_RE.fullmatch(ln.strip())]
        if len(alone) != 1 or alone[0] <= 1:
            continue
        k = alone[0]
        # Same number of lines: the other blocks' places do not move.
        lines[b.start:b.end + 1] = [block[0], block[k], *block[1:k], *block[k + 1:]]
        changed = True
    return "\n".join(lines) if changed else text
