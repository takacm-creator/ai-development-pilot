"""Check the owner's table of expected results and the tool for draft issues."""

import unittest
from contextlib import redirect_stderr
from io import StringIO

import live
import spec
from publisher import Refused, matches, table
from test_live import BAD, GOOD, local

HEAD = "| Call | Expected |\n|---|---|\n"
ROWS = """| `is_valid_prefix_length(24)` | `True` |
| `is_valid_prefix_length(33)` | `False` |
| `is_valid_prefix_length(True)` | `False` |
"""
DRAFT = f"""# Double a number

Provide double(n) for integers.

{HEAD}| `double(2)` | `4` |
| `double("x")` | ValueError |

Module: double_it
"""
DOUBLE = """def double(n):
    if type(n) is not int:
        raise ValueError("not an integer")
    return 2 * n
"""


class TableTests(unittest.TestCase):
    def test_usable_tables(self):
        self.assertEqual(table("Title\n\nNo table, only a line.\n\n---\n"), [])
        spec = (
            "Title\n\nText\n\n|call|EXPECTED|\n| :-- | --: |\n"
            '|`f( "a",  b=[1])`|`{"x": (1, 2)}`|\n'
            "  | f(-1) | ValueError |\n| `f(None)` | `TypeError` |\n"
            "| `f('ValueError')` | `'ValueError'` |\n| `f('é')` | `''` |\n\nModule: m\n"
        )
        self.assertEqual(
            table(spec),
            [
                ["f('a', b=[1])", "{'x': (1, 2)}", "result"],
                ["f(-1)", "ValueError", "refused"],
                ["f(None)", "TypeError", "refused"],
                ["f('ValueError')", "'ValueError'", "result"],
                ["f('\\xe9')", "''", "result"],
            ],
        )

    def test_text_without_a_table_is_left_alone(self):
        for text in (
            "Steps:\n\n- |\n- a\n",
            "Remove tags such as `<table>` or `<TABLE border>`.\n",
            "Use a|b or a - b.\n\n- - -\n",
        ):
            self.assertEqual(table(f"Title\n\n{text}\nModule: m\n"), [], text)

    def test_every_other_table_is_refused_with_a_reason(self):
        row = "| `f(1)` | `1` |\n"
        for text, reason in (
            (HEAD + row + "\xa0\nf(2) | 2\n", "empty line"),
            (HEAD + row + "\x0c\nf(2) | 2\n", "empty line"),
            (HEAD + "| `f(1)` | `-2j` |\n", "row 1: this is not a plain value"),
            (HEAD, "1 to 12 rows"),
            (HEAD + "".join(f"| f({n}) | 1 |\n" for n in range(13)), "1 to 12 rows"),
            ("| Input | Expected |\n|---|---|\n" + row, "heads"),
            ("Call | Expected\n---|---\nf(1) | 1\n", "empty line"),
            (HEAD + row + "`f(2)` | `2`\n", "empty line"),
            (HEAD + row + "More text\n", "empty line"),
            ("Text\n" + HEAD + row, "empty line"),
            ("Call | Expected\n---\t|\t---\nf(1) | 1\n", "empty line"),
            ("- Call | Expected\n  ---|---\n  f(1) | 1\n", "empty line"),
            ("".join(f"> {x}\n" for x in (HEAD + row).splitlines()), "quote"),
            ("> Call | Expected\n> ---|---\n> f(1) | 1\n", "quote"),
            ("<TABLE><tr><td>f(1)</td><td>1</td></tr></TABLE>\n", "HTML"),
            ("Text\rCall | Expected\r---|---\rf(1) | 1\n", "empty line"),
            ("| Call | Expected |\n" + row, "dashes"),
            (HEAD + row + "\n" + row, "gaps"),
            (HEAD + "| `f(1)` | `1` | x |\n", "two cells"),
            (HEAD + "| `f('a|b')` | `1` |\n", "two cells"),
            (HEAD + row + row, "twice"),
            (HEAD + "| `f(x)` | `1` |\n", "row 1: this is not a plain call"),
            (HEAD + "| `m.f(1)` | `1` |\n", "row 1"),
            (HEAD + "| `_f(1)` | `1` |\n", "row 1"),
            (HEAD + "| `f(*[1])` | `1` |\n", "row 1"),
            (HEAD + "| `f(1e999)` | `1` |\n", "row 1"),
            (HEAD + row + "| `f(2)` | five |\n", "row 2: this is not a plain value"),
            (HEAD + "| `f(2)` | |\n", "row 1"),
            (HEAD + "| `f(2)` | KeyError |\n", "row 1"),
            (HEAD + "| `f(2)` | `'" + "a" * 120 + "'` |\n", "too long"),
        ):
            with self.subTest(text), self.assertRaisesRegex(Refused, reason):
                table(f"Title\n\n{text}\nModule: m\n")

    def test_comparison_is_exact(self):
        source = (
            "def f(n):\n    if n == 9:\n        raise ValueError\n"
            "    if n == 8:\n        return [][n]\n"
            "    return {1: 1, 2: (1, 2), 3: {'b': 1, 'a': 2}, 4: 'a  b'}[n]\n"
        )
        right = [
            ["f(1)", "1", "result"],
            ["f(2)", "(1, 2)", "result"],
            ["f(3)", "{'a': 2, 'b': 1}", "result"],
            ["f(4)", "'a  b'", "result"],
            ["f(9)", "ValueError", "refused"],
        ]
        found = live.compare("m", source, right, local)["actual"]
        self.assertEqual(
            found[2:4], [["{'b': 1, 'a': 2}", "result"], ["'a  b'", "result"]]
        )
        for row, words in (
            (["f(1)", "True", "result"], "should give True but gives 1"),
            (["f(1)", "1.0", "result"], "should give 1.0 but gives 1"),
            (["f(2)", "[1, 2]", "result"], "gives (1, 2)"),
            (["f(2)", "(True, 2)", "result"], "gives (1, 2)"),
            (["f(3)", "{'a': 2, 'b': True}", "result"], "gives {'b': 1, 'a': 2}"),
            (["f(1)", "ValueError", "refused"], "should be refused with ValueError"),
            (["f(9)", "TypeError", "refused"], "is refused with ValueError"),
            (["f(9)", "'ValueError'", "result"], "is refused with ValueError"),
            (["f(8)", "ValueError", "refused"], "but fails with IndexError"),
            (["g(1)", "1", "result"], "but fails with AttributeError"),
            (["f(1, 2)", "TypeError", "refused"], "does not accept these arguments"),
        ):
            with self.subTest(row):
                data = live.compare("m", source, [right[0], row], local)
                self.assertNotEqual(data["exit_code"], 0)
                self.assertNotIn("actual", data)
                self.assertIn(words, data["mismatch"])
                self.assertIn(words, data["log"])

    def test_values_that_python_calls_equal_are_told_apart(self):
        for found, wanted in (
            ("0.0", "-0.0"),
            ("{True}", "{1}"),
            ("{1.0}", "{1}"),
            ("{True: 'a'}", "{1: 'a'}"),
            ("[{1.0}]", "[{1}]"),
            ("float('nan')", "'nan'"),
            ("type('int', (int,), {})(1)", "1"),
        ):
            with self.subTest(found):
                source = f"def f():\n    return {found}\n"
                data = live.compare("m", source, [["f()", wanted, "result"]], local)
                self.assertIn("mismatch", data)
                self.assertFalse(matches(found, wanted))
        source = "def f():\n    return {3, 1, 2}, {'b': None, 'a': b'x'}\n"
        wanted = "({1, 2, 3}, {'a': b'x', 'b': None})"
        data = live.compare("m", source, [["f()", wanted, "result"]], local)
        self.assertTrue(matches(data["actual"][0][0], wanted))

    def test_refusal_may_use_a_more_specific_error(self):
        source = "import json\ndef f(text):\n    return json.loads(text)\n"
        rows = [
            ["f('x')", "ValueError", "refused"],
            ["f(None)", "TypeError", "refused"],
        ]
        found = live.compare("m", source, rows, local)["actual"]
        self.assertEqual(found, [["ValueError", "refused"], ["TypeError", "refused"]])

    def test_result_that_cannot_be_written_out_is_named(self):
        loop = "def f():\n    a = []\n    a.append(a)\n    return a\n"
        for source in ("def f():\n    return 10 ** 5000\n", loop):
            data = live.compare("m", source, [["f()", "[]", "result"]], local)
            words = "f() should give [] but gives a result that cannot be shown"
            self.assertEqual(data["mismatch"], words)

    def test_row_that_never_finishes_is_named(self):
        source = "import os\ndef f(n):\n    return n if n == 1 else os._exit(3)\n"
        rows = [["f(1)", "1", "result"], ["f(2)", "2", "result"]]
        data = live.compare("m", source, rows, local)
        self.assertIn("f(2) should give 2 but gives no answer", data["mismatch"])


