"""Turn labelled issues into jobs, and finished jobs into pull requests.

This program holds the GitHub App key, so it runs under its own account from a
root-owned copy. It has no AI, never runs candidate code, imports nothing from this
repository and has no merge action. It only ever adds two new files on a new branch, or
one comment on an issue whose job stopped.
"""

import ast
import hashlib
import json
import keyword
import os
import re
import signal
import stat
import sys
import time
from pathlib import Path

REPO = "takacm-creator/ai-development-pilot"
REPO_ID = 1501959851
OWNER = 285274377
APP = "6304570"
INSTALLATION = 195028433
LABEL = "ai-ready"
API = "https://api.github.com"
LIMIT = 400_000
GATES = ["build", "tests", "qa", "e2e", "review"]
# Printable ASCII without backtick and pipe: it cannot leave a code span or table cell.
PLAIN = r"[ -_a-{}~]"
KINDS = {
    "result": "Result",
    "refused": "Refused",
    "error": "Stopped with an error",
}
RETRY = (
    "To try again, change the text of this issue, for example by making a rule more"
    " precise. That starts a new paid job of at most US$0.40."
)
STOPS = {
    "doubt": (
        "The AI code reviewer suspects a mistake but could not prove it with a test.",
        RETRY,
    ),
    "table": (
        "The table of expected results cannot be used.",
        (
            "Correct the table in this issue. That starts a new paid job of at most"
            " US$0.40. The table needs the heads Call and Expected, and 1 to 12 rows"
            " with one plain call and its result, or ValueError if it must be refused."
            " Leave an empty line before and after it."
        ),
    ),
    "expected": (
        "The last version of the code does not match your table of expected results.",
        (
            "Check this row first. If the table is wrong or contradicts a rule, correct"
            " the table. If the table is right, make the rule more precise. Either"
            " change starts a new paid job of at most US$0.40."
        ),
    ),
    "corrections": (
        "The checks kept finding mistakes until no corrections were left.",
        RETRY,
    ),
    "forbidden": (
        "The safety check refused every version of the code.",
        (
            "The AI team may only write code that calculates with its input. Not"
            " allowed are, for example, files, network access, other programs, extra"
            " packages, random numbers, the current time and printing to the screen."
            " If this issue needs one of these or something similar, a new attempt"
            " will probably stop as well. Otherwise the AI chose an unsuitable method,"
            " and a new attempt may work: change the text of this issue, which starts"
            " a new paid job of at most US$0.40."
        ),
    ),
    "unusable": ("One of the AI roles gave an answer that could not be used.", RETRY),
    "time": ("The job took longer than its time limit.", RETRY),
    "limit": (
        "A spending limit was reached, for this job or for the whole pilot.",
        (
            "Check the spending first. If the limit for the whole pilot is used up, a"
            " new job would stop as well."
        ),
    ),
    "fault": (
        "There was a technical problem, for example a model that did not answer.",
        (
            "The wording of this issue is not the cause. Adding a sentence starts a new"
            " paid job of at most US$0.40. If that stops too, the server needs a check."
        ),
    ),
}
EDITS = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) {
    userContentEdits(first: 100) {
      totalCount nodes { editor { ... on User { databaseId } } }
    } } } }"""


class Refused(ValueError):
    """The issue or result does not meet the rules, so nothing is published."""


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def blob(text):
    data = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class GitHub:
    """A short-lived token for one repository. Always revoked on exit."""

    def __init__(self, key):
        import jwt
        import requests

        self.http = requests.Session()
        self.http.trust_env = False
        now = int(time.time())
        claim = {"iss": APP, "iat": now - 60, "exp": now + 240}
        self._sign_in(jwt.encode(claim, key, algorithm="RS256"))
        wanted = {
            "repository_ids": [REPO_ID],
            "permissions": {
                "contents": "write",
                "issues": "write",  # Only for a comment when a job stops.
                "pull_requests": "write",
            },
        }
        url = f"{API}/app/installations/{INSTALLATION}/access_tokens"
        reply = self.http.post(url, json=wanted, timeout=15)
        reply.raise_for_status()
        self._sign_in(reply.json()["token"])

    def _sign_in(self, token):
        self.http.headers["Authorization"] = f"Bearer {token}"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for wait in (2, 0):
            try:
                url = f"{API}/installation/token"
                self.http.delete(url, timeout=15).raise_for_status()
                return
            except OSError:  # Every error from requests is an OSError.
                if not wait:
                    raise
                time.sleep(wait)

    @staticmethod
    def _json(reply):
        # A transferred issue answers with a redirect to another repository.
        gone = 300 <= reply.status_code < 400 or reply.status_code in (404, 410)
        require(not gone, f"moved or deleted on GitHub ({reply.status_code})")
        reply.raise_for_status()
        return reply.json()

    def get(self, path, missing=False):
        reply = self.http.get(
            f"{API}/repos/{REPO}/{path}", timeout=15, allow_redirects=False
        )
        if missing and reply.status_code == 404:
            return None
        return self._json(reply)

    def post(self, path, **data):
        return self._json(
            self.http.post(
                f"{API}/repos/{REPO}/{path}",
                json=data,
                timeout=30,
                allow_redirects=False,
            )
        )

    def editors(self, number):
        """User ids of everyone who changed the issue text. None for unknown."""
        owner, name = REPO.split("/")
        values = {"owner": owner, "name": name, "number": number}
        reply = self._json(
            self.http.post(
                f"{API}/graphql",
                json={"query": EDITS, "variables": values},
                timeout=15,
                allow_redirects=False,
            )
        )
        if "errors" in reply:  # Often temporary, so do not treat it as a refusal.
            raise RuntimeError("the edit history cannot be read")
        edits = reply["data"]["repository"]["issue"]["userContentEdits"]
        require(edits["totalCount"] == len(edits["nodes"]), "too many edits to check")
        return [
            ((edit or {}).get("editor") or {}).get("databaseId")
            for edit in edits["nodes"]
        ]


def pages(github, path):
    page = 1
    while items := github.get(f"{path}&per_page=100&page={page}"):
        yield from items
        page += 1


def task(issue):
    """Read the requirement and the module name from an issue."""
    body = (issue["body"] or "").replace("\r\n", "\n")
    names = re.findall(r"^Module: *`?([^`\s]+)`? *$", body, re.MULTILINE)
    require(len(names) == 1, "the issue needs exactly one line 'Module: name'")
    module = names[0].removesuffix(".py")
    require(
        re.fullmatch(r"[a-z][a-z0-9_]{1,39}", module)
        and not module.startswith("test")
        and not keyword.iskeyword(module)
        and module not in sys.stdlib_module_names,
        "the module name is not usable",
    )
    spec = f"{issue['title']}\n\n{body}\n"
    require(len(spec) <= 20_000 and "\0" not in spec, "the issue is too long")
    return {"module": module, "spec": spec}


def literal(source):
    """Read a literal value whose text reads back as the same value."""
    try:
        value = ast.literal_eval(source)
        same = exact(ast.literal_eval(ascii(value))) == exact(value)
    except (MemoryError, RecursionError, SyntaxError, TypeError, ValueError) as error:
        raise Refused("this is not a plain value") from error
    require(same, "this is not a plain value")
    return value


def call(source):
    """Write one plain call with literal arguments out again, or refuse it."""
    try:
        node = ast.parse(source.strip(), mode="eval").body
        name, keys = node.func.id, [k.arg for k in node.keywords]
        given = [ascii(literal(value)) for value in node.args]
        given += [f"{k.arg}={literal(k.value)!a}" for k in node.keywords]
    except (
        AttributeError,
        MemoryError,
        RecursionError,
        SyntaxError,
        ValueError,
    ) as error:
        raise Refused("this is not a plain call") from error
    shown = f"{name}({', '.join(given)})"
    usable = None not in keys and len(set(keys)) == len(keys) and name[0] != "_"
    require(usable and plain(shown, 120), "this call cannot be used or is too long")
    return shown


def table(spec):
    """Return the owner's expected results as [call, value, kind] rows.

    Every table in an issue must be in this form. Otherwise a typing mistake could
    switch the check off without anyone noticing.
    """
    html = "<table" in re.sub(r"`[^`\n]*`", "", spec).lower()
    require(not html, "write the table with | and not as HTML")
    lines = [line.strip(" \t") for line in re.split(r"\r\n?|\n", spec)]
    marked = []
    for number, line in enumerate(lines):
        inner = line.lstrip("> \t")  # GitHub also shows tables inside a quote.
        dashes = [cell.strip(" \t") for cell in inner.strip("|").split("|")]
        divider = "|" in inner and all(re.fullmatch(":?-+:?", c) for c in dashes)
        bullet = re.fullmatch(r"-[ \t]+\|", inner)  # A list item, for example in YAML.
        if inner.startswith("|") or divider and not bullet:
            require(inner == line, "the table must not be inside a quote")
            marked.append(number)
    if not marked:
        return []
    first, last = marked[0], marked[-1]
    block = lines[first : last + 1]
    require(len(block) == len(marked), "use only one table, without gaps")
    # GitHub adds a line that touches the table as a row, even without a bar.
    around = lines[max(first - 1, 0) : first] + lines[last + 1 : last + 2]
    require(not any(around), "leave an empty line before and after the table")
    cells = [
        [cell.strip() for cell in line.removeprefix("|").removesuffix("|").split("|")]
        for line in block
    ]
    for number, row in enumerate(cells, 1):
        require(len(row) == 2, f"line {number} of the table needs exactly two cells")
    heads = [head.lower() for head in cells[0]]
    require(heads == ["call", "expected"], "the heads must be Call and Expected")
    dashes = len(cells) > 1 and all(re.fullmatch(":?-+:?", c) for c in cells[1])
    require(dashes, "the line below the heads must contain only dashes")
    require(3 <= len(cells) <= 14, "the table needs 1 to 12 rows")
    rows = []
    for number, row in enumerate(cells[2:], 1):
        source, wanted = (
            c[1:-1].strip() if len(c) > 2 and c[0] == c[-1] == "`" else c for c in row
        )
        try:
            kind, value = "refused", wanted
            if wanted not in ("ValueError", "TypeError"):
                kind, value = "result", ascii(literal(wanted))
            require(plain(value, 120), "this value cannot be used or is too long")
            rows.append([call(source), value, kind])
        except Refused as error:
            raise Refused(f"row {number}: {error}") from error
    require(len({row[0] for row in rows}) == len(rows), "a call appears twice")
    return rows


def approved(github, number):
    """Return the issue only while all of its text and its label are the owner's."""
    issue = github.get(f"issues/{number}")
    require(issue["state"] == "open" and "pull_request" not in issue, "not open")
    require(issue["user"]["id"] == OWNER, "not written by the owner")
    require(LABEL in [label["name"] for label in issue["labels"]], "not labelled")
    by = None
    for event in pages(github, f"issues/{number}/events?"):
        actor = (event["actor"] or {}).get("id")
        if event["event"] == "labeled" and event["label"]["name"] == LABEL:
            by = actor
        require(event["event"] != "renamed" or actor == OWNER, "renamed by another")
    require(by == OWNER, "not labelled by the owner")
    require(set(github.editors(number)) <= {OWNER}, "edited by another")
    return issue


