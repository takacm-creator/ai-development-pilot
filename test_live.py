"""Run the live workflow with scripted replies and real unittest processes."""

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import live
from models import ModelError, Reply
from sandbox import RunnerError
from workflow import Blocked

GOOD = """def is_valid_prefix_length(value):
    return type(value) is int and 0 <= value <= 32
"""
BAD = """def is_valid_prefix_length(value):
    return isinstance(value, int) and 0 <= value <= 32
"""
HEAD = "import unittest\nfrom cidr_validator import is_valid_prefix_length as f\n\n"


def suite(name, line):
    return f"{HEAD}class T(unittest.TestCase):\n    def {name}(self):\n        {line}\n"


OWN = suite("test_range", "self.assertTrue(f(0))")
STRICT = suite("test_bool", "self.assertIs(f(True), False)")
PLAN = {
    "goal": "validate prefixes",
    "interfaces": "is_valid_prefix_length(value) -> bool",
    "steps": ["test", "code"],
    "criteria": {"A1": "booleans are rejected"},
}
QA = {"tests": STRICT, "covers": {"A1": "test_bool"}, "extra": "booleans"}
E2E = {"tests": STRICT, "journey": "validate a prefix"}
REVIEW = {
    "verdict": "pass",
    "findings": [],
    "tests": "",
    "examples": ["is_valid_prefix_length(24)", "is_valid_prefix_length(True)"],
}
FOUND = REVIEW | {
    "verdict": "block",
    "findings": [{"plain": "It accepts yes and no as numbers."}],
    "tests": STRICT,
}
WEAK = QA | {"tests": OWN, "covers": {"A1": "test_range"}}
BLIND = E2E | {"tests": OWN}  # Neither of these notices that BAD is wrong.


def code(module, tests=OWN):
    files = {"cidr_validator.py": module, "test_cidr_validator.py": tests}
    return {"files": files, "self_review": "checked"}