class DraftTests(unittest.TestCase):
    def test_good_draft_becomes_a_link_without_the_label(self):
        link = spec.check(DRAFT, DOUBLE)
        self.assertIn("/issues/new?title=Double%20a%20number&body=Provide", link)
        self.assertNotIn("ai-ready", link)
        self.assertNotIn("not%20an%20integer", link)

    def test_validator_that_never_refuses_is_only_pointed_out(self):
        draft = (
            f"Even\n\nText\n\n{HEAD}| `is_even(3)` | `False` |\n\nModule: even_check\n"
        )
        with redirect_stderr(StringIO()) as said:
            link = spec.check(draft, "def is_even(n):\n    return n % 2 == 0\n")
        self.assertIn("issues/new", link)
        self.assertIn("only one kind", said.getvalue())

    def test_bad_drafts_are_refused(self):
        for draft, reference, reason in (
            (DRAFT.replace("`4`", "`5`"), DOUBLE, "should give 5 but gives 4"),
            (DRAFT.replace("double_it", "vlan_list"), DOUBLE, "already used"),
            (DRAFT.replace("Module", "Name"), DOUBLE, "Module"),
            ("Title\n\nText\n\nModule: double_it\n", DOUBLE, "no table"),
            (DRAFT, "import os\n" + DOUBLE, "safety check"),
            (DRAFT + "x" * 7000, DOUBLE, "too long"),
        ):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                spec.check(draft, reference)


class DeveloperTests(unittest.TestCase):
    def test_table_finds_a_mistake_that_other_tests_miss(self):
        rows = table(f"T\n\n{HEAD}{ROWS}\n")
        self.assertIn("actual", live.compare("m", GOOD, rows, local))
        data = live.compare("m", BAD, rows, local)
        self.assertIn("(True) should give False but gives True", data["mismatch"])
