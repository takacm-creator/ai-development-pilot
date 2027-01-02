"""Tests for the IPv4 CIDR prefix length validator (PILOT-002)."""

import unittest

try:
    from cidr_validator import is_valid_prefix_length
except ImportError:
    is_valid_prefix_length = None


class ValidPrefixLengthTests(unittest.TestCase):
    def test_valid_prefix_lengths(self):
        for value in range(0, 33):
            with self.subTest(value=value):
                self.assertTrue(is_valid_prefix_length(value))

    def test_boundaries(self):
        self.assertTrue(is_valid_prefix_length(0))
        self.assertTrue(is_valid_prefix_length(32))


class InvalidPrefixLengthTests(unittest.TestCase):
    def test_negative_values_rejected(self):
        for value in (-1, -32, -100, -10**9):
            with self.subTest(value=value):
                self.assertFalse(is_valid_prefix_length(value))

    def test_values_above_32_rejected(self):
        for value in (33, 64, 100, 255, 10**9):
            with self.subTest(value=value):
                self.assertFalse(is_valid_prefix_length(value))


class BooleanInputTests(unittest.TestCase):
    def test_booleans_rejected(self):
        self.assertFalse(is_valid_prefix_length(True))
        self.assertFalse(is_valid_prefix_length(False))


class NonIntegerInputTests(unittest.TestCase):
    def test_strings_rejected(self):
        for value in ("0", "32", " 32", "32 ", "0x20", "1e1", "32.0", ""):
            with self.subTest(value=value):
                self.assertFalse(is_valid_prefix_length(value))

    def test_floats_rejected(self):
        for value in (0.0, 32.0, 16.5, float("inf"), float("nan")):
            with self.subTest(value=value):
                self.assertFalse(is_valid_prefix_length(value))

    def test_none_rejected(self):
        self.assertFalse(is_valid_prefix_length(None))

    def test_other_types_rejected(self):
        for value in (
            b"32",
            [32],
            (32,),
            {32},
            {"length": 32},
            object(),
            range(33),
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_prefix_length(value))


class ReturnTypeTests(unittest.TestCase):
    def test_always_returns_bool(self):
        for value in (0, 32, -1, 33, True, False, "32", 32.0, None, object()):
            with self.subTest(value=value):
                self.assertIsInstance(is_valid_prefix_length(value), bool)


if __name__ == "__main__":
    unittest.main()