def unused(github, module):
    for name in (f"{module}.py", f"test_{module}.py"):
        found = github.get(f"contents/{name}?ref=main", missing=True)
        require(found is None, f"{name} already exists on main")


def unclaimed(inbox, module, number):
    """Two issues for one module would only produce conflicting pull requests."""
    for path in inbox.glob("[0-9]*.json"):
        other = int(path.name.partition("-")[0])
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        same = isinstance(job, dict) and job.get("module") == module
        require(other == number or not same, f"issue {other} already uses {module}")


def write(path, data):
    """Appear complete or not at all. Readable by the other account's group."""
    part = path.with_name(f".{path.name}.part")
    part.unlink(missing_ok=True)
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    with open(fd, "w", encoding="utf-8") as out:
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    part.replace(path)


def read(path):
    """The other account writes this file, so take nothing about it on trust."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        with open(os.open(path, flags), "rb") as source:
            require(stat.S_ISREG(os.fstat(source.fileno()).st_mode), "not a file")
            data = source.read(LIMIT + 1)
        require(len(data) <= LIMIT, "the result is too large")
        return json.loads(data)
    except Refused:
        raise
    except (OSError, ValueError, RecursionError) as error:
        raise Refused("the result cannot be read") from error


def intake(github, inbox, say=print):
    """Save approved issues and set withdrawn ones aside. Count unexpected errors."""
    wanted, unsure = set(), set()
    for found in list(pages(github, f"issues?labels={LABEL}&state=open")):
        if "pull_request" in found:
            continue
        number = found["number"]
        try:
            work = task(approved(github, number))
            path = inbox / f"{number}-{sha256(work['spec'])[:12]}.json"
            unused(github, work["module"])
            unclaimed(inbox, work["module"], number)
            wanted.add(path.name)
            aside = path.with_suffix(".withdrawn")
            if aside.exists():
                aside.replace(path)
            if path.exists():
                continue
            base = github.get("branches/main")["commit"]["sha"]
            write(path, {"issue": number, "base": base, **work})
            say(f"issue {number}: accepted")
        except Refused as reason:
            say(f"issue {number}: not accepted: {reason}")
        except Exception as error:  # noqa: BLE001 - try the other issues
            unsure.add(number)
            say(f"issue {number}: failed: {type(error).__name__}")
    for path in sorted(inbox.glob("[0-9]*.json")):
        number = int(path.name.partition("-")[0])
        if path.name not in wanted and number not in unsure:
            path.replace(path.with_suffix(".withdrawn"))
            say(f"issue {number}: closed, changed or withdrawn")
    return len(unsure)


def plain(value, limit):
    return isinstance(value, str) and re.fullmatch(f"{PLAIN}{{1,{limit}}}", value)


def same_job(job, result):
    """Check a result against the job that this program itself wrote."""
    require(isinstance(result, dict), "the result is not an object")
    for key in ("issue", "base"):
        require(result.get(key) == job[key], f"the result has another {key}")
    require(result.get("spec") == sha256(job["spec"]), "another requirement")


def verify(job, result):
    same_job(job, result)
    files, module = result.get("files"), job["module"]
    require(
        isinstance(files, dict)
        and set(files) == {f"{module}.py", f"test_{module}.py"}
        and all(isinstance(s, str) and s.strip() for s in files.values()),
        "expected exactly the module and its tests",
    )
    try:
        digest = sha256(json.dumps(files, sort_keys=True))[:40]
        for source in files.values():
            source.encode()
    except UnicodeError as error:
        raise Refused("the files are not valid text") from error
    require(result.get("candidate") == digest, "the files do not match the candidate")
    require(result.get("stage") == "awaiting_human", "the job is not finished")
    passed = [[gate, digest] for gate in GATES]
    require(result.get("passed") == passed, "a gate is missing for these files")
    corrections, cost = result.get("corrections"), result.get("spent")
    require(type(corrections) is int and 0 <= corrections <= 2, "corrections")
    require(type(cost) is int and 0 <= cost <= 1_000_000, "cost")
    examples, notes = result.get("examples"), result.get("notes")
    require(
        isinstance(examples, list)
        and len(examples) <= 6
        and all(
            isinstance(row, list)
            and len(row) == 3
            and plain(row[0], 120)
            and plain(row[1], 120)
            and isinstance(row[2], str)
            and row[2] in KINDS
            for row in examples
        ),
        "the examples are not usable",
    )
    require(
        isinstance(notes, list)
        and len(notes) <= 3
        and all(plain(note, 300) for note in notes),
        "the reviewer's remarks are not usable",
    )
    wanted, actual = table(job["spec"]), result.get("actual", [])
    require(
        isinstance(actual, list)
        and len(actual) == len(wanted)
        and all(
            isinstance(found, list)
            and len(found) == 2
            and plain(found[0], 200)
            and found[1] == kind
            and (found[0] == value or kind == "result" and matches(found[0], value))
            for found, (_, value, kind) in zip(actual, wanted, strict=True)
        ),
        "the code does not match the owner's table",
    )
    return files


def matches(found, value):
    """Compare two written values. Sets and dictionaries can differ in order."""
    try:
        return exact(literal(found)) == exact(literal(value))
    except Refused:
        return False


def exact(value):
    """Write a value so that equal texts mean equal values of equal types.

    live.compare copies this function into the container, so it stands alone.
    """
    kind = type(value)
    if kind in (list, tuple):
        inner = [exact(item) for item in value]
    elif kind in (set, frozenset):
        inner = sorted(exact(item) for item in value)
    elif kind is dict:
        inner = sorted(f"{exact(key)}: {exact(item)}" for key, item in value.items())
    elif kind in (bool, bytes, complex, float, int, str, type(None), type(...)):
        return f"{kind.__name__} {value!a}"
    else:
        return "not a plain value"
    return f"{kind.__name__}({', '.join(inner)})"


def describe(job, result):
    """Fixed wording, the owner's own text, and short plain values in code spans."""
    asked = re.sub(r"(?m)^(Module:|[ \t]*\|).*\n?", "", job["spec"]).strip()
    quoted = "\n".join(f"> {line}".rstrip() for line in asked.split("\n"))
    shown = (
        "**There are no examples for this code, so you cannot compare results.** Do not"
        " merge on the green tick alone."
    )
    wanted, title = table(job["spec"]), "What the code does"
    checked = "This issue had no table of expected results."
    if wanted:
        rows = (
            f"| `{source}` | {KINDS[kind]}: `{value}` | {KINDS[kind]}: `{found}` |"
            for (source, value, kind), (found, _) in zip(
                wanted, result["actual"], strict=True
            )
        )
        checked = (
            f"The code was run for all {len(wanted)} rows, and every row matches.\n\n"
            "| Call | You expected | The code gives |\n|---|---|---|\n"
            + "\n".join(rows)
        )
        title = "More examples"
        shown = "There are no other examples."
    known = {row[0] for row in wanted}
    examples = [row for row in result["examples"] if row[0] not in known]
    if examples:
        rows = (
            f"| `{source}` | {KINDS[kind]}: `{value}` |"
            for source, value, kind in examples
        )
        shown = "| Example | What the code does |\n|---|---|\n" + "\n".join(rows)
    doubts = "The AI reviewer had no remarks."
    if result["notes"]:
        lines = (f"- `{note}`" for note in result["notes"])
        doubts = "Remarks from the AI review, not proved by a test:\n" + "\n".join(
            lines
        )
    return f"""Closes #{job["issue"]}.

## What you asked for

{quoted}

## Your table of expected results

{checked}

## {title}

These results come from running the code, not from an AI's description.

{shown}

## Still uncertain

{doubts}

Tests and an AI review can both miss a mistake.

## Your decision

1. Compare the results above with what you asked for.
2. Wait for GitHub's green tick. It runs the project's tests again.
3. If both are right, merge. If not, close this pull request and make the issue clearer.

<details><summary>Technical details</summary>

Written and reviewed by AI. Adds `{job["module"]}.py` and its tests; no other file changes.

| Check | Result |
|---|---|
| Build, including the import check | passed |
| Developer's own tests | passed |
| Your table of expected results | {"all rows match" if wanted else "none given"} |
| Independent QA tests | passed |
| End-to-end tests, written without seeing the code | passed |
| Code review by a third AI model | no mistake proved |
| Corrections used | {result["corrections"]} of 2 |
| Estimated model cost | US${result["spent"] / 1_000_000:.4f} |

All checks were made on these exact files (candidate `{result["candidate"][:12]}`). Tests ran in an isolated container.

</details>"""


