"""Check corrections: the owner's comment on an open pull request leads to a new version.

GitHub, Docker and the models are stand-ins. Nothing is sent and nothing is paid.
"""

import json
import unittest
from unittest.mock import patch

import project
import publisher
import test_project as shop
import worker
from publisher import OWNER, Refused
from sandbox import RunnerError

WISH = "Change: Write the discount in green."
BETTER = {"src/lib/shop.ts": "export const a = 3;\n"}


class PullGitHub(shop.ProjectGitHub):
    """Keeps every tree, and the comments of each issue and pull request."""

    def __init__(self):
        super().__init__()
        self.trees = {project.tree_hash(self.files): dict(self.files)}
        self.talks, self.changers, self.patches = {}, {}, []

    def say(self, text, number=6, user=OWNER, **more):
        talk = self.talks.setdefault(number, [])
        entry = {
            "id": 100 + sum(map(len, self.talks.values())),
            "node_id": f"C{number}-{len(talk)}",
            "body": text,
            "user": {"id": user},
            "html_url": f"https://comment/{number}/{len(talk)}",
            "performed_via_github_app": None,
        }
        talk.append(entry | more)
        return talk[-1]

    def comment_editors(self, node):
        return self.changers.get(node, [])

    def archive(self, sha):
        return shop.packed(self.trees[self.commits[sha]["tree"]["sha"]])

    def get(self, path, missing=False):
        plain, _, query = path.partition("?")
        words = plain.split("/")
        if words[0] == "issues" and words[-1] == "comments":
            first = "&page=" not in query or query.endswith("&page=1")
            return self.talks.get(int(words[1]), []) if first else []
        if words[0] == "compare":
            return {"merge_base_commit": {"sha": shop.BASE}}
        if plain.startswith("git/trees/"):
            files = self.trees[words[-1]]
            rows = [
                {"path": n, "mode": m, "type": self.kind, "sha": publisher.git_hash(d)}
                for n, (m, d) in files.items()
            ]
            return {"truncated": False, "tree": rows}
        return super().get(path, missing)

    def post(self, path, **data):
        words = path.split("/")
        if words[0] == "issues" and words[-1] == "comments":
            self.posts.append((path, data))
            app = {"id": int(publisher.APP)}
            return self.say(
                data["body"], int(words[1]), user=1, performed_via_github_app=app
            )
        reply = super().post(path, **data)
        if path == "git/trees":
            files = dict(self.files)
            for entry in data["tree"]:
                if "content" in entry:
                    files[entry["path"]] = (entry["mode"], entry["content"].encode())
                else:
                    del files[entry["path"]]
            self.trees[reply["sha"]] = files
        if path == "pulls":
            reply |= {"number": 6, "body": data["body"], "title": data["title"]}
        return reply

    def patch(self, path, **data):
        self.patches.append((path, data))
        if path.startswith("git/refs/heads/"):
            branch = path.removeprefix("git/refs/heads/")
            assert data["force"] is False
            self.refs[branch] = data["sha"]
            for pull in self.pulls:
                if pull["head"]["ref"] == branch:
                    pull["head"]["sha"] = data["sha"]
            return {}
        assert path == "pulls/6", path
        self.pulls[0] |= data
        return self.pulls[0]


