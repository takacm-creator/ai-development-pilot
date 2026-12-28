import unittest

from sandbox import command


class SandboxTests(unittest.TestCase):
    def test_only_fixed_entrypoints(self):
        for role in ("architect", "developer", "qa", "e2e", "review", "build", "tests"):
            args = command(role, "python@sha256:" + "1" * 64, "pilot-1")
            for arg in (
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user=65534:65534",
                "--pull=never",
            ):
                self.assertIn(arg, args)
            self.assertFalse(
                any(
                    x.startswith(("-v", "--volume", "--mount", "-e", "--env"))
                    for x in args[: args.index("python@sha256:" + "1" * 64)]
                )
            )
        with self.assertRaises(ValueError):
            command("merge", "python@sha256:" + "1" * 64, "pilot-1")
        with self.assertRaises(ValueError):
            command("qa", "python:latest", "pilot-1")
