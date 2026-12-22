"""The two marks a draft may carry: **bold** and `code`.

Models write them, and email shows no markdown, so a letter that uses them
goes out with a plain part that drops the marks and an HTML part that draws
them. The web app draws the same two (components/rich-text.tsx). Single
asterisks and underscores are left alone: they turn up in ordinary text.
"""

import re
from html import escape

#: `code`, or **bold** that hugs its words and does not start or end inside one.
_MARKS = re.compile(r"`([^`\n]+)`|(?<![\w*])\*\*(?=\S)(.+?)(?<=\S)\*\*(?![\w*])")


def has_marks(text: str) -> bool:
    return _MARKS.search(text) is not None


def plain(text: str) -> str:
    """The same words with the marks taken off."""
    return _MARKS.sub(lambda m: m[1] if m[1] is not None else plain(m[2]), text)


def html(text: str) -> str:
    """The text as HTML, its line breaks and indentation kept. Everything that
    is not one of the two marks is escaped: a client's words can end up here."""
    lines = []
    for line in text.split("\n"):
        indent = len(line) - len(line.lstrip(" "))
        lines.append("&nbsp;" * indent + _inline(line[indent:]))
    return "<br>\n".join(lines)


def _inline(text: str) -> str:
    out, at = [], 0
    for found in _MARKS.finditer(text):
        out.append(escape(text[at : found.start()]))
        if found[1] is not None:
            out.append(f"<code>{escape(found[1])}</code>")
        else:
            out.append(f"<strong>{_inline(found[2])}</strong>")
        at = found.end()
    out.append(escape(text[at:]))
    return "".join(out)
