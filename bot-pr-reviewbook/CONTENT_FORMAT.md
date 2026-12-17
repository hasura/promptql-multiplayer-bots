# Content format

The bot writes one JSON file, `authored.json`. `tools/assemble.py` combines it with the pull request fetched by `tools/fetch_pr.py`, checks it, and produces the content the interface displays. The code itself always comes from GitHub; `authored.json` only says which step owns which lines and explains them.

`sample/authored.json` is a complete working example for a fictional pull request.

## Top level

| Field | Required | Meaning |
|---|---|---|
| `headline` | no | Page title. A plain statement of what the PR achieves. Defaults to the PR title. |
| `dek` | no | One or two sentences under the title. |
| `related` | no | Links to related pull requests or their reviewbooks: `[{"label": "Backend PR", "url": "https://..."}]`. Shown under the title. |
| `purpose` | yes | The opening section (below). |
| `groups` | no | Groups of steps. Omit for a small PR; steps are then numbered 1, 2, 3. |
| `steps` | yes | At least one step. |
| `ownership` | yes | Which step owns each changed line. |
| `explanations` | yes | What each block of code does, its items, and how each item is tested. |
| `generated` | no | Generated files and how they were verified. |
| `nonText` | when needed | Every change without a text diff. |
| `kinds` | no | Override a file's inferred kind: `{"path": "Code"}`. Kinds are Code, Test, Documentation, Configuration and Lockfile; any other value is refused. Test, documentation, lockfile, generated and non-text files start collapsed in their step; the reader opens them with the arrow in the file's title bar. |
| `result` | yes | The overall review result. |
| `verification` | when results are given | What was run, the revision it ran on, and raw output. Required when any test case reports `pass` or `fail`. |

## purpose

```json
{
  "heading": "What the PR should do, in one line",
  "summary": ["The problem, then what this PR does about it."],
  "should": ["Behaviour the PR must deliver."],
  "shouldNot": ["Things it deliberately does not do."],
  "quote": "A short exact quotation from the PR description.",
  "answered": [{"q": "A question a reviewer might ask", "a": "How the description answers it"}]
}
```

`heading` (text) and `summary` (a list of text) are required. `should` and `shouldNot` are lists of text, `quote` is text, and `answered` is a list of `{"q": ..., "a": ...}` with both as text. The complete PR description is shown automatically. A reviewbook has no diagrams or reviewer notes: `reviewerNotes`, and `diagrams` on the purpose, a group or a step, are refused.

## groups

```json
{"id": "A", "title": "Short title", "why": "The problem this group solves.", "uses": ["B"]}
```

Labels are A, B, C… in order unless `label` is given. `uses` lists groups this one builds on.

## steps

```json
{
  "id": "reject",
  "group": "B",
  "title": "Refuse an attachment over the limit before saving it",
  "why": "Problem first, then what this step changes. Setup steps name the step they serve.",
  "serves": ["other-step-id"],
  "verdict": {
    "status": "changes",
    "summary": "What the review concluded about this step, in one or two sentences.",
    "changes": [
      {"title": "Check the declared size before reading the body", "body": "Why, and what to change.",
       "draft": "Suggested GitHub comment", "file": "src/upload.py", "line": 9}
    ]
  }
}
```

`id`, `title`, `why` and `verdict` are required. An `id` is 1 to 80 letters, digits, `-`, `_` or `.`, starting with a letter or digit. `scope`, `ledger`, `review-result` and `verification`, and ids starting with `verdict-`, `group-`, `block-`, `code-`, `cmt-` or `review-map`, are reserved for the page. `title` and `why` are text. `label` overrides the automatic label. Labels are `A.1`, `A.2`… within a group, or `1`, `2`… without groups.

The verdict closes the step:

| Field | Required | Meaning |
|---|---|---|
| `status` | yes | `approved` or `changes`. |
| `summary` | yes | The conclusion and the evidence behind it. |
| `changes` | for `changes` | The changes requested, in order. At least one when `status` is `changes`; none when it is `approved`. |

Each change has a `title` and `body`, and optionally, all as text, `draft` (a GitHub comment the reviewer can post), `file`, and `line` (a line number in the PR version of `file`; it needs `file`). `file` must exist at the head: a file this PR deletes is refused. A `line` must lie within the file, so a file the PR does not change must be fetched with `tools/fetch_pr.py --source PATH`. The page numbers the changes, links each to its file and shows the draft marked "not posted". The fields `checked`, `result`, `limits` and `finding` are refused.

## ownership

Each entry gives a step lines in one file:

```json
{"file": "src/upload.py", "step": "reject"}
{"file": "src/upload.py", "step": "result-size", "new": [[12, 12]], "old": [[8, 8]]}
{"pattern": "migrations/*.sql", "step": "schema"}
```

An entry without `new` or `old` claims every remaining changed line in the file. An entry with ranges claims those added (`new`, PR file numbers) or removed (`old`, original file numbers) lines and takes precedence. Every added and removed line must end up with exactly one step. Use `pattern` (shell-style) for many similar files.

