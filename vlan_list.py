from __future__ import annotations

from re import fullmatch

_NUM_RE = r"[1-9][0-9]*"
_ITEM_RE = r"(?:{num}|{num}-{num})".format(num=_NUM_RE)
_FULL_RE = r"{item}(?:,{item})*".format(item=_ITEM_RE)


def _parse_number(text: str) -> int:
    if not fullmatch(_NUM_RE, text):
        raise ValueError("invalid VLAN number: " + repr(text))
    number = int(text)
    if number < 1 or number > 4094:
        raise ValueError("VLAN out of range: " + repr(text))
    return number


def _parse_item(text: str) -> range:
    parts = text.split("-")
    if len(parts) == 1:
        start = _parse_number(parts[0])
        return range(start, start + 1)
    if len(parts) == 2:
        first = _parse_number(parts[0])
        last = _parse_number(parts[1])
        if first > last:
            raise ValueError("range start greater than end: " + repr(text))
        return range(first, last + 1)
    raise ValueError("invalid VLAN item: " + repr(text))


def expand_vlans(value: str) -> list[int]:
    """Expand a text list of VLAN numbers/ranges into a sorted list of ints.

    Raises ValueError for any invalid input, including non-string values,
    empty text, empty items, spaces, leading zeros, out-of-range numbers,
    and ranges whose start exceeds their end.
    """
    if not isinstance(value, str):
        raise ValueError("value must be a string")
    if not fullmatch(_FULL_RE, value):
        raise ValueError("invalid VLAN list: " + repr(value))
    result: set[int] = set()
    for item in value.split(","):
        result.update(_parse_item(item))
    return sorted(result)
