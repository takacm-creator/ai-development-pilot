from __future__ import annotations

import unittest

from vlan_compact import compact_vlans


class CompactVlansTests(unittest.TestCase):
    def test_a1_basic_mixed_output(self):
        self.assertEqual(compact_vlans([22, 10, 20, 21]), "10,20-22")

    def test_a2_pair_is_range_and_single_alone(self):
        self.assertEqual(compact_vlans([5, 6]), "5-6")
        self.assertEqual(compact_vlans([7]), "7")

    def test_a3_input_order_does_not_matter(self):
        self.assertEqual(compact_vlans([3, 1, 2]), "1-3")

    def test_a4_duplicates_counted_once(self):
        self.assertEqual(compact_vlans([4, 4, 4]), "4")

    def test_a5_boundaries_and_mixed_ranges(self):
        self.assertEqual(compact_vlans([1, 2, 9, 10, 4094]), "1-2,9-10,4094")

    def test_a6_empty_list_raises(self):
        with self.assertRaises(ValueError):
            compact_vlans([])

    def test_a7_out_of_range_raises(self):
        for bad in (0, 4095, [5000], [-1], [4094, 0]):
            with self.assertRaises(ValueError):
                compact_vlans(bad)

    def test_a8_bools_raise(self):
        for bad in ([True], [False], [1, True]):
            with self.assertRaises(ValueError):
                compact_vlans(bad)

    def test_a9_non_list_inputs_raise(self):
        for bad in ("1,2", (1, 2), None, 5):
            with self.assertRaises(ValueError):
                compact_vlans(bad)

    def test_a10_non_int_elements_raise(self):
        with self.assertRaises(ValueError):
            compact_vlans([1, "2", 3.0])

    def test_a11_gaps_stay_singles_no_space(self):
        self.assertEqual(compact_vlans([8, 3]), "3,8")

    def test_a12_long_runs_collapse_to_first_last(self):
        self.assertEqual(compact_vlans([100, 101, 102, 103, 200]), "100-103,200")


if __name__ == "__main__":
    unittest.main()
