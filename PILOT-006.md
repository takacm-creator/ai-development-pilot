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
- QA and E2E tests that do not load or run, or whose class or module setup fails, block the job. They are never counted as a pass or as a code defect. A hang, a kill for example at the memory limit, or a missing function that the tests import from the module does count as a defect. So does a reviewer test that runs but asserts something wrong, which can use up a correction.
- Use one `purse.sqlite` for the pilot and the practice projects. Real projects (`real=True` in `publisher.PROJECTS`) share `real.sqlite` beside it. The first ledger stops new calls at US$5.90 of the owner's US$6 (`CAP` in `live.py`), the second at US$9.90 of his US$10 (`REAL` in `worker.py`). A ledger refuses a call before it could pass its ceiling, and counts a timeout or missing cost report at the full reservation. If the provider refuses the first call because of too many requests (HTTP 429), nothing is charged, and the call is repeated after 30, 60 and 120 seconds, but in a web project a wait never goes beyond the hour of the job. A refusal after a first answer still counts at the full reservation and stops the job, because Hermes then reports no cost. The ledger stores its ceiling and rejects a different `CAP`, so raising the limit takes the owner's decision and a deliberate change to both. A call that never started is free. Hermes runs these calls through its gateway, so a timed-out call may still finish and cost more than its reservation. Costs are Hermes estimates from list prices, not invoices. For both reasons, keep a spending limit on the OpenRouter key too.
- The final reviewer comes from a third model family. It reads the requirement and the code after all tests passed. A mistake counts only when the reviewer's own test fails on the code; then the work returns to the developer and uses a correction. A block without such a test stops the job as a doubt, because nothing shows who is right. A pass is not proof: it means that no mistake was found. If the reviewer passes the code but also sent a test that cannot be used, the pull request says so. The reviewer also names 4 to 6 example calls. They must be plain calls with literal arguments, and their results come from running the module. A call that does not fit the module is left out, and a crash is shown as an error, not as a refusal.
- The build stage reads the module without running it (`screen.py`). Only listed imports are accepted, and the usual ways to reach the interpreter, the test runner or its output are refused, so generated code cannot simply print a passing report. A refusal is a normal build failure and uses a correction. This raises the bar; it is not proof against a determined attacker. The developer's own test file is not checked this way, so only QA, E2E and review results count as independent evidence. A module could also return objects that claim to equal everything; QA reads the code, but nothing else detects that.

## From issue to pull request

Two programs exchange files in `/srv/pilot` and run under separate accounts:

| | `publisher.py` | `worker.py` |
|---|---|---|
| Account | `pilot-publisher` | `hermes` |
| GitHub App key | yes, handed over by systemd | cannot read it |
| AI models and Docker | no | yes |
| Writes | `inbox` | `outbox` |

1. The owner writes an issue with exactly one line `Module: name` and adds the label `ai-ready`. The issue, every edit of its text or title, and the label must all come from the owner's account. The issue should have a table of expected results, see below.
2. The publisher saves the requirement and the current `main` commit to the inbox.
3. The worker runs one job at a time through the five roles. A blocked job is not repeated. Its full reason stays in `~/pilot-state/jobs/<job>/blocked.txt`, and the outbox gets a fixed reason code. The publisher turns that code into one comment on the issue. If the build check refused every version for what it uses, the comment lists what is not allowed and says when a new attempt would probably stop as well. To allow another attempt, change the issue text, for example by adding a sentence. That starts a new job with its own limit of US$0.40, still within the total.
4. The publisher checks the result against its own copy of the job, checks the issue again on GitHub and opens a pull request that adds exactly two new files. It never changes an existing file and has no merge action. The ruleset on `main` enforces that separately.
5. GitHub runs all tests again on its own machines (`.github/workflows/tests.yml`), and the import check again for AI pull requests. This does not depend on what the `hermes` account reported. The publisher's token has no permission for workflow files, so an AI pull request cannot weaken this check.
6. The pull request shows the owner's request, the example calls with their real results, and remarks that the reviewer could not prove. The owner compares the examples with the request, waits for the green tick, approves and merges, which closes the issue. Text from a model appears only as short plain ASCII inside code spans.

### Table of expected results

```
| Call | Expected |
|---|---|
| `compact_vlans([5, 6])` | `'5-6'` |
| `compact_vlans([])` | ValueError |
```

