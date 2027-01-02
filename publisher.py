"""Turn labelled issues into jobs, and finished jobs into pull requests.

This program holds the GitHub App key, so it runs under its own account from a
root-owned copy. It has no AI, never runs candidate code, imports nothing from this
repository and has no merge action. It makes a new branch with a pull request, adds a
commit to its own open pull request when the owner asks for a correction, and explains in
a comment why a job stopped. In the pilot a branch adds two new files. In a project it
changes files, but only where the owner's issue allows it.
"""

import ast
import base64
import difflib
import hashlib
import io
import json
import keyword
import os
import re
import signal
import stat
import sys
import tarfile
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path

LOGIN = "takacm-creator"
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
# What a new job normally costs at most: BUDGET in live.py and in project.py.
PRICE, CHANGE_PRICE = "US$0.40", "US$1.50"
RETRY = (
    "To try again, change the text of this issue, for example by making a rule more"
    " precise. That starts a new paid job, normally at most US$0.40."
)
STOPS = {
    "refused": (
        "The AI team finished, but the last safety check did not accept its result.",
        RETRY,
    ),
    "doubt": (
        "The AI code reviewer suspects a mistake but could not prove it with a test.",
        RETRY,
    ),
    "secret": (
        (
            "The project or this issue contains what looks like a password or key. The"
            " job stopped before it sent anything to an AI model."
        ),
        (
            "If it is a real one, change that password first, because it stays in the"
            " history of the repository and in the earlier versions of this issue."
            " Then remove it from the place named above. If it is only an example,"
            " write `example-password` instead. A place in a file can also be accepted: write"
            " the file name, a space and the word in brackets as one line into a file"
            " `.passwords-accepted` in the main folder. Finally change the text of this"
            " issue, which starts a new paid job, normally at most US$0.40."
        ),
    ),
    "package": (
        (
            "The project uses a package that is dangerous. Nothing was installed, and no"
            " AI model was asked."
        ),
        (
            "Update or replace the package first. The AI team cannot do that, because the"
            " package lists are protected. Then change the text of this issue, which"
            " starts a new paid job, normally at most US$0.40."
        ),
    ),
    "look": (
        "An AI model believes that it saw a mistake on the finished page.",
        RETRY,
    ),
    "table": (
        "The table of expected results cannot be used.",
        (
            "Correct the table in this issue. That starts a new paid job, normally at"
            " most US$0.40. The table needs the heads Call and Expected, and 1 to 12 rows"
            " with one plain call and its result, or ValueError if it must be refused."
            " Leave an empty line before and after it."
        ),
    ),
    "expected": (
        "The last version of the code does not match your table of expected results.",
        (
            "Check this row first. If the table is wrong or contradicts a rule, correct"
            " the table. If the table is right, make the rule more precise. Either"
            " change starts a new paid job, normally at most US$0.40."
        ),
    ),
    "corrections": (
        "The checks still found mistakes in the last version.",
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
            " a new paid job, normally at most US$0.40."
        ),
    ),
    "unusable": ("One of the AI roles gave an answer that could not be used.", RETRY),
    "time": ("The job took longer than its time limit.", RETRY),
    "limit": (
        "A spending limit was reached: the one of this job or the total one.",
        (
            "Check the spending first. If the total limit is used up, a"
            " new job would stop as well."
        ),
    ),
    "fault": (
        "There was a technical problem, for example a model that did not answer.",
        (
            "The wording of this issue is not the cause. Adding a sentence starts a new"
            " paid job, normally at most US$0.40. If that stops too, the server needs a"
            " check."
        ),
    ),
}
EDITS = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) {
    userContentEdits(first: 100) {
      totalCount nodes { editor { ... on User { databaseId } } }
    } } } }"""

COMMENT_EDITS = """query($node: ID!) {
  node(id: $node) { ... on IssueComment {
    userContentEdits(first: 100) {
      totalCount nodes { editor { ... on User { databaseId } } }
    } } } }"""
# How a comment of the owner on a pull request starts if he wants a new version.
WISH = re.compile(r"\s*change:\s*(\S.*)", re.IGNORECASE | re.DOTALL)
WISHES = """
The owner looked at the result and asked for these corrections. They win over the text
above, and a later one wins over an earlier one.
"""
READY = """**The new version is ready.** The description at the top is up to date. {look} \
If something is still wrong, write another comment that starts with `Change:`.
"""
EDITED = "a comment was edited by another person. Delete it and write a new one"
# The package lists and the accepted passwords are read from the approved commit.
REPAIR = (
    "If the place is in your comment or in the issue, edit it there. That starts a new paid job,"
    " normally at most US$1.50. A real password must be changed first, because GitHub"
    " keeps earlier versions. If the place is in a file or a package, this pull request"
    " cannot be repaired: correct it in the main version of the project, close this pull"
    " request and copy your `Change:` comments into the issue. The AI team then starts"
    " again from the corrected main version."
)


@dataclass(frozen=True)
class Project:
    """One repository. Each has its own token, exchange folder and receipts."""

    folder: str  # Below the exchange. Empty for the pilot itself.
    repo: str
    id: int
    change: bool = False  # True: jobs change the existing project.
    preview: int = 0  # Port of the server where the owner can look at the result.
    # True: paid from the owner's limit for real projects. False: practice.
    real: bool | None = None

    def __post_init__(self):
        # Forgotten, a real project would be paid from the practice limit.
        if self.change and self.real is None:
            raise ValueError(f"{self.repo}: say whether it is practice or real")


PROJECTS = (
    Project("", f"{LOGIN}/ai-development-pilot", 1501959851),
    Project(
        "webapp",
        f"{LOGIN}/ai-webapp-pilot",
        1516811406,
        True,
        preview=8090,
        real=False,
    ),
)
CHANGE_GATES = ["safety", "build", "tests", "browser", "look", "qa", "review"]
COUNTED = {"tests", "browser", "qa", "tests_before", "browser_before", "skipped"}
SNAPSHOT = 20_000_000  # Bytes of one project, unpacked.
# No issue can open these for an AI: they decide what is installed, run and checked.
GUARDED = re.compile(
    r"(^|/)(\.[^/]*|node_modules|agents\.md|claude\.md"
    r"|[^/]*(docker|container)file[^/]*|(docker-)?compose([.-][^/]*)?\.ya?ml"
    r"|package\.(json5?|ya?ml)|npm-shrinkwrap\.json|[^/]*[.-]lock\.(json|ya?ml)"
    r"|[^/]*\.lockb?|biome\.jsonc?|osv-scanner\.toml|requirements[^/]*\.txt"
    r"|go\.(mod|sum)|(pyproject|cargo)\.toml|pipfile|gemfile|composer\.json"
    r"|[^/]*\.(config|workspace)\.[^/]*|[^/]*\.conf|tsconfig[^/]*)(/|$)",
    re.IGNORECASE,
)
PART = r"[A-Za-z0-9_@()\[\]+-][A-Za-z0-9_@()\[\]+.-]*"
TESTS = re.compile(
    r"(^|/)(tests?|__tests__|specs?|e2e|cypress|playwright)/"
    r"|[._-](tests?|spec|cy)\.[^/]*$|(^|/)tests?[._-][^/]*$",
    re.IGNORECASE,
)


LOOKS = 2  # Pages that an issue can name for the design check.
ADDRESS = re.compile(r"/([A-Za-z0-9][\w-]*/)*", re.ASCII)
# The line that names them. Its first entry starts with a slash, or is one word with a
# slash, which is probably a mistyped address. Anything else is an ordinary sentence.
NAMED = re.compile(
    r"^Look at:(?= *`?/| *[^\s,]*/[^\s,]* *(?:,|$)) *(.*?) *$\n?", re.MULTILINE
)


class Refused(ValueError):
    """The issue or result does not meet the rules, so nothing is published."""


class Waiting(Refused):
    """Refused only for now. A later run tries the same result again."""


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def git_hash(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def blob(text):
    return git_hash(text.encode())


class GitHub:
    """A short-lived token for one repository. Always revoked on exit."""

    def __init__(self, key, project):
        import jwt
        import requests

        self.repo, self.id = project.repo, project.id
        self.http = requests.Session()
        self.http.trust_env = False
        now = int(time.time())
        claim = {"iss": APP, "iat": now - 60, "exp": now + 240}
        self._sign_in(jwt.encode(claim, key, algorithm="RS256"))
        wanted = {
            "repository_ids": [project.id],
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

    def _ask(self, method, path, missing=False, **more):
        """A wrong "not found" would refuse a good result for good, so ask again."""
        url = f"{API}/repos/{self.repo}/{path}"
        for wait in (2, 5, 0):
            reply = method(url, allow_redirects=False, **more)
            if missing and reply.status_code == 404:
                return None
            if reply.status_code not in (404, 410) or not wait:
                break
            time.sleep(wait)
        return self._json(reply)

    def get(self, path, missing=False):
        return self._ask(self.http.get, path, missing, timeout=15)

    def archive(self, sha):
        """Download one commit. GitHub redirects to a host that gets no token."""
        url = f"{API}/repos/{self.repo}/tarball/{sha}"
        with self.http.get(url, timeout=60, stream=True) as reply:
            reply.raise_for_status()
            data = b""
            for chunk in reply.iter_content(1 << 16):
                data += chunk
                require(len(data) <= SNAPSHOT, "the project is too large")
        return data

    def post(self, path, **data):
        return self._ask(self.http.post, path, json=data, timeout=30)

    def patch(self, path, **data):
        return self._ask(self.http.patch, path, json=data, timeout=30)

    def editors(self, number):
        """User ids of everyone who changed the issue text. None for unknown."""
        owner, name = self.repo.split("/")
        values = {"owner": owner, "name": name, "number": number}
        return self._editors(EDITS, values, lambda data: data["repository"]["issue"])

    def comment_editors(self, node):
        """The same for one comment."""
        return self._editors(COMMENT_EDITS, {"node": node}, lambda data: data["node"])

    def _editors(self, query, values, find):
        reply = self._json(
            self.http.post(
                f"{API}/graphql",
                json={"query": query, "variables": values},
                timeout=15,
                allow_redirects=False,
            )
        )
        if "errors" in reply:  # Often temporary, so do not treat it as a refusal.
            raise RuntimeError("the edit history cannot be read")
        edits = find(reply["data"])["userContentEdits"]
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


def wording(issue):
    """The owner's title and text, exactly as the worker gets them."""
    body = (issue["body"] or "").replace("\r\n", "\n")
    spec = f"{issue['title']}\n\n{body}\n"
    require(len(spec) <= 20_000 and "\0" not in spec, "the issue is too long")
    return spec


