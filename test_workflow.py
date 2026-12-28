import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from workflow import STAGES, Blocked, Controller, Revision

DEFECT = {
    "repro": "run",
    "expected": "a",
    "actual": "A",
    "impact": "wrong case",
    "regression": "test case",
}
FAILURES = {
    "build": {"exit_code": 1},
    "tests": {"exit_code": 1},
    "qa": {"verdict": "fail", "kind": "code", "defect": DEFECT},
    "e2e": {"verdict": "fail", "defect": DEFECT},
    "review": {"verdict": "fail", "kind": "code", "defect": DEFECT},
}


class FlowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "jobs.db"
        self.rev = Revision(10, "a" * 64, "b" * 40, "c" * 40)
        self.live = self.rev
        self.now = 200
        self.open_db()

    def open_db(self):
        self.flow = Controller(self.path, lambda: self.live, lambda: self.now)
        self.addCleanup(self.flow.close)
        self.flow.start(self.rev, budget=1000, seconds=90)

    def fresh(self, name):
        self.path = self.path.parent / name
        self.rev = self.live = Revision(10, "a" * 64, "b" * 40, "c" * 40)
        self.open_db()

    def develop(self, mark):
        ticket = self.flow.claim(10, "developer", model="fixture", reserve=0)
        self.rev = self.live = replace(self.rev, candidate=mark * 40)
        return self.flow.record(ticket, self.rev, self.result("developer"), cost=0)

    def result(self, role, **changes):
        return {
            "architect": {
                "goal": "labels",
                "interfaces": "normalize_label",
                "steps": ["test", "code"],
                "criteria": {"A": "trim"},
            },
            "developer": {"self_review": "checked", "red": "failed on baseline"},
            "build": {"exit_code": 0, "log": "build.log"},
            "tests": {"exit_code": 0, "log": "test.log", "count": 5},
            "qa": {
                "verdict": "pass",
                "observations": {"A": "trimmed"},
                "extra": "tabs",
            },
            "e2e": {
                "verdict": "pass",
                "journey": "import and normalize",
                "observed": "ok",
            },
            "review": {"verdict": "pass", "observed": "no mistake proved"},
        }[role] | changes

    def finish(self, role, **changes):
        data = self.result(role, **changes)
        ticket = self.flow.claim(10, role, model="fixture", reserve=0)
        return self.flow.record(ticket, self.rev, data, cost=0)

    def test_exact_sequence_and_restart(self):
        self.finish("architect")
        self.open_db()
        for role in STAGES[1:-1]:
            self.finish(role)
        self.assertEqual(self.flow.status(10)["stage"], "awaiting_human")
        with self.assertRaises(Blocked):
            self.flow.claim(10, "merge", model="fixture", reserve=0)

    def advance_to(self, target):
        for role in STAGES[:-1]:
            if role == target:
                return
            self.finish(role)

    def test_unknown_cost_or_invalid_reservation(self):
        for reserve in (0, -1, 0.1, 1001, True):
            with self.assertRaises(Blocked):
                self.flow.claim(10, "architect", model="paid", reserve=reserve)

    def test_cost_and_overrun_survive_restart(self):
        ticket = self.flow.claim(10, "architect", model="paid", reserve=600)
        data = self.result("architect")
        self.assertEqual(self.flow.record(ticket, self.rev, data, cost=601), "blocked")
        self.open_db()
        self.assertEqual(self.flow.status(10)["spent"], 601)
        with self.assertRaises(Blocked):
            self.finish("architect")

    def test_late_result_and_replay(self):
        ticket = self.flow.claim(10, "architect", model="paid", reserve=400)
        self.now += 90
        data = self.result("architect")
        self.assertEqual(self.flow.record(ticket, self.rev, data, cost=50), "blocked")
        with self.assertRaises(Blocked):
            self.flow.record(ticket, self.rev, data, cost=50)

    def test_stale_and_revoked(self):
        self.advance_to("end")
        for live in (
            None,
            replace(self.rev, base="e" * 40),
            replace(self.rev, candidate="d" * 40),
            replace(self.rev, spec="f" * 64),
        ):
            self.live = live
            with self.assertRaises(Blocked):
                self.flow.status(10)

    def test_no_missing_evidence(self):
        self.advance_to("qa")
        self.assertEqual(self.finish("qa", observations={}), "blocked")

    def test_failed_test_never_passes(self):
        self.advance_to("tests")
        self.assertEqual(self.finish("tests", exit_code=1), "developer")
        with self.assertRaises(Blocked):
            self.finish("qa")

    def test_correction_cap(self):
        for role, failure in FAILURES.items():
            with self.subTest(role):
                self.fresh(role)
                self.advance_to(role)
                for mark in "de":
                    target = "architect" if role == "e2e" else "developer"
                    self.assertEqual(self.finish(role, **failure), target)
                    if target == "architect":
                        self.finish("architect")
                    self.develop(mark)
                    for gate in STAGES[2 : STAGES.index(role)]:
                        self.finish(gate)
                self.assertEqual(self.finish(role, **failure), "blocked")

    def test_failed_candidate_cannot_be_resubmitted(self):
        for role, failure in FAILURES.items():
            with self.subTest(role):
                self.fresh(role)
                self.advance_to(role)
                if self.finish(role, **failure) == "architect":
                    self.finish("architect")
                ticket = self.flow.claim(10, "developer", model="fixture", reserve=0)
                data = self.result("developer")
                with self.assertRaisesRegex(Blocked, "already failed"):
                    self.flow.record(ticket, self.rev, data, cost=0)
                self.rev = self.live = replace(self.rev, candidate="d" * 40)
                self.assertEqual(
                    self.flow.record(ticket, self.rev, data, cost=0), "build"
                )

    def test_only_developer_changes_candidate(self):
        original = self.rev
        for role in STAGES[:-1]:
            if role == "developer":
                self.finish(role)
                continue
            with self.subTest(role):
                ticket = self.flow.claim(10, role, model="fixture", reserve=0)
                self.live = replace(original, candidate="d" * 40)
                with self.assertRaisesRegex(Blocked, "wrong revision"):
                    self.flow.record(ticket, self.live, self.result(role), cost=0)
                self.live = original
                self.flow.record(ticket, original, self.result(role), cost=0)

    def test_authorization_is_rechecked_when_recording(self):
        ticket = self.flow.claim(10, "architect", model="fixture", reserve=0)
        self.live = None
        with self.assertRaisesRegex(Blocked, "stale"):
            self.flow.record(ticket, self.rev, self.result("architect"), cost=0)

    def test_incomplete_evidence_blocks(self):
        for role, change in (
            ("tests", {"count": 0}),
            ("qa", {"defect": DEFECT}),
            ("qa", {"verdict": "fail", "kind": "code", "defect": {}}),
            ("e2e", {"observed": ""}),
            ("review", {"observed": ""}),
            ("review", {"verdict": "block"}),
            ("review", {"verdict": "fail", "kind": "code", "defect": {}}),
        ):
            with self.subTest(role=role, change=change):
                self.fresh(role + "-".join(change))
                self.advance_to(role)
                self.assertEqual(self.finish(role, **change), "blocked")

    def test_goal_and_criteria_cannot_be_weakened(self):
        for index, (change, target) in enumerate(
            (
                ({"goal": "easier"}, "blocked"),
                ({"criteria": {"A": "anything"}}, "blocked"),
                ({"criteria": {"B": "new"}}, "blocked"),
                ({"criteria": {"A": "trim", "B": "new"}}, "developer"),
            )
        ):
            with self.subTest(change):
                self.fresh(f"criteria{index}")
                self.advance_to("e2e")
                self.finish("e2e", **FAILURES["e2e"])
                self.assertEqual(self.finish("architect", **change), target)

    def test_spend_accumulates_and_unknown_cost_keeps_reservation(self):
        ticket = self.flow.claim(10, "architect", model="paid", reserve=600)
        data = self.result("architect")
        for cost in (None, -1, 0.5, True):
            with self.assertRaisesRegex(Blocked, "unknown charge"):
                self.flow.record(ticket, self.rev, data, cost=cost)
        self.assertEqual(self.flow.status(10)["active"]["reserve"], 600)
        self.flow.record(ticket, self.rev, data, cost=600)
        with self.assertRaisesRegex(Blocked, "budget exhausted"):
            self.flow.claim(10, "developer", model="paid", reserve=401)
        old, ticket = (
            ticket,
            self.flow.claim(10, "developer", model="paid", reserve=400),
        )
        with self.assertRaisesRegex(Blocked, "replayed"):
            self.flow.record(old, self.rev, self.result("developer"), cost=0)
        self.flow.record(ticket, self.rev, self.result("developer"), cost=400)
        self.assertEqual(self.flow.status(10)["spent"], 1000)

    def test_no_claim_after_deadline(self):
        self.now += 90
        with self.assertRaisesRegex(Blocked, "expired"):
            self.finish("architect")

    def test_start_rejects_another_revision(self):
        self.live = replace(self.rev, base="e" * 40)
        with self.assertRaisesRegex(Blocked, "different active revision"):
            self.flow.start(self.live)

    def test_checks_run_under_the_write_lock(self):
        held = []
        with closing(
            sqlite3.connect(self.path, timeout=0, isolation_level=None)
        ) as other:

            def live():
                try:
                    other.execute("BEGIN IMMEDIATE")
                    other.execute("ROLLBACK")
                    held.append(False)
                except sqlite3.OperationalError:
                    held.append(True)
                return self.rev

            self.flow.live = live
            self.finish("architect")
            self.flow.reconcile(10, self.rev, note="test")
        self.assertEqual(held, [True] * 3)

    def test_busy_ledger_is_blocked(self):
        self.flow.db.execute("PRAGMA busy_timeout=0")
        with closing(sqlite3.connect(self.path, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(Blocked, "busy"):
                self.finish("architect")
            other.execute("ROLLBACK")
        self.assertEqual(self.finish("architect"), "developer")

    def test_reconcile_charges_and_keeps_the_record(self):
        self.advance_to("build")
        self.finish("build", exit_code=1)
        ticket = self.flow.claim(10, "developer", model="paid", reserve=400)
        self.now += 1000
        old, moved = self.rev, replace(self.rev, base="e" * 40)
        with self.assertRaisesRegex(Blocked, "not authorized"):
            self.flow.reconcile(10, moved, note="base moved")
        self.live = moved
        for issue, note in ((10, " "), (11, "wrong issue")):
            with self.assertRaises(Blocked):
                self.flow.reconcile(issue, moved, note=note)
        self.flow.reconcile(10, moved, note="base moved")
        job = self.flow.status(10)
        self.assertEqual(
            (job["stage"], job["spent"], job["corrections"], job["active"]),
            ("architect", 400, 1, None),
        )
        self.assertEqual(job["history"][-1]["data"]["abandoned"]["id"], ticket[1])
        self.assertEqual(len(job["history"]), 4)
        with self.assertRaisesRegex(Blocked, "replayed"):
            self.flow.record(ticket, moved, self.result("developer"), cost=0)
        self.live = old
        self.flow.reconcile(10, old, note="base restored")
        self.finish("architect")
        with self.assertRaisesRegex(Blocked, "already failed"):
            self.finish("developer")

    def test_only_a_new_spec_resets_the_goal(self):
        for spec, target in (("a", "blocked"), ("f", "developer")):
            with self.subTest(spec):
                self.fresh("spec" + spec)
                self.finish("architect")
                self.rev = self.live = replace(self.rev, spec=spec * 64)
                self.flow.reconcile(10, self.rev, note="checked")
                self.assertEqual(self.finish("architect", goal="other"), target)

    def test_e2e_returns_to_design(self):
        self.advance_to("e2e")
        defect = {
            "repro": "run",
            "expected": "a",
            "actual": "A",
            "impact": "wrong case",
            "regression": "test case",
        }
        self.assertEqual(self.finish("e2e", verdict="fail", defect=defect), "architect")
        self.assertEqual(self.flow.status(10)["history"][-1]["data"]["defect"], defect)

    def test_new_candidate_from_developer(self):
        self.advance_to("developer")
        ticket = self.flow.claim(10, "developer", model="fixture", reserve=0)
        self.live = replace(self.rev, candidate="f" * 40)
        self.assertEqual(
            self.flow.record(
                ticket, self.live, {"red": "failed", "self_review": "checked"}, cost=0
            ),
            "build",
        )
        self.rev = self.live
        self.open_db()
        self.assertEqual(self.flow.status(10)["stage"], "build")

    def test_paid_run_requires_budget(self):
        self.live = replace(self.rev, issue=11)
        self.flow.start(self.live)
        with self.assertRaises(Blocked):
            self.flow.claim(11, "architect", model="paid", reserve=1)

    def test_qa_code_defect(self):
        self.advance_to("qa")
        self.assertEqual(
            self.finish(
                "qa",
                verdict="fail",
                kind="code",
                defect={
                    "repro": "a",
                    "expected": "a",
                    "actual": "A",
                    "impact": "case",
                    "regression": "test",
                },
            ),
            "developer",
        )

    def test_no_skipping_or_double_claim(self):
        with self.assertRaises(Blocked):
            self.finish("e2e")
        self.flow.claim(10, "architect", model="fixture", reserve=0)
        self.open_db()
        with self.assertRaises(Blocked):
            self.finish("architect")
