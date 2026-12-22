"""Which postings are worth a model call.

Scoring is the most frequent model call in the product and the free tiers
count requests, so anything code can rule out is ruled out here first: a
dead link, a stated budget under the freelancer's floor, no mention of
anything they do. The rest are ranked by how much they overlap, and only
the top few reach the model.

Nothing is written back. A posting left out stays unscored and is weighed
again next time, so a changed profile changes the answer.
"""

from __future__ import annotations

import re

from .sources.checking import is_dead

# Spellings that would otherwise read as no overlap.
ALIASES = {
    "javascript": ("js",),
    "typescript": ("ts",),
    "postgresql": ("postgres",),
    "node.js": ("node", "nodejs"),
    "react": ("react.js", "reactjs"),
    "next.js": ("nextjs",),
    "kubernetes": ("k8s",),
}

_AMOUNT = r"([$€£₹])\s?(\d[\d,]*(?:\.\d+)?)\s?(k\b)?"
# Only an amount the posting itself calls a budget or a fixed price. A bare
# "$" figure is as likely to be a salary, a funding round or a product price.
_BUDGET = re.compile(
    r"(?:budget|fixed[- ](?:price|fee))\s*(?:is|of|:|=|-|–)?\s*"
    r"(?:up to\s*|around\s*|about\s*|~\s*)?"
    + _AMOUNT
    + r"(?:\s*(?:-|–|to)\s*[$€£₹]?\s?(\d[\d,]*(?:\.\d+)?)\s?(k\b)?)?",
    re.IGNORECASE,
)
# A rate is not a project budget.
_PER_UNIT = re.compile(
    r"^\s*(?:/\s*|per\s+|an?\s+)(?:h|hr|hour|day|week|month|mo|year|yr)\b|^\s*(?:hourly|monthly)",
    re.IGNORECASE,
)
_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}


def profile_terms(profile: dict) -> list[str]:
    """What the freelancer works with: listed skills and project tags."""
    terms = list(profile.get("skills") or [])
    for item in profile.get("portfolio") or []:
        terms.extend(item.get("tags") or [])
    return sorted({str(t).strip().lower() for t in terms if t and str(t).strip()})


def _mentions(text: str, term: str) -> bool:
    spellings = (term, *ALIASES.get(term, ()))
    # The plain substring test first: a pattern that opens with a lookbehind
    # is tried at every character, and most terms are not in most postings.
    return any(
        s in text and re.search(rf"(?<![\w.+#]){re.escape(s)}(?:s\b)?(?![\w+#])", text)
        for s in spellings
    )


def matched(posting: dict, terms: list[str]) -> list[str]:
    text = f"{posting.get('title') or ''}\n{posting.get('body') or ''}".lower()
    return [term for term in terms if _mentions(text, term)]


def overlap(posting: dict, terms: list[str]) -> int:
    return len(matched(posting, terms))


def _money(digits: str, thousands: str | None) -> float:
    return float(digits.replace(",", "")) * (1000 if thousands else 1)


def under_budget_floor(posting: dict, profile: dict) -> bool:
    """True only when the posting states a budget, in the freelancer's
    currency, whose top end is below their minimum."""
    floor = profile.get("min_project_budget")
    if not floor:
        return False
    currency = (profile.get("rates") or {}).get("currency") or "USD"
    symbol = _SYMBOLS.get(currency.upper())
    text = f"{posting.get('title') or ''}\n{posting.get('body') or ''}"
    for match in _BUDGET.finditer(text):
        found, low, low_k, high, high_k = match.groups()
        if found != symbol or _PER_UNIT.match(text[match.end() :]):
            continue
        top = _money(high, high_k) if high else _money(low, low_k)
        return top < float(floor)
    return False


def select(postings: list[dict], profile: dict, limit: int) -> tuple[list[dict], dict[str, int]]:
    """The postings to score, best overlap first, and how many were ruled
    out for each reason. `postings` should arrive newest first: ties keep
    that order."""
    skipped = {"dead_link": 0, "under_budget": 0, "no_overlap": 0}
    terms = profile_terms(profile)
    candidates: list[tuple[int, dict]] = []
    for posting in postings:
        if is_dead(posting.get("link_status")):
            skipped["dead_link"] += 1
        elif under_budget_floor(posting, profile):
            skipped["under_budget"] += 1
        else:
            candidates.append((overlap(posting, terms), posting))

    # With nothing matching at all, the profile's wording is the likelier
    # problem, and an empty screen is worse than a few spent calls.
    if any(count for count, _ in candidates):
        matching = [c for c in candidates if c[0]]
        skipped["no_overlap"] = len(candidates) - len(matching)
        candidates = matching

    candidates.sort(key=lambda c: c[0], reverse=True)
    return [posting for _, posting in candidates[:limit]], skipped
