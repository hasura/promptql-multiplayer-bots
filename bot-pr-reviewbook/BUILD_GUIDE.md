# Review method

How to write a reviewbook for any pull request. `CONTENT_FORMAT.md` defines the fields; this file says what goes in them.

## Start from the actual pull request

- Review committed changes only. Do not describe local, planned or unpushed work as part of the PR. Record the head and base revisions. Check the head again before handing over; if it moved, refresh the affected steps and evidence instead of mixing revisions.
- Read the description, the code around each change, and the repository's own agent instructions (`CLAUDE.md`, `AGENTS.md` and similar). Check the stated purpose against the implementation. Do not invent a motivation the evidence does not support; if the reason is unclear, say so and ask.
- Keep distinct pull requests distinct, even when they implement one feature across several repositories. Each keeps its repository, number, revisions, purpose, coverage, checks, verdicts and link. Build one reviewbook per pull request, each in its own bot, and link them through `related`.

## Explain the why before the how

Every group and every step opens by answering:

1. What existing problem, missing capability or risk makes this change necessary? Say what goes wrong without it, not just what the new code is.
2. How does this change address it?
3. If it is setup, which later step uses it, and why does that step need it? Record this in `serves`.

A reader must not have to read a later step or its code to learn why a step exists. Repeat the context the step needs rather than relying on the purpose section. Keep it local: give this step's reason and how it connects to the overall goal, not the whole PR's motivation again.

For a feature, describe the capability being enabled; do not invent a previous bug. For a refactor, give the maintenance reason and the behaviour that must not change.

## Write plainly

- Write for a reviewer who has not seen the code. Use short sentences and everyday words; explain a technical term the first time it appears, or avoid it.
- Say each thing once, in the place a reader needs it. Do not repeat the same explanation in several sections; link to it instead.
- Organise for understanding rather than hiding detail. Collapse supporting material, but never drop it.

## Fit the structure to the pull request

- The purpose section comes first: what the PR should do, what it should not do, questions the description already answers, and points the reviewer should decide.
- Order changes the way a person understands them, not in file order. A small fix may be one step with no groups. Use groups only when they help. There is no fixed number of steps.
- Each step: the problem-first explanation; its files, with supporting test, documentation and generated files in the same step; and a verdict that closes it.
- Explain every block of code, including test and configuration blocks, as described in Explain the code below.
- Use diagrams wherever they make a flow, structure or before/after change easier to grasp, not as a quota. Use real file and function names, link boxes to the steps that implement them, and mark parts new, changed, removed or unchanged. Diagrams add to the changes; they never replace them. Every box and arrow can be commented on.
- End every step with a verdict: `approved`, or `changes` with each requested change listed. The summary states the conclusion and the evidence for it, including what was tested and what the tests do not prove. Each change says how sure you are (a proven bug, a question about intended behaviour, a suggestion), gives evidence, and points at the file and line. Draft a GitHub comment the reviewer can post; never post it yourself.

## Explain the code

Each block of code, meaning one step's lines in one file, gets three kinds of explanation. Together they let a reviewer understand a file without reading every line, and check the parts that matter.

### What this file does

- `summary`: one sentence, shown in bold. Say what the file is for, then what this PR changes in it. Example: "The HTTP client for one WhatsApp gateway connection; this PR makes `status()` also read the gateway's build tag from `/health`."
- `points`: a numbered list of what the change does, in the order a reader meets it. One fact per point, two short sentences at most. Name the functions, fields and values involved. Cover every change in the block, including imports and new types. Leave out anything the summary already said.
- Write the result, not the edit. Write "`status()` now sends `/status` and `/health` at the same time", not "updated `status()`". Write "a missing tag gives `null`", not "handles edge cases".
- A test file's summary says what it tests. Its points say what the PR changes about those tests and why.

### Items

An item is a note about one named piece of code, shown above its first line, or at the top of the diff when the code starts above it. Write one for every function, method, component, class, type, query or setting the block adds, changes or removes. Write one for any other definition whose purpose is not obvious from its name. Skip trivial declarations.

