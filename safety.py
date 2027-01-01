"""Look for passwords, foreign code and unsafe packages in a project. No AI.

Two established programs do the search in containers. The one that reads the project has
no network. The one that asks for known weaknesses gets only the lists of packages.
bench_safety.py tries both on planted examples, see PILOT-006.md.
"""

import json
import re
import subprocess
import time
from pathlib import Path

from sandbox import DOCKER, STOPPED, RunnerError, remove

GITLEAKS = (  # 8.30.1
    "ghcr.io/gitleaks/gitleaks"
    "@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"
)
OSV = (  # 2.8.1
    "ghcr.io/google/osv-scanner"
    "@sha256:d643fe87a1690564aad3675d994a2b602b03ac8284f54ee832b2222d0c0c2612"
)
RULES = Path(__file__).with_name("secrets.toml")
LIMITS = ["--cap-drop=ALL", "--security-opt=no-new-privileges", "--pull=never"]
LIMITS += ["--read-only", "--log-driver=none", "--cpus=2", "--pids-limit=256"]
LIMITS += ["--memory=1g"]
FOUND = 42  # Otherwise an error of the program would look like a found password.
NOTHING = 128  # The lists name no package, or none in a format that OSV knows.
MALICIOUS = 11.0  # Worse than the worst weakness, which has 10 points.
CRITICAL = 9.0
# For a weakness without points. The lowest points of each word, only to compare them.
WORDS = {
    "CRITICAL": (9.0, "rated critical"),
    "HIGH": (7.0, "rated high"),
    "MODERATE": (4.0, "rated moderate"),
    "MEDIUM": (4.0, "rated moderate"),
    "LOW": (0.1, "rated low"),
}
UNRATED = (0.0, "not rated yet")
PAUSE = 10
LISTS = re.compile(
    r"(^|/)([^/]*[.-]lock\.(json|ya?ml)|npm-shrinkwrap\.json|[^/]*\.lock"
    r"|requirements[^/]*\.txt|go\.mod)$",
    re.IGNORECASE,
)
CHECK_SUMS = {"generic-api-key"}  # What the check sums in a list of packages trigger.
SUMS = re.compile(r"(^|/)go\.sum$", re.IGNORECASE)  # Nothing but check sums.
# Some usual rules look only at files with such an ending. It excludes no file.
ENDINGS = {".yaml", ".yml", ".tf", ".hcl", ".php"}
SETTINGS = "osv-scanner.toml"  # Here the owner can accept a weakness.
ACCEPTED = ".passwords-accepted"  # Here he can accept a place: file name and rule.
ADDRESS = r"((?:https?:)?//[^\s\"'`<>)]{1,500})"
OPEN = r"[{\"'`\s]{0,20}"
URL = r"(?:new\s{1,20}URL\(\s{0,20})?[\"'`]"
SRC = re.compile(rf"\bsrc\s{{0,20}}={OPEN}{ADDRESS}", re.IGNORECASE)
HREF = re.compile(rf"\bhref\s{{0,20}}={OPEN}{ADDRESS}", re.IGNORECASE)
LOADS = re.compile(r"stylesheet|modulepreload|preload", re.IGNORECASE)
ANY = re.compile(ADDRESS, re.IGNORECASE)
FOREIGN = [
    re.compile(rule, re.IGNORECASE)
    for rule in (
        rf"\b(?:import|from|importScripts)\s{{0,20}}\(?\s{{0,20}}[\"'`]{ADDRESS}",
        rf"\b(?:Worker|register|addModule)\s{{0,20}}\(\s{{0,20}}{URL}{ADDRESS}",
        rf"@import\s{{1,20}}(?:url\(\s{{0,20}})?[\"']?{ADDRESS}",
    )
]
MADE = re.compile(r"createElement\(\s{0,20}[\"'`](?:script|link)\b", re.IGNORECASE)
SET = re.compile(rf"\.(?:src|href)\s{{0,20}}=\s{{0,20}}[\"'`]{ADDRESS}", re.IGNORECASE)
BODY = re.compile(r"</?script\b", re.IGNORECASE)  # Where the content of a script ends.
REMARK = re.compile(r"/\*.{0,2000}?\*/", re.DOTALL)