def inside(path, places):
    return any(path == place or path.startswith(f"{place}/") for place in places)


def looked_at(spec):
    """Read which pages the owner names for the design check. He may name none."""
    lines = NAMED.findall(spec)
    require(len(lines) <= 1, "the issue has at most one line 'Look at: /page'")
    found = []
    for part in lines[0].split(",") if lines else ():
        place = part.strip(" `")
        address = place.rstrip("/") + "/"
        usable = place and ADDRESS.fullmatch(address)
        require(usable, "a page after 'Look at:' is not usable")
        found.append(address)
    require(len(found) <= LOOKS, f"'Look at:' names at most {LOOKS} pages")
    return found


def scope(issue):
    """Read which folders or files of the project the owner opens for this issue."""
    spec = wording(issue)
    lines = re.findall(r"^May change: *(.+?) *$", spec, re.MULTILINE)
    require(len(lines) == 1, "the issue needs exactly one line 'May change: folder'")
    places = [part.strip(" `").rstrip("/") for part in lines[0].split(",")]
    for place in places:
        usable = re.fullmatch(f"{PART}(/{PART})*", place)
        require(usable, "a folder after 'May change:' is not usable")
        require(not GUARDED.search(place), f"{place} is protected")
    look = looked_at(spec)
    return {"paths": places, "spec": spec} | ({"look": look} if look else {})


