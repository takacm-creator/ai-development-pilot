import unittest
from subnet_mask import mask_to_prefix


class TestMaskToPrefix(unittest.TestCase):
    def test_valid_contiguous_masks(self):
        cases = {
            '255.255.255.0': 24,
            '255.255.254.0': 23,
            '255.255.0.0': 16,
            '128.0.0.0': 1,
            '255.255.255.254': 31,
        }
        for mask, expected in cases.items():
            with self.subTest(mask=mask):
                result = mask_to_prefix(mask)
                self.assertEqual(result, expected)
                self.assertIs(type(result), int)

    def test_all_ones_returns_32(self):
        result = mask_to_prefix('255.255.255.255')
        self.assertEqual(result, 32)
        self.assertIs(type(result), int)

    def test_all_zeros_returns_0(self):
        result = mask_to_prefix('0.0.0.0')
        self.assertEqual(result, 0)
        self.assertIs(type(result), int)

    def test_non_text_inputs_raise_value_error(self):
        for value in (24, None, b'255.255.255.0', []):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    mask_to_prefix(value)

    def test_empty_and_whitespace_raise_value_error(self):
        masks = [
            '',
            ' ',
            '255.255.255.0 ',
            ' 255.255.255.0',
            '\t255.255.255.0',
            '255.255.255.0\t',
            '255.255.255.0\n',
            '255.255.255.0\r',
            '255.255. 255.0',
            '255.255.255.0\r\n',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_signs_non_ascii_digits_and_punctuation_raise_value_error(self):
        masks = [
            '+255.255.255.0',
            '-255.255.255.0',
            '255.255.255.0x',
            '255.255.255.0!',
            '255.255.255.0/24',
            '２５５.255.255.0',
            '255.255.255.０',
            '255.255.255.٠',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_wrong_part_count_or_empty_part_raises_value_error(self):
        masks = [
            '255.255.255',
            '255.255.255.0.0',
            '255..255.0',
            '255.255.255.0.',
            '.255.255.255.0',
            '255.255.255.',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_octet_above_255_raises_value_error(self):
        masks = [
            '255.255.255.256',
            '999.0.0.0',
            '256.0.0.0',
            '0.0.0.300',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_leading_zero_raises_value_error(self):
        masks = [
            '255.255.255.00',
            '255.255.255.01',
            '0255.255.255.0',
            '00.0.0.0',
            '255.255.255.000',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_zero_before_one_and_wildcard_raise_value_error(self):
        masks = [
            '255.0.255.0',
            '255.255.255.1',
            '0.0.0.255',
            '128.0.128.0',
            '254.255.255.255',
        ]
        for mask in masks:
            with self.subTest(mask=mask):
                with self.assertRaises(ValueError):
                    mask_to_prefix(mask)

    def test_required_table(self):
        valid_cases = [
            ('255.255.255.0', 24),
            ('255.255.254.0', 23),
            ('255.255.255.255', 32),
            ('0.0.0.0', 0),
        ]
        for mask, expected in valid_cases:
            with self.subTest(mask=mask):
                self.assertEqual(mask_to_prefix(mask), expected)

        invalid_cases = [
            '255.0.255.0',
            '0.0.0.255',
            '255.255.255.256',
            '255.255.255.00',
            '255.255.255',
            24,
        ]
        for value in invalid_cases:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    mask_to_prefix(value)
