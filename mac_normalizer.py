from __future__ import annotations

import re

_COLON = re.compile(r"[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}")
_DASH = re.compile(r"[0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5}")
_DOT = re.compile(r"[0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2}")


def normalize_mac(value: object) -> str:
    """Return value normalized as six lowercase hex groups joined by colons.

    Accepts 'AA:BB:CC:DD:EE:FF', 'AA-BB-CC-DD-EE-FF' and 'AABB.CCDD.EEFF'
    in upper, lower or mixed case. Raises ValueError for anything else,
    including non-strings.
    """
    if not isinstance(value, str):
        raise ValueError("MAC address must be a string")
    if not (_COLON.fullmatch(value) or _DASH.fullmatch(value) or _DOT.fullmatch(value)):
        raise ValueError("invalid MAC address: %r" % (value,))
    hex_digits = value.replace(":", "").replace("-", "").replace(".", "").lower()
    return ":".join(hex_digits[i : i + 2] for i in range(0, 12, 2))
