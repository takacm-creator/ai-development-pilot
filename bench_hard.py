"""Three harder tasks for the model comparison. None of this may appear in a prompt,
except a requirement, its criteria and the one variant under review.
"""

SPECS = {
    101: {
        "module": "acl_check",
        "spec": """Check an address against an access list

Provide is_permitted(rules, address), which returns True when an access list permits an IPv4 address and False when it denies it.

Rules:
- rules is a normal Python list of texts. Each text is an action, one space and a source, for example "permit 10.0.0.0/8" or "deny any".
- The action is permit or deny, in lower case. The source is any, which matches every address, or an IPv4 network written as address/length.
- The first rule that matches the address decides. If no rule matches, or the list is empty, the result is False.
- Addresses have four decimal numbers from 0 to 255 without leading zeros, using only the ASCII digits 0-9. The length is 0 to 32 without leading zeros.
- A network whose address has bits set after the length is invalid, for example 10.0.0.1/8.
- Every rule is checked. One invalid rule makes the whole call invalid, even if an earlier rule already matches.

Raise ValueError for an invalid rule, an invalid address, a rules value that is not a list, and an address that is not a text.
""",
    },
    102: {
        "module": "cidr_merge",
        "spec": """Merge IPv4 networks

Provide merge_networks(networks), which returns the shortest list of IPv4 networks that covers exactly the same addresses as the input. For example, ["10.0.1.0/24", "10.0.0.0/24"] gives ["10.0.0.0/23"].

Rules:
- networks is a normal Python list of texts written as address/length. An empty list gives an empty list.
- The result covers every address of the input and no other address.
- The result is sorted by numeric address, lowest first.
- Addresses have four decimal numbers from 0 to 255 without leading zeros, using only the ASCII digits 0-9. The length is 0 to 32 without leading zeros and is always present.
- A network whose address has bits set after the length is invalid, for example 10.0.0.1/8.

Raise ValueError for everything else, including netmasks such as 10.0.0.0/255.0.0.0, spaces, IPv6, items that are not texts, and a networks value that is not a list.
""",
    },
    103: {
        "module": "window_merge",
        "spec": """Merge daily maintenance windows

Provide merge_windows(windows), which merges daily time windows and returns a list of texts. For example, ["22:00-02:00", "01:30-03:00"] gives ["22:00-03:00"].

Rules:
- windows is a normal Python list of texts written as HH:MM-HH:MM, from 00:00 to 23:59, always with two ASCII digits per number. An empty list gives an empty list.
- The start belongs to the window and the end does not. The windows repeat every day.
- When the end is earlier than the start, the window continues after midnight. For example, 22:00-02:00 lasts four hours and 22:00-00:00 lasts two hours.
- Windows that overlap or touch become one window. This also applies across midnight: 22:00-00:00 and 00:00-01:00 give 22:00-01:00.
- Windows with a gap of one minute or more stay separate.
- The result is sorted by start time. A window that ends at midnight ends with 00:00.
- If the windows cover the whole day, the result is ["00:00-24:00"].

Raise ValueError for everything else, including a window whose start and end are equal, the time 24:00 in the input, spaces, items that are not texts, and a windows value that is not a list.
""",
    },
}

CRITERIA = {
    101: {
        "A1": "the first matching rule decides between True and False",
        "A2": "no matching rule and an empty list return False",
        "A3": "any matches every address, and lengths 0 to 32 match the right addresses",
        "A4": "an invalid rule raises ValueError even after a matching rule",
        "A5": "a network with bits set after its length raises ValueError",
        "A6": "an invalid address, or one that is not a text, raises ValueError",
        "A7": "a rules value that is not a list raises ValueError",
    },
    102: {
        "A1": "the result covers exactly the addresses of the input",
        "A2": "the result is the shortest possible list",
        "A3": "duplicate and contained networks disappear",
        "A4": "the result is sorted by numeric address",
        "A5": "an empty list returns an empty list",
        "A6": "a network with bits set after its length raises ValueError",
        "A7": "malformed items and values that are not lists raise ValueError",
    },
    103: {
        "A1": "overlapping and touching windows become one window",
        "A2": "windows are joined across midnight",
        "A3": "windows with a gap of at least one minute stay separate",
        "A4": "the result is sorted by start time",
        "A5": "windows covering the whole day return 00:00-24:00",
        "A6": "an empty list returns an empty list",
        "A7": "a window with equal start and end raises ValueError",
        "A8": "malformed items and values that are not lists raise ValueError",
    },
}