def explain(job, result):
    """Tell the owner on the issue that a job stopped. Return the comment's address."""
    same_job(job, result)
    why, note, number = result.get("why"), result.get("note"), job["issue"]
    require(isinstance(why, str) and why in STOPS, "unknown reason")
    require(note == "" or plain(note, 300), "the remark is not usable")
    cause, advice = STOPS[why]
    label = "Its remark" if why == "doubt" else "Detail"
    remark = f"\n\n{label}: `{note}`" if note else ""
    return f"""**The AI team stopped working on this issue, so there is no pull request.**

{cause}{remark}

{advice}

<!-- pilot-job {number}-{result["spec"][:12]} -->"""


def comment(github, job, result):
    body, number = explain(job, result), job["issue"]
    now = task(approved(github, number))
    require(now["spec"] == job["spec"], "the issue changed after the work started")
    mark = body.rpartition("\n")[2]
    for old in pages(github, f"issues/{number}/comments?"):
        app = (old.get("performed_via_github_app") or {}).get("id")
        if str(app) == APP and mark in (old["body"] or ""):
            return old["html_url"]  # Made before a crash.
    return github.post(f"issues/{number}/comments", body=body)["html_url"]


def store(github, job, files):
    """Create the tree that adds the two files to the base commit."""
    base = github.get(f"git/commits/{job['base']}")
    entries = [
        {"path": name, "mode": "100644", "type": "blob", "content": source}
        for name, source in sorted(files.items())
    ]
    tree = github.post("git/trees", base_tree=base["tree"]["sha"], tree=entries)
    stored = {entry["path"]: entry["sha"] for entry in tree["tree"]}
    for name, source in files.items():
        require(stored.get(name) == blob(source), f"GitHub changed {name}")
    return tree["sha"]


