"""Markdown in a letter.

Models write it and email shows none of it, so a letter that has any goes out
with an HTML part and a plain part with the marks taken off. It is CommonMark
with tables and strikethrough, and a single newline is a line break.

A draft can carry words a stranger wrote, and a person approves what they can
see. So: HTML is shown as text, no image is loaded, and a link or an image
never hides where it goes -- the address is written out after it. Lines like
`[Price]: 800` are kept as written instead of being taken as link
definitions, which would drop them. The web app follows the same rules
(components/rich-text.tsx).
"""

from markdown_it import MarkdownIt
from markdown_it.token import Token

_MD = MarkdownIt("commonmark", {"html": False, "breaks": True})
_MD.enable(["table", "strikethrough"]).disable(["reference"])

#: Email programs ignore style sheets, so tables carry their own.
_STYLES = {
    "table_open": "border-collapse:collapse",
    "th_open": "border:1px solid #ccc;padding:4px 8px",
    "td_open": "border:1px solid #ccc;padding:4px 8px",
}
#: Tokens that carry words and no formatting.
_UNMARKED = {"paragraph_open", "paragraph_close", "inline", "text", "softbreak", "hardbreak"}


def has_markdown(text: str) -> bool:
    return any(
        t.type not in _UNMARKED
        for token in _parse(text)
        for t in (token, *(token.children or []))
    )


def html(text: str) -> str:
    return _MD.renderer.render(_parse(text), _MD.options, {})


def _words(content: str) -> Token:
    token = Token("text", "", 0)
    token.content = content
    return token


def _parse(text: str) -> list[Token]:
    tokens = _MD.parse(text)
    for token in tokens:
        if token.type in _STYLES:
            aligned = token.attrGet("style")
            token.attrSet("style", ";".join(filter(None, [str(aligned or ""), _STYLES[token.type]])))
        if token.children:
            token.children = _shown(token.children)
    return tokens


def _shown(children: list[Token]) -> list[Token]:
    """Images as their address, and every link followed by its own."""
    out: list[Token] = []
    open_links: list[tuple[str, int]] = []
    for child in children:
        if child.type == "image":
            source = _MD.normalizeLinkText(str(child.attrGet("src") or ""))
            out.append(_words(f"{child.content} ({source})" if child.content else source))
            continue
        out.append(child)
        if child.type == "link_open":
            open_links.append((str(child.attrGet("href") or ""), len(out)))
        elif child.type == "link_close" and open_links:
            href, start = open_links.pop()
            label = "".join(t.content for t in out[start:-1])
            address = _MD.normalizeLinkText(href)
            if label not in (address, address.removeprefix("mailto:"), href):
                out.append(_words(f" ({address})"))
    return out


# ── the plain part ──────────────────────────────────────────────────────


def plain(text: str) -> str:
    """The words without the marks, laid out as they were written. Text that
    has no Markdown is returned as it is."""
    if not has_markdown(text):
        return text
    source = text.split("\n")
    lines: list[str] = []
    lists: list[int | None] = []  # the next number, or None for bullets
    indents: list[int] = []
    cells: list[str] | None = None
    marker, quoted = "", 0

    def write(block: list[str]) -> None:
        nonlocal marker
        quote = "> " * quoted
        first = quote + " " * sum(indents[:-1] if marker else indents) + marker
        rest = quote + " " * sum(indents)
        for n, line in enumerate(block):
            lines.append(((rest if n else first) + line).rstrip())
        marker = ""

    for token in _parse(text):
        kind = token.type
        # A blank line before a block stays where the writer had one.
        if token.map and kind != "inline":
            start = token.map[0]
            if start and not source[start - 1].strip() and lines and lines[-1]:
                lines.append("")
        if kind == "bullet_list_open":
            lists.append(None)
        elif kind == "ordered_list_open":
            lists.append(int(token.attrGet("start") or 1))
        elif kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif kind == "list_item_open":
            number = lists[-1]
            marker = "- " if number is None else f"{number}. "
            if number is not None:
                lists[-1] = number + 1
            indents.append(len(marker))
        elif kind == "list_item_close":
            indents.pop()
        elif kind == "blockquote_open":
            quoted += 1
        elif kind == "blockquote_close":
            quoted -= 1
        elif kind in ("fence", "code_block"):
            write(token.content.rstrip("\n").split("\n"))
        elif kind == "hr":
            write(["---"])
        elif kind == "tr_open":
            cells = []
        elif kind == "tr_close" and cells is not None:
            write([" | ".join(cells)])
            cells = None
        elif kind == "inline":
            said = "".join(
                "\n" if t.type in ("softbreak", "hardbreak") else t.content
                for t in token.children or []
            )
            if cells is None:
                write(said.split("\n"))
            else:
                cells.append(said)
    return "\n".join(lines).strip()
