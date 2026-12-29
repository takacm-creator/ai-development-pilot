"""Check a draft issue and print a link that opens it on GitHub. Sends nothing.

spec.py DRAFT.md REFERENCE.py

The first line of the draft is the title. The reference is a solution that the author
of the draft wrote only to check the table. It stays on this computer, is run here
without a container, and must never be put into the issue.
"""

import sys
from pathlib import Path
from urllib.parse import quote, urlencode

import live
import publisher
from test_live import local


def check(draft, reference, runner=local):
    """Return the link, or raise ValueError with what must be corrected."""
    title, _, body = draft.replace("\r\n", "\n").strip().partition("\n")
    title, body = title.removeprefix("# ").strip(), body.strip() + "\n"
    task = publisher.task({"title": title, "body": body})
    module, rows = task["module"], publisher.table(task["spec"])
    if not rows:
        raise ValueError("the draft has no table of expected results")
    here = Path(__file__).parent
    if any((here / name).exists() for name in (f"{module}.py", f"test_{module}.py")):
        raise ValueError(f"the module name {module} is already used")
    if len({kind for *_, kind in rows}) == 1:
        print("NOTE: the table has only one kind of row", file=sys.stderr)
    thin = f"import unittest\nimport {module}\n"
    code, log = runner("build", {f"{module}.py": reference, f"test_{module}.py": thin})
    if code:
        raise ValueError(f"the safety check refuses the reference:\n{log}")
    found = live.compare(module, reference, rows, runner)
    if "actual" not in found:
        raise ValueError(found["mismatch"] or found["log"])
    # Without the label: the owner adds it after reading the table.
    query = urlencode({"title": title, "body": body}, quote_via=quote)
    link = f"https://github.com/{publisher.PROJECTS[0].repo}/issues/new?{query}"
    if len(link) > 7000:
        raise ValueError("the draft is too long for a link")
    return link


if __name__ == "__main__":
    draft, reference = (Path(p).read_text(encoding="utf-8") for p in sys.argv[1:])
    try:
        print(check(draft, reference))
    except ValueError as error:
        sys.exit(f"NOT READY: {error}")
