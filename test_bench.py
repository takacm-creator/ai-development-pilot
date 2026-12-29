"""Check the comparison itself: known-good and known-bad replies must score so."""

import json
import re
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import bench
from bench_cases import CRITERIA, HIDDEN, REFERENCE, SPECS, variants
from models import ModelError, OverBudget, Reply
from test_live import local

NOTHING = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n"


def reviewer(source):
    names = re.findall(r"def (test\w+)", source)
    covers = dict.fromkeys(CRITERIA[3], names[0])
    return {"tests": source, "covers": covers, "extra": "more", "journey": "use"}


class BenchTests(unittest.TestCase):
    def trial(self, role, *replies, name="all", issue=3):
        waiting, prompts = list(replies), []

        def ask(model, prompt, purse, label):
            prompts.append(prompt)
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Reply(reply, 10, 2.0)

        trial = bench.Trial(None, local, ask)
        row = trial.run((role, "lab/model", issue, name, 0))
        self.assertEqual(waiting, [])
        self.assertNotIn("class Hidden", "".join(prompts))
        json.dumps(row)
        return row

    def code(self, source, issue=3):
        module = SPECS[issue]["module"]
        tests = HIDDEN[issue].replace("Hidden", "Own")
        files = {f"{module}.py": source, f"test_{module}.py": tests}
        return {"files": files, "self_review": "checked"}

    def test_hidden_tests_separate_reference_from_every_defect(self):
        for issue, reference in REFERENCE.items():
            module = f"{SPECS[issue]['module']}.py"
            for name, source, bad in variants(issue):
                with self.subTest(issue=issue, name=name):
                    self.assertEqual(source == reference, not bad)
                    files = {module: source, "test_hidden.py": HIDDEN[issue]}
                    self.assertEqual(local("tests", files)[0] != 0, bad)

    def test_developer(self):
        self.assertEqual(self.trial("developer", self.code(REFERENCE[3]))["right"], 1)
        bad = REFERENCE[3].replace("<= 32", "<= 33")
        self.assertEqual(self.trial("developer", self.code(bad))["right"], 0)
        self.assertTrue(self.trial("developer", {"files": {}})["unusable"])

    def test_wrong_own_test_is_told_apart_from_wrong_code(self):
        reply = self.code(REFERENCE[3])
        name = "test_cidr_validator.py"
        reply["files"][name] = reply["files"][name].replace("range(33)", "range(34)")
        row = self.trial("developer", reply)
        self.assertEqual(row["right"], 0)
        self.assertIn("own tests are wrong", row["note"])
        self.assertEqual(row["replies"], [reply])
        bad = self.trial("developer", self.code(REFERENCE[3].replace("<= 32", "<= 33")))
        self.assertIn("own tests fail", bad["note"])

    def test_exit_code_counts_even_after_a_passing_summary(self):
        for target in ("test_hidden.py", "test_cidr_validator.py"):

            def runner(stage, files, target=target):
                code, log = local(stage, files)
                return (3 if target in files and code == 0 else code), log

            def ask(model, prompt, purse, label):
                return Reply(self.code(REFERENCE[3]), 10, 2.0)

            with self.subTest(target):
                trial = bench.Trial(None, runner, ask)
                row = trial.run(("developer", "lab/model", 3, "all", 0))
                self.assertEqual(row["right"], 0)

    def test_architect_is_judged_by_what_gets_built(self):
        plan = {
            "goal": "g",
            "interfaces": "i",
            "steps": ["s"],
            "criteria": {"A1": "range"},
        }
        row = self.trial("architect", plan, self.code(REFERENCE[3]))
        self.assertEqual((row["right"], row["cost"], row["seconds"]), (1, 20, 4.0))
        self.assertTrue(self.trial("architect", plan | {"criteria": {}})["unusable"])

    def test_qa_verdicts(self):
        strict = reviewer(HIDDEN[3])
        lax = reviewer(NOTHING + "        import cidr_validator\n")
        wrong = reviewer(NOTHING + "        self.fail()\n")
        for reply, name, expected in (
            (strict, "booleans", "right"),
            (strict, "reference", "right"),
            (lax, "booleans", "missed"),
            (wrong, "reference", "false alarm"),
            (wrong, "booleans", "unusable"),
            (strict | {"covers": {}}, "reference", "unusable"),
        ):
            with self.subTest(expected=expected, name=name):
                row = self.trial("qa", reply, name=name)
                self.assertEqual(row[expected], 1)

    def test_e2e_runs_once_against_every_variant(self):
        row = self.trial("e2e", reviewer(HIDDEN[3]))
        self.assertEqual((row["right"], row["of"], row["defects"]), (4, 4, 3))
        wrong = self.trial("e2e", reviewer(NOTHING + "        self.fail()\n"))
        counts = [wrong.get(k, 0) for k in ("right", "false alarm", "unusable", "of")]
        self.assertEqual(counts, [0, 1, 3, 4])
        broken = self.trial("e2e", reviewer("import nothing_here\n" + HIDDEN[3]))
        self.assertEqual((broken.get("right", 0), broken["unusable"]), (0, 4))

    def test_every_failure_keeps_the_true_denominators(self):
        for role, name, size in (
            ("qa", "booleans", (1, 1)),
            ("qa", "reference", (1, 0)),
            ("e2e", "all", (4, 3)),
            ("developer", "all", (1, 0)),
        ):
            with self.subTest(role=role, name=name):
                row = self.trial(role, ModelError("bad", None), name=name)
                self.assertEqual((row["of"], row["defects"]), size)
                self.assertEqual(row["unusable"], row["of"])
                self.assertEqual(row["cost"], bench.RESERVE)

    def test_builder_failure_is_not_the_architects_fault(self):
        plan = {"goal": "g", "interfaces": "i", "steps": ["s"], "criteria": {"A": "r"}}
        row = self.trial("architect", plan, ModelError("timeout", 5))
        self.assertIn("void", row)
        self.assertNotIn("of", row)
        self.assertEqual(row["cost"], 15)

    def test_cut_off_line_is_skipped_and_the_next_row_survives(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows"
            self.assertEqual(bench.load(path), [])
            bench.append(path, {"a": 1})
            with path.open("a") as out:
                out.write('{"key": ["qa"')
            bench.append(path, {"b": 2})
            bench.append(path, {"c": 3})
            self.assertEqual(bench.load(path), [{"a": 1}, {"b": 2}, {"c": 3}])

    def test_model_failure_is_scored_and_charged(self):
        row = self.trial("qa", ModelError("bad", 7), name="reference")
        self.assertEqual((row["cost"], row["of"]), (7, 1))
        table = bench.report([row, self.trial("e2e", reviewer(HIDDEN[3]))])
        self.assertIn("4/4", table)
        self.assertIn("0/1", table)

    def test_reaching_the_ceiling_is_not_a_model_failure(self):
        row = self.trial("qa", OverBudget("ceiling", 0), name="reference")
        self.assertIn("void", row)
        self.assertTrue(row["stop"])
        self.assertNotIn("unusable", row)

    def test_plan_is_fair_to_every_model(self):
        keys = list(bench.plan())
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(keys), 4 * 3 * (2 + 2 + 4 + 2))
        first = [{model for _, model, *_ in keys[n : n + 4]} for n in range(0, 48, 4)]
        self.assertEqual(first, [set(bench.MODELS)] * 12)

    def test_gate_never_lets_reservations_pass_the_limit(self):
        gate = bench.Gate(bench.LIMIT - 2 * bench.RESERVE)
        self.assertTrue(gate.enter())
        self.assertTrue(gate.enter())
        waiting = []
        thread = Thread(target=lambda: waiting.append(gate.enter()))
        thread.start()
        thread.join(0.2)
        self.assertEqual(waiting, [])  # It waits for a call in flight.
        gate.leave(0)
        thread.join(5)
        self.assertEqual(waiting, [True])
        gate.leave(1)
        gate.leave(bench.RESERVE)
        self.assertFalse(gate.enter())
        self.assertTrue(gate.closed)

    def test_crash_counts_in_full_and_stops_the_run(self):
        gates, real = [], bench.Gate

        def make(spent):
            gates.append(real(spent))
            return gates[-1]

        with (
            TemporaryDirectory() as tmp,
            patch.object(bench, "Gate", make),
            patch.object(bench, "WORKERS", 1),
            patch.object(bench.live, "docker", lambda image: local),
            patch.object(bench.Trial, "run", side_effect=RuntimeError("bug")) as run,
        ):
            paths = [str(Path(tmp) / name) for name in ("rows", "purse")]
            with self.assertRaises(RuntimeError):
                bench.main("image", *paths, "2")
        self.assertEqual(run.call_count, 1)
        (gate,) = gates
        found = (gate.active, gate.closed, gate.spent)
        self.assertEqual(found, (0, True, bench.RESERVE))

    def test_whole_run_stops_at_the_limit_and_resumes(self):
        def ask(model, prompt, purse, label):
            purse.settle(purse.reserve(label, bench.RESERVE), 60_000)
            return Reply({}, 60_000, 1.0)

        with (
            TemporaryDirectory() as tmp,
            patch.object(bench.live, "docker", lambda image: local),
            patch.object(bench.Trial.__init__, "__defaults__", (ask,)),
            redirect_stdout(StringIO()) as out,
        ):
            paths = [str(Path(tmp) / name) for name in ("rows", "purse")]
            bench.main("image", *paths, "2")
            self.assertEqual(len(bench.load(Path(paths[0]))), 2)
            bench.main("image", *paths)
            self.assertEqual(len(bench.load(Path(paths[0]))), 4)
            self.assertEqual(bench.used(paths[1]), 240_000)
        self.assertIn("stopped early", out.getvalue())
