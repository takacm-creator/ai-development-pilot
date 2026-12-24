# PILOT-006: controller, runner and live roles

The rehearsal has no paid calls, GitHub writes or merge action. It does not replace the existing GitHub approval rule. Never use a rehearsal verdict as permission to publish.

## Reproduce on the VPS

Use the hermes account, a trusted checkout and a preloaded rootless Python 3.12 slim image. Run `python3 -B -m unittest -v`. For the isolated exercise:

```sh
umask 077
state=$(mktemp -d)
image=$(docker --context rootless image inspect python:3.12-slim --format '{{index .RepoDigests 0}}')
python3 -B rehearse.py "$image" "$state"
python3 -B rehearse.py "$image" "$state"
```

The second invocation reads the completed record without running another job. Use a new directory for a fresh fixture. The fixture uses scripted role responses and synthetic snapshot IDs; it tests a deliberately incorrect identity function before replaying the merged implementation. The expected result is one correction and `awaiting_human`. Each stage starts a disposable container. Only approved Python files enter over stdin. Do not pass untrusted jobs to this prototype.

## Live models

`live.py` runs one task from `tasks.py` through real models. It still has no GitHub writes and no merge action. Models are called through the Hermes CLI, so this code never sees the OpenRouter key. They get no file or terminal tools and return JSON only; everything they write runs in the sandbox.

```sh
mkdir -p -m 700 ~/pilot-state/run1
python3 -B live.py "$image" ~/pilot-state/run1 ~/pilot-state/purse.sqlite 3
```

- A verdict comes from executing tests, not from a model's opinion. Every test must finish as `ok`: a skipped test or an expected failure is not evidence. QA must map each criterion to methods that unittest reported as `ok`, so a criterion that no test can prove blocks the job. E2E sees the requirement but not the plan or the code.
- Reviewer tests that do not load or run, or whose class or module setup fails, block the job. They are never counted as a pass or as a code defect. A hang, a kill for example at the memory limit, or a missing function that the tests import from the module does count as a defect. So does a reviewer test that runs but asserts something wrong, which can use up a correction.
- Use one `purse.sqlite` for all of PILOT-006. It refuses a call before it could pass the shared ceiling, and counts a timeout or missing cost report at the full reservation. The ledger stores its ceiling and rejects a different `CAP`, so raising the limit takes the owner's decision and a deliberate change to both. A call that never started is free. Hermes runs these calls through its gateway, so a timed-out call may still finish and cost more than its reservation. Costs are Hermes estimates from list prices, not invoices. For both reasons, keep a spending limit on the OpenRouter key too.
- Candidate code could print a fake test summary. QA reads the code, but the runner alone does not detect this.

## Model comparison

`bench.py` scores each role on known answers: hidden tests for the developer and architect, and seeded defects plus correct code for QA and E2E. It resumes from its results file. Run it as a user service so that it does not need a connected client:

```sh
systemd-run --user --unit=pilot6-bench --collect --same-dir --setenv=PATH="$PATH" \
  python3 -B bench.py "$image" ~/pilot-state/bench.jsonl ~/pilot-state/purse.sqlite
```

The tasks are small and the sample is small. Use the result to choose starting models, not as proof that one is better.

Results on 23 December 2026, with costs in US cents per trial:

| Role | Model | Right | Missed defects | False alarms | Unusable | Cost |
|---|---|---|---|---|---|---|
| QA | DeepSeek V4.1 Flash | 18/18 | 0/9 | 0/9 | 0 | 0.66 |
| QA | GLM 5.3 Flash | 15/18 | 0/9 | 1/9 | 2 | 0.07 |
| E2E | DeepSeek V4.1 Flash | 27/28 | 1/21 | 0/7 | 0 | 0.33 |
| E2E | GLM 5.3 Flash | 19/24 | 1/18 | 1/6 | 3 | 0.06 |
| Developer | DeepSeek V4.1 Flash | 6/7 | - | - | 1 | 0.90 |
| Developer | GLM 5.3 Flash | 5/7 | - | - | 0 | 0.07 |

E2E tests are written once per trial and then run against four variants, so those verdicts are not independent. "Missed" counts only wrong passes; an unusable review of a defect did not catch it either. The table merges two runs: it keeps twenty trials from an earlier version of `bench.py` with more repeats, so some totals are higher than the current plan produces. Some GLM reviews marked unusable may have been valid, because the scoring at that time rejected evidence from tests that print. The architect comparison stopped at the spending ceiling with one judged plan per model and shows nothing.

DeepSeek therefore reviews. GLM writes, so that author and reviewer come from different families. Both GLM developer failures failed their own tests; the hidden tests were not run on them, so the code itself may have been right. DeepSeek at low reasoning effort was no cheaper and slightly less accurate, so the default effort stays.

Full runs with this setup, on 23 and 24 December 2026:

| Issue | Result | Corrections | Cost in US cents |
|---|---|---|---|
| #1 | `awaiting_human` | 0 | about 1 |
| #6 | stopped: a QA call exceeded the 4-minute limit, now 8 minutes | - | unknown |
| #6 | `blocked`: the developer's own tests contradicted the requirement | 2 | - |
| #6 | `awaiting_human`, after the developer was told to question its failing tests | 2 | 2.3 |

Both finished candidates also passed the hidden tests. In the last run all three candidates did, so both corrections were spent on wrong developer tests. One success after the prompt change does not show that this is solved.

## Handoffs

- Architect: keep the goal fixed, define interfaces, ordered steps and a map of criterion IDs to expected outcomes. Corrections may add criteria, never remove or weaken them.
- Developer: provide the failing baseline and a self-review. Only this stage can introduce a candidate revision. Build and test are separate mandatory runner steps.
- QA: fresh context, independent test case and observation per criterion. Code defects return to development. Design problems return to architecture.
- E2E: check the original journey on a fresh candidate. Send reproduction, expected and actual results, impact and a regression case to the architect on failure.

## Trust boundary

Keep the SQLite database outside worktrees. A trusted adapter must supply a fresh authorized issue number, spec digest, base SHA and candidate SHA for each transition. The read-only inbox is not authority. The controller serializes claims and keeps incomplete work reserved after restart rather than replaying it. After checking what really happened, an operator can call `Controller.reconcile(issue, revision, note=...)` for a stuck, stale or blocked job. It charges any open reservation in full, keeps spend, corrections and history, and restarts at the architect. Never expose it to a role. A revision that failed a gate cannot be submitted again. A hung or flooding candidate counts as a failure; a Docker fault blocks the job without using a correction. Costs use integer micro-USD per issue. A reservation must cover the full possible charge before calling a model; provider-side limits are still necessary. Do not start a new ledger to retry a failed job.

Before live use: connect the trusted GitHub adapters, bind actual runner attestations to commits, and verify disconnected operation and repository-level owner-only merging. The existing approval rule alone does not prevent a bot merging after approval.
