# PILOT-006: offline controller and runner

This first slice of #10 has no paid calls, GitHub writes or merge action. It does not replace the existing GitHub approval rule. Never use a rehearsal verdict as permission to publish.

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

## Handoffs

- Architect: keep the goal fixed, define interfaces, ordered steps and a map of criterion IDs to expected outcomes. Corrections may add criteria, never remove or weaken them.
- Developer: provide the failing baseline and a self-review. Only this stage can introduce a candidate revision. Build and test are separate mandatory runner steps.
- QA: fresh context, independent test case and observation per criterion. Code defects return to development. Design problems return to architecture.
- E2E: check the original journey on a fresh candidate. Send reproduction, expected and actual results, impact and a regression case to the architect on failure.

## Trust boundary

Keep the SQLite database outside worktrees. A trusted adapter must supply a fresh authorized issue number, spec digest, base SHA and candidate SHA for each transition. The read-only inbox is not authority. The controller serializes claims and keeps incomplete work reserved after restart rather than replaying it. After checking what really happened, an operator can call `Controller.reconcile(issue, revision, note=...)` for a stuck, stale or blocked job. It charges any open reservation in full, keeps spend, corrections and history, and restarts at the architect. Never expose it to a role. A revision that failed a gate cannot be submitted again. A hung or flooding candidate counts as a failure; a Docker fault blocks the job without using a correction. Costs use integer micro-USD per issue. A reservation must cover the full possible charge before calling a model; provider-side limits are still necessary. Do not start a new ledger to retry a failed job.

Before live use: connect the trusted adapters, bind actual runner attestations to commits, isolate model sessions, enforce a shared billing ceiling, benchmark each role, and verify disconnected operation and repository-level owner-only merging. The existing approval rule alone does not prevent a bot merging after approval.