The owner approves this table before any code exists. After the developer's own tests, the tests stage runs every row against the module. Value and type must match exactly, and `ValueError` or `TypeError` means that the call must be refused with that error or a more specific kind of it. A call whose arguments do not fit the function is a wrong row. A wrong row goes back to the developer and uses a correction. The publisher reads the table again from its own copy of the job, refuses a result that does not match, and shows expected and actual results side by side.

The table has 1 to 12 rows with one plain call each, literal values only, and no vertical bar inside a cell. It needs an empty line before and after it, because GitHub shows a line that touches the table as another row. It may not be inside a quote or written as HTML. An issue may not contain any other table, because a typing mistake would otherwise switch the check off unnoticed. An unusable table stops the job before a model is called. An issue without a table still works, and its pull request says so. The developer sees the table as part of the requirement, so it does not replace the independent tests: code could match the rows and be wrong elsewhere.

`spec.py` checks a draft before the owner sees it. It needs a reference solution, which only tests the table and stays out of the issue. It prints a link without the label `ai-ready`; adding the label is the owner's approval.

Changing the text of a labelled issue starts a new job. When an issue is closed, changed or loses its label, the publisher sets the old job aside as `.withdrawn`, so a job that has not started will not run. A job that is already running finishes, but its result is not published. Reopening an issue continues a job that was set aside. If that job already led to a pull request, only a changed text starts new work. Two open issues cannot use the same module name; the second is refused. The publisher trusts the `hermes` account to report the gates honestly; it does not run the tests again. Anyone who controls that account could therefore open a misleading pull request, but could not merge it.

The GitHub App needs the repository permissions Contents, Pull requests and Issues, each with read and write access. Without write access to issues, GitHub refuses the token and the publisher does nothing, so change the permission before installing this version.

Order for an update that changes what the two programs exchange:

1. Stop `pilot-worker.timer` and let a running job finish.
2. Wait until the publisher has handled every finished job. It refuses results in an older format.
3. Change the App permission and, if GitHub asks for it, accept it for the installation.
4. Update `~/pilot-worker`, but keep its timer stopped. If `CAP` changed, store the same value in the ledger with `UPDATE cap SET cap = ...`. Otherwise every job stops with "This ledger has a different ceiling".
5. Install the publisher and check one clean run.
6. Start `pilot-worker.timer`.

A blocked job is normally retried by changing the issue text. An operator who restarts the same job with `Controller.reconcile` must also remove its `blocked.txt`, its file in the outbox and the publisher's receipt in `/var/lib/pilot-publisher`.

`deploy/install.sh` sets up the publisher. The owner runs it with sudo from a clean checkout of `main` that `hermes` cannot change, for example in the home directory of `aiadmin`. It stops if `hermes` can change the checkout or read the key.

The worker runs from its own checkout in `~/pilot-worker` as a user service of `hermes`. Setup: write `IMAGE` (the pinned image digest) and `PATH` (including the directory of the `hermes` command) to `~/.config/pilot-worker.env`, copy the two `deploy/pilot-worker.*` files to `~/.config/systemd/user/`, and enable `pilot-worker.timer`. The account needs lingering enabled, so that its services run without a login.

## Jobs that change a project

`publisher.PROJECTS` lists the repositories. Each has its own token, its own folder below `/srv/pilot` and its own receipts. The pilot adds one module per issue as described above. A project with `change=True` is changed by `project.py` instead:

