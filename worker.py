"""Run the oldest waiting job through the four roles. No GitHub access.

The inbox is written by the publisher's account and is read-only here. A finished job
is copied to the outbox. A blocked job stays in the state directory with its reason.
"""

import json
import os
import re
import sys
from pathlib import Path

import live
from models import Purse
from workflow import Blocked

GATES = ("build", "tests", "qa", "e2e")


def jobs(inbox, outbox, state):
    """Yield jobs without a result, oldest issue first."""
    for path in sorted(
        inbox.glob("[0-9]*.json"), key=lambda p: int(p.name.split("-")[0])
    ):
        done = (outbox / path.name).exists()
        if not done and not (state / path.stem / "blocked.txt").exists():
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


def result(job, report, files):
    """Report only gates that passed on the final candidate, in order."""
    final = report["revision"]["candidate"]
    passed = [
        [entry["role"], entry["revision"]["candidate"]]
        for entry in report["history"][-len(GATES) :]
        if entry["data"].get("verdict") == "pass" or entry["data"].get("exit_code") == 0
    ]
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
    }


def work(path, job, outbox, state, purse, runner, **options):
    directory = state / path.stem
    directory.mkdir(mode=0o700, exist_ok=True)
    task = {"module": job["module"], "spec": job["spec"]}
    report = files = None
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
    except Blocked as reason:
        summary = f"stopped: {reason}"
        if str(reason) == "stage unavailable":
            summary += " (an earlier run was interrupted, so its cost is unknown)"
    except Exception as error:  # noqa: BLE001 - do not hold up the queue
        summary = f"stopped: {type(error).__name__}: {error}"
    print(f"issue {job['issue']}\n{summary}")
    if not files or report["stage"] != "awaiting_human":
        (directory / "blocked.txt").write_text(summary, encoding="utf-8")
        return False
    part = outbox / f".{path.name}.part"
    with part.open("w", encoding="utf-8") as out:
        json.dump(result(job, report, files), out)
        out.flush()
        os.fsync(out.fileno())
    part.chmod(0o640)
    part.replace(outbox / path.name)
    return True


def run_next(inbox, outbox, state, purse, runner, **options):
    """Work on one job. Return None when nothing usable is waiting."""
    for path in jobs(inbox, outbox, state):
        job = load(path)
        if job:
            return work(path, job, outbox, state, purse, runner, **options)
        print(f"{path.name}: skipped because it cannot be used")
    return None


def main(image, exchange, state, ledger):
    import fcntl

    exchange, state = Path(exchange), Path(state)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(state / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        purse, runner = Purse(ledger, live.CAP), live.docker(image)
        run_next(exchange / "inbox", exchange / "outbox", state, purse, runner)


if __name__ == "__main__":
    os.umask(0o027)
    main(*sys.argv[1:])
