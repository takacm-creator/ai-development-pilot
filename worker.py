"""Run the oldest waiting job. No GitHub access.

Jobs of the pilot go through the five roles in live.py, jobs of a project through
project.py.

The inbox is written by the publisher's account and is read-only here. A finished job
is copied to the outbox. For a blocked job, the outbox gets a fixed reason code, and the
full reason stays in the state directory.
"""

import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

import live
import project
from live import clean
from models import Purse
from publisher import PROJECTS, Refused, table
from workflow import GATES, Blocked, failed

REAL = 9_900_000  # Micro-USD for all real projects, below the owner's US$10 limit.


def purse_for(place, ledger):
    """The real projects share one ledger. Practice and pilot share the other."""
    if place.real:
        return Purse(Path(ledger).with_name("real.sqlite"), REAL)
    return Purse(ledger, live.CAP)


def finished(path, outbox):
    return (outbox / path.name).exists()


def jobs(inbox, outbox, state, finished=finished):
    """Yield jobs without a result, oldest issue first."""
    for path in sorted(
        inbox.glob("[0-9]*.json"), key=lambda p: int(p.name.split("-")[0])
    ):
        if (
            not finished(path, outbox)
            and not (state / path.stem / "blocked.txt").exists()
        ):
            yield path


def load(path):
    """Read a job, or return None when it is damaged or was just withdrawn."""
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
        usable = (
            type(job["issue"]) is int
            and re.fullmatch(r"[a-z][a-z0-9_]*", job["module"])
            and isinstance(job["spec"], str)
            and re.fullmatch(r"[0-9a-f]{40}", job["base"])
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return job if usable else None


TABLE = "stopped: the table cannot be used: "


def forbidden(history):
    """Tell whether the build check refused every version for what it uses."""
    logs = [e["data"].get("log", "") for e in history if e["role"] == "build"]
    rule = re.compile(r"^\w+\.py: line \d+: .* not allowed$", re.MULTILINE)
    return bool(logs) and all(rule.search(log) for log in logs)


def reason(report, summary):
    """Return a fixed code for the owner, and the reviewer's remark for a doubt."""
    if summary.startswith(TABLE):
        return "table", clean(summary.removeprefix(TABLE))
    if not report or not report["history"]:
        known = {"stopped: budget exhausted": "limit", "stopped: expired": "time"}
        return known.get(summary, "fault"), ""
    last = report["history"][-1]
    error = str(last["data"].get("error", ""))
    if error.startswith(live.DOUBT):
        return "doubt", clean(error.removeprefix(live.DOUBT).lstrip(": "))
    if error == "model: shared ceiling reached" or last["cost"] > last["reserve"]:
        return "limit", ""
    if time.time() >= report["deadline"]:
        return "time", ""
    if error == live.REPEATED:
        if forbidden(report["history"]):
            return "forbidden", ""
        again = last["data"].get("candidate")
        gate = [
            entry
            for entry in report["history"]
            if failed(entry) and (not again or entry["revision"]["candidate"] == again)
        ][-1]
        if gate["data"].get("mismatch"):
            return "expected", clean(gate["data"]["mismatch"])
    if failed(last) and report["corrections"] >= 2:
        if last["data"].get("mismatch"):
            return "expected", clean(last["data"]["mismatch"])
        refused = last["role"] == "build" and forbidden(report["history"])
        return ("forbidden" if refused else "corrections"), ""
    technical = error.startswith(("runner:", "model:")) and "JSON" not in error
    return ("fault" if technical else "unusable"), ""


def stopped(job, report, summary):
    why, note = reason(report, summary)
    return {
        "issue": job["issue"],
        "base": job["base"],
        "spec": hashlib.sha256(job["spec"].encode()).hexdigest(),
        "stage": "blocked",
        "why": why,
        "note": note,
    }


def result(job, report, files):
    """Report only gates that passed on the final candidate, in order."""
    final = report["revision"]["candidate"]
    passed = [
        [entry["role"], entry["revision"]["candidate"]]
        for entry in report["history"][-len(GATES) :]
        if entry["data"].get("verdict") == "pass" or entry["data"].get("exit_code") == 0
    ]
    last = report["history"][-1]
    if last["role"] != GATES[-1]:
        raise ValueError("this job ended without a final review")
    (actual,) = (
        entry["data"].get("actual", [])
        for entry in report["history"][-len(GATES) :]
        if entry["role"] == "tests"
    )
    if len(actual) != len(table(job["spec"])):
        raise ValueError("the table was not checked, perhaps by an older version")
    review, notes = last["data"], [clean(note) for note in last["data"]["notes"]]
    if len(notes) > 3:
        notes[2:] = [f"{len(notes) - 2} more remarks are not shown here."]
    return {
        "issue": job["issue"],
        "base": job["base"],
        "spec": report["revision"]["spec"],
        "candidate": final,
        "files": files,
        "stage": report["stage"],
        "passed": passed,
        "corrections": report["corrections"],
        "spent": report["spent"],
        "examples": review["examples"],
        "actual": actual,
        "notes": notes,
    }


def send(path, data):
    """Appear complete or not at all. Readable by the publisher's group."""
    part = path.with_name(f".{path.name}.part")
    with part.open("w", encoding="utf-8") as out:
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    part.chmod(0o640)
    part.replace(path)


def work(path, job, outbox, state, purse, runner, **options):
    directory = state / path.stem
    directory.mkdir(mode=0o700, exist_ok=True)
    task = {"module": job["module"], "spec": job["spec"]}
    report = done = None
    try:
        report = live.deliver(
            job["issue"],
            directory,
            purse,
            runner,
            task=task,
            base=job["base"],
            **options,
        )
        summary = live.summary(report)
        store = live.Store(directory, job["issue"], job["spec"], job["base"])
        files = store.load(live.Revision(**report["revision"]))
        if report["stage"] == "awaiting_human":
            done = result(job, report, files)
    except Refused as error:
        report, summary = None, f"{TABLE}{error}"
    except Blocked as reason:
        summary = f"stopped: {reason}"
        if str(reason) == "stage unavailable":
            summary += " (an earlier run was interrupted, so its cost is unknown)"
    except Exception as error:  # noqa: BLE001 - do not hold up the queue
        report, summary = None, f"stopped: {type(error).__name__}: {error}"
    print(f"issue {job['issue']}\n{summary}")
    if not done:
        send(outbox / path.name, stopped(job, report, summary))
        (directory / "blocked.txt").write_text(summary, encoding="utf-8")
        return False
    send(outbox / path.name, done)
    return True


def run_next(
    inbox,
    outbox,
    state,
    purse,
    runner,
    *,
    load=load,
    work=work,
    finished=finished,
    **options,
):
    """Work on one job. Return None when nothing usable is waiting."""
    for path in jobs(inbox, outbox, state, finished):
        job = load(path)
        if job:
            return work(path, job, outbox, state, purse, runner, **options)
        print(f"{path.name}: skipped because it cannot be used")
    return None


def shown(inboxes):
    """Return the jobs whose preview may stay. A refused version must not be seen."""
    return {
        path.stem
        for inbox in inboxes
        for path in inbox.glob("[0-9]*.json")
        if not path.with_suffix(".refused").exists()
    }


def main(image, exchange, state, ledger):
    import fcntl

    exchange, state = Path(exchange), Path(state)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(state / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        runner = live.docker(image)
        # First of all, also while the pilot has jobs waiting.
        changing = [place.folder for place in PROJECTS if place.change]
        for folder in changing:
            project.attempt(lambda folder=folder: project.sweep(state / folder))
        waiting = shown([exchange / folder / "inbox" for folder in changing])
        project.attempt(lambda: project.expire(waiting))
        for place in PROJECTS:
            if place.change:
                # systemd ends a slow job with SIGTERM. Leave normally, so that the
                # containers are removed.
                signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
            folder = exchange / place.folder
            how = {}
            if place.change:
                how = {"load": project.load, "work": project.work}
                how["finished"] = project.finished
            done = run_next(
                folder / "inbox",
                folder / "outbox",
                state / place.folder,
                purse_for(place, ledger),
                runner,
                **how,
            )
            if done is not None:
                return  # One job per run. The timer starts the next one.


if __name__ == "__main__":
    os.umask(0o027)
    main(*sys.argv[1:])