1. The owner's issue needs one line such as `May change: src, tests`. Without it, or if it names a protected file, the job does not start. A second line such as `Look at: /app/dashboard` is optional. It names up to two pages for the design check in step 8, for example pages that change through a shared part. In a `Change:` comment, such a line has no effect. A sentence such as `Look at: the second card` is not read as an address. An AI can never change hidden files and folders such as `.github`, nor `AGENTS.md`, Docker and Compose files, `package.json`, lock files and other lists of packages, or the usual files for tool configuration. It cannot delete or empty a file that is recognised as a test by its name or folder. It can change one, and the pull request then says so.
2. A project has one job at a time. The oldest issue comes first. The next one waits until the earlier job is done and its pull request is merged or closed. If the publisher does not accept a finished result, it says why on the issue, and the next job can start.
3. The publisher downloads the approved commit, compares every file with its hash and puts all of it into the job. The worker still has no GitHub access.
4. Before any AI is asked, the worker searches the issue and the approved commit for passwords and keys (Gitleaks, with six more rules in `secrets.toml`, in a container without network). A finding stops the job, because an AI model would read the files. Then it asks a public database for known weaknesses of the packages (OSV-Scanner). Only the package lists leave the server for that. A package that is known as malicious, or a weakness with 9 or more of 10 points, stops the job before anything is installed. Smaller ones appear in the pull request. Then it builds the approved commit and runs its tests, to compare the numbers later. Packages are downloaded only here, before any AI has written a file.
5. Hermes edits a copy of the project. Its tools run in a container without network, key or Docker socket. The worker looks at every container it sees during the run and accepts the result only if network, rights, mounts and variable names are the expected ones. The only exception is the empty container without mounts that Hermes itself starts with `sleep 0`, usually once after each start of its gateway, to test the memory limits. It looks once a second, so this is a second safeguard behind the configuration and not a proof.
6. When every container of the agent is gone, the worker reads the change from the copy itself. It does not use the agent's summary. It refuses links, protected files, files outside the allowed folders, files that would replace a folder, and a change that is too large for the reviewer to read completely.
7. It searches the changed files for passwords and for code that is loaded from another server. A finding goes back to Hermes, without the value itself, before another model sees the files. A line or an address that the approved project already contains does not count. Then it lays the files out in a fresh folder, builds the image, and runs the unit tests and then the browser tests against the finished website. A run in which no test was counted is a failure. The numbers come from the output of the test programs.
8. The worker takes pictures of the finished start page and of at most two other pages, first those that the issue names after `Look at:`, then those whose own files the change adds or edits, on a desktop (1280 x 800) and on a phone (390 x 844): the page as it first appears and, if it can scroll, its end. A model that can read pictures compares each one with the text of the issue, without quoted code, and with a picture of the same page from before the change. A new page has no such picture, and if the old page cannot be photographed, the check goes on without it. A project with a sign-in program has stricter rules, see below. If it sees something broken, its remark goes back to Hermes. Every picture carries a random check code that the model must read back, so a verdict without a look at the picture does not count. If neither of two answers reads both codes, but at least one reads that of the finished page, a mistake reported there still counts; otherwise the model judges the finished page once more without the comparison. An answer with both codes right wins over an earlier one. If the project has a file `.design-check.mjs` in its main folder, its approved version signs in before every picture. No AI can change this file. If the start page or a named page that exists cannot be photographed with it before the change, the job stops before any AI is asked. An edited page that is not named is photographed in its old version only after the developer's first round. Then only a failed sign-in stops the job, because the change may repair a broken page. Remarks about a page that passes appear in the pull request. A page that cannot be photographed twice in a row goes back to Hermes, too.
9. A second model writes extra tests. They run together with the existing ones, but do not become part of the pull request. If one of them fails, that model decides whether its test or the code is wrong. It can correct its own tests twice per round before the report goes to the developer. It can also wrongly weaken a test, and the pull request does not show such corrections. A third model reviews the change and can stop it. Both are told which files they do not see.
10. The worker keeps the finished website running as a preview, on a port that only the server itself can reach. The owner opens it through his SSH connection. The preview cannot open web pages and has no name server.
11. The publisher checks the same rules again. GitHub must calculate the same tree that was tested. The pull request says how to open the preview, or that there is none.

Corrections on an open pull request: the owner writes a comment there that starts with `Change:`. Other comments, and comments by anyone else, start nothing. The comments become part of the requirement, and a later one wins over an earlier one. Hermes starts from the present version of the pull request. All checks run again, and the change is still compared with the approved commit, so the folders of the issue stay the limit. A test that the first version added must stay. The publisher adds the result as a new commit to the same pull request, updates its description and answers below it. If the job stops, the pull request keeps its version and the reason appears there. If someone changes the pull request while the job runs, the result is not published. Changing or deleting a `Change:` comment, or the issue, changes the requirement and can start a paid job at once. Going back to a text that was already done starts nothing; a new comment does. If a correction cannot start, the reason appears on the pull request. Only pull requests from the repository itself count, not those of a fork. If the publisher is interrupted in the seconds between the new commit and the new description, and a new comment arrives before its next run, the description can stay old and the first correction can be paid twice.

