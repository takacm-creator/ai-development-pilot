import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rehearse import exercise
from sandbox import RunnerError


class RehearsalTests(unittest.TestCase):
    def test_exercise_restarts_and_rejects_defect(self):
        seen = []

        def runner(role, files):
            seen.append(role)
            broken = "return text\n" in files["pilot.py"]
            bad = broken and role != "build"
            count = 6 if "test_journey.py" in files else 5
            return int(bad), f"Ran {count} tests in 0.02s\n\n" + (
                "FAILED" if bad else "OK"
            )

        with TemporaryDirectory() as tmp:
            result = exercise(Path(tmp), runner)
            self.assertEqual(result["stage"], "awaiting_human")
            self.assertEqual(result["corrections"], 1)
            self.assertEqual(result["spent"], 0)
            self.assertEqual(len(result["history"]), len(seen))
            self.assertEqual(
                seen,
                [
                    "architect",
                    "developer",
                    "build",
                    "tests",
                    "developer",
                    "build",
                    "tests",
                    "qa",
                    "e2e",
                    "review",
                ],
            )
            exercise(Path(tmp), runner)
            self.assertEqual(len(seen), 10)

    def test_runner_fault_blocks_without_a_correction(self):
        def runner(role, files):
            if role == "build":
                raise RunnerError("no docker")
            return 1, "Ran 5 tests in 0.02s\n\nFAILED"

        with TemporaryDirectory() as tmp:
            report = exercise(Path(tmp), runner)
        self.assertEqual((report["stage"], report["corrections"]), ("blocked", 0))
        self.assertEqual(report["history"][-1]["data"], {"infrastructure": "no docker"})

    def test_empty_run_is_not_success(self):
        with TemporaryDirectory() as tmp:
            report = exercise(
                Path(tmp), lambda role, files: (0, "Ran 0 tests in 0s\nOK")
            )
            self.assertEqual(report["stage"], "blocked")