def fetch(image):
    """Download a program once. The digest in its name fixes the content."""
    for words, seconds in ((["image", "inspect", image], 30), (["pull", image], 600)):
        try:
            done = subprocess.run(
                [*DOCKER, *words], capture_output=True, timeout=seconds, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RunnerError("a safety program could not be loaded") from error
        if not done.returncode:
            return
    raise RunnerError("a safety program could not be loaded")


def run(words, name, seconds):
    """Run a program in a container. Return its exit code and only its real output."""
    command = [*DOCKER, "run", "--rm", "--name", name, *LIMITS, *words]
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=seconds,
            check=False,
        )
    except OSError as error:
        raise RunnerError("Docker is not available") from error
    except subprocess.TimeoutExpired:
        remove(name)
        return STOPPED, ""
    return done.returncode, done.stdout.decode(errors="replace")


def passwords(folder, name):
    """Return [(file, first line, last line, rule)], never the value itself."""
    fetch(GITLEAKS)
    words = ["--network=none", "--volume", f"{folder}:/scan:ro"]
    words += ["--volume", f"{RULES}:/rules.toml:ro", GITLEAKS, "dir", "/scan"]
    # A comment in a file must not be able to switch the search off.
    words += ["--config", "/rules.toml", "--ignore-gitleaks-allow", "--redact"]
    words += ["--no-banner", "--exit-code", str(FOUND)]
    words += ["--report-format", "json", "--report-path", "-"]
    code, text = run(words, name, 120)
    try:
        rows = [
            (
                row["File"].removeprefix("/scan/"),
                int(row["StartLine"]),
                int(row["EndLine"]),
                str(row["RuleID"]),
            )
            for row in json.loads(text)
        ]
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise RunnerError(f"the password search failed: exit {code}") from error
    if code not in (0, FOUND) or bool(rows) != (code == FOUND):
        raise RunnerError(f"the password search failed: exit {code}")
    return sorted(set(rows))


def readable(data):
    """The text of a file, or None for a picture and other files without text."""
    kind = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        return data.decode(kind)
    except UnicodeError:
        # An older Windows file is text, too. Nearly every other file has a zero byte.
        return None if b"\0" in data else data.decode("cp1252", errors="replace")


def leaks(files, folder, search):
    """Search {path: bytes}. Return [(path, line, rule, the whole lines)].

    Gitleaks skips files because of their name or first characters. So every file gets a
    neutral name and starts with an empty line.
    """
    texts = {path: readable(data) for path, data in files.items()}
    shown = [(path, text) for path, text in sorted(texts.items()) if text is not None]
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    for number, (path, text) in enumerate(shown):
        ending = Path(path).suffix.lower()
        target = folder / f"{number}{ending if ending in ENDINGS else '.txt'}"
        target.write_bytes(b"\n" + text.encode())
        target.chmod(0o644)
    found = []
    for name, first, last, rule in search(folder):
        path, text = shown[int(name.partition(".")[0])]
        listed = LISTS.search(path) or SUMS.search(path)
        if listed and rule in CHECK_SUMS:
            continue
        lines = text.split("\n")[max(first - 2, 0) : max(last - 1, 1)]
        found.append((path, max(first - 1, 1), rule, "\n".join(lines)))
    return sorted(found)


def accepted(files):
    """The places that the owner accepted, as {(path, rule)}."""
    text = readable(files.get(ACCEPTED, ("", b""))[1]) or ""
    rows = (line.strip().rpartition(" ") for line in text.split("\n"))
    return {(path.strip(), rule) for path, _, rule in rows if path}