class CorrectionTests(unittest.TestCase):
    intake = shop.ProjectTests.intake
    work = shop.ProjectTests.work
    deliver = shop.ProjectTests.deliver

    def setUp(self):
        shop.ProjectTests.setUp(self)
        self.github = PullGitHub()
        self.intake()
        self.assertTrue(self.work(shop.NEW))
        self.assertEqual(self.deliver(), 0, self.said)
        (self.pull,) = self.github.pulls
        self.first = self.pull["head"]["sha"]
        self.docker, self.prompts = shop.FakeDocker(), []

    def test_comment_leads_to_a_new_version_of_the_same_pull_request(self):
        self.github.say(WISH)
        (path,) = self.intake()
        job = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(job["base"], shop.BASE)
        self.assertTrue(self.work(BETTER))
        self.assertEqual(self.deliver(), 0, self.said)

        self.assertEqual(len(self.github.pulls), 1)
        head = self.pull["head"]["sha"]
        self.assertNotEqual(head, self.first)
        commit = self.github.commits[head]
        self.assertEqual(commit["parents"], [{"sha": self.first}])
        # The first version was the start: its new test file is still there.
        files = self.github.trees[commit["tree"]["sha"]]
        self.assertEqual(files["src/lib/shop.ts"][1], b"export const a = 3;\n")
        self.assertIn("tests/unit/new.test.ts", files)
        self.assertIn("Write the discount in green.", self.prompts[0])
        self.assertIn("Write the discount in green.", self.pull["body"])

    def correct(self, *edits, wish=WISH, **more):
        """Comment, work and deliver. Return what the worker said."""
        self.docker = shop.FakeDocker()
        if wish:
            self.github.say(wish)
        self.intake()
        done = self.work(*edits, **more)
        self.assertEqual(self.deliver(), 0, self.said)
        return done

    def answers(self, number=6):
        """What the program wrote below the pull request."""
        talk = self.github.talks.get(number, [])
        return [entry["body"] for entry in talk if entry["user"]["id"] != OWNER]

    def head(self):
        return self.pull["head"]["sha"]

    def nothing_new(self):
        self.docker = shop.FakeDocker()
        self.intake()
        with patch("builtins.print"):
            return worker.run_next(
                *(self.dirs[name] for name in ("inbox", "outbox", "state")),
                self.purse,
                None,
                load=project.load,
                work=project.work,
                finished=project.finished,
                docker=self.docker,
            )

    def test_owner_is_told_once_that_the_new_version_is_ready(self):
        self.assertTrue(self.correct(BETTER))
        (answer,) = self.answers()
        self.assertIn("new version", answer)
        self.assertEqual(self.deliver(), 0)
        self.assertEqual(len(self.answers()), 1)
        self.assertEqual(self.answers(5), [])

    def test_finished_correction_is_not_done_again(self):
        self.correct(BETTER)
        self.assertIsNone(self.nothing_new())

    def test_second_correction_builds_on_the_first(self):
        self.correct(BETTER)
        second = self.head()
        more = {"src/lib/more.ts": "export const b = 1;\n"}
        self.assertTrue(self.correct(more, wish="change:\r\nAdd b."))
        commit = self.github.commits[self.head()]
        self.assertEqual(commit["parents"], [{"sha": second}])
        files = self.github.trees[commit["tree"]["sha"]]
        self.assertEqual(files["src/lib/shop.ts"][1], b"export const a = 3;\n")
        self.assertIn("src/lib/more.ts", files)
        self.assertIn("Correction 2:\nAdd b.", self.prompts[-3])

    def test_only_a_wish_of_the_owner_starts_a_job(self):
        self.github.say("Looks good. I would change: nothing.")
        self.github.say("Change:")
        self.github.say(WISH, user=7)
        self.github.say(WISH, number=5)
        self.assertIsNone(self.nothing_new())
        self.assertEqual(self.head(), self.first)

    def test_comment_edited_by_another_starts_nothing(self):
        entry = self.github.say(WISH)
        self.github.changers[entry["node_id"]] = [OWNER, None]
        self.assertIsNone(self.nothing_new())
        self.assertIn(publisher.EDITED, self.said[-2])

    def test_stopped_correction_keeps_the_version_and_explains_it(self):
        block = {"verdict": "block", "notes": ["Green is missing."]}
        more = {"src/lib/shop.ts": "export const a = 4;\n"}
        last = {"src/lib/shop.ts": "export const a = 5;\n"}
        replies = (shop.WRITTEN, block, block, block)
        self.assertFalse(self.correct(BETTER, more, last, replies=replies))
        self.assertEqual(self.head(), self.first)
        (answer,) = self.answers()
        self.assertIn("did not change this pull request", answer)
        self.assertIn("Green is missing.", answer)
        self.assertIn("Its preview has ended.", answer)
        self.assertIn("`Change:`", answer)
        self.assertNotIn("there is no pull request", answer)
        self.assertNotIn("text of this issue", answer)
        self.assertIsNone(self.nothing_new())
        # A new comment starts a new attempt.
        self.assertTrue(self.correct(BETTER, wish="Change: Use green, please."))
        self.assertNotEqual(self.head(), self.first)

    def test_explanation_knows_the_tests_of_the_open_version(self):
        self.docker = shop.FakeDocker(unit=[(1, "no")] * 3)
        self.github.say(WISH)
        self.intake()
        rounds = [{"src/lib/shop.ts": f"{n}\n"} for n in range(3)]
        self.assertFalse(self.work(*rounds, replies=[{"reason": "It is \u20ac5."}]))
        self.assertIn("=== tests/unit/new.test.ts", self.prompts[-1])
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertIn("An AI model explains: It is EUR5.`", self.answers()[-1])

    def test_every_advice_fits_a_correction(self):
        job = {"issue": 5, "base": "b", "spec": "s", "pull": 6, "head": "h"}
        for why in set(publisher.STOPS) - {"table", "expected", "forbidden"}:
            result = job | {"spec": publisher.sha256("s"), "why": why, "note": ""}
            self.assertNotIn("text of this issue", publisher.explain(job, result))
            self.assertNotIn("wording of this issue", publisher.explain(job, result))

    def test_developer_who_changes_nothing_stops_the_job(self):
        self.assertFalse(self.correct({}, replies=()))
        (answer,) = self.answers()
        self.assertIn("did not change anything", answer)

    def test_test_of_the_first_version_must_stay(self):
        gone = BETTER | {"tests/unit/new.test.ts": None}
        back = {"tests/unit/new.test.ts": "x\n"}
        self.assertTrue(self.correct(gone, back))
        self.assertIn("tests/unit/new.test.ts is a test and must stay", self.prompts[1])

    def test_publisher_checks_the_test_of_the_first_version_too(self):
        self.github.say(WISH)
        (path,) = self.intake()
        job = json.loads(path.read_text(encoding="utf-8"))
        for source in ("", None):
            changes = BETTER | {"tests/unit/new.test.ts": source}
            with self.assertRaises(Refused):
                publisher.allowed(job, changes)
        with self.assertRaisesRegex(Refused, "must stay"):
            publisher.allowed(job, BETTER)

    def test_password_in_the_open_version_stops_before_any_ai(self):
        self.github.say(WISH)
        self.intake()
        self.docker.places = [{}, {}, {"export const a = 2": (1, "some-rule")}]
        self.assertFalse(self.work(replies=()))
        self.assertEqual(self.deliver(), 0)
        (answer,) = self.answers()
        self.assertIn("src/lib/shop.ts line 1 (some-rule)", answer)

    def test_password_in_a_comment_is_named_without_a_wrong_line(self):
        self.github.say(WISH)
        self.intake()
        self.docker.places = [{"green": (15, "some-rule")}]
        self.assertFalse(self.work(replies=()))
        self.assertEqual(self.deliver(), 0)
        self.assertIn("this issue or your comments (some-rule)", self.answers()[0])

    def test_pull_request_that_changed_meanwhile_is_left_alone(self):
        self.github.say(WISH)
        self.intake()
        self.assertTrue(self.work(BETTER))
        tree = self.github.commits[self.first]["tree"]
        parents = [{"sha": self.first}]
        self.github.commits["f" * 40] = {"tree": tree, "parents": parents}
        self.pull["head"]["sha"] = "f" * 40
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertEqual(self.head(), "f" * 40)
        (answer,) = self.answers()
        self.assertIn("the pull request changed after the work started", answer)

    def test_crash_between_commit_and_description_is_repaired(self):
        self.github.say(WISH)
        self.intake()
        self.assertTrue(self.work(BETTER))
        normal = self.github.patch

        def broken(path, **data):
            if path.startswith("pulls/"):
                raise ConnectionError
            return normal(path, **data)

        with patch.object(self.github, "patch", broken):
            self.assertEqual(self.deliver(), 1)
        second = self.head()
        self.assertNotEqual(second, self.first)
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertEqual(self.head(), second)
        self.assertIn("Write the discount in green.", self.pull["body"])
        self.assertEqual(len(self.answers()), 1)

    def test_merged_pull_request_gets_no_new_version(self):
        self.github.say(WISH)
        self.intake()
        self.assertTrue(self.work(BETTER))
        self.github.pulls.clear()
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertEqual(self.head(), self.first)

    def test_result_for_another_version_is_refused(self):
        self.github.say(WISH)
        (path,) = self.intake()
        self.assertTrue(self.work(BETTER))
        job = json.loads(path.read_text(encoding="utf-8"))
        found = self.dirs["outbox"] / path.name
        result = json.loads(found.read_text(encoding="utf-8"))
        publisher.verify_change(job, result)
        with self.assertRaisesRegex(Refused, "another head"):
            publisher.verify_change(job, result | {"head": "f" * 40})
        # Nor does the worker take it for the result of a later job.
        job["head"] = "f" * 40
        path.write_text(json.dumps(job), encoding="utf-8")
        self.assertFalse(project.finished(path, self.dirs["outbox"]))

    def test_old_wish_that_comes_back_starts_from_the_present_version(self):
        entry = self.github.say(WISH)
        self.intake()
        entry["body"] = "Change: Use blue."
        self.assertTrue(self.correct(BETTER, wish=None))
        second = self.head()
        entry["body"] = WISH
        job = json.loads(self.intake()[0].read_text(encoding="utf-8"))
        self.assertEqual(job["head"], second)

    def test_developer_is_told_that_this_is_a_correction(self):
        told = "the version that the owner looked at"
        self.correct(BETTER)
        self.assertIn(told, self.prompts[0])
        first = project.DEVELOPER.format(folder="f", spec="s", paths="p")
        self.assertNotIn(told, first)

    def test_undelivered_result_for_an_older_version_is_done_again(self):
        entry = self.github.say(WISH)
        self.intake()
        self.assertTrue(self.work(BETTER))  # Finished, but not yet published.
        entry["body"] = "Change: Use blue."
        blue = {"src/lib/shop.ts": "export const a = 4;\n"}
        self.assertTrue(self.correct(blue, wish=None))
        second = self.head()
        entry["body"] = WISH
        self.assertTrue(self.correct(BETTER, wish=None))
        commit = self.github.commits[self.head()]
        self.assertEqual(commit["parents"], [{"sha": second}])

    def test_correction_waits_for_the_pull_request_of_another_issue(self):
        head = {"ref": "ai/issue-7-abc", "sha": "7" * 40, "repo": {"id": 1}}
        self.github.pulls.append(self.pull | {"number": 9, "head": head})
        self.github.say(WISH)
        self.assertEqual(self.intake(), [])
        self.assertIn("it waits until the open pull request", self.said[-2])

    def push(self, name, text, mode="100644"):
        """The owner adds a commit to the pull request himself."""
        tree = dict(self.github.trees[self.github.commits[self.head()]["tree"]["sha"]])
        tree[name] = (mode, text.encode())
        sha = project.tree_hash(tree)
        self.github.trees[sha] = tree
        commit = publisher.sha256(sha)[:40]
        parents = [{"sha": self.head()}]
        self.github.commits[commit] = {"tree": {"sha": sha}, "parents": parents}
        self.pull["head"]["sha"] = commit
        return commit

    def stranger(self, repo):
        head = {"ref": "ai/issue-5-stranger", "sha": self.first, "repo": repo}
        return self.pull | {"number": 66, "head": head}

    def test_pull_request_from_another_repository_does_not_count(self):
        self.github.say(WISH)
        (path,) = self.intake()
        for repo in ({"id": 99}, None):
            self.github.pulls[:] = [self.stranger(repo), self.pull]
            self.assertEqual(self.intake(), [path])
        self.assertTrue(self.work(BETTER))
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertNotEqual(self.head(), self.first)

    def test_wish_on_a_pull_request_of_a_stranger_starts_nothing(self):
        self.github.pulls[:] = [self.stranger({"id": 99})]
        self.github.say(WISH, number=66)
        self.assertIsNone(self.nothing_new())
        self.assertEqual(self.prompts, [])

    def test_refused_version_loses_its_preview(self):
        self.github.say(WISH)
        (path,) = self.intake()
        self.assertTrue(self.work(BETTER))
        self.assertEqual(worker.shown([self.dirs["inbox"]]), {path.stem})
        self.push("src/lib/mine.ts", "export const c = 1;\n")
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertEqual(worker.shown([self.dirs["inbox"]]), set())
        (answer,) = self.answers()
        self.assertIn("did not change this pull request", answer)
        self.assertIn("Do not decide by the preview", answer)
        self.assertNotIn("Its preview has ended", answer)

    def test_accepted_version_keeps_its_preview(self):
        self.correct(BETTER)
        self.intake()
        self.assertEqual(len(worker.shown([self.dirs["inbox"]])), 1)

    def test_advice_about_files_leads_to_a_new_start(self):
        job = {"issue": 5, "base": "b", "spec": "s", "pull": 6, "head": "h"}
        for why in ("secret", "package"):
            result = job | {"spec": publisher.sha256("s"), "why": why, "note": ""}
            text = publisher.explain(job, result)
            self.assertIn("close this pull request", text)
            self.assertIn("copy your `Change:` comments into the issue", text)
            self.assertIn("in your comment or in the issue", text)

    def test_owner_reads_once_why_a_correction_cannot_start(self):
        self.push("Dockerfile", "FROM other\n")
        self.github.say(WISH)
        for _ in range(3):
            self.assertEqual(self.intake(), [])
        (answer,) = self.answers()
        self.assertIn("Dockerfile is protected", answer)

    def test_owner_reads_that_a_comment_was_edited_by_another(self):
        entry = self.github.say(WISH)
        self.github.changers[entry["node_id"]] = [7]
        for _ in range(2):
            self.assertEqual(self.intake(), [])
        (answer,) = self.answers()
        self.assertIn("edited by another", answer)
        self.assertIn("No new job was started", answer)

    def test_waiting_for_another_pull_request_is_no_reason_to_write(self):
        head = {"ref": "ai/issue-7-abc", "sha": "7" * 40, "repo": {"id": 1}}
        self.github.pulls.append(self.pull | {"number": 9, "head": head})
        self.github.say(WISH)
        self.intake()
        self.assertEqual(self.answers(), [])

    def test_waiting_job_follows_the_pull_request(self):
        self.github.say(WISH)
        self.intake()
        head = self.push("src/lib/mine.ts", "export const c = 1;\n")
        self.assertTrue(self.correct(BETTER, wish=None))
        commit = self.github.commits[self.head()]
        self.assertEqual(commit["parents"], [{"sha": head}])
        self.assertIn("src/lib/mine.ts", self.github.trees[commit["tree"]["sha"]])

    def test_executable_file_is_refused_and_not_changed_silently(self):
        self.push("src/run.sh", "echo 1\n", mode="100755")
        self.github.say(WISH)
        self.assertEqual(self.intake(), [])
        self.assertIn("src/run.sh has other rights", self.answers()[0])

    def test_answer_does_not_promise_a_missing_preview(self):
        def broken(*_):
            raise RunnerError("no preview")

        self.docker = shop.FakeDocker()
        self.github.say(WISH)
        self.intake()
        with (
            patch.object(self.docker, "preview", broken),
            patch.object(project, "unshow"),
        ):
            self.assertTrue(self.work(BETTER))
        self.assertEqual(self.deliver(), 0)
        self.assertIn("There is no preview", self.answers()[0])
        self.assertNotIn("look at the page", self.answers()[0])

    def test_whole_run_after_a_crash_finishes_the_same_version(self):
        self.github.say(WISH)
        (path,) = self.intake()
        self.assertTrue(self.work(BETTER))
        before = path.read_text(encoding="utf-8")
        with patch.object(publisher, "describe_change", side_effect=ConnectionError):
            self.assertEqual(self.deliver(), 1)
        second = self.head()
        self.assertNotEqual(second, self.first)
        self.assertEqual(self.intake(), [path])
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertEqual(self.head(), second)
        self.assertEqual(len(self.answers()), 1)

    def test_new_job_does_not_inherit_the_mark_of_a_refused_one(self):
        self.github.say(WISH)
        (path,) = self.intake()
        path.unlink()
        path.with_suffix(".refused").touch()
        self.assertEqual(self.intake(), [path])
        self.assertEqual(worker.shown([self.dirs["inbox"]]), {path.stem})

    def test_version_published_at_the_second_try_keeps_its_preview(self):
        self.github.say(WISH)
        (path,) = self.intake()
        self.assertTrue(self.work(BETTER))
        with (
            patch.object(publisher, "publish", side_effect=Refused("not now")),
            patch.object(publisher, "tell", side_effect=ConnectionError),
        ):
            self.assertEqual(self.deliver(), 1)
        self.assertEqual(self.deliver(), 0, self.said)
        self.assertNotEqual(self.head(), self.first)
        self.assertEqual(worker.shown([self.dirs["inbox"]]), {path.stem})

    def test_waiting_job_follows_in_spite_of_an_older_result(self):
        entry = self.github.say(WISH)
        self.intake()
        self.assertTrue(self.work(BETTER))  # Finished, but not yet published.
        entry["body"] = "Change: Use blue."
        blue = {"src/lib/shop.ts": "export const a = 4;\n"}
        self.assertTrue(self.correct(blue, wish=None))
        entry["body"] = WISH
        self.intake()
        head = self.push("src/lib/mine.ts", "export const c = 1;\n")
        (path,) = self.intake()
        job = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(job["head"], head)

    def test_other_issue_still_waits(self):
        other = self.github.issues[5] | {"number": 7, "title": "Another wish"}
        self.github.issues[7] = other
        self.github.say(WISH)
        names = [path.name.partition("-")[0] for path in self.intake()]
        self.assertEqual(names, ["5"])


if __name__ == "__main__":
    unittest.main()
