"""Offline rehearsal. Scripted role outputs, real isolated builds and tests."""

import hashlib
import json
import re
import sys
from contextlib import closing
from pathlib import Path

from sandbox import RunnerError, run
from workflow import Controller, Revision

ROOT = Path(__file__).parent
BASE = "a711347cc43a15424fc6fa403440e372f98f7aca"
EXTRA = """import unittest
from pilot import normalize_label

class Journey(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(normalize_label("  One\\u00a0TWO! "), "one two!")
"""


def exercise(directory, runner):
    # Synthetic fixture digests are never approval for a real PR.
    files = {
        n: (ROOT / n).read_text(encoding="utf8") for n in ("pilot.py", "test_pilot.py")
    }
    broken = files | {"pilot.py": "def normalize_label(text):\n    return text\n"}

    def revision(snapshot):
        digest = hashlib.sha256(
            json.dumps(snapshot, sort_keys=True).encode()
        ).hexdigest()
        return Revision(
            10, hashlib.sha256(EXTRA.encode()).hexdigest(), BASE, digest[:40]
        )

    good, bad = revision(files), revision(broken)
    db = directory / "fixture.sqlite"
    current = bad

    def live():
        return current

    with closing(Controller(db, live)) as flow:
        if flow.db.execute("SELECT 1 FROM jobs WHERE issue=10").fetchone():
            current = Revision(**flow._load(10)["revision"])
            if current not in (good, bad):
                raise ValueError("changed fixture")
        flow.start(current)
    while True:
        with closing(Controller(db, live)) as flow:
            job = flow.status(10)
            stage = job["stage"]
            if stage in ("blocked", "awaiting_human"):
                return job
            ticket = flow.claim(10, stage, model="fixture", reserve=0)
            if stage == "developer" and job["corrections"]:
                current = good
            snapshot = (files if current == good else broken).copy()
            if stage in ("qa", "e2e", "review"):
                snapshot["test_journey.py"] = EXTRA
            try:
                code, log = runner(stage, snapshot)
            except RunnerError as error:
                flow.record(ticket, current, {"infrastructure": str(error)}, cost=0)
                continue
            match = re.search(r"Ran (\d+) tests? in ", log)
            count = int(match[1]) if match else 0
            proof = hashlib.sha256(log.encode()).hexdigest()
            data = {}
            if stage in ("build", "tests"):
                data = {"exit_code": code, "log": proof, "count": count}
            elif stage in ("architect", "developer") and count >= 5:
                if stage == "architect" and code == 1:
                    data = {
                        "goal": "normalize labels",
                        "interfaces": "normalize_label",
                        "steps": ["trim and lower"],
                        "criteria": {"A": "normalize whitespace"},
                    }
                elif stage == "developer" and (
                    (current == bad and code == 1) or (current == good and code == 0)
                ):
                    data = {
                        "red": "seeded case mismatch",
                        "self_review": "fixture replay",
                    }
            elif code == 0 and count >= 6:
                if stage == "qa":
                    data = {
                        "verdict": "pass",
                        "observations": {"A": proof},
                        "extra": "nonbreaking space",
                    }
                elif stage == "e2e":
                    data = {
                        "verdict": "pass",
                        "journey": "normalize mixed label",
                        "observed": proof,
                    }
                elif stage == "review":
                    data = {"verdict": "pass", "observed": proof}
            data.update(runner_exit=code, log_hash=proof, test_count=count)
            flow.record(ticket, current, data, cost=0)


if __name__ == "__main__":

    def docker(stage, snapshot):
        result = run(stage, sys.argv[1], snapshot)
        return result.returncode, result.stdout.decode(errors="replace")

    report = exercise(Path(sys.argv[2]), docker)
    for item in report["history"]:
        data = item["data"]
        if "infrastructure" in data:
            print(item["role"], "runner failure:", data["infrastructure"])
        else:
            print(item["role"], data["runner_exit"], data["test_count"])
    print("Fixture only:", report["stage"], "corrections:", report["corrections"])
    sys.exit(int(report["stage"] != "awaiting_human" or report["corrections"] != 1))