def local(stage, files):
    """Run code written in this file. Model output never reaches this runner."""
    with TemporaryDirectory() as tmp:
        for name, source in files.items():
            (Path(tmp) / name).write_text(source, encoding="utf-8")
        task = [Path(live.__file__).with_name("screen.py")]
        if stage != "build":
            task = ["-m", "unittest", "discover", "-s", ".", "-v"]
        done = subprocess.run(
            [sys.executable, "-B", *task],
            cwd=tmp,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    return done.returncode, done.stdout.decode().replace("\r", "")


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.asked = []

    def deliver(self, *replies, runner=local):
        waiting = list(replies)

        def ask(model, prompt, purse, label):
            if label.endswith(":review") and not waiting:
                return Reply(REVIEW, 0, 1.0)  # Tests about earlier stages.
            self.asked.append((label, model, prompt))
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Reply(reply, 100, 1.0)

        job = live.deliver(3, self.dir, None, runner, ask=ask)
        self.assertEqual(waiting, [])
        return job

    def outcome(self, job):
        return job["stage"], job["corrections"], job["spent"]

    def test_success_and_restart(self):
        job = self.deliver(PLAN, code(GOOD), QA, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 0, 400))
        self.assertEqual(self.outcome(self.deliver()), ("awaiting_human", 0, 400))
        self.assertIn("awaiting_human", live.summary(job))
        final = live.Store(self.dir, 3, live.TASKS[3]["spec"]).load(
            live.Revision(**job["revision"])
        )
        self.assertEqual(final["cidr_validator.py"], GOOD)

    def test_note_among_the_files_is_moved_out(self):
        reply = code(GOOD)
        reply["files"]["self_review"] = reply.pop("self_review")
        job = self.deliver(PLAN, reply, QA, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 0, 400))
        self.assertEqual(job["history"][1]["data"]["self_review"], "checked")
        final = live.Store(self.dir, 3, live.TASKS[3]["spec"]).load(
            live.Revision(**job["revision"])
        )
        self.assertEqual(sorted(final), ["cidr_validator.py", "test_cidr_validator.py"])

    def test_writer_testers_and_reviewer_come_from_different_companies(self):
        company = {role: name.split("/")[0] for role, name in live.MODELS.items()}
        self.assertNotEqual(company["developer"], company["e2e"])
        chosen = {company[role] for role in ("developer", "qa", "review")}
        self.assertEqual(len(chosen), 3)

    def test_review_shows_real_results(self):
        job = self.deliver(PLAN, code(GOOD), QA, E2E, REVIEW)
        self.assertEqual(self.outcome(job), ("awaiting_human", 0, 500))
        self.assertEqual(
            job["history"][-1]["data"]["examples"],
            [
                ["is_valid_prefix_length(24)", "True", "result"],
                ["is_valid_prefix_length(True)", "False", "result"],
            ],
        )
        label, model, prompt = self.asked[-1]
        self.assertEqual((label, model), ("3:review", live.MODELS["review"]))
        self.assertIn(GOOD, prompt)
        self.assertIn(live.TASKS[3]["spec"], prompt)

    def test_proved_mistake_returns_to_developer(self):
        replies = [PLAN, code(BAD), WEAK, BLIND, FOUND, code(GOOD), QA, E2E, REVIEW]
        job = self.deliver(*replies)
        self.assertEqual(self.outcome(job), ("awaiting_human", 1, 900))
        self.assertIn("It accepts yes and no as numbers.", self.asked[5][2])
        self.assertIn("test_bool", self.asked[5][2])

    def test_failing_review_test_counts_even_when_the_reviewer_says_pass(self):
        found = FOUND | {"verdict": "pass"}
        replies = [PLAN, code(BAD), WEAK, BLIND, found, code(GOOD), QA, E2E, REVIEW]
        self.assertEqual(self.deliver(*replies)["corrections"], 1)

    def test_doubt_without_proof_stops_the_job(self):
        for index, change in enumerate(
            (
                {"tests": ""},
                {"tests": None},
                {"tests": OWN},
                {"tests": "def broken("},
                {"tests": STRICT, "verdict": "maybe"},
                {"verdict": "block", "findings": "x", "tests": ""},
            )
        ):
            with self.subTest(index), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                job = self.deliver(PLAN, code(GOOD), QA, E2E, FOUND | change)
                self.assertEqual(self.outcome(job), ("blocked", 0, 500))

    def test_only_plain_calls_become_examples(self):
        for claim in (
            None,
            "text",
            [None, 3, "", "f", "f(", "1 + 1", "f(x)", "f(g(1))", "f(*[1])"],
            ["f(**{'a': 1})", "_f(1)", "a.f(1)", "f('`')", "f('a|b')"],
            ["f(" + "[" * 5000, f"f('{'a' * 200}')", "f(1); g(2)", "f(\0)"],
        ):
            self.assertEqual(live.calls(claim), [], claim)
        claims = ['f("a\\n")', "f( 'é' , b=2)", "f(1)", "f(1)"]
        shown = ["f('a\\n')", "f('\\xe9', b=2)", "f(1)"]
        self.assertEqual(live.calls(claims), shown)
        self.assertEqual(len(live.calls([f"f({n})" for n in range(20)])), 6)

    def test_examples_tell_refusals_from_crashes(self):
        source = (
            "class Odd:\n    def __repr__(self):\n        return 'a\\nb'\n"
            "def f(n):\n    if n < 0:\n        raise ValueError('x')\n"
            "    if n == 9:\n        return [][n]\n    if n == 8:\n"
            "        return Odd()\n    return '`' if n == 1 else 'x' * n\n"
        )
        claims = ["g(1)", "f(2)", "f(1, 2)", "f(-1)", "f(9)", "f(300)"]
        rows = live.demonstrate("m", source, claims, local)
        self.assertEqual(
            rows[:3],
            [
                ["f(2)", "'xx'", "result"],
                ["f(-1)", "ValueError", "refused"],
                ["f(9)", "IndexError", "error"],
            ],
        )
        self.assertEqual((len(rows), len(rows[3][1])), (4, 80))
        claims = ["f(1)", "f(8)", "f(1e999)", "f(n=1, n=2)"]
        rows = live.demonstrate("m", source, claims, local)
        hidden = ["f(1)", "cannot be shown here", "result"]
        self.assertEqual(rows, [hidden, ["f(8)", "a b", "result"]])

    def test_docker_fault_in_the_examples_does_not_block_good_code(self):
        def runner(stage, files):
            if "test_examples.py" in files:
                raise RunnerError("no docker")
            return local(stage, files)

        job = self.deliver(PLAN, code(GOOD), QA, E2E, REVIEW, runner=runner)
        self.assertEqual(self.outcome(job), ("awaiting_human", 0, 500))
        self.assertEqual(job["history"][-1]["data"]["examples"], [])
        self.assertEqual(job["history"][-1]["data"]["notes"], [live.NO_EXAMPLES])

    def test_remarks_are_never_lost_silently(self):
        hidden = "The reviewer gave a remark that cannot be shown."
        unused = "The reviewer also wrote a test that could not be used."
        for change, notes in (
            ({"findings": [{"rule": "x"}, {"plain": "Odd."}]}, [hidden, "Odd."]),
            ({"findings": {"plain": "Odd."}}, ["Odd."]),
            ({"findings": "text"}, [hidden]),
            ({"tests": "def broken("}, [unused]),
            ({"findings": None}, []),
        ):
            with self.subTest(change), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                job = self.deliver(PLAN, code(GOOD), QA, E2E, REVIEW | change)
                self.assertEqual(job["stage"], "awaiting_human")
                self.assertEqual(job["history"][-1]["data"]["notes"], notes)

    def test_examples_that_cannot_be_trusted_are_left_out(self):
        for source in (
            "1 +",
            "def f(n):\n    raise SystemExit(0)\n",
            "def g(n):\n    return n\n",
        ):
            self.assertEqual(live.demonstrate("m", source, ["f(1)"], local), [])
        fake = "def f(n):\n    print('\\nEXAMPLES x [[0, 1, 9]]')\n    return n\n"
        rows = live.demonstrate("m", fake, ["f(1)"], local)
        self.assertEqual(rows, [["f(1)", "1", "result"]])

    def test_reviewers_see_only_what_their_role_allows(self):
        self.deliver(PLAN, code(GOOD), QA, E2E)
        prompts = {label.split(":")[1]: text for label, _, text in self.asked}
        self.assertIn(GOOD, prompts["qa"])
        self.assertNotIn(GOOD, prompts["e2e"])
        self.assertNotIn("booleans are rejected", prompts["e2e"])
        self.assertIn(live.TASKS[3]["spec"], prompts["e2e"])
        for label, model, _ in self.asked:
            self.assertEqual(model, live.MODELS[label.split(":")[1]])

    def test_qa_defect_returns_to_developer_with_evidence(self):
        job = self.deliver(PLAN, code(BAD), QA, code(GOOD), QA, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 1, 600))
        self.assertIn("<defect>", self.asked[3][2])
        self.assertIn("test_bool", self.asked[3][2])

    def test_e2e_defect_returns_to_architect_who_cannot_weaken(self):
        weak = QA | {"tests": OWN, "covers": {"A1": "test_range"}}
        plan = PLAN | {"goal": "easier", "criteria": {"A1": "anything", "A2": "bool"}}
        both = QA | {"covers": {"A1": "test_bool", "A2": "test_bool"}}
        job = self.deliver(PLAN, code(BAD), weak, E2E, plan, code(GOOD), both, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 1, 800))
        self.assertEqual(job["goal"], "validate prefixes")
        self.assertEqual(job["criteria"], {"A1": "booleans are rejected", "A2": "bool"})

    def test_unusable_developer_results_block(self):
        hollow = suite("test_nothing", "self.assertTrue(True)").replace(
            "from cidr_validator import is_valid_prefix_length as f\n", ""
        )
        extra = code(GOOD)
        extra["files"]["conftest.py"] = "pass"
        for index, reply in enumerate((code(GOOD, hollow), extra, {"files": []})):
            with self.subTest(index), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                job = self.deliver(PLAN, reply)
                self.assertEqual(self.outcome(job), ("blocked", 0, 200))

    def test_unusable_qa_evidence_blocks_without_blaming_the_code(self):
        for index, change in enumerate(
            (
                {"tests": "def broken("},
                {"tests": "x = 1"},
                {"tests": None},
                {"covers": {}},
                {"covers": {"A1": "test_imaginary"}},
                {"covers": ["A1"]},
                {"covers": {"A1": []}},
                {"covers": {"A1": ["test_bool", "test_imaginary"]}},
                {"extra": ""},
            )
        ):
            with self.subTest(index), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                job = self.deliver(PLAN, code(GOOD), QA | change)
                self.assertEqual(self.outcome(job), ("blocked", 0, 300))

    def test_tests_that_prove_nothing_never_pass(self):
        """Each of these once let a wrong module through."""
        wrong = "def is_valid_prefix_length(value):\n    return 'always wrong'\n"
        method = "    def test_bool"
        plain = suite("test_other", "pass") + "\ndef test_bool():\n    pass\n"
        for index, tests in enumerate(
            (
                STRICT.replace(method, f"    @unittest.skip('x')\n{method}"),
                STRICT.replace(method, f"    @unittest.expectedFailure\n{method}"),
                "import unittest\nraise unittest.SkipTest('x')\n" + STRICT,
                plain,
            )
        ):
            for stage in ("tests", "qa", "e2e"):
                with self.subTest(index, stage=stage), TemporaryDirectory() as tmp:
                    self.dir = Path(tmp)
                    easy = suite("test_bool", "self.assertTrue(f(0))")
                    replies = [PLAN, code(wrong, easy), QA | {"tests": easy}, E2E]
                    if stage == "tests":
                        replies = [PLAN, code(wrong, tests)]
                    elif stage == "qa":
                        replies[2:] = [QA | {"tests": tests}]
                    else:
                        replies[3] = E2E | {"tests": tests}
                    if tests is plain and stage != "qa":
                        continue  # Only QA cites test names.
                    self.assertEqual(self.deliver(*replies)["stage"], "blocked")

    def test_faked_report_is_stopped_before_the_module_runs(self):
        report = (
            "test_bool (test_qa.T.test_bool) ... ok\\n\\nRan 1 test in 0.1s\\n\\nOK\\n"
        )
        fake = (
            "def is_valid_prefix_length(value):\n"
            f"    os.write(2, b'\\n{report}')\n"
            "    os._exit(0)\n"
        )
        for head in ("import os\n", "import re\nos = re.enum.sys.modules['os']\n"):
            with self.subTest(head), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                files = {"cidr_validator.py": head + fake, "test_qa.py": STRICT}
                exit_code, log = local("qa", files)
                self.assertEqual((exit_code, live.passes(log)), (0, 1))  # It works.
                job = self.deliver(PLAN, code(head + fake), code(GOOD), QA, E2E)
                self.assertEqual(self.outcome(job), ("awaiting_human", 1, 500))
                self.assertIn("is not allowed", self.asked[-3][2])

    def test_developer_is_told_what_the_build_accepts(self):
        self.deliver(PLAN, code(GOOD), QA, E2E)
        prompts = {label.split(":")[1]: text for label, _, text in self.asked}
        self.assertIn(live.rules(), prompts["developer"])
        self.assertNotIn(live.rules(), prompts["qa"] + prompts["e2e"])

    def test_only_started_methods_count_as_evidence(self):
        log = (
            "test_a (test_qa.T.test_a) ... rejected True\nok\n"
            "test_b (test_qa.T.test_b)\nA docstring. ... ok\n"
            "test_e (test_other.T.test_e) ... ok\n"
        )
        names = {"test_qa.T.test_a", "test_qa.T.test_b"}
        self.assertEqual(live.started(log, "test_qa"), names)
        for tail, count in (
            ("OK", 2),
            ("OK (skipped=1)", 0),
            ("OK (expected failures=1)", 0),
            ("FAILED (failures=1)", 0),
            ("NO TESTS RAN", 0),
        ):
            text = f"Ran 2 tests in 0.001s\n\n{tail}\n"
            self.assertEqual(live.passes(text), count)
        warned = "coroutine 'T.test_a' was never awaited\nRan 1 test in 0.1s\n\nOK\n"
        self.assertEqual(live.passes(warned), 0)

    def test_output_during_a_test_does_not_hide_the_evidence(self):
        noisy = STRICT.replace(
            "        self.assert",
            "        import sys\n        print('noise', file=sys.stderr)\n"
            "        print('more', flush=True)\n        self.assert",
        )
        job = self.deliver(PLAN, code(GOOD), QA | {"tests": noisy}, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 0, 400))

    def test_citing_a_test_in_a_class_that_never_ran_is_no_evidence(self):
        wrong = "def is_valid_prefix_length(value):\n    return 'always wrong'\n"
        easy = suite("test_a", "self.assertTrue(f(0))")
        plain = "\nclass TestBool:\n    def test_a(self):\n        raise ValueError\n"
        claim = {"tests": easy + plain, "covers": {"A1": "TestBool.test_a"}}
        job = self.deliver(PLAN, code(wrong, easy), QA | claim)
        self.assertEqual(self.outcome(job), ("blocked", 0, 300))

    def test_developer_is_told_to_question_its_own_failing_test(self):
        bad_test = suite("test_range", "self.assertTrue(f(33))")
        job = self.deliver(PLAN, code(GOOD, bad_test), code(GOOD), QA, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 1, 500))
        self.assertIn("first decide which side is wrong", self.asked[2][2])
        self.assertIn("f(33)", self.asked[2][2])

    def test_reviewer_mistakes_are_not_blamed_on_the_code(self):
        unexpected = STRICT.replace(
            "    def test_bool", "    @unittest.expectedFailure\n    def test_bool"
        )
        setup = (
            "\nclass S(unittest.TestCase):\n    @classmethod\n"
            "    def setUpClass(cls):\n        undefined_name\n"
            "    def test_s(self):\n        pass\n"
        )
        for index, tests in enumerate(
            (
                "import missing_package\n" + STRICT,
                unexpected,
                STRICT + setup,
                HEAD + setup,
            )
        ):
            with self.subTest(index), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                job = self.deliver(PLAN, code(GOOD), QA | {"tests": tests})
                self.assertEqual(self.outcome(job), ("blocked", 0, 300))

    def test_missing_function_and_hang_are_defects(self):
        renamed = GOOD.replace("is_valid_prefix_length", "valid")
        own = OWN.replace("is_valid_prefix_length", "valid")
        job = self.deliver(PLAN, code(renamed, own), QA, code(GOOD), QA, E2E)
        self.assertEqual(self.outcome(job), ("awaiting_human", 1, 600))

        for exit_code in (live.STOPPED, 137, -9):

            def runner(stage, files, exit_code=exit_code):
                if stage == "e2e" and "isinstance" in files["cidr_validator.py"]:
                    return exit_code, ""
                return local(stage, files)

            with self.subTest(exit_code), TemporaryDirectory() as tmp:
                self.dir = Path(tmp)
                weak = QA | {"tests": suite("test_bool", "self.assertTrue(f(0))")}
                replies = [PLAN, code(BAD), weak, E2E, PLAN, code(GOOD), QA, E2E]
                job = self.deliver(*replies, runner=runner)
                self.assertEqual(self.outcome(job), ("awaiting_human", 1, 800))

    def test_developer_receives_the_plan(self):
        self.deliver(PLAN, code(GOOD), QA, E2E)
        prompts = {label.split(":")[1]: text for label, _, text in self.asked}
        self.assertIn(PLAN["interfaces"], prompts["developer"])
        self.assertNotIn(PLAN["interfaces"], prompts["e2e"])

    def test_changed_requirement_does_not_reuse_an_old_result(self):
        self.deliver(PLAN, code(GOOD), QA, E2E)
        task = live.TASKS[3] | {"spec": "something else"}
        with (
            patch.dict(live.TASKS, {3: task}),
            self.assertRaisesRegex(Blocked, "requirement"),
        ):
            self.deliver()

    def test_qa_may_cite_tests_in_common_notations(self):
        names = {"test_qa.T.test_a", "test_qa.T.test_b"}
        for claim in ("test_a", "T.test_a", "test_qa.T.test_a()", ["test_a"]):
            self.assertEqual(len(live.covered(claim, names)), 1, claim)
        for claim in (["T.test_a", "test_b"], "test_a; T.test_b", "test_a, test_b"):
            self.assertEqual(len(live.covered(claim, names)), 2, claim)
        for claim in (
            None,
            "",
            "test_",
            "est_a",
            "Other.test_a",
            3,
            {"test_a": 1},
            "test_a and test_b",
        ):
            self.assertEqual(live.covered(claim, names), [])

    def test_resubmitted_candidate_blocks_and_is_charged(self):
        job = self.deliver(PLAN, code(BAD), QA, code(BAD))
        self.assertEqual(self.outcome(job), ("blocked", 1, 400))

    def test_model_failure_after_a_defect_blocks_and_is_charged(self):
        job = self.deliver(PLAN, code(BAD), QA, ModelError("not JSON", 70))
        self.assertEqual(self.outcome(job), ("blocked", 1, 370))

    def test_unknown_charge_stops_and_keeps_the_reservation(self):
        with self.assertRaisesRegex(Blocked, "unknown charge"):
            self.deliver(PLAN, ModelError("timeout", None))
        with self.assertRaisesRegex(Blocked, "stage unavailable"):
            self.deliver()

    def test_runner_fault_is_charged_but_not_a_correction(self):
        def runner(stage, files):
            if stage == "qa":
                raise RunnerError("no docker")
            return local(stage, files)

        job = self.deliver(PLAN, code(GOOD), QA, runner=runner)
        self.assertEqual(self.outcome(job), ("blocked", 0, 300))

    def test_changed_candidate_file_is_noticed(self):
        self.deliver(PLAN, ModelError("stop", 0))
        for path in (self.dir / "candidates").iterdir():
            path.write_text("{}")
            revision = live.Revision(3, "a" * 64, live.BASE, path.stem)
            with self.assertRaises(ValueError):
                live.Store(self.dir, 3, "").load(revision)
