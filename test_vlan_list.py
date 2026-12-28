from __future__ import annotations

import unittest

from vlan_list import expand_vlans


class ExpandVlansTests(unittest.TestCase):
    def test_a1_basic_list_and_range(self) -> None:
        self.assertEqual(expand_vlans("10,20-22"), [10, 20, 21, 22])

    def test_a2_non_string_raises(self) -> None:
        for bad in (4094, None, b"1", ["1"], 3.5, True):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    expand_vlans(bad)

    def test_a3_empty_string_raises(self) -> None:
        with self.assertRaises(ValueError):
            expand_vlans("")

    def test_a4_empty_items_raise(self) -> None:
        for bad in ("1,,2", ",1", "1,"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    expand_vlans(bad)

    def test_a5_leading_zeros_raise(self) -> None:
        with self.assertRaises(ValueError):
            expand_vlans("01,1-05")
        with self.assertRaises(ValueError):
            expand_vlans("00")

    def test_a6_bounds(self) -> None:
        with self.assertRaises(ValueError):
            expand_vlans("0,4095")
        self.assertEqual(expand_vlans("1,4094"), [1, 4094])

    def test_a7_single_number_range(self) -> None:
        self.assertEqual(expand_vlans("5-5"), [5])
        with self.assertRaises(ValueError):
            expand_vlans("6-5")

    def test_a8_repeats_and_overlaps_merged(self) -> None:
        self.assertEqual(expand_vlans("10,10,11-13,12"), [10, 11, 12, 13])

    def test_a9_spaces_rejected(self) -> None:
        for bad in ("1 ,2", " 1", "1 ", "1\t", "1\n2"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    expand_vlans(bad)

    def test_a10_other_separators_rejected(self) -> None:
        for bad in ("1;2", "1+2", "1.2"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    expand_vlans(bad)

    def test_a11_triple_range_rejected(self) -> None:
        with self.assertRaises(ValueError):
            expand_vlans("1-2-3")

    def test_a12_sorted_result_of_ints(self) -> None:
        result = expand_vlans("3,1,2")
        self.assertEqual(result, [1, 2, 3])
        self.assertIs(type(result), list)
        for element in result:
            self.assertIs(type(element), int)

    def test_negative_numbers_rejected(self) -> None:
        with self.assertRaises(ValueError):
            expand_vlans("-1,2")

    def test_full_range(self) -> None:
        self.assertEqual(len(expand_vlans("1-4094")), 4094)


if __name__ == "__main__":
    unittest.main()