def known(block, texts):
    """Tell whether these complete lines already exist in the approved project.

    Spaces around a line do not matter. `texts` went through plain() before.
    """
    block = plain(block)
    return bool(block.strip()) and any(block in text for text in texts)


def plain(text):
    return "\n" + "\n".join(line.strip() for line in text.split("\n")) + "\n"


def lists(files):
    """The files that only name packages. Nothing else may leave the server."""
    found = {path: files[path] for path in files if LISTS.search(path)}
    if found and SETTINGS in files:
        found[SETTINGS] = files[SETTINGS]
    return found


def packages(folder, name):
    """Return [(package with version, points, in words)], the worst first.

    None means that the lists name no package.
    """
    fetch(OSV)
    words = ["--tmpfs=/tmp", "--volume", f"{folder}:/scan:ro", OSV, "scan", "source"]
    words += ["--recursive", "--no-ignore", "--format", "json"]
    if (Path(folder) / SETTINGS).exists():
        words += ["--config", f"/scan/{SETTINGS}"]
    for wait in (PAUSE, 0):
        code, text = run([*words, "/scan"], name, 180)
        if code == NOTHING:
            return None
        found = weaknesses(code, text)
        if found is not None:
            return found
        time.sleep(wait)
    raise RunnerError(f"the package check gave no answer: exit {code}")


def weaknesses(code, text):
    """Read the report. None means that it is not usable."""
    worst = {}
    try:
        for result in json.loads(text)["results"] or []:
            for row in result["packages"]:
                shown = f"{row['package']['name']} {row['package']['version']}"
                words = {
                    item["id"]: (item.get("database_specific") or {}).get("severity")
                    for item in row.get("vulnerabilities") or []
                }
                for group in row.get("groups") or []:
                    points = float(group.get("max_severity") or 0)
                    rated = (points, f"{int(points * 10) / 10:.1f} of 10")
                    if not points:
                        said = [str(words.get(name)).upper() for name in group["ids"]]
                        rated = max(WORDS.get(word, UNRATED) for word in said)
                    if any(name.startswith("MAL-") for name in group["ids"]):
                        rated = (MALICIOUS, "malicious")
                    worst[shown] = max(rated, worst.get(shown, UNRATED))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None
    if code != (1 if worst else 0):
        return None
    rows = [(name, *rated) for name, rated in worst.items()]
    return sorted(rows, key=lambda row: (-row[1], row[0]))


def tags(text, name):
    """Yield each tag of this name up to its end, and the place of that end.

    A ">" inside quotes or braces does not end a tag. The search goes on behind it, so
    a tag that never ends costs no extra time and still contains what follows.
    """
    start, end = re.compile(rf"<{name}\b", re.IGNORECASE), 0
    while match := start.search(text, end):
        quote, depth, end = "", 0, match.end()
        for end in range(match.end(), min(len(text), match.end() + 20_000)):
            sign = text[end]
            if quote:
                quote = "" if sign == quote else quote
            elif sign in "\"'`":
                quote = sign
            elif sign in "{}":
                depth += 1 if sign == "{" else -1
            elif sign == ">" and depth <= 0:
                break
        yield text[match.start() : end], end


def loaded(text):
    """The addresses of other servers from which a file loads code."""
    # A remark can stand inside an import. It must not hide code either: look twice.
    both = (text, REMARK.sub(" ", text))
    found = {m[1] for rule in FOREIGN for part in both for m in rule.finditer(part)}
    for tag, end in tags(text, "script"):
        found |= {match[1] for match in SRC.finditer(tag)}
        if "importmap" in tag.lower():
            body = BODY.split(text[end : end + 20_000], maxsplit=1)[0]
            found |= {match[1] for match in ANY.finditer(body)}
    for tag, _ in tags(text, "link"):
        if LOADS.search(tag):
            found |= {match[1] for match in HREF.finditer(tag)}
    if MADE.search(text):
        found |= {match[1] for match in SET.finditer(text)}
    return found
