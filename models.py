"""Bounded model calls through the Hermes CLI. This code never sees the API key."""

import json
import math
import re
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

HERMES = ["hermes"]
SECONDS = 480
RESERVE = 100_000  # Micro-USD per call. Covers SECONDS of output at flash prices.
ATTEMPTS = 2  # One retry, only when the reply is not a JSON object.
WAITS = (30, 60, 120)  # Seconds before each new try at a busy provider.
REFUSED = re.compile(r"\bHTTP 429\b")  # Too many requests.


class ModelError(RuntimeError):
    """No usable reply. A cost of None means the charge is unknown."""

    def __init__(self, reason, cost):
        super().__init__(reason)
        self.cost = cost


class NotStarted(ModelError):
    """The call never reached a model, so nothing was spent on it."""


class OverBudget(NotStarted):
    """The shared ceiling refused the call."""


class Busy(NotStarted):
    """The provider refused the first call for now. Waiting helps."""


@dataclass(frozen=True)
class Reply:
    data: dict
    cost: int
    seconds: float


class Purse:
    """One ceiling in micro-USD shared by every issue, process and retry."""

    def __init__(self, path, cap):
        self.path = path
        with closing(self._open()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS cap (id INTEGER PRIMARY KEY, cap)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls"
                " (id TEXT PRIMARY KEY, label TEXT, reserve INTEGER, cost INTEGER)"
            )
            db.execute("INSERT OR IGNORE INTO cap VALUES (1, ?)", (cap,))
            if db.execute("SELECT cap FROM cap").fetchone()[0] != cap:
                raise ValueError("This ledger has a different ceiling")

    def _open(self):
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def spent(self):
        """Unknown charges count at their full reservation."""
        with closing(self._open()) as db:
            return self._total(db)

    @staticmethod
    def _total(db):
        query = "SELECT COALESCE(SUM(COALESCE(cost, reserve)), 0) FROM calls"
        return db.execute(query).fetchone()[0]

    def reserve(self, label, amount):
        ticket = uuid.uuid4().hex
        with closing(self._open()) as db:
            db.execute("BEGIN IMMEDIATE")
            cap = db.execute("SELECT cap FROM cap").fetchone()[0]
            if self._total(db) + amount > cap:
                db.execute("ROLLBACK")
                raise OverBudget("shared ceiling reached", 0)
            db.execute(
                "INSERT INTO calls VALUES (?, ?, ?, NULL)", (ticket, label, amount)
            )
            db.execute("COMMIT")
        return ticket

    def settle(self, ticket, cost):
        with closing(self._open()) as db:
            db.execute("UPDATE calls SET cost=? WHERE id=?", (cost, ticket))


def charge(usage, model):
    """Read the cost of one finished call, or raise if it cannot be trusted."""
    try:
        report = json.loads(usage.read_text(encoding="utf-8"))
        dollars = report["total_including_auxiliary"]["estimated_cost_usd"]
        if type(dollars) not in (int, float) or not 0 < dollars < math.inf:
            raise ValueError
        done = report["completed"] is True and report["failed"] is False
        same = (report["provider"], report["model"]) == ("openrouter", model)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ModelError("no usable cost report", None) from error
    return math.ceil(dollars * 1_000_000), done and same


def refused(usage):
    """Tell if the provider refused the very first call, so that nothing was spent.

    A refusal after a first answer is different: that answer has an unknown cost.
    """
    try:
        report = json.loads(usage.read_text(encoding="utf-8"))
        used = [report["input_tokens"], report["output_tokens"]]
        return (
            report["failed"] is True
            and all(type(count) is int and count == 0 for count in used)
            and bool(REFUSED.search(report["failure"]))
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def patient(call, until=math.inf):
    """Repeat a call while the provider is busy, but not beyond a point in time."""
    for seconds in WAITS:
        try:
            return call()
        except Busy:
            if time.time() + seconds >= until:
                raise
            time.sleep(seconds)
    return call()


def storable(value):
    """Reject what cannot be saved, sent in a later prompt or written to a file."""
    if isinstance(value, str):
        return "\0" not in value and not any("\ud800" <= c <= "\udfff" for c in value)
    if isinstance(value, dict):
        return all(storable(k) and storable(v) for k, v in value.items())
    if isinstance(value, list):
        return all(map(storable, value))
    return not isinstance(value, float) or math.isfinite(value)


def parse(reply):
    """Read one JSON object. Accept a stray code fence and one missing last brace."""
    reply = reply.strip()
    if reply.startswith("```"):
        reply = reply[3:].removeprefix("json")
    reply = reply.removesuffix("```").rstrip()
    for ending in ("", "}"):
        try:
            data = json.loads(reply + ending, strict=False)
        except ValueError:
            continue
        except RecursionError:
            return None
        return data if isinstance(data, dict) and storable(data) else None
    return None


def looked(usage):
    """Tell whether the model itself saw the picture, not a helper that describes it."""
    report = json.loads(usage.read_text(encoding="utf-8"))
    helpers = (report.get("auxiliary") or {}).get("by_task") or {}
    calls = report.get("api_calls")
    return type(calls) is int and calls > 1 and "vision" not in helpers


def once(model, prompt, purse, label, picture=None, reserve=RESERVE):
    ticket = purse.reserve(label, reserve)
    with TemporaryDirectory() as empty:
        usage = Path(empty) / "usage.json"
        tools = "vision" if picture else "todo"
        options = ["--provider", "openrouter", "-m", model, "-t", tools]
        options += ["--ignore-rules", "--usage-file", str(usage)]
        try:
            result = subprocess.run(
                HERMES + ["-z", prompt] + options,
                cwd=empty,
                timeout=SECONDS,
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as error:
            # The gateway may finish the turn anyway, so keep the reservation.
            raise ModelError("the call timed out", None) from error
        except (OSError, ValueError) as error:
            purse.settle(ticket, 0)
            raise NotStarted(f"Hermes did not start: {error}", 0) from error
        if refused(usage):
            purse.settle(ticket, 0)
            raise Busy("the provider refused the call: too many requests", 0)
        cost, usable = charge(usage, model)
        blind = picture and not looked(usage)
    purse.settle(ticket, cost)
    if not usable or result.returncode:
        raise ModelError("the call did not complete as requested", cost)
    if blind:
        return None, cost  # A verdict without a look at the picture is worth nothing.
    return parse(result.stdout.decode(errors="replace")), cost


def ask(
    model,
    prompt,
    purse,
    label,
    picture=None,
    until=math.inf,
    reserve=RESERVE,
    fits=lambda cost: True,
):
    """Return one JSON object. Every attempt is charged to the purse.

    With a picture, the prompt must tell the model to open it with vision_analyze.
    `fits` tells whether a second attempt may follow after this cost.
    """
    began, total = time.monotonic(), 0
    for attempt in range(ATTEMPTS):
        if attempt and (time.time() >= until or not fits(total)):
            break
        try:
            data, cost = patient(
                lambda: once(model, prompt, purse, label, picture, reserve), until
            )
        except ModelError as error:
            error.cost = None if error.cost is None else total + error.cost
            raise
        total += cost
        if data is not None:
            return Reply(data, total, time.monotonic() - began)
    raise ModelError("the reply was not usable", total)