def own(github, pull):
    """Tell whether a pull request can be from this program. A fork can use any name."""
    head = pull["head"]
    same = (head["repo"] or {}).get("id") == github.id
    return same and head["ref"].startswith("ai/issue-")


def opened(github, number):
    """Return the open pull request that this program made for an issue, or None."""
    for pull in pages(github, "pulls?state=open"):
        mine = pull["head"]["ref"].startswith(f"ai/issue-{number}-")
        if mine and own(github, pull):
            return pull
    return None


def answered(github, pull, head, step):
    """Do a step of a correction. If it is refused, the owner reads why, once."""
    try:
        return step()
    except Refused as reason:
        note = re.sub(f"[^{PLAIN[1:]}", "?", str(reason))[:300]
        body = (
            "**The AI team cannot start this correction.**\n\n"
            f"Reason: `{note}`\n\nNo new job was started. It starts by itself when"
            " this is repaired.\n\n"
        )
        mark = f"<!-- pilot-wish {sha256(note)[:12]}-{head[:12]} -->"
        tell(github, pull, body + mark)
        raise


def wishes(github, pull):
    """Return the corrections that the owner asked for, oldest first."""
    found = []
    for entry in pages(github, f"issues/{pull['number']}/comments?"):
        wish = WISH.fullmatch((entry["body"] or "").replace("\r\n", "\n"))
        if not wish or (entry["user"] or {}).get("id") != OWNER:
            continue
        editors = set(github.comment_editors(entry["node_id"]))
        require(editors <= {OWNER}, EDITED)
        found.append(wish[1].strip())
    return found


def request(github, issue):
    """What the owner wants now: his issue, and his corrections of the open result."""
    work, pull = scope(issue), opened(github, issue["number"])
    if pull:
        where = pull["number"], pull["head"]["sha"]
        return answered(github, *where, lambda: wished(github, work, pull))
    return work


def wished(github, work, pull):
    """Add the corrections to the requirement."""
    found = wishes(github, pull)
    if found:
        listed = (f"\nCorrection {n}:\n{wish}\n" for n, wish in enumerate(found, 1))
        work["spec"] += WISHES + "".join(listed)
        usable = len(work["spec"]) <= 20_000 and "\0" not in work["spec"]
        require(usable, "the issue and its corrections are too long")
        work |= {"pull": pull["number"], "head": pull["head"]["sha"]}
    return work


def continued(github, work):
    """Add the approved commit and what the pull request changes so far."""
    base = github.get(f"compare/main...{work['head']}")["merge_base_commit"]["sha"]
    work = work | {"base": base} | snapshot(github, base)
    old, new, start = work["files"], snapshot(github, work["head"])["files"], {}
    for path in sorted(old.keys() | new.keys()):
        if path not in new:
            start[path] = None
        elif path not in old or old[path] != new[path]:
            usual = old.get(path, ["100644"])[0]
            require(new[path][0] == usual, f"{path} has other rights than usual")
            try:
                start[path] = base64.b64decode(new[path][1]).decode()
            except UnicodeError as error:
                raise Refused(f"{path} is not text") from error
    return work | {"start": allowed(work, start)}


