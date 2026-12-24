"""Compare models by role on tasks with known answers. Resumes from its results file.

developer: code written from fixed criteria is checked against hidden tests.
architect: a fixed developer builds from the plan; the hidden tests judge it.
qa:        reviews one variant of known code; a defect must fail its tests.
e2e:       writes blind tests once, which then run against every variant.
"""

import json
import random
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock

import live
from bench_cases import CRITERIA, HIDDEN, REFERENCE, variants
from models import RESERVE, ModelError, NotStarted, Purse, ask
from sandbox import RunnerError
from tasks import TASKS
from workflow import route

CANDIDATES = ("deepseek/deepseek-v4.1-flash", "z-ai/glm-5.3-flash")
BUILDER = "deepseek/deepseek-v4.1-flash"
REPEATS = {"architect": 1, "developer": 2, "qa": 1, "e2e": 2}
SOUND = 3  # Reviews of correct code per task. A false alarm wastes a correction.
WORKERS = 2  # Each call in flight holds a full reservation of the shared ceiling.


def job_for(issue, criteria=None):
    return {"criteria": criteria or CRITERIA[issue], "history": []}


def plan():
    for issue in TASKS:
        for model in CANDIDATES:
            for role, repeats in REPEATS.items():
                if role != "qa":
                    for repeat in range(repeats):
                        yield role, model, issue, "all", repeat
                    continue
                for name, _, bad in variants(issue):
                    for repeat in range(repeats if bad else SOUND):
                        yield role, model, issue, name, repeat


class Trial:
    def __init__(self, purse, runner, ask=ask):
        self.purse, self.runner, self.ask = purse, runner, ask

    def call(self, role, model, issue, job, files, label):
        question = live.prompt(role, TASKS[issue], job, files)
        reply = self.ask(model, question, self.purse, label)
        self.cost += reply.cost
        self.seconds += reply.seconds
        self.replies.append(reply.data)
        return reply.data

    def hidden(self, issue, reply):
        """Accept only when the developer contract and the hidden tests both pass."""
        data, files = live.developer(TASKS[issue], reply, self.runner)
        if not files:
            return {"unusable": 1, "note": data["error"]}
        code, log = self.runner("build", files)
        if code:
            return {"right": 0, "note": f"build fails: {log[-600:]}"}
        module = f"{TASKS[issue]['module']}.py"
        checks = {module: files[module], "test_hidden.py": HIDDEN[issue]}
        code, log = self.runner("tests", files)
        hidden_code, hidden_log = self.runner("tests", checks)
        correct = hidden_code == 0 and live.passes(hidden_log) > 0
        if code or not live.passes(log):
            blame = "own tests are wrong" if correct else "own tests fail"
            return {"right": 0, "note": f"{blame}: {log[-600:]}"}
        return {"right": int(correct), "note": "" if correct else hidden_log[-600:]}

    def developer(self, model, issue, name, label):
        reply = self.call("developer", model, issue, job_for(issue), {}, label)
        return self.hidden(issue, reply)

    def architect(self, model, issue, name, label):
        job = {"stage": "architect", "history": []}
        data = live.architect(job, self.call("architect", model, issue, job, {}, label))
        if route(dict(job), data) != "developer":
            return {"unusable": 1, "note": "the plan does not meet the contract"}
        built = job_for(issue, data["criteria"])
        built["history"].append({"role": "architect", "data": data})
        try:
            reply = self.call("developer", BUILDER, issue, built, {}, label)
        except NotStarted:
            raise
        except ModelError as error:
            self.charge(error)
            raise RunnerError(f"builder: {error}") from error
        return self.hidden(issue, reply)

    def verdict(self, role, issue, reply, source):
        module = f"{TASKS[issue]['module']}.py"
        job = job_for(issue)
        data = live.judge(role, TASKS[issue], job, reply, {module: source}, self.runner)
        blocked = route({"stage": role, **job}, data) == "blocked"
        return data, blocked

    def review(self, role, issue, reply, name, source, bad):
        """Classify one verdict against the known truth."""
        data, blocked = self.verdict(role, issue, reply, source)
        if blocked:
            return "unusable", data.get("error") or "criteria not covered"
        if data["verdict"] == "pass":
            return ("missed" if bad else "right"), name
        note = f"{name}: {data['defect']['actual'][-600:]}"
        if not bad:
            return "false alarm", note
        # Tests that also fail on correct code did not find this defect.
        sound, _ = self.verdict(role, issue, reply, REFERENCE[issue])
        if sound.get("verdict") != "pass":
            return "unusable", f"{name}: the tests also reject correct code"
        return "right", ""

    def qa(self, model, issue, name, label):
        source, bad = next((s, b) for n, s, b in variants(issue) if n == name)
        module = TASKS[issue]["module"]
        # The reviewer sees the module and a thin developer test, as in a real run.
        files = {
            f"{module}.py": source,
            f"test_{module}.py": f"import unittest\nimport {module}\n",
        }
        reply = self.call("qa", model, issue, job_for(issue), files, label)
        result, note = self.review("qa", issue, reply, name, source, bad)
        return {result: 1, "note": note}

    def e2e(self, model, issue, name, label):
        reply = self.call("e2e", model, issue, job_for(issue), {}, label)
        total = defaultdict(int)
        notes = []
        for variant, source, bad in variants(issue):
            result, note = self.review("e2e", issue, reply, variant, source, bad)
            total[result] += 1
            if result != "right":
                notes.append(note)
        return dict(total) | {"note": "\n".join(notes)}

    def charge(self, error):
        """Count an unknown charge like the shared ledger does."""
        self.cost += RESERVE if error.cost is None else error.cost

    def run(self, key):
        role, model, issue, name, repeat = key
        self.cost, self.seconds, self.replies = 0, 0.0, []
        label = f"bench:{role}:{issue}:{repeat}"
        judged = [b for n, _, b in variants(issue) if role == "e2e" or n == name]
        size = {"of": len(judged) or 1, "defects": sum(judged)}
        try:
            result = size | getattr(self, role)(model, issue, name, label)
        except NotStarted as error:
            self.charge(error)
            result = {"void": str(error), "stop": True}
        except ModelError as error:
            self.charge(error)
            result = size | {"unusable": size["of"], "note": f"model: {error}"}
        except RunnerError as error:
            result = {"void": str(error)}
        except ValueError as error:
            result = size | {"unusable": size["of"], "note": str(error)}
        return {
            "key": list(key),
            "cost": self.cost,
            "seconds": round(self.seconds, 1),
            **result,
            "replies": self.replies,  # Kept so that a scoring fix costs nothing.
        }


