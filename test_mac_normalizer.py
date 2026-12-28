from __future__ import annotations

import unittest

from mac_normalizer import normalize_mac


class NormalizeMacTests(unittest.TestCase):
    def assert_invalid(self, value: object) -> None:
        with self.assertRaises(ValueError):
            normalize_mac(value)

    def test_colon_form(self) -> None:
        self.assertEqual(
            normalize_mac("AA:BB:CC:DD:EE:FF"), "aa:bb:cc:dd:ee:ff"
        )

    def test_dash_form_lower_and_mixed(self) -> None:
        self.assertEqual(
            normalize_mac("aa-bb-cc-dd-ee-ff"), "aa:bb:cc:dd:ee:ff"
        )
        self.assertEqual(
            normalize_mac("Aa-Bb-Cc-Dd-Ee-Ff"), "aa:bb:cc:dd:ee:ff"
        )

    def test_dotted_form_upper_and_mixed(self) -> None:
        self.assertEqual(
            normalize_mac("AABB.CCDD.EEFF"), "aa:bb:cc:dd:ee:ff"
        )
        self.assertEqual(
            normalize_mac("aB3c.4D5e.F678".replace(" ", "")),
            "ab:3c:4d:5e:f6:78",
        )

    def test_mixed_separators_rejected(self) -> None:
        self.assert_invalid("AA:BB-CC:DD-EE:FF")

    def test_missing_and_extra_groups_rejected(self) -> None:
        self.assert_invalid("AA:BB:CC:DD:EE")
        self.assert_invalid("AA:BB:CC:DD:EE:FF:00")

    def test_surrounding_spaces_rejected(self) -> None:
        self.assert_invalid(" AA:BB:CC:DD:EE:FF")
        self.assert_invalid("AA:BB:CC:DD:EE:FF ")

    def test_non_ascii_rejected(self) -> None:
        self.assert_invalid("AA:BB:CC:DD:EE:FF\u00e9")

    def test_non_string_inputs_rejected(self) -> None:
        self.assert_invalid(123456789012)
        self.assert_invalid(None)
        self.assert_invalid(b"AABBCCDDEEFF")
        self.assert_invalid(["AABB.CCDD.EEFF"])

    def test_unaccepted_forms_rejected(self) -> None:
        self.assert_invalid("AABBCCDDEEFF")
        self.assert_invalid("AA BB CC DD EE FF")

    def test_trailing_control_whitespace_rejected(self) -> None:
        self.assert_invalid("AA:BB:CC:DD:EE:FF\n")


if __name__ == "__main__":
    unittest.main()