def publish(github, job, result):
    files = verify(job, result)
    number, base = job["issue"], job["base"]
    now = task(approved(github, number))
    require(now["spec"] == job["spec"], "the issue changed after the work started")
    branch = f"ai/issue-{number}-{result['candidate'][:12]}"
    mine = github.get(f"pulls?state=all&head={REPO.partition('/')[0]}:{branch}")
    if not mine:
        for pull in pages(github, "pulls?state=open"):
            other = pull["head"]["ref"].startswith(f"ai/issue-{number}-")
            require(not other, "this issue already has an open pull request")
        unused(github, job["module"])
    tree = store(github, job, files)

    def check(sha):
        """After a crash, continue only from exactly the commit made here."""
        commit = github.get(f"git/commits/{sha}")
        same = commit["tree"]["sha"] == tree
        parents = [parent["sha"] for parent in commit["parents"]]
        require(same and parents == [base], f"{branch} holds something else")

    if mine:
        rejected = mine[0]["state"] == "closed" and not mine[0]["merged_at"]
        require(not rejected, "the owner closed the pull request with these files")
        check(mine[0]["head"]["sha"])
        return mine[0]["html_url"]
    found = github.get(f"git/ref/heads/{branch}", missing=True)
    if found:
        check(found["object"]["sha"])
    else:
        message = f"feat: add {job['module']} (#{number})"
        commit = github.post("git/commits", message=message, tree=tree, parents=[base])
        github.post("git/refs", ref=f"refs/heads/{branch}", sha=commit["sha"])
    pull = github.post(
        "pulls",
        title=f"AI: add {job['module']} (#{number})",
        head=branch,
        base="main",
        body=describe(job, result),
    )
    return pull["html_url"]


