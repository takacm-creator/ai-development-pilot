"""Check the search for passwords, foreign code and unsafe packages. Docker is a stand-in."""

import json
import re
import subprocess
import time
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import bench_safety
import safety
from sandbox import RunnerError


def leak(file, line, **more):
    row = {"File": f"/scan/{file}", "StartLine": line, "EndLine": line}
    return row | {"RuleID": "x"} | more


def package(name, version, *groups, **words):
    rows = [{"ids": ids, "max_severity": score} for ids, score in groups]
    more = [
        {"id": key.replace("_", "-"), "database_specific": {"severity": word}}
        for key, word in words.items()
    ]
    row = {"package": {"name": name, "version": version}, "groups": rows}
    return row | {"vulnerabilities": more}


class SafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.calls = []

    def answer(self, *answers):
        """Let the container program answer with these exit codes and texts."""
        waiting = list(answers)

        def run(words, name, seconds):
            self.calls.append(words)
            return waiting.pop(0)

        return patch.multiple(safety, run=run, fetch=lambda image: None, PAUSE=0)

    def test_place_of_a_password_is_named_but_never_the_password(self):
        found = [
            leak("src/a.ts", 3, Secret="hunter22", Match="pw=hunter22"),
            leak("src/a.ts", 3),
            leak("src/b.ts", 1),
        ]
        with self.answer((safety.FOUND, json.dumps(found))):
            places = safety.passwords(self.folder, "job")
        self.assertEqual(places, [("src/a.ts", 3, 3, "x"), ("src/b.ts", 1, 1, "x")])

    def test_clean_folder_has_no_places(self):
        with self.answer((0, "[]")):
            self.assertEqual(safety.passwords(self.folder, "job"), [])

    def test_password_search_has_no_network_and_cannot_be_switched_off(self):
        with self.answer((0, "[]")):
            safety.passwords(self.folder, "job")
        (words,) = self.calls
        for word in ("--network=none", "--redact", "--ignore-gitleaks-allow"):
            self.assertIn(word, words)
        self.assertIn(f"{self.folder}:/scan:ro", words)
        self.assertIn(safety.GITLEAKS, words)
        self.assertIn(f"{safety.RULES}:/rules.toml:ro", words)
        self.assertEqual(words[words.index("--config") + 1], "/rules.toml")

    def test_rules_can_be_read_by_the_program(self):
        """Its regular expressions repeat at most 1000 times and cannot look ahead."""
        rules = tomllib.loads(safety.RULES.read_text(encoding="utf-8"))
        self.assertTrue(rules["extend"]["useDefault"])
        self.assertEqual(len(rules["rules"]), 6)
        for rule in rules["rules"]:
            texts = [rule["regex"]]
            texts += [x for part in rule["allowlists"] for x in part["regexes"]]
            for text in texts:
                with self.subTest(text):
                    re.compile(text)
                    self.assertNotRegex(text, r"\(\?(<?[=!]|P=)")
                    counts = re.findall(r"\{(\d+)(?:,(\d*))?\}", text)
                    numbers = [int(n) for pair in counts for n in pair if n]
                    self.assertLessEqual(max(numbers, default=0), 1000)

    def test_own_rules_fit_the_planted_examples(self):
        """Python stands in for the real program, which bench_safety.py runs."""
        rules = tomllib.loads(safety.RULES.read_text(encoding="utf-8"))["rules"]

        def hits(text):
            found = set()
            for rule in rules:
                fine = [x for part in rule["allowlists"] for x in part["regexes"]]
                for match in re.finditer(rule["regex"], text):
                    value = next(filter(None, match.groups()))
                    read = any(word in text.lower() for word in rule["keywords"])
                    if read and not any(re.search(x, value) for x in fine):
                        found.add(rule["id"])
            return found

        planted = bench_safety.bad()
        ours = """simple.ts dollar.ts random.ts german.ts database.ts dollar-db.ts .env
            plain.env compose.yml settings.yaml smtp.json login.test.ts bearer.ts
            Dockerfile docker-compose.yml package-lock.json date.env date.ts slash.env
            or.ts nullish.ts compare.ts typed.ts mail.ts mail.env compare2.ts
            bracket.ts bracket2.ts bracket3.ts userpass.ts smtppass.ts lower.env
            pass.yaml pass2.env word.ts next-line.ts word.env word.json word-router.ts
            comment.astro openrouter.ts openai.ts aws.ts"""
        for name in ours.split():
            with self.subTest(name):
                self.assertTrue(hits(planted[name]))
        for name, text in bench_safety.GOOD.items():
            with self.subTest(name):
                self.assertEqual(hits(text), set())

    def test_search_that_failed_is_not_a_clean_result(self):
        for answer in (
            (1, ""),
            (127, "[]"),
            (0, ""),
            (0, "nonsense"),
            (safety.FOUND, "[]"),
            (safety.FOUND, "{}"),
            (0, json.dumps([leak("a", 1)])),
            (safety.FOUND, json.dumps([{"File": "/scan/a"}])),
        ):
            with (
                self.subTest(answer),
                self.answer(answer),
                self.assertRaises(RunnerError),
            ):
                safety.passwords(self.folder, "job")

    def packages(self, *answers):
        (self.folder / "package-lock.json").write_text("{}", encoding="utf-8")
        with self.answer(*answers):
            return safety.packages(self.folder, "job")

    def test_worst_known_weakness_of_each_package_counts(self):
        data = {
            "results": [
                {
                    "packages": [
                        package(
                            "domutils",
                            "3.2.2",
                            (["GHSA-1"], "5.3"),
                            (["GHSA-2"], "7.5"),
                        ),
                        package("axios", "0.21.0", (["GHSA-3", "MAL-1"], "")),
                        package("odd", "1.0.0", (["GHSA-4"], "")),
                        package("word", "1.0.0", (["GHSA-5"], ""), GHSA_5="CRITICAL"),
                    ]
                }
            ]
        }
        self.assertEqual(
            self.packages((1, json.dumps(data))),
            [
                ("axios 0.21.0", 11.0, "malicious"),
                ("word 1.0.0", 9.0, "rated critical"),
                ("domutils 3.2.2", 7.5, "7.5 of 10"),
                ("odd 1.0.0", 0.0, "not rated yet"),
            ],
        )

    def test_package_check_without_an_answer_is_tried_once_more(self):
        good = (0, json.dumps({"results": []}))
        self.assertEqual(self.packages((127, ""), good), [])
        found = json.dumps(
            {"results": [{"packages": [package("a", "1", (["G"], "5"))]}]}
        )
        none = json.dumps({"results": []})
        for bad in (
            (127, ""),
            (127, none),
            (124, ""),
            (0, "nonsense"),
            (1, "{}"),
            (1, none),
            (1, found.replace('"5"', '"inf"')),
            (0, found),
        ):
            with self.subTest(bad), self.assertRaises(RunnerError):
                self.packages(bad, bad)

    def test_lists_without_a_package_are_not_checked(self):
        self.assertIsNone(self.packages((128, "")))

    def test_package_check_sees_the_folder_and_the_owners_settings(self):
        good = (0, json.dumps({"results": []}))
        self.packages(good)
        self.assertNotIn("--config", self.calls[0])
        for word in ("--no-ignore", "--recursive", f"{self.folder}:/scan:ro"):
            self.assertIn(word, self.calls[0])
        (self.folder / "osv-scanner.toml").write_text("", encoding="utf-8")
        self.packages(good)
        self.assertIn("/scan/osv-scanner.toml", self.calls[1])

    def test_program_runs_closed_and_a_failure_is_no_answer(self):
        done = SimpleNamespace(returncode=7, stdout=b"out", stderr=b"noise")
        with patch.object(safety.subprocess, "run", return_value=done) as called:
            self.assertEqual(safety.run(["image", "word"], "job", 5), (7, "out"))
        command = called.call_args.args[0]
        for word in ("--cap-drop=ALL", "--read-only", "--pull=never", "--memory=1g"):
            self.assertIn(word, command)
        self.assertLess(command.index("--read-only"), command.index("image"))
        late = subprocess.TimeoutExpired("docker", 5)
        with (
            patch.object(safety.subprocess, "run", side_effect=late),
            patch.object(safety, "remove") as removed,
        ):
            code, text = safety.run(["image"], "job", 5)
        removed.assert_called_once_with("job")
        self.assertNotIn(code, (0, 1, safety.FOUND, safety.NOTHING))
        self.assertEqual(text, "")
        with (
            patch.object(safety.subprocess, "run", side_effect=OSError),
            self.assertRaises(RunnerError),
        ):
            safety.run(["image"], "job", 5)

    def test_program_is_downloaded_only_when_it_is_missing(self):
        for codes, calls, fails in (
            ([0], 1, False),
            ([1, 0], 2, False),
            ([1, 1], 2, True),
        ):
            answers = [SimpleNamespace(returncode=code) for code in codes]
            with (
                self.subTest(codes),
                patch.object(safety.subprocess, "run", side_effect=answers) as called,
            ):
                if fails:
                    with self.assertRaises(RunnerError):
                        safety.fetch(safety.OSV)
                else:
                    safety.fetch(safety.OSV)
                self.assertEqual(called.call_count, calls)
                self.assertIn(safety.OSV, called.call_args.args[0])

    def test_no_name_or_first_character_hides_a_file(self):
        files = {
            "package-lock.json": b"BM one",
            "public/jquery-shop.js": b"two\r\nthree\nfour",
            "logo.svg": "\u00e4".encode(),
            "old.txt": "five".encode("utf-16"),
            "photo.png": b"\x89PNG\0\xff\xfe",
            "older.env": "f\u00fcr".encode("cp1252"),
            "marked.env": "\ufeffsix".encode(),
            "deploy/App.YAML": b"seven",
        }
        seen = {}

        def search(folder):
            for path in folder.iterdir():
                seen[path.name] = path.read_bytes().decode()
            name = next(name for name, text in seen.items() if "three" in text)
            lock = next(name for name, text in seen.items() if "BM" in text)
            return [
                (name, 3, 4, "x"),
                (lock, 2, 2, "generic-api-key"),
                (lock, 2, 2, "password-in-address"),
                (lock, 2, 2, "github-pat"),
            ]

        found = safety.leaks(files, self.folder / "s", search)
        self.assertEqual(len(seen), 7)
        for name, text in seen.items():
            self.assertRegex(name, r"^\d+\.yaml$" if "seven" in text else r"^\d+\.txt$")
            self.assertTrue(text.startswith("\n"))
        for text in ("five", "f\u00fcr", "six", "seven"):
            self.assertIn(f"\n{text}", seen.values())
        self.assertEqual(
            found,
            [
                ("package-lock.json", 1, "github-pat", "BM one"),
                ("package-lock.json", 1, "password-in-address", "BM one"),
                ("public/jquery-shop.js", 2, "x", "three\nfour"),
            ],
        )

    def test_check_sums_are_no_keys(self):
        def search(folder):
            return [("0.txt", 2, 2, "generic-api-key"), ("0.txt", 2, 2, "github-pat")]

        for number, name in enumerate(
            ("go.sum", "app/go.sum", "yarn.lock", "go.sum.ts")
        ):
            with self.subTest(name):
                found = safety.leaks({name: b"x"}, self.folder / str(number), search)
                self.assertEqual(len(found), 2 if name.endswith(".ts") else 1)

    def test_only_complete_lines_are_known(self):
        old = [safety.plain("a\n  key = 1\r\nb\n\n"), safety.plain("c")]
        for block, there in (
            ("key = 1", True),
            ("\tkey = 1  \r", True),
            ("", False),
            ("\n", False),
            ("a\nkey = 1", True),
            ("c", True),
            ("key = 12", False),
            ("ey = 1", False),
            ("b\nc", False),
        ):
            with self.subTest(block):
                self.assertEqual(safety.known(block, old), there)

    def test_only_package_lists_leave_the_server(self):
        files = {
            "package-lock.json": ("100644", b"{}"),
            "app/yarn.lock": ("100644", b""),
            "osv-scanner.toml": ("100644", b""),
            "src/secret-plan.ts": ("100644", b"x"),
            "package.json": ("100644", b"{}"),
        }
        chosen = set(safety.lists(files))
        self.assertEqual(
            chosen, {"package-lock.json", "app/yarn.lock", "osv-scanner.toml"}
        )
        self.assertEqual(safety.lists({"src/a.ts": ("100644", b"")}), {})
        # The owner's settings alone are no list of packages.
        self.assertEqual(safety.lists({"osv-scanner.toml": ("100644", b"")}), {})

    def test_code_from_another_server_is_found(self):
        for text in (
            '<script src="https://cdn.example.com/a.js"></script>',
            "<script async src='//cdn.example.com/a.js'></script>",
            '<script\n  is:inline\n  src="https://cdn.example.com/a.js"\n></script>',
            'import x from "https://esm.sh/x";',
            'import "https://esm.sh/x";',
            "const x = await import(`https://esm.sh/x`);",
            'export { a } from "http://example.com/a.js";',
            '@import url("https://example.com/a.css");',
            "@import 'https://example.com/a.css';",
            '<link rel="stylesheet" href="https://example.com/a.css">',
            '<link href="//example.com/a.js" rel="modulepreload">',
            'importScripts("https://example.com/a.js")',
            'const s = document.createElement("script"); s.src = "https://a.test/a.js";',
            "await import(/* @vite-ignore */ 'https://a.test/a.js')",
            'const a = "/*"; import "https://a.test/a.js"; const b = "*/";',
            '<script type="importmap">{"imports": {"x": "https://a.test/x.js"}}</script>',
            'new Worker("https://a.test/a.js")',
            'new Worker(new URL("https://a.test/a.js"))',
            'navigator.serviceWorker.register("https://a.test/a.js")',
            '<script define:vars={{ f: () => 1 }} src="https://a.test/a.js"></script>',
            '<script data-x="a > b" src="https://a.test/a.js"></script>',
            '<script data-x="' + "a" * 9000 + '" src="https://a.test/a.js"></script>',
            '<script data-x="never closed> <script src="https://a.test/a.js"></script>',
        ):
            with self.subTest(text):
                self.assertEqual(len(safety.loaded(text)), 1)

    def test_ordinary_addresses_are_no_foreign_code(self):
        for text in (
            '<a href="https://example.com">Shop</a>',
            '<link rel="canonical" href="https://example.com/">',
            '<script src="/a.js"></script>',
            'import x from "../lib/x";',
            '<img src="https://example.com/a.png">',
            'await fetch("https://example.com/api");',
            "// import this from https://example.com",
            '<script>const a = "https://example.com";</script>',
            '<script>const i = new Image(); i.src = "https://example.com/a.png";</script>',
            '<script type="importmap">{}</script><a href="https://example.com">A</a>',
            'const label = document.createElement("a"); label.href = "https://example.com";',
        ):
            with self.subTest(text):
                self.assertEqual(safety.loaded(text), set())

    def test_search_for_foreign_code_is_fast_on_strange_files(self):
        for part in (
            "<script src=" + " " * 100,
            "<script ",
            "<link ",
            "/*",
            "import(" + " " * 50,
            "{'",
            "<script type=importmap>",
        ):
            with self.subTest(part):
                start = time.perf_counter()
                safety.loaded(part * (60_000 // len(part)))
                self.assertLess(time.perf_counter() - start, 3)


if __name__ == "__main__":
    unittest.main()
