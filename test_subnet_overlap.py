"""Unit tests for :mod:`subnet_overlap`.

Run with::

    python3 -m unittest discover -v
"""

import time
import unittest

from subnet_overlap import networks_overlap


class OverlapExamplesTest(unittest.TestCase):
    """Examples given verbatim in the issue."""

    def test_issue_example_subnet_of_24_returns_true(self) -> None:
        self.assertIs(networks_overlap("192.168.1.0/24", "192.168.1.128/25"), True)

    def test_issue_example_disjoint_24s_returns_false(self) -> None:
        self.assertIs(networks_overlap("192.168.1.0/24", "192.168.2.0/24"), False)

    def test_issue_example_slash8_contains_slash16_returns_true(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", "10.1.0.0/16"), True)

    def test_issue_example_adjacent_25s_returns_false(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/25", "10.0.0.128/25"), False)

    def test_issue_example_default_route_overlaps_everything(self) -> None:
        self.assertIs(networks_overlap("0.0.0.0/0", "192.168.1.0/24"), True)

    def test_issue_example_identical_host_routes_return_true(self) -> None:
        self.assertIs(networks_overlap("192.168.1.1/32", "192.168.1.1/32"), True)

    def test_issue_example_host_bits_set_returns_false(self) -> None:
        self.assertIs(networks_overlap("192.168.1.1/24", "192.168.1.0/24"), False)


class OverlapSemanticsTest(unittest.TestCase):
    """Identity, containment, disjointness and adjacency."""

    def test_identical_networks_return_true(self) -> None:
        self.assertIs(networks_overlap("172.16.0.0/12", "172.16.0.0/12"), True)

    def test_host_route_inside_network_returns_true(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", "10.255.255.255/32"), True)

    def test_host_route_at_network_address_returns_true(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", "10.0.0.0/32"), True)

    def test_host_route_just_outside_network_returns_false(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", "11.0.0.0/32"), False)

    def test_adjacent_host_routes_return_false(self) -> None:
        self.assertIs(networks_overlap("192.168.1.1/32", "192.168.1.2/32"), False)

    def test_adjacent_networks_of_different_sizes_return_false(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/24", "10.0.1.0/23"), False)

    def test_deeply_nested_containment_returns_true(self) -> None:
        self.assertIs(networks_overlap("128.0.0.0/1", "200.100.50.25/32"), True)

    def test_disjoint_halves_of_address_space_return_false(self) -> None:
        self.assertIs(networks_overlap("0.0.0.0/1", "128.0.0.0/1"), False)

    def test_two_default_routes_overlap(self) -> None:
        self.assertIs(networks_overlap("0.0.0.0/0", "0.0.0.0/0"), True)

    def test_default_route_overlaps_top_host(self) -> None:
        self.assertIs(networks_overlap("0.0.0.0/0", "255.255.255.255/32"), True)


class SymmetryTest(unittest.TestCase):
    """The result must not depend on argument order."""

    PAIRS = [
        ("192.168.1.0/24", "192.168.1.128/25"),
        ("192.168.1.0/24", "192.168.2.0/24"),
        ("10.0.0.0/25", "10.0.0.128/25"),
        ("0.0.0.0/0", "8.8.8.8/32"),
        ("10.0.0.0/8", "10.1.0.0/16"),
        ("192.168.1.1/24", "192.168.1.0/24"),
        ("10.0.0.0/8", 42),
    ]

    def test_symmetry_for_all_pairs(self) -> None:
        for a, b in self.PAIRS:
            with self.subTest(a=a, b=b):
                self.assertIs(networks_overlap(a, b), networks_overlap(b, a))

    def test_containment_is_symmetric(self) -> None:
        self.assertIs(networks_overlap("10.1.0.0/16", "10.0.0.0/8"), True)

    def test_adjacency_is_symmetric(self) -> None:
        self.assertIs(networks_overlap("10.0.0.128/25", "10.0.0.0/25"), False)


class PrefixBoundaryTest(unittest.TestCase):
    """Prefix lengths 0..32 inclusive are accepted; others rejected."""

    def test_every_prefix_length_from_0_to_32_is_accepted(self) -> None:
        for prefix in range(33):
            with self.subTest(prefix=prefix):
                network = f"0.0.0.0/{prefix}"
                self.assertIs(networks_overlap(network, network), True)

    def test_prefix_33_is_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/33", "10.0.0.0/8"), False)

    def test_negative_prefix_is_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/-1", "10.0.0.0/8"), False)

    def test_large_prefix_is_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/320", "10.0.0.0/8"), False)

    def test_slash31_point_to_point_pair_overlap(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/31", "10.0.0.1/32"), True)

    def test_broadcast_host_route_is_accepted(self) -> None:
        self.assertIs(networks_overlap("255.255.255.255/32", "255.255.255.0/24"), True)


class HostBitsTest(unittest.TestCase):
    """Network strings with host bits set are invalid."""

    def test_host_bits_in_second_argument_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", "10.0.0.1/8"), False)

    def test_host_bits_in_default_route_rejected(self) -> None:
        self.assertIs(networks_overlap("0.0.0.1/0", "0.0.0.0/0"), False)

    def test_host_bits_in_last_bit_of_slash31_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.1/31", "10.0.0.0/24"), False)


class MalformedAddressTest(unittest.TestCase):
    """Malformed IPv4 addresses and notations are rejected."""

    def assertRejected(self, value: object) -> None:
        self.assertIs(networks_overlap(value, "0.0.0.0/0"), False)
        self.assertIs(networks_overlap("0.0.0.0/0", value), False)

    def test_octet_above_255_rejected(self) -> None:
        self.assertRejected("256.0.0.0/8")

    def test_too_few_octets_rejected(self) -> None:
        self.assertRejected("10.0.0/24")

    def test_too_many_octets_rejected(self) -> None:
        self.assertRejected("10.0.0.0.0/24")

    def test_empty_octet_rejected(self) -> None:
        self.assertRejected("10..0.0/24")

    def test_trailing_dot_rejected(self) -> None:
        self.assertRejected("10.0.0.0./24")

    def test_empty_string_rejected(self) -> None:
        self.assertRejected("")

    def test_hex_octet_rejected(self) -> None:
        self.assertRejected("0x0a.0.0.0/8")

    def test_signed_octet_rejected(self) -> None:
        self.assertRejected("+10.0.0.0/8")

    def test_leading_zero_octet_rejected(self) -> None:
        self.assertRejected("010.0.0.0/8")

    def test_leading_zero_multi_digit_prefix_rejected(self) -> None:
        self.assertRejected("10.0.0.0/08")

    def test_double_zero_prefix_rejected(self) -> None:
        self.assertRejected("0.0.0.0/00")

    def test_ipv6_network_rejected(self) -> None:
        self.assertRejected("2001:db8::/32")

    def test_ipv4_mapped_ipv6_rejected(self) -> None:
        self.assertRejected("::ffff:10.0.0.0/104")

    def test_missing_prefix_rejected(self) -> None:
        self.assertRejected("10.0.0.0")

    def test_empty_prefix_rejected(self) -> None:
        self.assertRejected("10.0.0.0/")

    def test_dotted_netmask_rejected(self) -> None:
        self.assertRejected("10.0.0.0/255.0.0.0")

    def test_wildcard_mask_rejected(self) -> None:
        self.assertRejected("10.0.0.0/0.255.255.255")

    def test_multiple_slashes_rejected(self) -> None:
        self.assertRejected("10.0.0.0/8/8")


class CharacterValidationTest(unittest.TestCase):
    """Non-ASCII digits, whitespace and control characters are rejected."""

    def assertRejected(self, value: str) -> None:
        self.assertIs(networks_overlap(value, "0.0.0.0/0"), False)
        self.assertIs(networks_overlap("0.0.0.0/0", value), False)

    def test_arabic_indic_digits_rejected(self) -> None:
        self.assertRejected("١٠.0.0.0/8")

    def test_fullwidth_digits_in_prefix_rejected(self) -> None:
        self.assertRejected("10.0.0.0/８")

    def test_superscript_digit_rejected(self) -> None:
        self.assertRejected("10.0.0.0/²")

    def test_leading_space_rejected(self) -> None:
        self.assertRejected(" 10.0.0.0/8")

    def test_trailing_newline_rejected(self) -> None:
        self.assertRejected("10.0.0.0/8\n")

    def test_internal_space_rejected(self) -> None:
        self.assertRejected("10.0.0.0 /8")

    def test_tab_rejected(self) -> None:
        self.assertRejected("10.0.0.0/\t8")

    def test_nul_character_rejected(self) -> None:
        self.assertRejected("10.0.0.0/8\x00")

    def test_non_breaking_space_rejected(self) -> None:
        self.assertRejected("10.0.0.0/8 ")


class TypeValidationTest(unittest.TestCase):
    """Only values whose exact type is ``str`` are accepted."""

    def test_none_rejected(self) -> None:
        self.assertIs(networks_overlap(None, "10.0.0.0/8"), False)

    def test_bytes_rejected(self) -> None:
        self.assertIs(networks_overlap(b"10.0.0.0/8", "10.0.0.0/8"), False)

    def test_integer_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8", 167772160), False)

    def test_ipaddress_object_rejected(self) -> None:
        import ipaddress

        net = ipaddress.IPv4Network("10.0.0.0/8")
        self.assertIs(networks_overlap(net, "10.0.0.0/8"), False)

    def test_tuple_rejected(self) -> None:
        self.assertIs(networks_overlap(("10.0.0.0", 8), "10.0.0.0/8"), False)

    def test_str_subclass_rejected(self) -> None:
        class FancyStr(str):
            pass

        self.assertIs(networks_overlap(FancyStr("10.0.0.0/8"), "10.0.0.0/8"), False)

    def test_hostile_str_subclass_does_not_raise(self) -> None:
        class HostileStr(str):
            def __len__(self) -> int:
                raise RuntimeError("boom")

            def split(self, *args: object, **kwargs: object) -> list[str]:
                raise RuntimeError("boom")

        self.assertIs(networks_overlap(HostileStr("10.0.0.0/8"), "10.0.0.0/8"), False)

    def test_both_arguments_invalid_returns_false(self) -> None:
        self.assertIs(networks_overlap(None, None), False)


class RobustnessTest(unittest.TestCase):
    """Return type, performance and long-input regression tests."""

    def test_return_type_is_exactly_bool(self) -> None:
        for args in [
            ("10.0.0.0/8", "10.0.0.0/8"),
            ("10.0.0.0/8", "11.0.0.0/8"),
            ("garbage", "10.0.0.0/8"),
            (None, 1),
        ]:
            with self.subTest(args=args):
                self.assertIs(type(networks_overlap(*args)), bool)

    def test_large_networks_do_not_enumerate_addresses(self) -> None:
        start = time.perf_counter()
        for _ in range(1000):
            networks_overlap("0.0.0.0/0", "0.0.0.0/1")
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_excessively_long_input_rejected_quickly(self) -> None:
        huge = "1" * 10_000_000 + ".0.0.0/8"
        start = time.perf_counter()
        result = networks_overlap(huge, "0.0.0.0/0")
        elapsed = time.perf_counter() - start
        self.assertIs(result, False)
        self.assertLess(elapsed, 0.05)

    def test_long_valid_looking_padding_rejected(self) -> None:
        self.assertIs(networks_overlap("10.0.0.0/8" + "0" * 1000, "10.0.0.0/8"), False)

    def test_regression_trailing_newline_not_accepted_by_dollar_anchor(self) -> None:
        # A naive ``re.match(r"...$")`` would accept a trailing "\n".
        self.assertIs(networks_overlap("10.0.0.0/8\n", "10.0.0.0/8"), False)

    def test_regression_ipaddress_netmask_forms_not_accepted(self) -> None:
        # ipaddress.IPv4Network accepts "/255.0.0.0" and "/0.255.255.255".
        self.assertIs(networks_overlap("10.0.0.0/255.0.0.0", "10.0.0.0/8"), False)
        self.assertIs(networks_overlap("10.0.0.0/0.255.255.255", "10.0.0.0/8"), False)


if __name__ == "__main__":
    unittest.main()
