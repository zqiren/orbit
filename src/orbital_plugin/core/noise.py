# SPDX-License-Identifier: GPL-3.0-or-later
"""A short Chinese session is not a test prompt.

The app's noise rule (``agent_os/onboarding/history.py`` ``is_noise``) drops a
session of two turns or fewer when its first and last messages read as a
one-word probe (``is_probe_text``). That function counts words by spaces, so
any text with no space is one word: ``帮我给这个库加一个命令行工具，并写测试`` is
dropped like ``PING``. The scan, the setup list, the import and the
dashboard all use the rule, so such a session never shows anywhere.

The vendored file stays byte-identical to the app (``tools/sync_from_app.py``),
so the fix lives here: :func:`is_probe_text` reads a text with no space but
three or more CJK characters as a sentence, and otherwise asks the app's own
function. It is put in place of the app's in that one module when this
module is imported (``install``); ``is_noise`` looks the name up at call
time, so every caller (``analyze``, ``left_off``, the first read) gets it.
The same change belongs in the app (``docs/build/day-one-install-report.md``);
once the app has it, this module and its imports come out.
"""

from __future__ import annotations

from agent_os.onboarding import history as _history

# The app's function, kept for every text this rule does not decide.
APP_IS_PROBE_TEXT = getattr(_history, "_app_is_probe_text", _history.is_probe_text)


# A text with no space and at least this many CJK characters is a sentence,
# not a one-word probe ("继续" and "你好" still are).
CJK_SENTENCE = 3


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3040 <= o <= 0x30FF
            or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FFFF)


def is_probe_text(text: str | None) -> bool:
    """The app's rule, except that a text the app would call one word because
    it has no space, holding ``CJK_SENTENCE`` or more CJK characters, is a
    sentence and not a probe."""
    if text:
        t = text.strip()
        if len(t.split()) <= 1 and sum(1 for ch in t if _is_cjk(ch)) >= CJK_SENTENCE:
            return False
    return APP_IS_PROBE_TEXT(text)


def install() -> None:
    """Put :func:`is_probe_text` in place of the app's (once; idempotent)."""
    if _history.is_probe_text is not is_probe_text:
        _history._app_is_probe_text = APP_IS_PROBE_TEXT
        _history.is_probe_text = is_probe_text


install()