def snapshot(github, base):
    """Return the tree and every file of one commit, each checked against its hash."""
    tree = github.get(f"git/commits/{base}")["tree"]["sha"]
    listed = github.get(f"git/trees/{tree}?recursive=1")
    require(not listed["truncated"], "the project has too many files")
    wanted = {e["path"]: e for e in listed["tree"] if e["type"] != "tree"}
    kinds = {entry["mode"] for entry in wanted.values()}
    require(kinds <= {"100644", "100755"}, "links and submodules are not supported")
    files, size = {}, 0
    with tarfile.open(fileobj=io.BytesIO(github.archive(base)), mode="r:gz") as tar:
        for member in tar:
            path = member.name.partition("/")[2]
            if not member.isfile() or path not in wanted:
                continue
            size += member.size
            require(size <= SNAPSHOT, "the project is too large")
            data = tar.extractfile(member).read()
            same = git_hash(data) == wanted[path]["sha"]
            require(same, f"{path} differs from the commit")
            files[path] = [wanted[path]["mode"], base64.b64encode(data).decode()]
    require(set(files) == set(wanted), "the download is not complete")
    return {"tree": tree, "files": files}


def task(issue):
    """Read the requirement and the module name from an issue."""
    spec = wording(issue)
    body = spec.partition("\n\n")[2]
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
    """Read a result. A short error of the disk must not refuse it for good."""
    for wait in (1, 3):
        try:
            return read_once(path)
        except Refused as error:
            if not isinstance(error.__cause__, OSError):
                raise
            time.sleep(wait)
    return read_once(path)


def read_once(path):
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


def alone(github, inbox, receipts, number, mine=None):
    """Two changes of one project at the same time could contradict each other.

    An open pull request of the same issue counts, too: its preview must not be
    replaced by the one of another version. Only a correction of `mine` may go on.
    """
    for path in inbox.glob("[0-9]*.json"):
        other = int(path.name.partition("-")[0])
        busy = other != number and not (receipts / path.name).exists()
        if busy:
            raise Waiting(f"it waits until issue {other} is done")
    for pull in pages(github, "pulls?state=open"):
        other = own(github, pull) and (mine is None or pull["number"] != mine)
        if other:
            raise Waiting("it waits until the open pull request is merged or closed")


def outdated(github, path, head=None):
    """Tell whether main or the corrected version moved on since a job was written."""
    job = json.loads(path.read_text(encoding="utf-8"))
    if head:
        return job.get("head") != head
    return job["base"] != github.get("branches/main")["commit"]["sha"]


def has_result(path, aside):
    """Tell whether the outbox holds a result of the job that was set aside."""
    if not os.path.lexists(path):
        return False
    try:
        result, job = read(path), json.loads(aside.read_text(encoding="utf-8"))
        return all(result.get(key) == job.get(key) for key in ("base", "head"))
    except (OSError, ValueError, KeyError, TypeError):
        return True  # Keep it. Its refusal will tell the owner.


class Teller:
    """Keep one file per order for the agent of the project. Without a folder, keep none.

    The agent may only read it. It has no access to GitHub, so an answer holds the
    whole text that the owner sees there. A failure must never hold up the work.
    """

    def __init__(self, folder=None):
        self.folder = folder

    def __call__(self, number, **news):
        if not self.folder or not self.folder.is_dir():
            return
        path = self.folder / f"{number}.json"
        try:
            old = dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            old = {"issue": number}
        if old | news == old:
            return
        try:
            write(path, old | news | {"since": time.strftime("%Y-%m-%d %H:%M %Z")})
        except OSError as error:
            print(f"issue {number}: state not written: {type(error).__name__}")

    def close(self, still_open):
        """Every other order was closed, or the owner took its label away."""
        if self.folder and self.folder.is_dir():
            for path in self.folder.glob("[0-9]*.json"):
                if path.stem.isdecimal() and int(path.stem) not in still_open:
                    self(int(path.stem), order="closed", reason="")


QUIET = Teller()


def kept(receipt):
    """The answer that was given to a job. Only the state for the agent needs it."""
    try:
        return json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def intake(github, inbox, say=print, receipts=None, preview=0, status=QUIET):
    """Save approved issues and set withdrawn ones aside. Count unexpected errors.

    The jobs of a project come with `receipts`. They are taken one at a time.
    """
    change = receipts is not None
    wanted, unsure = set(), set()
    listed = list(pages(github, f"issues?labels={LABEL}&state=open"))
    for found in sorted(listed, key=lambda issue: issue["number"]):
        if "pull_request" in found:
            continue
        number = found["number"]
        known = {}  # The agent must not read what somebody else wrote.
        try:
            issue = approved(github, number)
            known = {"title": issue["title"]}
            work = request(github, issue) if change else task(issue)
            path = inbox / f"{number}-{sha256(work['spec'])[:12]}.json"
            if not change:
                unused(github, work["module"])
                unclaimed(inbox, work["module"], number)
            wanted.add(path.name)
            aside = path.with_suffix(".withdrawn")
            done = change and (receipts / path.name).exists()
            head = work.get("head")
            found = inbox.parent / "outbox" / path.name
            waits = head and not done and path.exists()
            if waits and not has_result(found, path) and outdated(github, path, head):
                path.unlink()  # The pull request changed before the job was done.
            if change and not done and not path.exists():
                alone(github, inbox, receipts, number, work.get("pull"))
                # Without a result, start again from the present state of main.
                if (
                    aside.exists()
                    and (head or not has_result(found, aside))
                    and outdated(github, aside, head)
                ):
                    aside.unlink()
            if aside.exists():
                aside.replace(path)
            if path.exists():
                order = "answered" if done else "accepted"
                answer = kept(receipts / path.name) if done else None
                status(number, **known, order=order, reason="", answer=answer)
                continue
            if "pull" in work:
                work = answered(
                    github, work["pull"], head, partial(continued, github, work)
                )
                work["preview"] = preview
            else:
                work["base"] = github.get("branches/main")["commit"]["sha"]
                if change:
                    work |= snapshot(github, work["base"]) | {"preview": preview}
            path.with_suffix(".refused").unlink(missing_ok=True)
            write(path, {"issue": number, **work})
            say(f"issue {number}: accepted")
            status(number, **known, order="accepted", reason="", answer=None)
        except Refused as reason:
            say(f"issue {number}: not accepted: {reason}")
            order = "waiting" if isinstance(reason, Waiting) else "not accepted"
            status(number, **known, order=order, reason=str(reason))
        except Exception as error:  # noqa: BLE001 - try the other issues
            unsure.add(number)
            say(f"issue {number}: failed: {type(error).__name__}")
    for path in sorted(inbox.glob("[0-9]*.json")):
        number = int(path.name.partition("-")[0])
        if path.name not in wanted and number not in unsure:
            path.replace(path.with_suffix(".withdrawn"))
            say(f"issue {number}: closed, changed or withdrawn")
    status.close({issue["number"] for issue in listed})
    return len(unsure)


