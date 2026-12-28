"""Check the planted mistakes and the scoring of the reviewer comparison."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import bench_review as bench
from models import ModelError, NotStarted, Purse, Reply
from test_live import local

RIGHT = """import unittest
from vlan_list import expand_vlans
class T(unittest.TestCase):
    def test_limit(self):
        with self.assertRaises(ValueError):
            expand_vlans("4095")
"""
KEY = ("lab/model", 17, "4095 accepted", 0)


def block(tests):
    return {"verdict": "block", "findings": [], "tests": tests}


class ReviewBenchTests(unittest.TestCase):
    def test_each_mistake_is_real_and_survives_the_developers_tests(self):
        for issue, name, old, new, call, expected in bench.MISTAKES:
            module = bench.SPECS[issue][0]
            line = f"self.assertEqual({call}, {expected})"
            if expected is ValueError:
                line = f"self.assertRaises(ValueError, lambda: {call})"
            check = (
                f"import unittest\nfrom {module} import *\n"
                f"class T(unittest.TestCase):\n    def test_it(self):\n        {line}\n"
            )
            good, bad = bench.files_for(issue), bench.planted(issue, old, new)
            with self.subTest(name):
                self.assertIs(
                    bench.fails(local, module, good[f"{module}.py"], check), False
                )
                self.assertIs(
                    bench.fails(local, module, bad[f"{module}.py"], check), True
                )
                self.assertEqual(local("build", bad)[0], 0)
                if issue not in bench.REFERENCE:
                    self.assertEqual(local("tests", bad)[0], 0)

    def test_scoring(self):
        wrong = RIGHT.replace("4095", "4094")
        for name, reply, expected in (
            ("4095 accepted", block(RIGHT), "proved"),
            ("4095 accepted", block(wrong), "noticed"),
            ("4095 accepted", block(""), "noticed"),
            ("4095 accepted", block("def f(:"), "noticed"),
            ("4095 accepted", {"verdict": "pass"}, "missed"),
            ("correct", {"verdict": "pass"}, "right"),
            ("correct", block(wrong), "false alarm"),
            ("correct", block(RIGHT), "unproved alarm"),
            ("correct", {"verdict": "maybe"}, "unusable"),
        ):
            with self.subTest(name, expected=expected):
                edit = next(m for m in bench.MISTAKES if m[1] == "4095 accepted")
                files = bench.files_for(17)
                if name != "correct":
                    files = bench.planted(17, *edit[2:4])
                self.assertEqual(bench.judge(17, name, files, reply, local), expected)

    def test_prompt_shows_the_planted_code_but_never_the_answer(self):
        def ask(model, prompt, purse, label):
            self.assertIn("number > 4095", prompt)
            self.assertNotIn("4095 accepted", prompt)
            return Reply(block(RIGHT), 70, 1.0)

        row = bench.trial(KEY, None, local, ask)
        self.assertEqual((row["result"], row["cost"]), ("proved", 70))
        self.assertIn("lab/model", bench.report([row]))

    def test_failed_calls(self):
        for error, expected in (
            (ModelError("late", None), {"result": "unusable", "cost": bench.RESERVE}),
            (NotStarted("ceiling", 0), {"void": "ceiling", "cost": 0}),
        ):

            def ask(*_, error=error):
                raise error

            row = bench.trial(KEY, None, local, ask)
            self.assertEqual({k: row[k] for k in expected}, expected)

    def test_only_review_calls_count_towards_the_limit(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "purse"
            purse = Purse(ledger, 1_000_000)
            purse.settle(purse.reserve("review:1:x", 100), 30)
            purse.reserve("review:1:y", 100)
            purse.reserve("17:qa", 100)
            self.assertEqual(bench.used(ledger), 130)

    def test_first_cases_mix_mistakes_and_correct_code(self):
        names = [name for _, name, _ in bench.cases()]
        self.assertEqual(len(names), len(set(bench.cases())))
        self.assertEqual(names[:8].count("correct"), 4)
        self.assertEqual(len(names), len(bench.MISTAKES) + 2 * len(bench.SPECS))
