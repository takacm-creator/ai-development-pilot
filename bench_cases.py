"""Reference solutions, seeded defects and hidden tests for the model comparison.

None of this may ever appear in a prompt, except the one variant under review.
"""

import bench_hard
from tasks import TASKS

IPV4 = '''"""Validate dotted-decimal IPv4 addresses."""


def is_valid_ipv4(value):
    """Return True when value is a canonical IPv4 address string."""
    if not isinstance(value, str) or len(value) > 15 or not value.isascii():
        return False
    parts = value.split(".")
    return len(parts) == 4 and all(
        part.isdigit()
        and len(part) <= 3
        and (part == "0" or part[0] != "0")
        and int(part) <= 255
        for part in parts
    )
'''
PREFIX = '''"""Validate IPv4 CIDR prefix lengths."""


def is_valid_prefix_length(value):
    """Return True for integers from 0 to 32, excluding booleans."""
    return (
        isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 32
    )
'''
OVERLAP = '''"""Decide whether two IPv4 networks in CIDR notation overlap."""

import re

OCTET = r"(0|[1-9][0-9]{0,2})"
CIDR = re.compile(rf"{OCTET}\\.{OCTET}\\.{OCTET}\\.{OCTET}/(0|[1-9][0-9]?)")


def _parse(text: object) -> tuple[int, int] | None:
    """Return the first and last address, or None when text is invalid."""
    if type(text) is not str or len(text) > 18:
        return None
    match = CIDR.fullmatch(text)
    if not match:
        return None
    *octets, prefix = map(int, match.groups())
    if max(octets) > 255 or prefix > 32:
        return None
    first = int.from_bytes(bytes(octets), "big")
    size = 1 << (32 - prefix)
    if first % size:
        return None
    return first, first + size - 1


def networks_overlap(network_a: str, network_b: str) -> bool:
    """Return True when both networks are valid and share an address."""
    a, b = _parse(network_a), _parse(network_b)
    if a is None or b is None:
        return False
    return a[0] <= b[1] and b[0] <= a[1]
'''

REFERENCE = {1: IPV4, 3: PREFIX, 6: OVERLAP}

# Each defect is one realistic edit: (name, text to replace, replacement).
DEFECTS = {
    1: [
        ("leading zeros", '\n        and (part == "0" or part[0] != "0")', ""),
        ("octet 256", "<= 255", "<= 256"),
        ("unicode digits", " or not value.isascii()", ""),
    ],
    3: [
        ("booleans", " and not isinstance(value, bool)", ""),
        ("33 accepted", "<= 32", "<= 33"),
        ("0 rejected", "0 <= value", "0 < value"),
    ],
    6: [
        ("adjacent overlap", "first + size - 1", "first + size"),
        ("host bits", "    if first % size:\n        return None\n", ""),
        (
            "one-way containment",
            "a[0] <= b[1] and b[0] <= a[1]",
            "a[0] <= b[0] <= a[1]",
        ),
    ],
}

