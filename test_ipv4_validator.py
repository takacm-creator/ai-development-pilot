"""Tests for the IPv4 address validator (PILOT-001)."""

import unittest

from ipv4_validator import is_valid_ipv4


class ValidAddressTests(unittest.TestCase):
    def test_valid_addresses(self):
        for value in (
            "0.0.0.0",
            "1.2.3.4",
            "8.8.8.8",
            "192.168.1.1",
            "10.0.0.1",
            "172.16.254.3",
            "255.255.255.255",
            "127.0.0.1",
            "9.9.9.9",
            "100.200.250.1",
        ):
            with self.subTest(value=value):
                self.assertTrue(is_valid_ipv4(value))

    def test_single_digit_octets(self):
        self.assertTrue(is_valid_ipv4("1.1.1.1"))
        self.assertTrue(is_valid_ipv4("0.1.2.3"))


class InvalidOctetTests(unittest.TestCase):
    def test_octet_above_255(self):
        for value in (
            "256.0.0.1",
            "1.256.0.1",
            "1.2.256.1",
            "1.2.3.256",
            "999.999.999.999",
            "1.2.3.40000",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_wrong_octet_count(self):
        for value in (
            "1.2.3",
            "1.2.3.4.5",
            "1",
            "1.2",
            "1.2.3.4.5.6.7",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_empty_octets(self):
        for value in (
            ".1.2.3",
            "1..2.3",
            "1.2.3.",
            "1.2..3",
            "1.2.3.4.",
            ".1.2.3.4",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))


class LeadingZeroTests(unittest.TestCase):
    def test_leading_zeros_rejected(self):
        for value in (
            "01.2.3.4",
            "1.02.3.4",
            "1.2.03.4",
            "1.2.3.04",
            "00.0.0.0",
            "010.010.010.010",
            "192.168.001.1",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_single_zero_is_fine(self):
        self.assertTrue(is_valid_ipv4("0.0.0.0"))


class CharacterSetTests(unittest.TestCase):
    def test_unicode_digits_rejected(self):
        for value in (
            "١.2.3.4",  # Arabic-Indic digit one
            "１.2.3.4",  # Fullwidth digit one
            "1.2.3.٤",  # Arabic-Indic digit four
            "١٢.2.3.4",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_whitespace_rejected(self):
        for value in (
            " 1.2.3.4",
            "1.2.3.4 ",
            "1. 2.3.4",
            "1.2.3.4\n",
            "1.2.3.4\t",
            "1.2.3.4\r",
            "1.2.3.4\x0b",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_control_characters_rejected(self):
        for value in (
            "1.2.3.4\x00",
            "\x00.2.3.4",
            "1.2.3\x01.4",
            "1.2.3.4\x1f",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))

    def test_other_characters_rejected(self):
        for value in (
            "1.2.3.4a",
            "a.2.3.4",
            "1.2.3.-4",
            "1.2.3.+4",
            "1.2.3.4e",
            "1.2.3.4.",
            "1.2.3.4;5",
            "1.2.3.4/5",
            "1.2.3.4:80",
            "1.2.3.4#5",
            "1.2.3.4%0",
            "1.2.3.4\\5",
            "1.2.3.4|5",
            "1.2.3.4&5",
            "1.2.3.4*5",
            "1.2.3.4(5)",
            "1.2.3.4[5]",
            "1.2.3.4{5}",
            "1.2.3.4<5>",
            "1.2.3.4'5'",
            "1.2.3.4\"5\"",
            "1.2.3.4~5",
            "1.2.3.4`5",
            "1.2.3.4^5",
            "1.2.3.4=5",
            "1.2.3.4+5",
            "1.2.3.4-5",
            "1.2.3.4,5",
            "1.2.3.4.5.6.7.8.9.10.11.12.13.14.15.16.17.18.19.20",
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))


class InputTypeTests(unittest.TestCase):
    def test_non_string_inputs_rejected(self):
        for value in (
            None,
            1,
            1.0,
            b"1.2.3.4",
            ["1", "2", "3", "4"],
            ("1", "2", "3", "4"),
            {"1", "2", "3", "4"},
            True,
            False,
            object(),
        ):
            with self.subTest(value=value):
                self.assertFalse(is_valid_ipv4(value))


class LongInputTests(unittest.TestCase):
    def test_excessively_long_input_rejected_without_exception(self):
        long_value = "1." * 10000 + "1"
        self.assertFalse(is_valid_ipv4(long_value))

    def test_very_long_octet_rejected_without_exception(self):
        long_value = "1.2.3." + "9" * 100000
        self.assertFalse(is_valid_ipv4(long_value))

    def test_empty_string_rejected(self):
        self.assertFalse(is_valid_ipv4(""))

    def test_only_dots_rejected(self):
        self.assertFalse(is_valid_ipv4("...."))
        self.assertFalse(is_valid_ipv4("."))


if __name__ == "__main__":
    unittest.main()
