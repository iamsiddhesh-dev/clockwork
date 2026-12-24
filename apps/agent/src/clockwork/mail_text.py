"""The words of a received email: what the client wrote this time, as text.

Takes a message as Gmail gives it (`format=full`). The plain part is used if
there is one, else the HTML with its tags taken out. The quoted copy of what
is being answered is dropped: the conversation already holds it, and with it
goes the opt-out link we put under every letter. Attachments are named as
present and never read.
"""

import base64
import re
from html.parser import HTMLParser

#: A model has 8,000 tokens a minute on the free tier; a longer email is cut.
MAX_CHARS = 6_000

_ORIGINAL = re.compile(r"^-{2,}\s*original message\s*-{2,}$", re.I)
_CHARSET = re.compile(r'charset="?([\w.:-]+)', re.I)


def body_of(message: dict) -> str:
    plain: list[str] = []
    html: list[str] = []
    attached = _walk(message.get("payload") or {}, plain, html)
    text = "\n".join(plain).strip() or _from_html("\n".join(html))
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")  # postgres cannot store one
    said = without_quote(text) or text.strip()
    if len(said) > MAX_CHARS:
        said = said[:MAX_CHARS].rstrip() + "\n[the rest of this email is in Gmail]"
    if attached:
        said = f"{said}\n[sent with an attachment, which Clockwork has not read]".strip()
    return said or "(an email with no text)"


def _walk(part: dict, plain: list[str], html: list[str]) -> bool:
    """Collect the text parts. True if something was attached."""
    if part.get("filename"):
        return True
    kind = (part.get("mimeType") or "").lower()
    data = (part.get("body") or {}).get("data")
    if data and kind in ("text/plain", "text/html"):
        (plain if kind == "text/plain" else html).append(_decode(data, part))
    # Every part is walked, so none is skipped for an attachment before it.
    return any([_walk(inner, plain, html) for inner in part.get("parts") or []])


def _decode(data: str, part: dict) -> str:
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    headers = {h["name"].lower(): h["value"] for h in part.get("headers") or []}
    named = _CHARSET.search(headers.get("content-type", ""))
    try:
        text = raw.decode(named[1] if named else "utf-8", errors="replace")
    except (LookupError, ValueError):  # a charset python does not know, or not one for text
        text = raw.decode("utf-8", errors="replace")
    # Some charsets can spell half a character, which nothing can store.
    return text.encode("utf-8", errors="replace").decode()


def without_quote(text: str) -> str:
    """`text` less the copy of the earlier message under it. Answers written
    between quoted lines are kept, with the lines they answer."""
    lines = text.split("\n")
    for at, line in enumerate(lines):
        stripped = line.strip()
        if _ORIGINAL.match(stripped) or (
            stripped.startswith("From:")
            and any(later.startswith("Sent:") for later in lines[at + 1 : at + 4])
        ):
            lines = lines[:at]
            break
        # "On <date> <name> wrote:", which Gmail may wrap onto a second line.
        if stripped.startswith("On "):
            for end in (at, at + 1):
                if end < len(lines) and lines[end].rstrip().endswith("wrote:"):
                    rest = lines[end + 1 :]
                    if all(not r.strip() or r.startswith(">") for r in rest):
                        return "\n".join(lines[:at]).strip()
    while lines and (not lines[-1].strip() or lines[-1].startswith(">")):
        lines.pop()
    return "\n".join(lines).strip()


class _Text(HTMLParser):
    _HIDDEN = {"script", "style", "head", "title", "blockquote"}
    _BREAKS = {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._HIDDEN:
            self._hidden += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self._hidden = max(0, self._hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _from_html(html: str) -> str:
    reader = _Text()
    reader.feed(html)
    reader.close()
    text = "".join(reader.parts).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()
