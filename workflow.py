"""Trusted coordinator for one pilot repository. No credentials or merge action."""

import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass


class Blocked(ValueError):
    """The coordinator cannot safely advance."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


@dataclass(frozen=True)
class Revision:
    issue: int
    spec: str
    base: str
    candidate: str

    def __post_init__(self):
        require(type(self.issue) is int and self.issue > 0, "invalid issue")
        for value, size in ((self.spec, 64), (self.base, 40), (self.candidate, 40)):
            require(
                isinstance(value, str)
                and len(value) == size
                and re.fullmatch("[0-9a-f]+", value),
                "invalid digest",
            )


GATES = ("build", "tests", "qa", "e2e", "review")
STAGES = ("architect", "developer", *GATES, "awaiting_human")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def fields(data, *keys):
    return isinstance(data, dict) and all(text(data.get(k)) for k in keys)


def route(job, data):
    """Check the role contract. Never promote an incomplete result."""
    role = job["stage"]
    if not isinstance(data, dict):
        return "blocked"
    if role == "architect":
        criteria, steps = data.get("criteria"), data.get("steps")
        if not (
            fields(data, "goal", "interfaces")
            and isinstance(steps, list)
            and steps
            and all(map(text, steps))
            and isinstance(criteria, dict)
            and criteria
            and all(map(text, criteria))
            and all(map(text, criteria.values()))
        ):
            return "blocked"
        if job.get("goal", data["goal"]) != data["goal"] or any(
            criteria.get(k) != v for k, v in job.get("criteria", {}).items()
        ):
            return "blocked"
        job.update(goal=data["goal"], criteria=criteria)
    elif role == "developer":
        if not fields(data, "self_review", "red"):
            return "blocked"
    elif role in ("build", "tests"):
        if not fields(data, "log") or type(data.get("exit_code")) is not int:
            return "blocked"
        if data["exit_code"] != 0:
            return "developer"
        if role == "tests" and not (
            type(data.get("count")) is int and data["count"] > 0
        ):
            return "blocked"
    elif data.get("verdict") == "fail":
        if not fields(
            data.get("defect"), "repro", "expected", "actual", "impact", "regression"
        ):
            return "blocked"
        in_code = role in ("qa", "review") and data.get("kind") == "code"
        return "developer" if in_code else "architect"
    elif data.get("verdict") != "pass" or "defect" in data:
        return "blocked"
    elif role == "qa":
        results = data.get("observations")
        if not (fields(data, "extra") and fields(results, *job["criteria"])):
            return "blocked"
    elif role == "review":
        if not fields(data, "observed"):
            return "blocked"
    elif not fields(data, "journey", "observed"):
        return "blocked"
    return STAGES[STAGES.index(role) + 1]


def failed(entry):
    """True when a gate judged this revision defective. Runner faults do not count."""
    data = entry["data"]
    if not isinstance(data, dict):
        return False
    if entry["role"] in ("build", "tests"):
        return data.get("exit_code") not in (None, 0)
    return entry["role"] in ("qa", "e2e", "review") and data.get("verdict") == "fail"


class Controller:
    """Live callback must return the authorized revision, or None. One DB per repo.

    The callback runs while the write lock is held, so it must be fast.
    """

    def __init__(self, path, live, clock=time.time):
        self.live = live
        self.clock = clock
        self.db = sqlite3.connect(path, isolation_level="IMMEDIATE")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS jobs (issue INTEGER PRIMARY KEY, state TEXT NOT NULL)"
        )

    def close(self):
        self.db.close()

    @contextmanager
    def _write(self):
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                yield
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                raise
            raise Blocked("ledger busy; nothing was saved") from error

    def start(self, rev, *, budget=0, seconds=600):
        require(type(budget) is int and 0 <= budget <= 1_000_000, "budget in micro-USD")
        require(type(seconds) is int and seconds > 0, "invalid time limit")
        require(self.live() == rev, "not authorized")
        job = {
            "revision": asdict(rev),
            "stage": "architect",
            "deadline": self.clock() + seconds,
            "budget": budget,
            "spent": 0,
            "corrections": 0,
            "active": None,
            "history": [],
        }
        with self._write():
            self.db.execute(
                "INSERT OR IGNORE INTO jobs VALUES (?,?)", (rev.issue, json.dumps(job))
            )
            require(
                self._load(rev.issue)["revision"] == asdict(rev),
                "different active revision",
            )

    def _load(self, issue):
        row = self.db.execute(
            "SELECT state FROM jobs WHERE issue=?", (issue,)
        ).fetchone()
        require(row, "unknown job")
        return json.loads(row[0])

    def _store(self, job):
        self.db.execute(
            "UPDATE jobs SET state=? WHERE issue=?",
            (json.dumps(job, allow_nan=False), job["revision"]["issue"]),
        )

    def status(self, issue):
        job = self._load(issue)
        require(self.live() == Revision(**job["revision"]), "stale or unauthorized")
        return job

    def claim(self, issue, role, *, model, reserve):
        with self._write():
            job = self.status(issue)
            require(
                role in STAGES[:-1] and job["stage"] == role and not job["active"],
                "stage unavailable",
            )
            require(self.clock() < job["deadline"], "expired")
            require(
                text(model) and type(reserve) is int and reserve >= 0,
                "invalid reservation",
            )
            require(
                reserve > 0 or model in ("fixture", "runner"),
                "paid call without reservation",
            )
            require(job["spent"] + reserve <= job["budget"], "budget exhausted")
            ticket = (issue, uuid.uuid4().hex)
            job["active"] = {
                "id": ticket[1],
                "role": role,
                "model": model,
                "reserve": reserve,
            }
            self._store(job)
        return ticket

    def record(self, ticket, rev, data, *, cost):
        with self._write():
            job = self._load(ticket[0])
            active = job["active"]
            require(active and active["id"] == ticket[1], "unknown or replayed result")
            require(self.live() == rev, "stale or unauthorized")
            if active["role"] == "developer":
                job["revision"]["candidate"] = rev.candidate
            require(asdict(rev) == job["revision"], "wrong revision")
            repeated = any(
                failed(entry) and entry["revision"] == asdict(rev)
                for entry in job["history"]
            )
            job["history"].append(
                dict(**active, data=data, revision=asdict(rev), cost=cost)
            )
            job["active"] = None
            require(type(cost) is int and cost >= 0, "unknown charge; keep reservation")
            job["spent"] += cost
            target = "blocked"
            if self.clock() < job["deadline"] and cost <= active["reserve"]:
                target = route(job, data)
            # An unusable developer result still records its cost and blocks.
            require(target != "build" or not repeated, "candidate already failed")
            if target == "architect" or (
                target == "developer" and active["role"] != "architect"
            ):
                if job["corrections"] >= 2:
                    target = "blocked"
                else:
                    job["corrections"] += 1
            job["stage"] = target
            self._store(job)
            return job["stage"]

    def reconcile(self, issue, rev, *, note, seconds=600):
        """Operator only. Restart a stuck or stale job without erasing its record."""
        require(text(note), "explain the reconciliation")
        require(type(seconds) is int and seconds > 0, "invalid time limit")
        with self._write():
            job = self._load(issue)
            require(rev.issue == issue and self.live() == rev, "not authorized")
            active = job["active"]
            charged = active["reserve"] if active else 0
            if job["revision"]["spec"] != rev.spec:
                job.pop("goal", None)
                job.pop("criteria", None)
            job["history"].append(
                {
                    "role": "operator",
                    "data": {"note": note, "from": job["stage"], "abandoned": active},
                    "revision": asdict(rev),
                    "cost": charged,
                }
            )
            job.update(
                revision=asdict(rev),
                stage="architect",
                active=None,
                spent=job["spent"] + charged,
                deadline=self.clock() + seconds,
            )
            self._store(job)
