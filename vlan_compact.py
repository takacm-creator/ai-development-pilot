from __future__ import annotations

from typing import List


def _validate(values: object) -> None:
    """Raise ValueError unless values is a non-empty list of valid VLAN ints."""
    if type(values) is not list:
        raise ValueError("input must be a list")
    if len(values) == 0:
        raise ValueError("input must not be empty")
    for item in values:
        # bool is a subclass of int; True and False are not VLAN numbers.
        if type(item) is not int:
            raise ValueError("elements must be int values")
        if item < 1 or item > 4094:
            raise ValueError("VLAN numbers must be between 1 and 4094")


def compact_vlans(values: List[int]) -> str:
    """Turn a list of VLAN numbers (1-4094) into a short text.

    Numbers are deduplicated, sorted ascending, and consecutive runs of
    two or more numbers are written as 'first-last'; isolated numbers
    are written alone. Parts are joined by single commas without spaces.

    Raises ValueError for anything that is not a non-empty list of
    ints in the range 1..4094 (including True and False).
    """
    _validate(values)
    numbers = sorted(set(values))
    parts = []
    i = 0
    n = len(numbers)
    while i < n:
        j = i
        while j + 1 < n and numbers[j + 1] == numbers[j] + 1:
            j += 1
        if j - i >= 1:
            parts.append(str(numbers[i]) + "-" + str(numbers[j]))
        else:
            parts.append(str(numbers[i]))
        i = j + 1
    return ",".join(parts)