def report(rows):
    groups = defaultdict(lambda: defaultdict(float))
    for row in rows:
        role, model, *_ = row["key"]
        total = groups[role, model]
        total["calls"] += 1
        total["cost"] += row["cost"]
        total["seconds"] += row["seconds"]
        for name in ("right", "missed", "false alarm", "unusable", "of", "defects"):
            total[name] += row.get(name, 0)
        total["void"] += "void" in row
    head = "role       model                         trials right/judged missed"
    lines = [head + "  false  unusable void  u$/trial  s/trial"]
    for (role, model), t in sorted(groups.items()):
        good = t["of"] - t["defects"]
        judged = f"{t['right']:.0f}/{t['of']:.0f}"
        missed = f"{t['missed']:.0f}/{t['defects']:.0f}" if t["defects"] else "-"
        false = f"{t['false alarm']:.0f}/{good:.0f}" if t["defects"] else "-"
        lines.append(
            f"{role:<11}{model:<30}{t['calls']:>6.0f}{judged:>13}{missed:>7}{false:>7}"
            f"{t['unusable']:>10.0f}{t['void']:>5.0f}{t['cost'] / t['calls']:>10.0f}"
            f"{t['seconds'] / t['calls']:>9.1f}"
        )
    return "\n".join(lines)


def load(path):
    """Read complete rows. A line cut off by a crash is skipped and run again."""
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def append(path, row):
    before = path.read_bytes() if path.exists() else b""
    torn = bool(before) and not before.endswith(b"\n")
    with path.open("a", encoding="utf-8") as out:
        out.write("\n" * torn + json.dumps(row) + "\n")


def main(image, results, ledger, roles=""):
    path, purse, lock = Path(results), Purse(ledger, live.CAP), Lock()
    done = {tuple(row["key"]) for row in load(path) if "void" not in row}
    chosen = roles.split(",") if roles else list(REPEATS)
    todo = [key for key in plan() if key not in done and key[0] in chosen]
    random.Random(10).shuffle(todo)
    stop = Event()

    def work(key):
        if stop.is_set():
            return
        row = Trial(purse, live.docker(image)).run(key)
        if row.get("stop"):
            stop.set()
        with lock:
            append(path, row)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, todo))
    latest = {tuple(row["key"]): row for row in load(path)}
    print(report(latest.values()))
    if stop.is_set():
        print("stopped early: calls could not start; run again to resume")
    print(f"shared ledger: {purse.spent()} of {live.CAP}u$")


if __name__ == "__main__":
    main(*sys.argv[1:])