def plain(value, limit):
    return isinstance(value, str) and re.fullmatch(f"{PLAIN}{{1,{limit}}}", value)


def same_job(job, result):
    """Check a result against the job that this program itself wrote."""
    require(isinstance(result, dict), "the result is not an object")
    for key in ("issue", "base", "head"):
        require(result.get(key) == job.get(key), f"the result has another {key}")
    require(result.get("spec") == sha256(job["spec"]), "another requirement")


def finished(result, candidate, gates):
    """Every gate passed on exactly this candidate, and the figures are plausible."""
    require(result.get("stage") == "awaiting_human", "the job is not finished")
    passed = [[gate, candidate] for gate in gates]
    require(result.get("passed") == passed, "a gate is missing for these files")
    corrections, cost = result.get("corrections"), result.get("spent")
    require(type(corrections) is int and 0 <= corrections <= 2, "corrections")
    # Only a check for nonsense: a paid result must not be lost for its price.
    require(type(cost) is int and 0 <= cost <= 3_000_000, "cost")
    notes = result.get("notes")
    require(
        isinstance(notes, list)
        and len(notes) <= 3
        and all(plain(note, 300) for note in notes),
        "the reviewer's remarks are not usable",
    )


def places(path):
    """Yield the path as a file, and each folder above it as a folder."""
    yield path, "file"
    while "/" in path:
        path = path.rpartition("/")[0]
        yield path, "folder"


def allowed(job, changes):
    """Check a set of changes against the owner's issue. None deletes a file."""
    require(isinstance(changes, dict) and changes, "there is no change")
    count = len(changes)
    require(count <= 40, f"the change has {count} files, and 40 are allowed")
    size, taken = 0, {}
    for path in job["files"]:
        taken |= {name.lower(): (name, kind) for name, kind in places(path)}
    for path, source in changes.items():
        usable = isinstance(path, str) and re.fullmatch(f"{PART}(/{PART})*", path)
        shown = ascii(path)[:80]
        require(usable and len(path) <= 200, f"the file name {shown} is not usable")
        require(not GUARDED.search(path), f"{path} is protected")
        require(inside(path, job["paths"]), f"{path} is outside the allowed folders")
        for name, kind in places(path):
            # In git, a file with the name of a folder would remove the whole folder.
            known = taken.setdefault(name.lower(), (name, kind))
            require(known[1] == kind, f"{path} would replace a file or folder")
            require(known[0] == name, f"{path} exists in other case")
        if source is None:
            require(path in job["files"], f"{path} does not exist")
            require(not TESTS.search(path), f"{path} is a test and must stay")
            continue
        require(isinstance(source, str) and "\0" not in source, f"{path} is not text")
        emptied = path in job["files"] and TESTS.search(path) and not source.strip()
        require(not emptied, f"{path} is a test and must not become empty")
        try:
            source.encode()
        except UnicodeError as error:
            raise Refused(f"{path} is not valid text") from error
        size += len(json.dumps(source))  # As it is handed over, well below LIMIT.
    for path, source in job.get("start", {}).items():
        if source and path not in job["files"] and TESTS.search(path):
            kept = (changes.get(path) or "").strip()
            require(kept, f"{path} is a test and must stay")
    require(size <= 250_000, "the change is too large")
    return changes