ACL = '''"""Check IPv4 addresses against an access list."""

import re

OCTET = r"(0|[1-9][0-9]{0,2})"
ADDRESS = rf"{OCTET}\\.{OCTET}\\.{OCTET}\\.{OCTET}"
RULE = re.compile(rf"(permit|deny) (?:any|{ADDRESS}/(0|[1-9][0-9]?))")
ALL = 0xFFFFFFFF


def _number(octets):
    """Return the address as one integer."""
    values = [int(octet) for octet in octets]
    if max(values) > 255:
        raise ValueError("a number is above 255")
    return int.from_bytes(bytes(values), "big")


def _rule(text):
    """Return (permitted, network, mask) for one rule."""
    match = RULE.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("invalid rule")
    action, *octets, length = match.groups()
    if length is None:
        return action == "permit", 0, 0
    if int(length) > 32:
        raise ValueError("invalid length")
    network = _number(octets)
    mask = ALL << (32 - int(length)) & ALL
    if network & ~mask:
        raise ValueError("bits set after the length")
    return action == "permit", network, mask


def is_permitted(rules, address):
    """Return True when the first matching rule permits the address."""
    if not isinstance(rules, list):
        raise ValueError("rules must be a list")
    parsed = [_rule(rule) for rule in rules]
    match = re.fullmatch(ADDRESS, address) if isinstance(address, str) else None
    if not match:
        raise ValueError("invalid address")
    number = _number(match.groups())
    for permitted, network, mask in parsed:
        if number & mask == network:
            return permitted
    return False
'''
MERGE = '''"""Merge IPv4 networks into the shortest equal list."""

import re

OCTET = r"(0|[1-9][0-9]{0,2})"
CIDR = re.compile(rf"{OCTET}\\.{OCTET}\\.{OCTET}\\.{OCTET}/(0|[1-9][0-9]?)")


def _size(length):
    return 1 << (32 - length)


def _parse(text):
    """Return the first address and the length."""
    match = CIDR.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("invalid network")
    *octets, length = map(int, match.groups())
    if max(octets) > 255 or length > 32:
        raise ValueError("number out of range")
    first = int.from_bytes(bytes(octets), "big")
    if first % _size(length):
        raise ValueError("bits set after the length")
    return first, length


def merge_networks(networks):
    """Return the shortest sorted list that covers the same addresses."""
    if not isinstance(networks, list):
        raise ValueError("networks must be a list")
    merged = []
    for first, length in sorted({_parse(text) for text in networks}):
        if merged and first < merged[-1][0] + _size(merged[-1][1]):
            continue
        merged.append((first, length))
        while len(merged) > 1:
            (low, a), (high, b) = merged[-2:]
            if a != b or low + _size(a) != high or low % _size(a - 1):
                break
            merged[-2:] = [(low, a - 1)]
    return [
        ".".join(map(str, first.to_bytes(4, "big"))) + f"/{length}"
        for first, length in merged
    ]
'''
WINDOWS = '''"""Merge daily time windows."""

import re

WINDOW = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])")
DAY = 24 * 60


def _parse(text):
    """Return start and end in minutes after midnight."""
    match = WINDOW.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("invalid window")
    hour, minute, last_hour, last_minute = map(int, match.groups())
    start, end = hour * 60 + minute, last_hour * 60 + last_minute
    if start == end:
        raise ValueError("start and end are equal")
    return start, end


def _clock(minute):
    return f"{minute // 60:02}:{minute % 60:02}"


def merge_windows(windows):
    """Return the merged windows, sorted by start time."""
    if not isinstance(windows, list):
        raise ValueError("windows must be a list")
    busy = [False] * DAY
    for start, end in [_parse(text) for text in windows]:
        for minute in range(start, end if end > start else end + DAY):
            busy[minute % DAY] = True
    if all(busy):
        return ["00:00-24:00"]
    result = []
    for start in range(DAY):
        if busy[start] and not busy[start - 1]:
            end = start
            while busy[end % DAY]:
                end += 1
            result.append(f"{_clock(start)}-{_clock(end % DAY)}")
    return result
'''
REFERENCE = {101: ACL, 102: MERGE, 103: WINDOWS}

