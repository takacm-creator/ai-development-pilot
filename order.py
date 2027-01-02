"""Help a project agent to prepare an order and to see how it stands.

pilot-order check FILE      checks the text with the rules of the publisher, prints a link
pilot-order status [NUMBER] prints the state of the newest or of one order

It has no key and no access to GitHub. Only the owner creates the order and labels it.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

import publisher

EXCHANGE = Path("/srv/pilot")
PROJECT = next(place for place in publisher.PROJECTS if place.folder == "webapp")
LINK = 7_500  # GitHub refuses addresses of about 8,000 characters.
# A line that probably names a page: a colon follows, or an address comes later.
MEANT = re.compile(
    r"^[^\w\n]*look[ \t]+at(?:[ \t]*:|\b.*[ `]/)", re.IGNORECASE | re.MULTILINE
)


def check(path):
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        print("Not usable: the file cannot be read as UTF-8 text")
        return 1
    title, _, body = text.partition("\n")
    title, body = title.removeprefix("# ").strip(), body.strip()
    if not 0 < len(title) <= 256:
        print("Not usable: the first line must be a title of at most 256 characters")
        return 1
    try:
        found = publisher.scope({"title": title, "body": body})
    except publisher.Refused as reason:
        print(f"Not usable: {reason}")
        return 1
    # The publisher would ignore such a line, and nobody would look at the page.
    if len(MEANT.findall(body)) > len(publisher.NAMED.findall(body)):
        print(
            "Not usable: 'Look at:' must be followed directly by an address like /order/"
        )
        return 1
    print("The order is usable.")
    print("Folders it opens:", ", ".join(found["paths"]))
    print(
        "Pages for the design check:", ", ".join(found.get("look", [])) or "start page"
    )
    start = f"https://github.com/{PROJECT.repo}/issues/new?title={quote(title)}"
    link = f"{start}&body={quote(body)}"
    if len(link) > LINK:
        print(
            "The text is too long for a link. The owner must paste it into the order."
        )
        link = start
    print(link)
    return 0


def status(number=None):
    folder = EXCHANGE / PROJECT.folder / "status"
    if not folder.is_dir():
        print("No state is available.")
        return 1
    found = {int(path.stem): path for path in folder.glob("[0-9]*.json")}
    if number is None and not found:
        print("No order yet.")
        return 0
    path = found.get(max(found) if number is None else int(number))
    if not path:
        print(f"Order {number} is unknown.")
        return 1
    print(json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=1))
    return 0


def main(*words):
    match words:
        case ("check", path):
            return check(path)
        case ("status",):
            return status()
        case ("status", number) if number.isdecimal():
            return status(number)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