def verify_change(job, result):
    same_job(job, result)
    changes, candidate = allowed(job, result.get("changes")), result.get("candidate")
    usable = isinstance(candidate, str) and re.fullmatch("[0-9a-f]{40}", candidate)
    require(usable and candidate != job["tree"], "the candidate is not usable")
    finished(result, candidate, CHANGE_GATES)
    counts = result.get("counts")
    require(
        isinstance(counts, dict)
        and set(counts) == COUNTED
        and all(type(n) is int and 0 <= n < 10_000 for n in counts.values())
        and all(counts[name] for name in COUNTED - {"skipped"}),
        "the number of tests is missing",
    )
    seen = result.get("look")
    usable = isinstance(seen, list) and len(seen) <= 3
    usable = usable and all(plain(note, 300) for note in seen)
    require(usable, "the remarks about the look are not usable")
    require("packages" in result, "the report about the packages is missing")
    weak = result["packages"]
    require(weak is None or weaknesses(weak), "the report about packages is not usable")
    shown = result.get("preview", False)
    usable = type(shown) is bool and (not shown or job.get("preview"))
    require(usable, "the preview is not usable")
    return changes


RATED = r"[0-8]\.\d of 10|rated (high|moderate|low)|not rated yet"


def weaknesses(report):
    """Known weaknesses that did not stop the job: how many, and the worst five."""
    if not isinstance(report, dict) or set(report) != {"count", "worst"}:
        return False
    count, worst = report["count"], report["worst"]
    return (
        type(count) is int
        and 0 <= count < 10_000
        and isinstance(worst, list)
        and len(worst) == min(count, 5)
        and all(
            isinstance(row, list)
            and len(row) == 2
            and plain(row[0], 100)
            and isinstance(row[1], str)
            and re.fullmatch(RATED, row[1])
            for row in worst
        )
    )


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
    finished(result, digest, GATES)
    examples = result.get("examples")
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


def describe_change(job, result):
    """The same idea for a project: what was asked, what changed, what was checked."""
    asked = re.sub(r"(?m)^May change:.*\n?", "", job["spec"])
    asked = NAMED.sub("", asked).strip()
    quoted = "\n".join(f"> {line}".rstrip() for line in asked.split("\n"))
    rows, touched = [], []
    for path, source in sorted(result["changes"].items()):
        known = path in job["files"]
        what = "deleted" if source is None else "changed" if known else "new"
        rows.append(f"| `{path}` | {what} |")
        if known and TESTS.search(path):
            old = base64.b64decode(job["files"][path][1]).decode(errors="replace")
            new = difflib.unified_diff(
                old.split("\n"), source.split("\n"), n=0, lineterm=""
            )
            lines = list(new)[2:]  # Without the two lines of the head.
            gone, more = (sum(x.startswith(m) for x in lines) for m in "-+")
            touched.append(f"- `{path}`: {gone} lines removed, {more} lines added")
    files = "\n".join(rows)
    warning = "No existing test was changed."
    if touched:
        warning = (
            "**Existing tests were changed.** That is right only if your issue changes"
            " what they check:\n" + "\n".join(touched)
        )
    doubts = "The AI reviewer had no remarks."
    if result["notes"]:
        doubts = "Remarks from the AI review, not proved by a test:\n" + "\n".join(
            f"- `{note}`" for note in result["notes"]
        )
    seen = "nothing broken found"
    if result["look"]:
        seen = "no reason to stop, but see the remarks below"
        doubts += "\n\nRemarks from the AI model that looked at the page:\n"
        doubts += "\n".join(f"- `{note}`" for note in result["look"])
    weak, packages = result["packages"], "not checked, no usable package list found"
    if weak:
        packages = "none found"
    if weak and weak["count"]:
        packages = (
            f"no critical one known, {weak['count']} packages with others, see below"
        )
        doubts += "\n\nInstalled packages with known weaknesses, the worst first. They"
        doubts += " were there before this change:\n"
        doubts += "\n".join(f"- `{name}` ({rated})" for name, rated in weak["worst"])
    if weak and "osv-scanner.toml" in job["files"]:
        packages += ", without those you accepted in `osv-scanner.toml`"
    secrets = "none found"
    if ".passwords-accepted" in job["files"]:
        secrets = "no others than those you accepted in `.passwords-accepted`"
    counts = result["counts"]
    if any(counts[kind] < counts[f"{kind}_before"] for kind in ("tests", "browser")):
        warning += "\n\n**Fewer tests passed than before this change.**"
    if counts["skipped"]:
        warning += f"\n\n**Tests that were skipped: {counts['skipped']}.**"
    look = "There is no preview for this change."
    steps = [
        "Wait for GitHub's green tick. It builds and tests everything again.",
        (
            "If the result is what you asked for, merge. If not, write a comment below"
            " that starts with `Change:` and say what should be different. That starts a"
            " new paid job, normally at most US$1.50, and the new version appears here."
            " If you do not want the change at all, close this pull request."
        ),
    ]
    if result.get("preview"):
        steps.insert(0, "Look at the page.")
        look = f"""1. Open the PuTTY window of `aiadmin` and leave it open.
2. On the same computer, open http://localhost:{job["preview"]} in a private browser window, so that nothing from an older version is mixed in.
3. Try what you asked for.

The page shows exactly the files of this pull request. It disappears after the merge. If it does not open although the window is connected, the preview has ended. Nobody can open it from the internet."""
    decision = "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1))
    return f"""Closes #{job["issue"]}.

## What you asked for

{quoted}

## Look at the page

{look}

## What changes

| File | Change |
|---|---|
{files}

{warning}

## What was checked

| Check | Result |
|---|---|
| Search for passwords and keys in the files | {secrets} |
| Known weaknesses of the installed packages | {packages} |
| The website builds as a Docker image | passed |
| Tests of the project | {counts["tests"]} passed (before: {counts["tests_before"]}) |
| Tests in a real browser, on the finished image | {counts["browser"]} passed (before: {counts["browser_before"]}) |
| Look of the start page and of changed pages on desktop and phone, by an AI model | {seen} |
| Extra tests by a second AI model | {counts["qa"]} passed |
| Code review by a third AI model | no reason to stop |

## Still uncertain

{doubts}

Tests and AI checks can miss a mistake. The AI saw only the beginning and the end of the start page and of at most two other pages that the issue names or whose own files were changed, without clicking anything there. It compared them with the page before the change where it could read a picture of it, and it does not judge taste. No human has looked at the page yet.

## Your decision

{decision}

<details><summary>Technical details</summary>

Written and reviewed by AI. Corrections used: {result["corrections"]} of 2. Estimated model cost: US${result["spent"] / 1_000_000:.4f}. All checks were made on exactly these files (tree `{result["candidate"][:12]}`). The tests ran without internet access. Their numbers come from the output of the test programs.

</details>"""