## explanations

One per step and file that the step owns. `BUILD_GUIDE.md` says how to write each field.

```json
{
  "step": "reject",
  "file": "src/upload.py",
  "summary": "What the file is for; what this PR changes in it.",
  "points": ["One fact about the change per point."],
  "items": [
    {
      "start": 7, "end": 11,
      "kind": "function", "name": "upload", "status": "changed",
      "text": "What it does and who uses it.",
      "before": "How it behaved before this PR.",
      "now": "How it behaves now.",
      "oldStart": 6, "oldEnd": 8,
      "tests": [
        {"change": "new", "test": "test_rejects_upload_over_limit", "file": "tests/test_upload.py", "line": 8,
         "direct": true, "result": "pass",
         "scenario": "The setup and the call, with real values.", "output": "What the test expects."}
      ],
      "testsHidden": 0
    }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `summary` | yes | One sentence, shown in bold. Generated files may omit it; their `points` are still shown. |
| `points` | no | Numbered list under the summary. |
| `items` | no | Notes on named pieces of code, each shown above the first line of the code that the block displays: where the code starts, or the top of the diff when it starts above. |

Item fields:

| Field | Required | Meaning |
|---|---|---|
| `start`, `end` | yes | The item's lines: new lines for `new` and `changed`, old lines for `removed`. Both lie within the file, and at least one is shown in this block. A `new` item covers at least one added line and a `removed` item at least one removed line; a `changed` item covers an added line or has `oldStart`–`oldEnd` covering a removed one. |
| `kind` | yes | `function`, `method`, `component`, `hook`, `class`, `constant`, `variable`, `type`, `test`, `sql`, `graphql`, `setting` or `other`. |
| `name` | yes | The name as written in the code. It identifies the item for comments and reviewed marks, so two items in one block cannot share a name and side. |
| `status` | yes | `new`, `changed` or `removed`. |
| `text` | yes | What it does. |
| `before`, `now` | for `changed` | Old and new behaviour. |
| `oldStart`, `oldEnd` | no | For `changed`: the old lines it replaces. Give both or neither. Not allowed in a file this PR adds. |
| `whyRemoved` | for `removed` | Why it goes. |
| `tests` | for tested kinds | The test report (below). Required for `function`, `method`, `component`, `hook`, `sql` and `graphql` items: an empty list means the review found no test that exercises the item, and the page says so. Optional for other kinds, such as settings and classes: give it when tests check the item, and omit it otherwise. |
| `testsHidden` | no | Untouched tests left out because they do not check the changed behaviour. |

Test case fields:

| Field | Required | Meaning |
|---|---|---|
| `change` | yes | `new`, `changed`, `removed` or `relevant`. |
| `test` | yes | The exact title, as declared in the test file (see below). |
| `file` | yes | The test file, by its path in the PR's file list: the path at the head, or the deleted path when the PR removes the whole file. For `new`, `changed` and `removed` it must be a file this PR changes. A `relevant` test in a file the PR does not change must be fetched with `tools/fetch_pr.py --source PATH`. |
| `line`, `baseLine` | no | The line that declares the test at the head and at the base (`oldTitle` for `baseLine`). Required at a revision where the title is declared more than once. A `new` test has no `baseLine` and a `removed` test has no `line`. |
| `scenario`, `output` | yes | Setup and call; what the test expects. For `removed`, what it used to check. |
| `before` | for `changed` | `{"scenario": "...", "output": "..."}` before the PR. |
| `whatChanged` | for `changed` | One sentence. |
| `oldTitle` | no | For `changed`: the title before a rename. |
| `why` | for `relevant` | Why the untouched test matters to this change. |
| `direct` | no | `false` when the test reaches the item through another function. |
| `result` | no | `pass`, `fail` or `null`. Not set for `removed`. |

A test counts as present only on a line that declares it: `def`, `func`, `fn`, `fun`, `function`, `void` or `class` followed by its exact name, or `it`, `test`, `describe`, `context`, `specify`, `scenario`, `example`, `suite`, `bench` or `t.Run` (also `b.Run` and a testify suite's `s.Run`) called with its exact title in quotes. The test function may sit on `RSpec`, `Deno`, `tap`, `t` or `test` and carry modifiers such as `.skip`, `.only`, `.todo`, `.concurrent`, `.each` or `.describe`; any other method, such as `pattern.test(...)` or `test.setTimeout(...)`, is not a test. A comment, a line inside a multi-line string or a longer title that contains it does not count. A test written as a `do ... end` block (Ruby, Elixir) is warned about rather than compared, because its end cannot be told.

Each kind of test must match both revisions. A renamed test file is read under its old path at the base.

| `change` | At the head | At the base |
|---|---|---|
| `new` | `test` is present | `test` is absent |
| `changed` | `test` is present | `oldTitle` (or `test`) is present |
| `removed` | `test` is absent | `test` is present |
| `relevant` | `test` is present | `test` is present |

A `new` test's declaration must not be an unchanged line of the base, and a `removed` test's must not be an unchanged line of the head, so citing a surviving test with the same title in another suite is refused. When a title is declared more than once at the base, a `changed` or `relevant` test is matched to its base occurrence through the diff; give `baseLine` if that fails. A title split from its call (`test(` on one line, the quoted title on the next) counts, with the call's line as the declaration, and so does a table-driven test, `test.each(table)('title', ...)` or ``test.each`table`('title', ...)``, whose table is compared as part of the test. Nothing inside a `/* ... */` comment or a triple-quoted string counts, wherever the comment or string opens, and brackets there do not end a test. A `baseLine` must agree with the diff: when the head declaration is an unchanged line of the base, `baseLine` must be that line. A rename must be real: the head declaration must not be an unchanged line of the base, and the `oldTitle` declaration must not be an unchanged line of the head. A `new` or `removed` test is refused while its title is declared as often at the other revision, since an edited declaration such as `test` becoming `test.skip` is a changed test.

For `changed` and `relevant`, the whole test is also compared: its decorators or attributes (`@...`, `#[...]` or C# `[...]`), its declaration, and its body (the deeper-indented lines after a declaration ending in `:`, or everything up to where its brackets close, including a `{` body that opens on the next line). A `changed` test must differ between the revisions; a `relevant` test must be identical. When the end of a test cannot be told, such as a Ruby `do ... end` block, the assembler warns that the comparison was not made.

Every block needs a summary except generated files, which show their verification instead. A file that is only renamed needs one too. Every removed line in code, test and configuration files, other than blank lines, comments, imports and closing brackets, must fall inside a `removed` item or a `changed` item's `oldStart`–`oldEnd`. The fields `explanation` and `notes` are refused; use `summary`, `points` and `items`. There is at most one explanation per step and file, and every explanation must match a text block: a change without a text diff is described in its `nonText` entry instead.

## generated

```json
{
  "file": "src/generated/api_types.py",
  "status": "verified",
  "source": "How you know it is generated, such as its header.",
  "generator": "api-gen",
  "command": "api-gen openapi.yaml -o src/generated/api_types.py",
  "evidence": "What you did to verify it and what you found."
}
```

`status` is `verified`, `partly` or `unverified`. `verified` requires `command` and `evidence`. Use `pattern` instead of `file` for many files. Generated files still need ownership entries; their lines stay in the review.

## nonText

Every changed file without a text diff (binary, symlink, submodule, mode-only):

```json
{"file": "docs/diagram.png", "kind": "binary", "step": "docs", "summary": "What changed.", "reviewed": false, "evidence": "How it was checked, if it was."}
```

`summary` is required text, `reviewed` is true or false, and `evidence` is text.

## result and verification

```json
"result": {
  "headline": "One sentence: the overall conclusion.",
  "body": ["Supporting paragraphs."],
  "evidence": [{"value": "12 / 12", "label": "tests passed"}],
  "limits": "What the review did not prove."
},
"verification": {
  "revision": "full or abbreviated (7+ characters) commit the tests ran on",
  "summary": ["Commands and environment."],
  "logs": [{"title": "pytest · 12 passed", "text": "raw output"}]
}
```

`summary` is a list of text, each log has a `title` and `text`, and `revision` is a commit hash of 7 to 40 lowercase hex characters. When any test case reports `pass` or `fail`, `verification.logs` must hold at least one log with text, and `verification.revision` must be the PR's head. If the tests ran on another commit, rerun them at the head or set the results to `null`.

## Artifacts on the bot

| Artifact | Written by | Holds |
|---|---|---|
| `reviewbook_content` | `tools/assemble.py --upload` | Everything the page shows |
| `reviewbook_state` | `app/reviewbook_actions.py` | Theme and reviewed marks, with the revision they were marked on. Keys are a step id, `scope`, `file:<block>` for a file explanation, `item:<block>:<item>` for an item note, or `done:<block>` for a whole file marked reviewed. Each value is the head revision the mark was made on; a mark from an earlier revision shows as not reviewed until it is made again |
| `reviewbook_comments` | `app/reviewbook_actions.py` | Comments: anchor, text, status, and for code lines the file, side, line numbers, exact code and revision |
| `reviewbook` | `app/reviewbook.run.json` | The interface |

Comment anchors: a step id, `verdict-<step>`, `scope`, `ledger`, `review-result`, `verification`, `code-<file>-R<new line>` or `-L<old line>`, `file-<block>` for a file's explanation, and `item-<block>:<item>` for an item.

`<block>` is `<step id>:<path>` with the path percent-encoded, or `h-` and a SHA-1 hash of that when it is longer than 300 characters. `<item>` is `new:` or `old:` (for a `removed` item) and the item's percent-encoded name, or a hash of the name when it is longer than 200 characters. Both depend only on what the step, file and item are, so comments and reviewed marks stay attached when blocks are added, removed or reordered.