A failed check goes back to Hermes with its report, at most twice. If the project's own tests still fail, if the last change was not allowed or empty, or if a version whose tests failed comes back unchanged, one more question to a cheap model explains the stop to the owner, for example that his requirement contradicts a test. The comment says that an AI model wrote this explanation. Without an answer, he reads only the short note. A new model call starts only within the first hour and only if its reservation still fits into US$1.50. One call can cost more than its reservation, so this is not a hard limit. Each round of the agent has 15 minutes. A step that fills the server's disk is stopped, except while an image is built. After the job only the log, the costs, the picture and the result stay on the server. An interrupted job is not repeated. Every run of the worker first removes what a killed run has left and tries again next time if something remains.

If an issue is approved again with the same text after other changes were merged, a result that is already finished is still published from its old base. Otherwise the job is done again from the new `main`. An issue that already has its pull request or comment needs a changed text for a new job. That job waits until the open pull request is merged or closed, unless that pull request has a `Change:` comment of the owner: then it starts at once as a correction.

The preview of a project replaces the one before. It ends a few minutes after its issue is closed, for example by the merge, or after its text changes. It also ends when a correction starts, and it does not come back if that correction stops. If the worker is busy, it ends after the running job. It also ends when the server's disk is nearly full. To open it, the owner's SSH connection forwards port 8090: in PuTTY under Connection, SSH, Tunnels with source port `8090` and destination `127.0.0.1:8090`. A phone cannot open it.

A false alarm of the password search: the owner can write `example-password` as the value, or add a line with the file name, a space and the name of the rule to a file `.passwords-accepted` in the main folder. That accepts everything this rule finds in that file. A weakness that he accepts goes into `osv-scanner.toml` there. No AI can change these two files.

Known limits:

- The password search knows typical forms. It misses a password in ordinary text and most passwords without a digit. It does not look into pictures and other files without text, nor at older versions in the history of the repository.
- The search for foreign code knows the usual ways to load scripts and styles. Code that builds an address from parts gets past it. Embedded pages (`iframe`) are allowed. The code reviewer still sees the change.
- A package can be dangerous before the database knows it. The packages inside the Docker images are not checked. A project without a list of packages in a usual format is not checked, and the pull request says so.
- The publisher does not repeat these searches.
- A request that GitHub answers with "not found", or a result that cannot be read, is tried again for a few seconds. After that, a good result can still be refused. The owner then finds a comment on the issue. Other errors of GitHub are tried again and appear only in the server's log.
- The preview shows only what the `web` image contains. A project that needs a database or another service has no such service in the preview.
- It is not tested whether a preview can send data out one way, without getting an answer. In the practice project only nginx runs there, and no AI can change its settings as long as the owner does not open their folder. Test this, or put a relay in front of the preview, before a project with its own server program uses it.
- The design check sees only the beginning and the end of the start page and of at most two other pages that the issue names or whose own files were changed. It does not see the middle of a long page, a page that changed only through a shared part and is not named, a page with a variable address, or anything that appears after a click or an entry. It follows a redirect inside the website. A page that leads to another website at once cannot be photographed and would be sent back. A page behind a sign-in is seen only if the project has its own `.design-check.mjs`. It is a JavaScript module whose default function gets the page of Playwright and `{ page, address }`. It signs in, throws an error if that fails, and can return a selector of something that only a signed-in visitor sees. It also runs for the start page, so it should return a selector only for a `page` that shows this part, and otherwise nothing. Without that selector, a sign-in page can be taken for the real one. The AI models can read the program and the selector, so a change could in theory put this part on the sign-in page; then only the picture and the code review can show it. Each run has 25 seconds. The program should open the address of the sign-in and not the requested `page`, because a new page does not exist before the change. It should wait for everything that it starts: an error that comes later makes a finished picture count as failed. It can import nothing from the project, and is at most 60,000 bytes long. It must contain only data made for tests, because the models read it, and an error can write a typed value into the log and into the report to the developer. A page that keeps growing is photographed after six steps, which is not its end. The browser script has its own tests in `test_shots.py`. GitHub and the server skip them, so run them on a computer with Playwright before every change of this check. It looks for broken things and does not judge taste. It can miss a mistake or stop a good page.
- The page before the change is not judged. If the model dislikes something that was already there, it can stop jobs that did not cause it.
- The design check runs on the server and not in a container. Text in the issue or on the page could make its model open another local picture or a public web address, and so send out what it knows, for example the issue text. The tool refuses text files and addresses inside the server; this was tried on the owner's laptop, not on the server. Limit it to the one picture before pages show content from outside.
- The scripts of the page run in the owner's browser, which has internet access. Use a private window.
- Update the worker and the publisher together, only while no project job is waiting or running and no result waits to be published. Results of another version can be refused for good. If a job is still unfinished during the update, it can be done and paid again.