def explain(job, result):
    """Tell the owner on the issue that a job stopped. Return the comment's address."""
    same_job(job, result)
    why, note, number = result.get("why"), result.get("note"), job["issue"]
    require(isinstance(why, str) and why in STOPS, "unknown reason")
    require(note == "" or plain(note, 300), "the remark is not usable")
    cause, advice = STOPS[why]
    if "paths" in job:  # It changes a project.
        advice = advice.replace(PRICE, CHANGE_PRICE)
    label = "Its remark" if why in ("doubt", "look") else "Detail"
    remark = f"\n\n{label}: `{note}`" if note else ""
    if "pull" in job:
        mine = "your last comment that starts with `Change:`"
        advice = advice.replace("the text of this issue", mine)
        advice = advice.replace("wording of this issue", "wording of your comment")
        ended = " Its preview has ended." if job.get("preview") else ""
        if why == "refused":  # It was finished, so its preview has started.
            ended = (
                " Do not decide by the preview: for a few minutes, it can show a version"
                " that was not published."
            )
        return f"""**The AI team could not make this correction and did not change this pull request.**{ended}

{cause}{remark}

{REPAIR if why in ("secret", "package") else advice}

<!-- pilot-job {number}-{result["spec"][:12]}-{job["head"][:12]} -->"""
    return f"""**The AI team stopped working on this issue, so there is no pull request.**

{cause}{remark}

{advice}

<!-- pilot-job {number}-{result["spec"][:12]} -->"""


def comment(github, job, result):
    """Explain a stop to the owner. Return the answer for the receipt."""
    body = explain(job, result)
    now = wanted_now(github, job)
    require(now == job["spec"], "the issue changed after the work started")
    url = tell(github, job.get("pull", job["issue"]), body)
    text = body.rpartition("\n")[0].strip()  # Without the mark.
    return {"result": "stopped", "url": url, "text": text}


def tell(github, number, body):
    """Write a comment once. Its last line is a mark that no other comment has."""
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


def store_change(github, job, result):
    """GitHub must arrive at the same tree that the worker built and tested."""
    base = github.get(f"git/commits/{job['base']}")["tree"]["sha"]
    require(base == job["tree"], "the base commit has another tree")
    entries = []
    for path, source in sorted(result["changes"].items()):
        mode = job["files"].get(path, ["100644"])[0]
        entry = {"path": path, "mode": mode, "type": "blob"}
        body = {"sha": None} if source is None else {"content": source}
        entries.append(entry | body)
    tree = github.post("git/trees", base_tree=base, tree=entries)["sha"]
    require(tree == result["candidate"], "the change does not match the tested files")
    return tree


def wanted_now(github, job):
    """The owner's present wish in the same form as in the job."""
    issue = approved(github, job["issue"])
    return request(github, issue)["spec"] if "paths" in job else wording(issue)


def improve(github, job, result):
    """Add the corrected version as a new commit to the open pull request."""
    verify_change(job, result)
    now = wanted_now(github, job)
    require(now == job["spec"], "the issue changed after the work started")
    pull = opened(github, job["issue"])
    branch, head = pull["head"]["ref"], pull["head"]["sha"]
    tree = store_change(github, job, result)
    if head == job["head"]:
        message = f"{pull['title']}: correction"
        commit = github.post("git/commits", message=message, tree=tree, parents=[head])
        head = commit["sha"]
        github.patch(f"git/refs/heads/{branch}", sha=head, force=False)
    else:  # After a crash, continue only from exactly the commit made here.
        commit = github.get(f"git/commits/{head}")
        parents = [parent["sha"] for parent in commit["parents"]]
        same = commit["tree"]["sha"] == tree and parents == [job["head"]]
        require(same, "the pull request changed after the work started")
    github.patch(f"pulls/{job['pull']}", body=describe_change(job, result))
    look = "There is no preview of it."
    if result.get("preview"):
        look = "Please look at the page again."
    mark = f"<!-- pilot-version {head[:12]} -->"
    tell(github, job["pull"], f"{READY.format(look=look)}\n{mark}")
    return pull["html_url"]


