import unittest

from pilot import normalize_label


class TestNormalizeLabel(unittest.TestCase):
    def test_mixed_case_is_lowercased(self):
        self.assertEqual(normalize_label("Hello World"), "hello world")

    def test_tabs_and_newlines_collapse(self):
        self.assertEqual(normalize_label("a\tb\n c"), "a b c")

    def test_empty_input_returns_empty(self):
        self.assertEqual(normalize_label(""), "")

    def test_whitespace_only_returns_empty(self):
        self.assertEqual(normalize_label("   \t\n  "), "")

    def test_punctuation_is_preserved(self):
        self.assertEqual(normalize_label("Hello, World!"), "hello, world!")


if __name__ == "__main__":
    unittest.main()