- `text`: what the item does and who uses it. One to three sentences. Say what it does in its current form, not what the PR did to it.
- A `changed` item also gets `before` and `now`. `before` describes the old behaviour; `now` describes the new behaviour and the reason, if the reason is not already given. Mention only what differs. Do not repeat `text`.
- A `removed` item points at old lines and gets `whyRemoved`. Say what replaces it, or why it is no longer needed. When a changed item replaces old lines, give their range in `oldStart` and `oldEnd` instead.
- Be concrete. Write "Returns `null` when `/health` answers without a version, and `undefined` when it does not answer", not "returns the version or a fallback value".
- Say each thing once. A detail that belongs to one item goes in that item, not also in the file points.

### How this is tested

Function, method, component, hook, query and GraphQL items get a `tests` list. An empty list says the review found no test that exercises the item, so give one only after looking. The page shows the list as a collapsed report grouped by `change`:

- `new`: tests this PR adds that exercise the item.
- `changed`: tests this PR edits. Give `before` (the old scenario and output), the current scenario and output, and `whatChanged`: one sentence on what the edit checks now and why the PR needed it. If the test was renamed, give `oldTitle`.
- `removed`: tests this PR deletes. Say what they checked, give the base line in `baseLine` and no `line`, and leave `result` unset.
- `relevant`: tests this PR does not touch that still exercise the item's changed behaviour. Give `why`. When the test file is not part of the PR, fetch it with `tools/fetch_pr.py --source PATH` so the title can be checked. Be strict: include a test only if it calls the item, directly or through one caller, and checks behaviour the PR changes. List nothing just because it is in the same file. Count the untouched tests you left out in `testsHidden`.

For every case:

- `scenario`: the setup and the call, with the real values. Example: "The limit is set to 4 bytes and `upload()` is called with 5 bytes."
- `output`: what the test expects the code to do or return, with the real values. Example: "`upload()` raises `TooLarge`; nothing is saved."
- `direct`: `false` when the test reaches the item through another function.
- `result`: `pass` or `fail` from the test run you recorded under `verification`, with `verification.revision` set to the head; `null` if that run did not include the test. Never guess a result.
- `test` is the test's exact title as declared in the file, and `line` is the line that declares it. A `removed` test gives `baseLine` instead of `line`, has no `result`, and uses the deleted path when the PR removes the whole file. A test you only edited is `changed`, never `relevant`; the assembler compares the test at both revisions.

## Account for every change

- Reconcile the complete changed-file list with GitHub: added, modified, deleted, renamed and copied files, tests, documentation, configuration, migrations, lockfiles, generated output, binaries, symlinks, submodules and mode changes.
- Every added and removed line belongs to exactly one step. Unchanged context may repeat and is marked as context.
- Old line numbers and text must match the base file; new ones must match the head file. A removed line has an old number and no new one; an added line the reverse. When GitHub omits a diff, compute it from the two file versions. An absent diff is never zero changes.
- A change without a text diff appears with a description of what changed and whether you could inspect it. If you could not, say so. Do not claim a complete review while anything is inaccessible.
- `tools/assemble.py` enforces these rules. Counting lines proves the review includes every change, not that every change is correct.

## Generated changes stay in scope

- Label genuinely generated files from reliable evidence: a generator header, repository configuration or build scripts. Do not guess from size or file name. Code written by an AI agent is not generated output.
- Keep generated changes in the reviewbook. They may be collapsed, but must remain readable in full.
- Verify them yourself: regenerate at the head and compare, or otherwise check them against their inputs, and look for unrelated changes or secrets. Record the generator, command and result.
- Use `verified` only with that evidence. Then the reviewer can usually check the inputs rather than read every generated line. Use `partly` or `unverified` otherwise, and say what remains.

## Evidence

- Review every change for correctness and interactions, not only what the tests cover. Look at callers, failure paths, security and privacy.
- Distinguish tests you ran, code you read, CI results and what the author reports. Record commands, revisions and raw output. A mocked test is not end-to-end proof.
- Report the pull request's checks and existing reviews as fetched: which checks ran and their results, or that none exist. A pending status with no checks does not mean anything is running. Read existing review comments, say which ones the reviewbook addresses, and do not repeat a point an earlier reviewer already raised without crediting it.
- State what remains unproved in each step's verdict and in the overall result.

## Before handing over

- `tools/assemble.py` passes.
- Open the reviewbook and check: navigation, the code is readable, files collapse and expand, complete-file views open, comments save on lines and diagram boxes, reviewed marks persist, and the layout works on a phone-width screen.
- Testing must not change the person's saved comments or post anything to a chat.