def deliver(github, inbox, outbox, receipts, say=print):
    """Publish finished jobs and explain stopped ones. Count unexpected errors, but try every job."""
    problems = 0
    for source in sorted(inbox.glob("[0-9]*.json")):
        found, receipt = outbox / source.name, receipts / source.name
        if receipt.exists() or not os.path.lexists(found):
            continue
        number = source.name.partition("-")[0]
        try:
            job = json.loads(source.read_text(encoding="utf-8"))
            result = read(found)
            ended = isinstance(result, dict) and result.get("stage") == "blocked"
            url = (comment if ended else publish)(github, job, result)
            write(receipt, {"url": url})
            say(f"issue {number}: {url}")
        except Refused as reason:
            say(f"issue {number}: not published: {reason}")
        except Exception as error:  # noqa: BLE001 - try the other jobs
            problems += 1
            say(f"issue {number}: failed: {type(error).__name__}")
    return problems


def hold(stopping):
    """Delay SIGTERM while the token is being created or revoked."""
    if hasattr(signal, "pthread_sigmask"):
        how = signal.SIG_BLOCK if stopping else signal.SIG_UNBLOCK
        signal.pthread_sigmask(how, {signal.SIGTERM})


def main(key, exchange, receipts):
    # systemd stops a slow run with SIGTERM. Leave normally, so the token is revoked.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    inbox, outbox = Path(exchange) / "inbox", Path(exchange) / "outbox"
    hold(True)
    with GitHub(Path(key).read_bytes()) as github:
        try:
            hold(False)
            problems = intake(github, inbox)
            problems += deliver(github, inbox, outbox, Path(receipts))
        finally:
            hold(True)
    return int(problems > 0)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