def publish(github, job, result):
    if "pull" in job:
        return improve(github, job, result)
    change = "paths" in job
    files = (verify_change if change else verify)(job, result)
    number, base = job["issue"], job["base"]
    now = wording(approved(github, number))
    require(now == job["spec"], "the issue changed after the work started")
    branch = f"ai/issue-{number}-{result['candidate'][:12]}"
    mine = github.get(f"pulls?state=all&head={LOGIN}:{branch}")
    if not mine:
        for pull in pages(github, "pulls?state=open"):
            same = pull["head"]["ref"].startswith(f"ai/issue-{number}-")
            if same and own(github, pull):
                raise Waiting("this issue already has an open pull request")
        if not change:
            unused(github, job["module"])
    tree = store_change(github, job, result) if change else store(github, job, files)

    def check(sha):
        """After a crash, continue only from exactly the commit made here."""
        commit = github.get(f"git/commits/{sha}")
        same = commit["tree"]["sha"] == tree
        parents = [parent["sha"] for parent in commit["parents"]]
        require(same and parents == [base], f"{branch} holds something else")

    title = f"feat: add {job.get('module')}"
    if change:
        title = " ".join(job["spec"].partition("\n")[0].split())[:100]
    if mine:
        rejected = mine[0]["state"] == "closed" and not mine[0]["merged_at"]
        require(not rejected, "the owner closed the pull request with these files")
        check(mine[0]["head"]["sha"])
        return mine[0]["html_url"]
    found = github.get(f"git/ref/heads/{branch}", missing=True)
    if found:
        check(found["object"]["sha"])
    else:
        message = f"{title} (#{number})"
        commit = github.post("git/commits", message=message, tree=tree, parents=[base])
        github.post("git/refs", ref=f"refs/heads/{branch}", sha=commit["sha"])
    pull = github.post(
        "pulls",
        title=f"AI: {title.removeprefix('feat: ')} (#{number})",
        head=branch,
        base="main",
        body=(describe_change if change else describe)(job, result),
    )
    return pull["html_url"]


def refusal(github, job, reason):
    """Tell the owner why a project's result is not published.

    Without this, the project would wait for the job forever and nobody would know.
    """
    note = re.sub(f"[^{PLAIN[1:]}", "?", str(reason))[:300]
    stopped = {key: job[key] for key in ("issue", "base", "head") if key in job}
    stopped["spec"] = sha256(job["spec"])
    return comment(github, job, stopped | {"why": "refused", "note": note})


def settle(github, job, found, refused):
    """Publish one result, or explain on the issue why there is none.

    Return the answer that the owner got, for the receipt.
    """
    try:
        result = read(found)
        if "paths" in job and isinstance(result, dict):
            # The worker does the job again, see project.finished().
            earlier = any(
                result.get(key, job.get(key)) != job.get(key)
                for key in ("base", "head")
            )
            if earlier:
                raise Waiting("the result belongs to an earlier approval")
        ended = isinstance(result, dict) and result.get("stage") == "blocked"
        if ended:
            answer = comment(github, job, result)
        else:
            answer = {"result": "ready", "url": publish(github, job, result)}
            if "paths" in job:
                answer["text"] = describe_change(job, result)
        refused.unlink(missing_ok=True)  # An earlier try may have left it.
        return answer
    except Waiting:
        raise
    except Refused as reason:
        if "paths" not in job:
            raise
        refused.touch()  # The worker ends the preview of this version.
        return refusal(github, job, reason)


def deliver(github, inbox, outbox, receipts, say=print, status=QUIET):
    """Publish finished jobs and explain stopped ones. Count unexpected errors, but try every job."""
    problems = 0
    for source in sorted(inbox.glob("[0-9]*.json")):
        found, receipt = outbox / source.name, receipts / source.name
        if receipt.exists() or not os.path.lexists(found):
            continue
        number = source.name.partition("-")[0]
        try:
            job = json.loads(source.read_text(encoding="utf-8"))
            answer = settle(github, job, found, source.with_suffix(".refused"))
            write(receipt, answer)
            say(f"issue {number}: {answer['url']}")
            status(job["issue"], order="answered", reason="", answer=answer)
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


def serve(key, project, exchange, receipts):
    """Handle one repository with a token that is valid for nothing else."""
    inbox, outbox = exchange / "inbox", exchange / "outbox"
    receipts.mkdir(mode=0o700, exist_ok=True)
    hold(True)
    with GitHub(key, project) as github:
        try:
            hold(False)
            own = receipts if project.change else None
            status = Teller(exchange / "status") if project.change else QUIET
            problems = intake(
                github, inbox, receipts=own, preview=project.preview, status=status
            )
            return problems + deliver(github, inbox, outbox, receipts, status=status)
        finally:
            hold(True)


def main(key, exchange, receipts):
    # systemd stops a slow run with SIGTERM. Leave normally, so the token is revoked.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    secret, problems = Path(key).read_bytes(), 0
    for project in PROJECTS:
        folders = Path(exchange) / project.folder, Path(receipts) / project.folder
        try:
            problems += serve(secret, project, *folders)
        except Exception as error:  # noqa: BLE001 - try the other repositories
            problems += 1
            print(f"{project.repo}: failed: {type(error).__name__}")
        hold(False)
    return int(problems > 0)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
