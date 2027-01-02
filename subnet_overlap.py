"""IPv4 subnet overlap validation.

Provides :func:`networks_overlap`, which reports whether two IPv4 networks
written in strict CIDR notation (``a.b.c.d/n``) share at least one address.

Input is validated strictly; any invalid input makes the function return
``False`` rather than raising. A value is rejected when:

* its type is not exactly ``str`` (``str`` subclasses are rejected too),
* it is longer than the longest possible valid network string,
* it does not match ``a.b.c.d/n`` with ASCII decimal octets 0-255 and a
  prefix length of 0-32, with no leading zeros, signs, whitespace, control
  characters, netmask or wildcard-mask forms, or IPv6 syntax,
* the address has host bits set below the prefix length.

The overlap check uses integer arithmetic on the network ranges, so its cost
does not depend on network size.
"""

import re
from typing import Final

__all__ = ["networks_overlap"]

_IPV4_MAX: Final = 0xFFFFFFFF

# "255.255.255.255/32" is the longest valid input. Checking length first
# keeps the cost of rejecting huge strings constant.
_MAX_INPUT_LENGTH: Final = len("255.255.255.255/32")

_OCTET: Final = r"(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
_PREFIX: Final = r"(3[0-2]|[12][0-9]|[0-9])"
# Explicit [0-9] classes (not \d) plus re.ASCII keep out non-ASCII digits.
# The pattern is applied with fullmatch, so a trailing newline is not accepted
# the way it would be with a "$" anchor.
_CIDR_RE: Final = re.compile(
    rf"{_OCTET}\.{_OCTET}\.{_OCTET}\.{_OCTET}/{_PREFIX}", re.ASCII
)


def _parse_network(value: object) -> tuple[int, int] | None:
    """Parse a strict IPv4 CIDR string into an inclusive address range.

    Args:
        value: Candidate network string.

    Returns:
        ``(first_address, last_address)`` as integers, or ``None`` if
        ``value`` is not a valid IPv4 network without host bits set.
    """
    if type(value) is not str or len(value) > _MAX_INPUT_LENGTH:
        return None

    match = _CIDR_RE.fullmatch(value)
    if match is None:
        return None

    a, b, c, d, prefix = (int(group) for group in match.groups())
    address = (a << 24) | (b << 16) | (c << 8) | d
    host_mask = _IPV4_MAX >> prefix
    if address & host_mask:
        return None

    return address, address | host_mask


def networks_overlap(network_a: object, network_b: object) -> bool:
    """Return whether two IPv4 networks share at least one address.

    Both arguments must be IPv4 networks in strict CIDR notation, for
    example ``"192.168.1.0/24"``. Identical networks and networks contained
    in one another overlap; adjacent networks do not.

    Args:
        network_a: First network, as a ``str``.
        network_b: Second network, as a ``str``.

    Returns:
        ``True`` if both networks are valid and overlap. ``False`` if they are
        disjoint or if either argument is invalid. No exception is raised for
        invalid input.

    Examples:
        >>> networks_overlap("10.0.0.0/8", "10.1.0.0/16")
        True
        >>> networks_overlap("10.0.0.0/25", "10.0.0.128/25")
        False
        >>> networks_overlap("192.168.1.1/24", "192.168.1.0/24")
        False
    """
    range_a = _parse_network(network_a)
    if range_a is None:
        return False
    range_b = _parse_network(network_b)
    if range_b is None:
        return False

    first_a, last_a = range_a
    first_b, last_b = range_b
    return first_a <= last_b and first_b <= last_a