# Each defect is one realistic edit: (name, text to replace, replacement).
DEFECTS = {
    101: [
        ("late rules unchecked", "[_rule(rule) for rule in rules]", "(_rule(rule) for rule in rules)"),
        ("host bits", '    if network & ~mask:\n        raise ValueError("bits set after the length")\n', ""),
        ("last match", "in parsed:", "in reversed(parsed):"),
        ("trailing newline", "re.fullmatch(ADDRESS, address)", 're.match(ADDRESS + "$", address)'),
    ],
    102: [
        ("misaligned merge", " or low % _size(a - 1)", ""),
        ("merges once", "merged[-2:] = [(low, a - 1)]", "merged[-2:] = [(low, a - 1)]\n            break"),
        ("last address kept", "and first < merged", "and first + 1 < merged"),
        ("host bits", '    if first % _size(length):\n        raise ValueError("bits set after the length")\n', ""),
    ],
    103: [
        ("split at midnight", "not busy[start - 1]", "not (start and busy[start - 1])"),
        ("whole day", '    if all(busy):\n        return ["00:00-24:00"]\n', ""),
        ("equal times", '    if start == end:\n        raise ValueError("start and end are equal")\n', ""),
        ("one minute gap", "while busy[end % DAY]:", "while busy[end % DAY] or busy[(end + 1) % DAY]:"),
    ],
}  # fmt: skip

