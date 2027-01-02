"""IPv4 address validator (PILOT-001).

Validates dotted-quad IPv4 addresses with strict rules:
- exactly four octets separated by single dots,
- each octet is one to three ASCII decimal digits,
- no leading zeros (``0`` itself is allowed),
- each octet has a numeric value of 255 or less,
- only string inputs are accepted; anything else is invalid,
- arbitrarily long inputs are rejected without raising exceptions.
"""

import re

__all__ = ["is_valid_ipv4"]

# A single octet: "0" or a 1-2 digit number not starting with zero,
# or a 3 digit number not starting with zero.
_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9][0-9]|[0-9])"

_IPV4_RE = re.compile(r"\A" + _OCTET + r"(?:\." + _OCTET + r"){3}\Z")


def is_valid_ipv4(value):
    """Return True if *value* is a valid IPv4 address string.

    Only ``str`` inputs are considered. The check is anchored and
    character-class based, so Unicode digits, whitespace, control
    characters, leading zeros, out-of-range octets and non-string
    inputs are all rejected without raising exceptions.
    """
    if not isinstance(value, str):
        return False
    return _IPV4_RE.match(value) is not None
