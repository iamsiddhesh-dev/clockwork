"""The lines the app would write, as the formatter makes them."""

import json
import logging
from contextlib import contextmanager
from typing import Iterator

from clockwork.logs import JsonFormatter


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        # Formatted now, while the ids are still in context.
        self.lines.append(json.loads(self.format(record)))


@contextmanager
def logged() -> Iterator[list[dict]]:
    """Every clockwork logger's lines, info and up, written inside the block."""
    handler = _Lines()
    log = logging.getLogger("clockwork")
    level = log.level
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        yield handler.lines
    finally:
        log.removeHandler(handler)
        log.setLevel(level)