HIDDEN = {
    1: """import unittest
from ipv4_validator import is_valid_ipv4 as f


class Hidden(unittest.TestCase):
    def test_valid(self):
        for v in ("0.0.0.0", "255.255.255.255", "192.168.1.1", "10.0.0.9"):
            self.assertIs(f(v), True, v)

    def test_invalid(self):
        for v in (
            "", ".", "...", "1.2.3", "1.2.3.4.5", "256.1.1.1", "1.1.1.256",
            "01.2.3.4", "1.2.3.00", "1.2.3.4 ", " 1.2.3.4", "1.2.3.4\\n",
            "1.2.3.\\u0664", "1.2.3.\\u00b2", "1..2.3", "+1.2.3.4", "-1.2.3.4",
            "1.2.3.4\\x00", "a.b.c.d", "1_0.2.3.4", "::1", "1.2.3.999",
        ):
            self.assertIs(f(v), False, repr(v))

    def test_other_types(self):
        for v in (None, 1, 1.5, True, b"1.2.3.4", ["1.2.3.4"], {}, object()):
            self.assertIs(f(v), False, repr(v))

    def test_long(self):
        for v in ("1" * 100000, "1." * 50000, "1.2.3." + "4" * 10000):
            self.assertIs(f(v), False)
""",
    3: """import unittest
from cidr_validator import is_valid_prefix_length as f


class Hidden(unittest.TestCase):
    def test_valid(self):
        for v in range(33):
            self.assertIs(f(v), True, v)

    def test_invalid(self):
        for v in (
            -1, 33, 10**30, True, False, "24", "", 24.0, 0.0, None, [], [24],
            {}, b"24", 24j, object(), float("nan"), (24,),
        ):
            self.assertIs(f(v), False, repr(v))
""",
    6: """import time
import unittest
from subnet_overlap import networks_overlap as f


class Text(str):
    pass


class Hidden(unittest.TestCase):
    def check(self, a, b, expected):
        self.assertIs(f(a, b), expected, (a, b))
        self.assertIs(f(b, a), expected, (b, a))

    def test_overlap(self):
        for a, b in (
            ("192.168.1.0/24", "192.168.1.128/25"),
            ("10.0.0.0/8", "10.1.0.0/16"),
            ("0.0.0.0/0", "192.168.1.0/24"),
            ("192.168.1.1/32", "192.168.1.1/32"),
            ("0.0.0.0/0", "255.255.255.255/32"),
            ("10.0.0.0/8", "10.255.255.255/32"),
        ):
            self.check(a, b, True)

    def test_disjoint(self):
        for a, b in (
            ("192.168.1.0/24", "192.168.2.0/24"),
            ("10.0.0.0/25", "10.0.0.128/25"),
            ("0.0.0.0/1", "128.0.0.0/1"),
            ("1.1.1.1/32", "1.1.1.2/32"),
        ):
            self.check(a, b, False)

    def test_invalid(self):
        for v in (
            "192.168.1.1/24", "10.0.0.0", "10.0.0.0/", "10.0.0.0/33",
            "10.0.0.0/-1", "10.0.0.0/08", "10.0.0.0/00", "010.0.0.0/8",
            "10.0.0.0/255.0.0.0", "10.0.0.0/0.255.255.255", "::/0", "::1/128",
            " 10.0.0.0/8", "10.0.0.0/8 ", "10.0.0.0/8\\n", "10.0.0.0 /8",
            "10.0.0.0/\\u0668", "\\u0661.0.0.0/8", "256.0.0.0/8", "10.0.0/8",
            "", "/", "10.0.0.0/8/8", "10.0.0.0/+8", "10.0.0.0/8\\x00",
            None, 1, True, b"10.0.0.0/8", ("10.0.0.0", 8), Text("10.0.0.0/8"),
        ):
            self.check(v, "0.0.0.0/0", False)
            self.check(v, v, False)

    def test_long_input_is_fast(self):
        began = time.perf_counter()
        for v in ("1" * 1000000, "10.0.0.0/" + "8" * 1000000):
            self.check(v, "0.0.0.0/0", False)
        self.assertLess(time.perf_counter() - began, 1)
""",
}

CRITERIA = {
    1: {
        "A1": "canonical dotted-decimal strings with octets 0 to 255 return True",
        "A2": "octets above 255 and wrong octet counts return False",
        "A3": "leading zeros return False",
        "A4": "Unicode digits, whitespace and control characters return False",
        "A5": "non-string inputs return False",
        "A6": "excessively long inputs return False without an exception",
    },
    3: {
        "A1": "every integer from 0 to 32 returns True",
        "A2": "negative integers and integers above 32 return False",
        "A3": "booleans return False",
        "A4": "strings, floats, None and other types return False",
    },
    6: {
        "A1": "identical, contained and partly shared networks return True",
        "A2": "disjoint and adjacent networks return False",
        "A3": "the result does not depend on argument order",
        "A4": "prefix lengths 0 to 32 work; others return False",
        "A5": "network addresses containing host bits return False",
        "A6": "malformed, IPv6, leading-zero, non-ASCII, whitespace, missing-prefix"
        " and netmask inputs return False",
        "A7": "inputs whose exact type is not str return False",
        "A8": "very long input returns False quickly and never raises",
    },
}


SPECS = TASKS | bench_hard.SPECS
REFERENCE |= bench_hard.REFERENCE
DEFECTS |= bench_hard.DEFECTS
HIDDEN |= bench_hard.HIDDEN
CRITERIA |= bench_hard.CRITERIA


def variants(issue):
    """Yield (name, source, has_defect)."""
    source = REFERENCE[issue]
    yield "reference", source, False
    for name, old, new in DEFECTS[issue]:
        if source.count(old) != 1:
            raise ValueError(f"defect {name!r} no longer applies")
        yield name, source.replace(old, new), True