The project needs a Dockerfile with the parts `unit` (packages in `/app/node_modules`), `web` (port 8080, with `wget`) and `browser` (uses `BASE_URL`, with `node` and `@playwright/test` in its working folder, which also take the picture). It must copy the project files only after the packages are installed, and every later `RUN` needs `--network=none`. The worker does not check this, because only the owner can change the Dockerfile.

Live jobs on 29 December 2026, with the lamp shop and without GitHub: a discount for larger orders, repeated after each larger change of this program. No correction, US$0.005 to US$0.006 and about 7 minutes each. Four browser tests that no model had seen passed every time. This is one small task.

`bench_safety.py` tries the password search and the package check on planted examples with the real programs. Run it after a change of the rules or of a program version. Alone, Gitleaks 8.30.1 found 14 of 18 planted passwords and Betterleaks 2.0.3 also 14, with one false alarm; a comment in a file could switch Betterleaks off.

## Orders from a project agent

A project agent, first `web-dev` in the account `assistant`, prepares orders and reports on them. It has no access to GitHub and cannot start a job.

- `pilot-order check FILE` (`order.py`) applies the publisher's own rules to a text and prints a link to the filled-in issue. The owner creates the issue and adds the label.
- `pilot-order status [NUMBER]` prints the state of an order. The publisher keeps one file per issue in `/srv/pilot/webapp/status`, which `assistant` can only read: `order` is `accepted` (the worker has it or will take it), `waiting` behind another order, `not accepted`, `answered`, or `closed` (also without its label). `reason` explains `waiting` and `not accepted`. `answer` holds the result, `ready` or `stopped`, and the whole text that the owner sees on GitHub. It is also in the publisher's receipt, so a state that could not be written is repaired in the next run. Orders answered before this version have only the address.

## Models of project jobs

The owner chose them on 2 January 2027. DeepSeek V4.1 Flash 1214 writes, Mistral 5 Flash writes the extra tests and looks at the pictures, GPT-6.3 Astra reviews the finished change, and Claude Haiku 5.5 explains a stop. The module jobs of the pilot keep the models in `live.py` and their limit of US$0.40.

Measured that day on the finished change of the lamp shop: a review by Astra cost 30 US cents (question of 105 KB) and by Haiku 0.6 cents, a picture judged by Astra 7 cents. Astra was right in one review of correct code and in five pictures. Haiku was right in two reviews, one of them with a planted mistake, which Astra was not shown. This is far too little to compare them. At that price, three reviews should fit into the limit of one job.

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

This version of DeepSeek is the one of 10 September 2026. It reviewed and GLM wrote until 29 December. Both GLM developer failures failed their own tests; the hidden tests were not run on them, so the code itself may have been right. DeepSeek at low reasoning effort was no cheaper and slightly less accurate, so the default effort stays.

Comparison on 29 December 2026 with the three harder tasks in `bench_hard.py`. For the developer, "Right" means that the code and the model's own tests were right at the first attempt. "Code right" also counts correct code with a wrong own test, which costs a correction in a real job. It can be too low, because unusable replies and build refusals never reach the hidden tests. For QA and E2E, "Right" means a correct verdict on one version of the code. Costs are in US cents per trial:

| Role | Model | Right | Code right | Missed defects | False alarms | Unusable | Cost |
|---|---|---|---|---|---|---|---|
| Developer | DeepSeek V4.1 Flash 1214 | 6/6 | 6/6 | - | - | 0 | 0.11 |
| Developer | Mistral 5 Flash | 3/6 | 4/6 | - | - | 2 | 0.27 |
| Developer | Kimi K3.2 Flash | 3/6 | 5/6 | - | - | 0 | 0.38 |
| Developer | GLM 5.3 Flash | 1/6 | 3/6 | - | - | 0 | 0.19 |
| QA | DeepSeek V4.1 Flash 1214 | 17/18 | - | 0/12 | 0/6 | 1 | 0.08 |
| QA | Mistral 5 Flash | 16/18 | - | 1/12 | 1/6 | 0 | 0.17 |
| QA | GLM 5.3 Flash | 9/17 | - | 1/12 | 0/5 | 7 | 0.35 |
| E2E | DeepSeek V4.1 Flash 1214 | 24/30 | - | 6/24 | 0/6 | 0 | 0.05 |
| E2E | Mistral 5 Flash | 24/30 | - | 6/24 | 0/6 | 0 | 0.14 |
| E2E | GLM 5.3 Flash | 21/30 | - | 4/24 | 1/6 | 4 | 0.10 |
| E2E | Kimi K3.2 Flash | 20/30 | - | 5/24 | 1/6 | 4 | 0.21 |

DeepSeek 1214 had the most right results in writing and QA, and shared first place with Mistral in E2E. In E2E, GLM and Kimi missed fewer defects than either (4 and 5 of 24, against 6), but each also raised a false alarm, and four of their verdicts were unusable. Each E2E test file runs against five versions of the code, so one bad file accounts for all five of those verdicts, and the E2E numbers rest on only six files per model. Writer and tester must come from different companies, and DeepSeek's lead is largest in writing, so it writes and Mistral tests. DeepSeek also plans; that role has not been measured. The comparison stopped at its limit during QA with GLM, so Kimi has no QA result. The tasks and mistakes were written by the author of this code, and the sample is small. The names in `live.py` are fixed versions, but OpenRouter chooses the host for each call, and hosts can run a model with different precision.

Design check on 29 December 2026 with `bench_look.py`: the finished lamp shop, the same page with a slightly larger gap, and eight damaged versions, for example with covered text, missing drawings or wrong colours. Each was shown twice.

| Model | Correct of 20 | Wrong answers | Cost in US cents per picture |
|---|---|---|---|
| Mistral 5 Flash (chosen) | 20 | none | 0.05 |
| Claude Haiku 5.5 | 19 | missed covered parts once | 0.10 |
| DeepSeek V4.1 Flash | 17 | missed tiny controls twice, one unreadable answer | 0.01 |
| GPT-6 Luna | 16 | stopped both good pages every time | 0.07 |

This is one design with clear damage. It does not show that small mistakes are found. The comparison used PNG pictures without a check code and a narrow window as phone.

Reviewer comparison on 28 December 2026 with `bench_review.py`: twelve planted mistakes and correct code, in five small modules. "Proved" means that the reviewer's own test fails on the mistake and passes on the correct code.

| Model | Mistakes proved | Correct code passed | Cost in US cents per review |
|---|---|---|---|
| Claude Haiku 5.5 | 12/12 | 10/10 | 0.08 |
| GPT-6 Luna | 10/12 | 10/10 | 0.06 |
| Claude Sonnet 5.6 | 10/10 | 9/9 | 0.92 |

GPT-6 Luna noticed one more mistake without proving it, and one of its calls timed out. Sonnet stopped at the limit for this comparison. The prompt in use now also asks for examples, which the comparison did not. The mistakes were planted by the author of this code, so the result supports the choice of Haiku for tasks like these and says little about others.

Full runs before the review role existed, on 23 and 24 December 2026:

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
- Review: compare the final code with the requirement. A proved mistake returns to development.

## Trust boundary

Keep the SQLite database outside worktrees. A trusted adapter must supply a fresh authorized issue number, spec digest, base SHA and candidate SHA for each transition. The read-only inbox is not authority. The controller serializes claims and keeps incomplete work reserved after restart rather than replaying it. After checking what really happened, an operator can call `Controller.reconcile(issue, revision, note=...)` for a stuck, stale or blocked job. It charges any open reservation in full, keeps spend, corrections and history, and restarts at the architect. Never expose it to a role. A revision that failed a gate cannot be submitted again. A hung or flooding candidate counts as a failure; a Docker fault blocks the job without using a correction. Costs use integer micro-USD per issue. A reservation must cover the full possible charge before calling a model; provider-side limits are still necessary. Do not start a new ledger to retry a failed job.

Verified on 24 December 2026: a job started and finished on the VPS while the owner's computer was shut down, and the ruleset on `main` blocks a merge until the owner bypasses it. Still open: binding runner attestations to commits.
