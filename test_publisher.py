"""Run worker and publisher together against a stand-in GitHub. Nothing is sent."""

import json
import os
import signal
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import publisher
import worker
from models import ModelError, Reply
from publisher import OWNER, Refused
from test_live import BAD, E2E, FOUND, GOOD, PLAN, QA, REVIEW, code, local, suite
from test_spec import HEAD, ROWS

BASE = "b" * 40
OPEN = {"state": "open", "merged_at": None}
BODY = (
    "Accept integers from 0 to 32. Reject booleans.\r\n\r\nModule: cidr_validator\r\n"
)


def make(number, module="cidr_validator"):
    return {
        "number": number,
        "title": "Validate prefixes",
        "body": BODY.replace("cidr_validator", module),
        "state": "open",
        "user": {"id": OWNER},
        "labels": [{"name": "ai-ready"}],
    }


OPENS = "def is_valid_prefix_length(value):\n    return open(value)\n"
FAILS = suite("test_fails", "self.fail()")
IMPORTS = ("random", "time", "os")


class FakeGitHub:
    def __init__(self):
        self.issues = {12: make(12)}
        self.events = [
            {"event": "labeled", "label": {"name": "ai-ready"}, "actor": {"id": OWNER}}
        ]
        self.main, self.refs, self.pulls, self.posts = set(), {}, [], []
        self.commits = {BASE: {"tree": {"sha": "t" * 40}, "parents": []}}
        self.edits, self.broken, self.comments = [], {}, []
        self.id = 1

    def editors(self, number):
        return self.edits

    def get(self, path, missing=False):
        path, _, query = path.partition("?")
        first = "&page=" not in query or query.endswith("&page=1")
        kind, _, rest = path.partition("/")
        if path == "issues":
            return list(self.issues.values()) if first else []
        if kind == "issues" and rest.endswith("/events"):
            return self.events if first else []
        if kind == "issues" and rest.endswith("/comments"):
            return self.comments if first else []
        if kind == "issues":
            if int(rest) in self.broken:
                raise self.broken[int(rest)]
            return self.issues[int(rest)]
        if path == "branches/main":
            return {"commit": {"sha": BASE}}
        if kind == "contents":
            return {} if rest in self.main else None
        if path.startswith("git/commits/"):
            return self.commits[path.removeprefix("git/commits/")]
        if path.startswith("git/ref/heads/"):
            sha = self.refs.get(path.removeprefix("git/ref/heads/"))
            return {"object": {"sha": sha}} if sha else None
        if path == "pulls":
            branch = query.partition(":")[2]
            found = [p for p in self.pulls if not branch or p["head"]["ref"] == branch]
            return found if first else []
        raise AssertionError(path)

    def post(self, path, **data):
        self.posts.append((path, data))
        sha = publisher.sha256(json.dumps(data, sort_keys=True))[:40]
        if path == "git/trees":
            tree = [
                {"path": e["path"], "sha": publisher.blob(e["content"])}
                for e in data["tree"]
            ]
            return {"sha": sha, "tree": tree}
        if path == "git/commits":
            parents = [{"sha": parent} for parent in data["parents"]]
            self.commits[sha] = {"tree": {"sha": data["tree"]}, "parents": parents}
            return {"sha": sha}
        if path == "git/refs":
            self.refs[data["ref"].removeprefix("refs/heads/")] = data["sha"]
            return {}
        if path == "pulls":
            head = {"ref": data["head"], "sha": self.refs[data["head"]]}
            head["repo"] = {"id": self.id}
            pull = {"html_url": "https://pr/1", "head": head, "number": 90} | OPEN
            self.pulls.append(pull)
            return pull
        if path.endswith("/comments"):
            app = {"id": int(publisher.APP)}
            url = {"html_url": "https://comment/1", "performed_via_github_app": app}
            self.comments.append(data | url)
            return self.comments[-1]
        raise AssertionError(path)


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = {}
        for name in ("inbox", "outbox", "state", "receipts"):
            self.dirs[name] = Path(tmp.name) / name
            self.dirs[name].mkdir()
        self.github, self.said, self.problems = FakeGitHub(), [], 0

    def intake(self):
        self.problems = publisher.intake(
            self.github, self.dirs["inbox"], self.said.append
        )
        return sorted(self.dirs["inbox"].glob("[0-9]*.json"))

    def waiting(self):
        return list(
            worker.jobs(self.dirs["inbox"], self.dirs["outbox"], self.dirs["state"])
        )

    def work(self, *replies):
        waiting = list(replies)

        def ask(model, prompt, purse, label):
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Reply(reply, 100, 1.0)

        folders = [self.dirs[name] for name in ("inbox", "outbox", "state")]
        done = worker.run_next(*folders, None, local, ask=ask)
        self.assertEqual(waiting, [])
        return done

    def deliver(self):
        return publisher.deliver(
            self.github,
            self.dirs["inbox"],
            self.dirs["outbox"],
            self.dirs["receipts"],
            self.said.append,
        )

    def finished(self):
        (path,) = self.intake()
        self.assertTrue(self.work(PLAN, code(GOOD), QA, E2E, REVIEW))
        job = json.loads(path.read_text())
        found = self.dirs["outbox"] / path.name
        return job, json.loads(found.read_text()), found

    def steps(self):
        return [path for path, _ in self.github.posts]

    def test_issue_becomes_one_pull_request(self):
        self.assertTrue(self.finished())
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(
            self.steps(), ["git/trees", "git/commits", "git/refs", "pulls"]
        )
        tree, commit, ref, pull = [data for _, data in self.github.posts]
        self.assertEqual(
            [(e["path"], e["mode"]) for e in tree["tree"]],
            [("cidr_validator.py", "100644"), ("test_cidr_validator.py", "100644")],
        )
        self.assertEqual(tree["tree"][0]["content"], GOOD)
        self.assertEqual(commit["parents"], [BASE])
        self.assertRegex(ref["ref"], "^refs/heads/ai/issue-12-[0-9a-f]{12}$")
        self.assertEqual((pull["base"], pull["head"]), ("main", ref["ref"][11:]))
        self.assertIn("Closes #12", pull["body"])
        for _ in range(2):
            self.intake()
            self.deliver()
        self.assertEqual(len(self.github.posts), 4)

    def test_lost_receipt_or_half_finished_publish_makes_no_second_pull(self):
        job, result, _ = self.finished()
        self.deliver()
        for receipt in self.dirs["receipts"].iterdir():
            receipt.unlink()
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(len(self.github.pulls), 1)
        self.assertEqual(len(list(self.dirs["receipts"].iterdir())), 1)
        self.github.pulls.clear()  # The branch was made, but not the pull request.
        publisher.publish(self.github, job, result)
        steps = self.steps()
        self.assertEqual((steps.count("git/refs"), steps.count("pulls")), (1, 2))

    def test_branch_with_other_content_is_not_published(self):
        job, result, _ = self.finished()
        self.deliver()
        (branch,) = self.github.refs
        mine = self.github.commits[self.github.refs[branch]]
        self.github.posts.clear()
        for name, change in (
            ("content", {"tree": {"sha": "e" * 40}}),
            ("history", {"parents": [{"sha": "e" * 40}]}),
        ):
            self.github.commits["f" * 40] = mine | change
            head = {"ref": branch, "sha": "f" * 40}
            for pulls in ([], [{"html_url": "x", "head": head} | OPEN]):
                with self.subTest(name, pulls=len(pulls)):
                    self.github.refs[branch] = "f" * 40
                    self.github.pulls = pulls
                    with self.assertRaisesRegex(Refused, "something else"):
                        publisher.publish(self.github, job, result)
        self.assertEqual(set(self.steps()), {"git/trees"})

    def test_only_the_owners_open_labelled_issue_is_accepted(self):
        stranger = {"id": 1}
        label = self.github.events[0]
        for name, change in (
            ("author", {"user": stranger}),
            ("closed", {"state": "closed"}),
            ("pull request", {"pull_request": {}}),
            ("label removed", {"labels": []}),
            ("no module", {"body": "text"}),
            ("empty", {"body": None}),
            ("two modules", {"body": "Module: a_b\nModule: c_d"}),
            ("path", {"body": "Module: ../a"}),
            ("test file", {"body": "Module: test_a"}),
            ("standard library", {"body": "Module: json"}),
            ("keyword", {"body": "Module: class"}),
            ("too long", {"body": BODY + "x" * 20_000}),
        ):
            with self.subTest(name):
                self.github = FakeGitHub()
                self.github.issues[12] |= change
                self.assertEqual(self.intake(), [])
        for name, events in (
            ("label by another", [label | {"actor": stranger}]),
            ("last label by another", [label, label | {"actor": stranger}]),
            ("deleted account", [label | {"actor": None}]),
            ("no event", []),
            ("renamed by another", [label, {"event": "renamed", "actor": stranger}]),
        ):
            with self.subTest(name):
                self.github = FakeGitHub()
                self.github.events = events
                self.assertEqual(self.intake(), [])
        for name, edits in (("edited by another", [OWNER, 1]), ("unknown", [None])):
            with self.subTest(name):
                self.github = FakeGitHub()
                self.github.edits = edits
                self.assertEqual(self.intake(), [])
        self.github = FakeGitHub()
        self.github.edits = [OWNER, OWNER]
        self.github.events.append({"event": "renamed", "actor": {"id": OWNER}})
        self.assertEqual(len(self.intake()), 1)

    def test_existing_file_is_never_replaced(self):
        for name in ("cidr_validator.py", "test_cidr_validator.py"):
            self.github.main = {name}
            self.assertEqual(self.intake(), [])
        self.github.main = set()
        job, result, _ = self.finished()
        self.github.main = {"cidr_validator.py"}
        with self.assertRaisesRegex(Refused, "already exists"):
            publisher.publish(self.github, job, result)
        self.assertEqual(self.github.posts, [])

    def test_approval_is_checked_again_before_publishing(self):
        job, result, _ = self.finished()
        for change in (
            {"state": "closed"},
            {"labels": []},
            {"body": BODY + "Also accept 33."},
            {"title": "Something else"},
        ):
            with self.subTest(change):
                self.github.issues[12] = make(12) | change
                with self.assertRaises(Refused):
                    publisher.publish(self.github, job, result)
        self.github.issues[12] = make(12)
        head = {"ref": "ai/issue-12-other", "repo": {"id": self.github.id}}
        self.github.pulls = [{"html_url": "x", "head": head}]
        with self.assertRaisesRegex(Refused, "already has an open"):
            publisher.publish(self.github, job, result)
        self.assertEqual(self.github.posts, [])

    def test_withdrawn_or_outdated_jobs_do_not_run(self):
        (old,) = self.intake()
        self.github.issues[12]["body"] = BODY + "Also accept 33."
        (new,) = self.intake()
        self.assertNotEqual(old, new)
        self.assertEqual(self.waiting(), [new])
        self.github.issues[12]["body"] = BODY  # The first text is wanted again.
        self.assertEqual(self.intake(), [old])
        self.github.broken = {12: OSError("network")}  # Unknown is not withdrawn.
        self.assertEqual((self.intake(), self.problems), ([old], 1))
        self.github.broken = {}
        self.github.issues.clear()
        self.assertEqual((self.intake(), self.problems), ([], 0))

    def test_altered_results_are_refused(self):
        job, result, _ = self.finished()
        files, final = result["files"], result["candidate"]
        extra = files | {".github/workflows/x.yml": "on: push"}
        for name, change in (
            ("issue", {"issue": 13}),
            ("base", {"base": "a" * 40}),
            ("requirement", {"spec": "0" * 64}),
            ("candidate", {"candidate": "0" * 40}),
            ("content", {"files": files | {"cidr_validator.py": BAD}}),
            ("extra file", {"files": extra}),
            ("missing file", {"files": {"cidr_validator.py": GOOD}}),
            ("not text", {"files": files | {"cidr_validator.py": 1}}),
            ("surrogate", {"files": files | {"cidr_validator.py": "\ud800"}}),
            ("blocked", {"stage": "blocked"}),
            ("missing gate", {"passed": result["passed"][1:]}),
            ("gate on other code", {"passed": [["build", "0" * 40]] * 5}),
            ("corrections", {"corrections": "1 | x"}),
            ("cost", {"spent": True}),
            ("no examples field", {"examples": None}),
            ("seven examples", {"examples": [["f(1)", "1", "result"]] * 7}),
            ("table break", {"examples": [["f(1)", "1 | x", "result"]]}),
            ("code span break", {"examples": [["f(1)", "` @all", "result"]]}),
            ("line break", {"examples": [["f(1)\n", "1", "result"]]}),
            ("unknown kind", {"examples": [["f(1)", "1", "fine"]]}),
            ("odd kind", {"examples": [["f(1)", "1", ["result"]]]}),
            ("remark", {"notes": ["` @everyone"]}),
            ("long remark", {"notes": ["x" * 301]}),
        ):
            with self.subTest(name), self.assertRaises(Refused):
                publisher.verify(job, result | change)
        self.assertEqual(result["passed"], [[gate, final] for gate in worker.GATES])
        with self.assertRaises(Refused):
            publisher.verify(job, [])

    def test_unreadable_or_huge_result_is_refused(self):
        _, _, found = self.finished()
        for text in ("{", "[" * 100_000, " " * (publisher.LIMIT + 1)):
            found.write_text(text)
            self.assertEqual(self.deliver(), 0)
        found.unlink()
        found.mkdir()
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.github.posts, [])
        self.assertEqual(sum("not published" in line for line in self.said), 4)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs Linux")
    def test_pipe_or_link_in_the_outbox_is_refused(self):
        _, _, found = self.finished()
        real = found.rename(self.dirs["state"] / "real.json")
        found.symlink_to(real)
        self.assertEqual(self.deliver(), 0)
        found.unlink()
        os.mkfifo(found)
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.github.posts, [])
        self.assertEqual(sum("not published" in line for line in self.said), 2)

    def test_one_bad_issue_does_not_stop_the_next(self):
        self.github.issues[13] = make(13, "module_b")
        self.assertEqual(len(self.intake()), 2)
        replies = [PLAN, code(GOOD), QA, E2E, REVIEW]
        self.assertTrue(self.work(*replies))
        text = json.dumps(replies).replace("cidr_validator", "module_b")
        self.assertTrue(self.work(*json.loads(text)))
        self.github.broken = {12: Refused("moved")}
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(len(self.github.pulls), 1)
        self.github.issues[14] = make(14, "module_c")
        self.github.broken = {12: KeyError("state")}
        self.assertEqual((len(self.intake()), self.problems), (3, 1))
        self.assertEqual(self.deliver(), 1)
        self.assertEqual(len(self.github.pulls), 1)
        self.assertIn("issue 12: failed: KeyError", self.said)

    def test_moved_or_deleted_on_github_is_a_refusal(self):
        for status in (301, 404, 410):
            with self.subTest(status), self.assertRaises(Refused):
                publisher.GitHub._json(SimpleNamespace(status_code=status))

    def test_short_error_does_not_refuse_a_good_result(self):
        github = object.__new__(publisher.GitHub)
        github.repo = "x/y"

        def ask(*codes, missing=False, post=False):
            left = [
                SimpleNamespace(
                    status_code=code, json=lambda: "found", raise_for_status=int
                )
                for code in codes
            ]
            answer = lambda *_, **__: left.pop(0)
            github.http = SimpleNamespace(get=answer, post=answer)
            if post:
                return github.post("git/trees"), len(left)
            return github.get("pulls", missing=missing), len(left)

        with patch.object(publisher.time, "sleep"):
            self.assertEqual(ask(404, 410, 200), ("found", 0))
            self.assertEqual(ask(404, 200, missing=True), (None, 1))
            self.assertEqual(ask(404, 200, post=True), ("found", 0))
            with self.assertRaises(Refused):
                ask(404, 404, 404)

    def test_short_error_of_the_disk_does_not_refuse_a_good_result(self):
        path = self.dirs["outbox"] / "good.json"
        path.write_text("{}", encoding="utf-8")
        real, errors = os.open, [OSError("busy"), OSError("busy")]

        def busy(*args, **more):
            if errors:
                raise errors.pop()
            return real(*args, **more)

        with (
            patch.object(publisher.time, "sleep"),
            patch.object(publisher.os, "open", busy),
        ):
            self.assertEqual(publisher.read(path), {})
        path.unlink()
        with patch.object(publisher.time, "sleep"), self.assertRaises(Refused):
            publisher.read(path)

    def test_two_open_issues_cannot_use_one_module(self):
        self.github.issues[13] = make(13)
        (first,) = self.intake()
        self.assertTrue(first.name.startswith("12-"))
        self.assertIn(
            "issue 13: not accepted: issue 12 already uses cidr_validator", self.said
        )
        del self.github.issues[12]
        self.intake()  # Sets the first job aside, which frees the name.
        (second,) = self.intake()
        self.assertTrue(second.name.startswith("13-"))

    def test_waiting_job_stops_when_its_file_reaches_main(self):
        self.assertEqual(len(self.intake()), 1)
        self.github.main = {"cidr_validator.py"}
        self.assertEqual(self.intake(), [])

    def test_pull_request_closed_by_the_owner_is_not_used_again(self):
        job, result, _ = self.finished()
        url = publisher.publish(self.github, job, result)
        self.github.pulls[0] |= {"state": "closed", "merged_at": "2026-12-24"}
        self.assertEqual(publisher.publish(self.github, job, result), url)
        self.github.pulls[0]["merged_at"] = None
        with self.assertRaisesRegex(Refused, "closed the pull request"):
            publisher.publish(self.github, job, result)

    def test_unreadable_edit_history_does_not_withdraw_a_job(self):
        reply = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"errors": [{"type": "RATE_LIMITED"}]},
        )
        real = object.__new__(publisher.GitHub)
        real.http = SimpleNamespace(post=lambda *_, **__: reply)
        (path,) = self.intake()
        self.github.editors = real.editors
        self.assertEqual((self.intake(), self.problems), ([path], 1))

    def test_revoking_the_token_is_tried_twice(self):
        for failures, raises in ((0, False), (1, False), (2, True)):
            calls = []

            def delete(*_, calls=calls, failures=failures, **__):
                calls.append(1)
                if len(calls) <= failures:
                    raise OSError("unavailable")
                return SimpleNamespace(raise_for_status=lambda: None)

            session = object.__new__(publisher.GitHub)
            session.http = SimpleNamespace(delete=delete)
            with self.subTest(failures), patch.object(publisher.time, "sleep"):
                if raises:
                    self.assertRaises(OSError, session.__exit__)
                else:
                    session.__exit__()
                self.assertEqual(len(calls), min(failures + 1, 2))

    def test_stopping_a_slow_run_still_revokes_the_token(self):
        def stop(*_):
            signal.raise_signal(signal.SIGTERM)

        before = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        self.addCleanup(publisher.hold, False)
        key = self.dirs["state"] / "key"
        key.write_bytes(b"")
        moments = ["work"]
        if hasattr(signal, "pthread_sigmask"):
            moments.append("sign in")
        for moment in moments:
            ended = []

            class Session:
                def __init__(self, key, project, moment=moment):
                    if moment == "sign in":
                        stop()

                def __enter__(self):
                    return self

                def __exit__(self, *_, ended=ended):
                    ended.append(True)

            work = stop if moment == "work" else lambda *_: self.fail("went on")
            with (
                self.subTest(moment),
                patch.object(publisher, "GitHub", Session),
                patch.object(publisher, "intake", lambda *_, **__: work()),
            ):
                with self.assertRaises(SystemExit):
                    publisher.main(key, self.dirs["state"], self.dirs["receipts"])
                self.assertEqual(ended, [True])

    def test_damaged_inbox_file_does_not_hold_up_the_queue(self):
        self.intake()
        for index, text in enumerate(("", "{}", "[]", '{"issue": "1"}')):
            (self.dirs["inbox"] / f"{index}-x.json").write_text(text)
        self.assertTrue(self.work(PLAN, code(GOOD), QA, E2E, REVIEW))

    def test_blocked_job_is_not_repeated_or_published(self):
        for index, (why, replies) in enumerate(
            (
                ("unusable", [PLAN, {"files": {}}]),
                ("fault", [PLAN, ModelError("timeout", None)]),
                (
                    "forbidden",
                    [PLAN, code(OPENS), code(OPENS + "#"), code(OPENS + "##")],
                ),
                ("forbidden", [PLAN, code(OPENS), code(OPENS)]),
                (
                    "forbidden",
                    [PLAN, *(code(f"import {m}\n{GOOD}") for m in IMPORTS)],
                ),
                ("corrections", [PLAN, code("1 +"), code("2 +"), code(OPENS)]),
                ("corrections", [PLAN, code(OPENS), code("1 +"), code(OPENS + "#")]),
                (
                    "corrections",
                    [PLAN, code(OPENS), code(GOOD, FAILS), code(OPENS + "#")],
                ),
                ("unusable", [PLAN, code("1 +"), code("1 +")]),
                ("fault", [RuntimeError("unexpected")]),
            )
        ):
            with self.subTest(index):
                self.setUp()
                self.intake()
                self.assertFalse(self.work(*replies))
                self.assertEqual(self.waiting(), [])
                for _ in range(2):
                    self.assertEqual(self.deliver(), 0)
                self.assertEqual(self.steps(), ["issues/12/comments"])
                (body,) = [data["body"] for _, data in self.github.posts]
                for sentence in publisher.STOPS[why]:
                    self.assertIn(sentence, body)
                (reason,) = self.dirs["state"].glob("*/blocked.txt")
                self.assertTrue(reason.read_text())

    def test_doubt_is_explained_once_and_only_as_plain_text(self):
        self.intake()
        note = "@everyone `x` | <b>\nCloses #1 \u00e9"
        doubt = FOUND | {"tests": "", "findings": [{"plain": note}]}
        self.assertFalse(self.work(PLAN, code(GOOD), QA, E2E, doubt))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn("`@everyone 'x' / <b> Closes #1 ?`", comment["body"])
        for receipt in self.dirs["receipts"].iterdir():
            receipt.unlink()
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(len(self.github.comments), 1)
        for receipt in self.dirs["receipts"].iterdir():
            receipt.unlink()
        comment["performed_via_github_app"] = None  # Someone else copied the mark.
        self.deliver()
        self.assertEqual(len(self.github.comments), 2)

    def test_altered_reason_or_changed_issue_gets_no_comment(self):
        (path,) = self.intake()
        self.work(PLAN, {"files": {}})
        found = self.dirs["outbox"] / path.name
        good = json.loads(found.read_text())
        for change in (
            {"why": "@everyone"},
            {"why": ["doubt"]},
            {"note": "`x"},
            {"note": None},
            {"issue": 13},
            {"spec": "0" * 64},
        ):
            with self.subTest(change):
                found.write_text(json.dumps(good | change))
                self.assertEqual(self.deliver(), 0)
        found.write_text(json.dumps(good))
        self.github.issues[12]["body"] += "Also accept 33."
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.github.posts, [])

    def test_reasons(self):
        def report(role="qa", corrections=0, late=False, cost=0, **data):
            entry = {"role": role, "data": data, "cost": cost, "reserve": 5}
            deadline = 0 if late else 9e12
            return {
                "history": [entry],
                "corrections": corrections,
                "deadline": deadline,
            }

        for given, summary, why in (
            (None, "stopped: budget exhausted", "limit"),
            (None, "stopped: expired", "time"),
            (None, "stopped: unknown charge; keep reservation", "fault"),
            (report(error="model: shared ceiling reached"), "", "limit"),
            (report(cost=6, verdict="pass"), "", "limit"),
            (report(error="model: the reply was not a JSON object"), "", "unusable"),
            (report(error="model: the call timed out"), "", "fault"),
            (report(error="runner: no docker"), "", "fault"),
            (report(error="the reviewer sent no tests"), "", "unusable"),
            (report("review", late=True, verdict="pass"), "", "time"),
            (report(late=True, verdict="fail"), "", "time"),
            (report(verdict="fail"), "", "unusable"),
            (report(corrections=2, verdict="fail"), "", "corrections"),
            (report("tests", corrections=2, exit_code=1), "", "corrections"),
        ):
            with self.subTest(why, summary=summary):
                self.assertEqual(worker.reason(given, summary), (why, ""))
        doubt = f"{worker.live.DOUBT}: budget exhausted"
        found = worker.reason(report("review", error=doubt), "")
        self.assertEqual(found, ("doubt", "budget exhausted"))

    def test_job_finished_by_an_older_version_does_not_stop_the_queue(self):
        (path,) = self.intake()
        real = worker.live.deliver

        def deliver(*args, **options):
            job = real(*args, **options)
            return job | {"history": job["history"][:-1]}

        with patch.object(worker.live, "deliver", deliver):
            self.assertFalse(self.work(PLAN, code(GOOD), QA, E2E, REVIEW))
        self.assertEqual(self.waiting(), [])
        found = json.loads((self.dirs["outbox"] / path.name).read_text())
        self.assertEqual((found["stage"], found["why"]), ("blocked", "fault"))

    def test_stopped_job_of_a_closed_or_unlabelled_issue_gets_no_comment(self):
        self.intake()
        self.work(PLAN, {"files": {}})
        for change in ({"state": "closed"}, {"labels": []}):
            self.github.issues[12] = make(12) | change
            self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.github.posts, [])

    def test_token_asks_for_exactly_the_needed_permissions(self):
        sent = []

        def post(url, json, timeout):
            sent.append(json)
            return SimpleNamespace(
                raise_for_status=lambda: None, json=lambda: {"token": "t"}
            )

        session = SimpleNamespace(headers={}, post=post)
        modules = {
            "jwt": SimpleNamespace(encode=lambda *_, **__: "j"),
            "requests": SimpleNamespace(Session=lambda: session),
        }
        with patch.dict("sys.modules", modules):
            publisher.GitHub(b"key", publisher.PROJECTS[1])
        rights = {"contents": "write", "issues": "write", "pull_requests": "write"}
        wanted = {"repository_ids": [publisher.PROJECTS[1].id], "permissions": rights}
        self.assertEqual(sent, [wanted])

    def give_table(self, rows=ROWS):
        self.github.issues[12]["body"] += f"\r\n{HEAD}{rows}".replace("\n", "\r\n")

    def test_table_of_the_owner_is_checked_and_shown(self):
        self.give_table()
        self.intake()
        replies = [PLAN, code(BAD), code(GOOD), QA, E2E, REVIEW]
        self.assertTrue(self.work(*replies))
        (found,) = self.dirs["outbox"].glob("*.json")
        self.assertEqual(json.loads(found.read_text())["corrections"], 1)
        self.deliver()
        body = self.github.posts[-1][1]["body"]
        row = "| `is_valid_prefix_length(True)` | Result: `False` | Result: `False` |\n"
        self.assertIn(row, body)
        self.assertIn("The code was run for all 3 rows, and every row matches.", body)
        self.assertIn("There are no other examples.", body)
        self.assertNotIn("> |", body)
        self.assertIn("| Your table of expected results | all rows match |", body)

    def test_result_that_contradicts_the_table_is_not_published(self):
        self.give_table()
        job, good, found = self.finished()
        rows = good["actual"]
        for actual in (
            None,
            [],
            rows[:2],
            [*rows[:2], ["True", "result"]],
            [*rows[:2], ["False", "refused"]],
            [*rows[:2], ["` @all", "result"]],
            [*rows[:2], "x"],
        ):
            with self.subTest(actual), self.assertRaises(Refused):
                publisher.verify(job, good | {"actual": actual})
        found.write_text(json.dumps({k: v for k, v in good.items() if k != "actual"}))
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(self.github.posts, [])

    def test_unusable_table_stops_before_any_model_is_called(self):
        self.give_table("| `f(1)` | five |\n")
        self.intake()
        self.assertFalse(self.work())
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["table"][0], comment["body"])
        self.assertIn("Detail: `row 1: this is not a plain value`", comment["body"])

    def test_pull_request_shows_what_the_code_gave_and_not_the_table(self):
        self.give_table()
        self.intake()
        given = [["(True)", "result"], ["(False)", "result"], ["(False)", "result"]]
        with patch.object(worker.live, "compare", lambda *_: {"actual": given}):
            self.assertTrue(self.work(PLAN, code(GOOD), QA, E2E, REVIEW))
        self.deliver()
        body = self.github.posts[-1][1]["body"]
        self.assertIn("(24)` | Result: `True` | Result: `(True)` |\n", body)

    def test_job_whose_table_was_never_checked_is_reported(self):
        self.give_table()
        self.intake()
        with patch.object(worker.live, "compare", lambda *_: {}):
            self.assertFalse(self.work(PLAN, code(GOOD), QA, E2E, REVIEW))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["fault"][0], comment["body"])

    def test_wrong_table_is_named_when_the_developer_changes_nothing(self):
        self.give_table("| `is_valid_prefix_length(24)` | `False` |\n")
        self.intake()
        self.assertFalse(self.work(PLAN, code(GOOD), code(GOOD)))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["expected"][0], comment["body"])
        self.assertIn("should give False but gives True", comment["body"])

    def test_wrong_table_is_named_when_the_developer_goes_back(self):
        """The first version fits the rules, the second one only the wrong table."""
        self.give_table("| `is_valid_prefix_length(True)` | `True` |\n")
        self.intake()
        self.assertFalse(self.work(PLAN, code(GOOD), code(BAD), QA, code(GOOD)))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["expected"][0], comment["body"])
        self.assertIn("should give True but gives False", comment["body"])

    def test_table_is_not_blamed_when_it_already_matched(self):
        """The second version fits the table, fails QA and is sent again."""
        self.give_table("| `is_valid_prefix_length(24)` | `True` |\n")
        self.intake()
        wrong = code(
            GOOD.replace("return", "return not"), FAILS.replace("fail()", "id()")
        )
        self.assertFalse(self.work(PLAN, wrong, code(BAD), QA, code(BAD)))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["unusable"][0], comment["body"])

    def test_remark_keeps_its_spaces_and_shows_a_cut(self):
        self.assertEqual(worker.clean("'a  b'\n\tx `y`|"), "'a  b'  x 'y'/")
        cut = worker.clean("x" * 301)
        self.assertEqual((len(cut), cut[-4:]), (300, "x..."))

    def test_wrong_table_is_named_when_corrections_are_used_up(self):
        self.give_table("| `is_valid_prefix_length(24)` | `False` |\n")
        self.intake()
        versions = [code(GOOD), code(GOOD + "#"), code(GOOD + "##")]
        self.assertFalse(self.work(PLAN, *versions))
        self.assertEqual(self.deliver(), 0)
        (comment,) = self.github.comments
        self.assertIn(publisher.STOPS["expected"][0], comment["body"])
        detail = "Detail: `is_valid_prefix_length(24) should give False but gives True`"
        self.assertIn(detail, comment["body"])

    def test_every_kind_of_example_is_named(self):
        job, result, _ = self.finished()
        rows = [["f(2)", "ValueError", "refused"], ["f(3)", "IndexError", "error"]]
        body = publisher.describe(job, result | {"examples": rows})
        self.assertIn("| `f(2)` | Refused: `ValueError` |", body)
        self.assertIn("| `f(3)` | Stopped with an error: `IndexError` |", body)
        body = publisher.describe(job, result | {"examples": []})
        self.assertIn("merge on the green tick alone.", body)

    def test_more_than_three_remarks_are_counted(self):
        (path,) = self.intake()
        many = [{"plain": f"Remark {n}."} for n in range(5)]
        review = REVIEW | {"findings": many}
        self.assertTrue(self.work(PLAN, code(GOOD), QA, E2E, review))
        found = json.loads((self.dirs["outbox"] / path.name).read_text())
        last = "3 more remarks are not shown here."
        self.assertEqual(found["notes"], ["Remark 0.", "Remark 1.", last])
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(len(self.github.pulls), 1)

    def test_text_from_models_stays_out_of_the_description(self):
        self.intake()
        plan = PLAN | {"goal": "@everyone"}
        review = REVIEW | {"findings": [{"plain": "`@all` | é"}]}
        self.work(plan, code(GOOD) | {"self_review": "@everyone"}, QA, E2E, review)
        self.deliver()
        self.assertEqual(len(self.github.pulls), 1)
        self.assertNotIn("@everyone", json.dumps(self.github.posts))
        self.assertIn("- `'@all' / ?`\n", self.github.posts[-1][1]["body"])

    def test_description_shows_the_request_and_real_results(self):
        self.finished()
        self.deliver()
        body = self.github.posts[-1][1]["body"]
        self.assertIn("> Accept integers from 0 to 32. Reject booleans.\n", body)
        self.assertNotIn("Module:", body)
        self.assertIn("| `is_valid_prefix_length(24)` | Result: `True` |\n", body)
        self.assertIn("The AI reviewer had no remarks.", body)

    def test_publisher_stands_alone(self):
        source = Path(publisher.__file__).read_text(encoding="utf-8")
        for name in Path(publisher.__file__).parent.glob("*.py"):
            self.assertNotRegex(source, rf"(?m)^\s*(import|from) {name.stem}\b")
        self.assertNotIn('merge"', source)
        self.assertNotIn("/merge", source)
