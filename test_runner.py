"""Exercise sandbox.run against a stand-in Docker command. No container runs."""

import json
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sandbox

IMAGE = "python@sha256:" + "1" * 64
FAKE = """import json, sys, time
from pathlib import Path
here = Path(__file__).parent
mode = (here / "mode").read_text()
args = sys.argv[1:]
with open(here / "calls", "a") as calls:
    calls.write(json.dumps(args) + "\\n")
if args[0] == "info":
    if mode == "down":
        sys.exit(1)
    print(json.dumps([] if mode == "rootful" else ["name=rootless"]))
elif args[0] == "run":
    data = sys.stdin.buffer.read()
    if mode == "hang":
        time.sleep(30)
    while mode == "flood":
        sys.stdout.write("x" * 65536)
    if mode.isdigit():
        sys.exit(int(mode))
    sys.stdout.buffer.write(data)
"""


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "docker.py").write_text(FAKE, encoding="utf-8")
        docker = [sys.executable, str(self.dir / "docker.py")]
        fake = patch.object(sandbox, "DOCKER", docker)
        fake.start()
        self.addCleanup(fake.stop)

    def run_job(self, mode, files=None):
        (self.dir / "mode").write_text(mode)
        return sandbox.run("tests", IMAGE, files or {"a.py": "pass"})

    def calls(self):
        path = self.dir / "calls"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def assert_removed(self):
        calls = self.calls()
        name = calls[1][calls[1].index("--name") + 1]
        self.assertEqual(calls[2:], [["rm", "-f", name]])

    def test_sources_arrive_and_output_returns(self):
        files = {"a.py": "x" * 400_000, "b.py": "é"}
        result = self.run_job("echo", files)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), files)
        self.assertEqual([call[0] for call in self.calls()], ["info", "run"])

    def test_hung_job_is_stopped_and_removed(self):
        self.assertLessEqual(sandbox.SECONDS, 60)
        began = time.monotonic()
        with patch.object(sandbox, "SECONDS", 2):
            result = self.run_job("hang")
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(result.returncode, sandbox.STOPPED)
        self.assertIn(b"time limit", result.stdout)
        self.assert_removed()

    def test_flood_is_capped_and_removed(self):
        self.assertLessEqual(sandbox.OUTPUT, 1_000_000)
        result = self.run_job("flood")
        self.assertEqual(result.returncode, sandbox.STOPPED)
        self.assertIn(b"output limit", result.stdout[-50:])
        self.assertLess(len(result.stdout), sandbox.OUTPUT + 100)
        self.assert_removed()

    def test_interrupt_removes_the_container(self):
        (self.dir / "mode").write_text("hang")
        args = sandbox.DOCKER + ["run"]
        with (
            patch.object(sandbox, "remove", return_value=True) as remove,
            patch.object(sandbox.threading, "Timer") as timer,
        ):
            timer.return_value.start.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                sandbox.attached(args, b"", "pilot-1")
        remove.assert_called_once_with("pilot-1")

    def test_unconfirmed_removal_is_a_runner_failure(self):
        with (
            patch.object(sandbox, "remove", return_value=False),
            self.assertRaisesRegex(sandbox.RunnerError, "remove"),
        ):
            self.run_job("flood")

    def test_docker_faults_are_not_candidate_failures(self):
        for mode in ("125", "126", "127", "rootful", "down"):
            with self.subTest(mode), self.assertRaises(sandbox.RunnerError):
                self.run_job(mode)
        for mode in ("1", "137"):
            self.assertEqual(self.run_job(mode).returncode, int(mode))

    def test_unsafe_snapshots_never_reach_docker(self):
        for files in (
            {},
            {"../a.py": ""},
            {"a.py\n": ""},
            {"A.py": ""},
            {"a.sh": ""},
            {"a.py": b""},
            {"a.py": "x" * 500_001},
        ):
            with self.subTest(list(files)), self.assertRaises(ValueError):
                sandbox.run("tests", IMAGE, files)
        self.assertEqual(self.calls(), [])


class CommandTests(unittest.TestCase):
    def test_exact_command(self):
        for role, task in (
            ("build", ["-c", sandbox.SCREEN]),
            ("tests", ["-m", "unittest", "discover", "-s", ".", "-v"]),
        ):
            self.assertEqual(
                sandbox.command(role, IMAGE, "pilot-1"),
                [
                    "docker",
                    "--context",
                    "rootless",
                    "run",
                    "-i",
                    "--rm",
                    "--name",
                    "pilot-1",
                    "--pull=never",
                    "--network=none",
                    "--read-only",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--user=65534:65534",
                    "--cpus=1",
                    "--memory=256m",
                    "--pids-limit=32",
                    "--log-driver=none",
                    "--ulimit=fsize=1048576:1048576",
                    "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777",
                    "--workdir=/tmp",
                    IMAGE,
                    "python",
                    "-IB",
                    "-c",
                    sandbox.BOOT,
                    *task,
                ],
            )