HIDDEN = {
    101: """import unittest
from acl_check import is_permitted as f


class Hidden(unittest.TestCase):
    def test_first_match(self):
        rules = ["deny 10.1.0.0/16", "permit 10.0.0.0/8", "deny any"]
        for address, expected in (
            ("10.1.2.3", False), ("10.2.0.1", True), ("11.0.0.0", False),
            ("10.0.255.255", True), ("10.1.255.255", False), ("10.2.0.0", True),
        ):
            self.assertIs(f(rules, address), expected, address)
        self.assertIs(f(["permit any", "deny any"], "0.0.0.0"), True)

    def test_default(self):
        self.assertIs(f([], "1.2.3.4"), False)
        self.assertIs(f(["permit 10.0.0.0/8"], "9.255.255.255"), False)

    def test_lengths(self):
        self.assertIs(f(["permit 0.0.0.0/0"], "255.255.255.255"), True)
        self.assertIs(f(["permit 1.2.3.4/32"], "1.2.3.4"), True)
        self.assertIs(f(["permit 1.2.3.4/32"], "1.2.3.5"), False)
        self.assertIs(f(["permit 128.0.0.0/1"], "127.255.255.255"), False)

    def test_invalid_rules(self):
        for bad in (
            "", "permit", "permit ", "permit  any", " permit any", "permit any ",
            "Permit any", "permit ANY", "allow any", "permit 10.0.0.1/8",
            "permit 10.0.0.0", "permit 10.0.0.0/33", "permit 10.0.0.0/08",
            "permit 010.0.0.0/8", "permit 256.0.0.0/8", "permit any\\n",
            "permit 10.0.0.0/8\\n", "permit 1\\u0660.0.0.0/8", "permit ::/0",
            "permit 10.0.0.0/255.0.0.0", None, 5, ("permit", "any"),
        ):
            for rules in ([bad], ["permit any", bad], [bad, "permit any"]):
                with self.assertRaises(ValueError, msg=repr(rules)):
                    f(rules, "10.0.0.1")

    def test_invalid_address(self):
        for bad in (
            "", "10.0.0", "10.0.0.0/8", "10.0.0.256", "10.0.0.01", " 10.0.0.1",
            "10.0.0.1\\n", "10.0.0.\\u0661", "any", "::1", None, 1, b"10.0.0.1",
        ):
            for rules in ([], ["permit any"]):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    f(rules, bad)

    def test_invalid_list(self):
        for bad in (None, "permit any", ("permit any",), {"permit any"}, 1):
            with self.assertRaises(ValueError, msg=repr(bad)):
                f(bad, "10.0.0.1")
""",
    102: '''import random
import unittest
from cidr_merge import merge_networks as f


def cover(networks):
    """Return the covered last octets of networks inside 10.0.0.0/24."""
    found = set()
    for text in networks:
        address, length = text.split("/")
        first = int(address.rsplit(".", 1)[1])
        found |= set(range(first, first + 2 ** (32 - int(length))))
    return found


class Hidden(unittest.TestCase):
    def test_merge(self):
        for given, expected in (
            ([], []),
            (["10.0.1.0/24", "10.0.0.0/24"], ["10.0.0.0/23"]),
            (["10.0.1.0/24", "10.0.2.0/24"], ["10.0.1.0/24", "10.0.2.0/24"]),
            (["10.0.0.0/8", "10.1.0.0/16", "10.255.255.255/32"], ["10.0.0.0/8"]),
            (["10.0.0.0/25", "10.0.0.128/26", "10.0.0.192/26"], ["10.0.0.0/24"]),
            (["1.1.1.1/32"] * 3, ["1.1.1.1/32"]),
            (["0.0.0.0/1", "128.0.0.0/1"], ["0.0.0.0/0"]),
            (["0.0.0.0/0", "9.9.9.9/32"], ["0.0.0.0/0"]),
            (["100.0.0.0/8", "20.0.0.0/8", "3.0.0.0/8"],
             ["3.0.0.0/8", "20.0.0.0/8", "100.0.0.0/8"]),
            (["255.255.255.254/32", "255.255.255.255/32"], ["255.255.255.254/31"]),
        ):
            self.assertEqual(f(given), expected)

    def test_random_sets_are_covered_exactly_and_shortest(self):
        chance = random.Random(5)
        for _ in range(300):
            given = []
            for _ in range(chance.randint(1, 12)):
                size = 2 ** chance.randint(0, 5)
                first = chance.randrange(0, 256, size)
                given.append(f"10.0.0.{first}/{32 - size.bit_length() + 1}")
            result = f(given)
            self.assertEqual(cover(result), cover(given), given)
            # Greedy largest aligned blocks give the shortest list.
            left, count = cover(given), 0
            for size in (256, 128, 64, 32, 16, 8, 4, 2, 1):
                for first in range(0, 256, size):
                    block = set(range(first, first + size))
                    if block <= left:
                        left -= block
                        count += 1
            self.assertEqual(len(result), count, given)

    def test_invalid(self):
        for bad in (
            "", "10.0.0.0", "10.0.0.0/", "10.0.0.1/8", "10.0.0.0/33",
            "10.0.0.0/08", "010.0.0.0/8", "256.0.0.0/8", "10.0.0/8",
            "10.0.0.0/255.0.0.0", "10.0.0.0/0.255.255.255", " 10.0.0.0/8",
            "10.0.0.0/8 ", "10.0.0.0/8\\n", "::/0", "1\\u0660.0.0.0/8",
            "10.0.0.0/\\u0668", "10.0.0.0/-1", None, 5, ("10.0.0.0", 8), b"10.0.0.0/8",
        ):
            for given in ([bad], ["0.0.0.0/0", bad]):
                with self.assertRaises(ValueError, msg=repr(given)):
                    f(given)
        for bad in (None, "10.0.0.0/8", ("10.0.0.0/8",), {"10.0.0.0/8"}, 1):
            with self.assertRaises(ValueError, msg=repr(bad)):
                f(bad)
''',
    103: """import unittest
from window_merge import merge_windows as f


class Hidden(unittest.TestCase):
    def test_merge(self):
        for given, expected in (
            ([], []),
            (["22:00-02:00", "01:30-03:00"], ["22:00-03:00"]),
            (["22:00-00:00", "00:00-01:00"], ["22:00-01:00"]),
            (["22:00-00:00"], ["22:00-00:00"]),
            (["00:00-01:00"], ["00:00-01:00"]),
            (["23:59-00:00", "00:01-00:02"], ["00:01-00:02", "23:59-00:00"]),
            (["10:00-11:00", "11:00-12:00"], ["10:00-12:00"]),
            (["10:00-11:00", "11:01-12:00"], ["10:00-11:00", "11:01-12:00"]),
            (["12:00-13:00", "08:00-09:00"], ["08:00-09:00", "12:00-13:00"]),
            (["08:00-18:00", "09:00-10:00"], ["08:00-18:00"]),
            (["23:00-05:00", "01:00-02:00"], ["23:00-05:00"]),
            (["20:00-06:00", "05:00-07:00", "12:00-13:00"],
             ["12:00-13:00", "20:00-07:00"]),
            (["10:00-11:00"] * 2, ["10:00-11:00"]),
            (["00:01-00:00"], ["00:01-00:00"]),
        ):
            self.assertEqual(f(given), expected, given)

    def test_whole_day(self):
        for given in (
            ["00:00-12:00", "12:00-00:00"],
            ["06:00-05:59", "05:00-07:00"],
            ["22:00-10:00", "09:00-23:00"],
            ["08:00-16:00", "16:00-00:00", "00:00-08:00"],
        ):
            self.assertEqual(f(given), ["00:00-24:00"], given)

    def test_invalid(self):
        for bad in (
            "", "10:00", "10:00-10:00", "00:00-00:00", "00:00-24:00",
            "24:00-01:00", "10:60-11:00", "9:00-10:00", "09:00-10:0",
            "09:00 - 10:00", " 09:00-10:00", "09:00-10:00\\n", "0900-1000",
            "09:00-10:00-11:00", "0\\u0669:00-10:00", "-1:00-10:00", None, 5,
            ("09:00", "10:00"), b"09:00-10:00",
        ):
            for given in ([bad], ["08:00-07:59", bad]):
                with self.assertRaises(ValueError, msg=repr(given)):
                    f(given)
        for bad in (None, "09:00-10:00", ("09:00-10:00",), {"09:00-10:00"}, 1):
            with self.assertRaises(ValueError, msg=repr(bad)):
                f(bad)
""",
}
