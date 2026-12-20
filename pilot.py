"""Label normalization helpers."""

import re

_WHITESPACE_RUN = re.compile(r"\s+")


def normalize_label(text: str) -> str:
    """Collapse whitespace runs to a single space, strip, and lowercase."""
    return _WHITESPACE_RUN.sub(" ", text).strip().lower()
