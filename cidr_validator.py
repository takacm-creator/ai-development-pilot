"""IPv4 CIDR prefix length validator (PILOT-002).

Validates IPv4 CIDR prefix lengths with strict rules:
- only true integers (``bool`` excluded) are accepted,
- the value must be in the range 0 to 32 inclusive,
- strings, floats, ``None`` and all other non-integer inputs
  are rejected without raising exceptions,
- the function always returns a boolean.
"""

__all__ = ["is_valid_prefix_length"]


def is_valid_prefix_length(value):
    """Return True if *value* is a valid IPv4 CIDR prefix length.

    A valid prefix length is an integer from 0 to 32 inclusive.
    Booleans are rejected even though ``bool`` is a subclass of
    ``int``; strings, floats, ``None`` and any other non-integer
    input are rejected as well. The function never raises and
    always returns a ``bool``.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return 0 <= value <= 32
