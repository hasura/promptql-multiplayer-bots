# Acceptance and coverage

From `bot-pr-reviewbook/`:

```sh
python3 tests/make_sample.py
python3 -m unittest discover -s tests -v
python3 tools/assemble.py --snapshot sample/snapshot.json --authored sample/authored.json --out sample/content.json
```

## Automated

`tests/test_assemble.py` runs `tools/assemble.py` against the fictional sample and checks that it:

1. Passes the sample: 7 files, +29/−1, every changed line owned by exactly one step.
2. Labels steps A.1, B.1… with groups and 1, 2… without.
3. Fails when a line has no step, or more than one.
4. Fails when a displayed line differs from the real file, or a changed file is missing.
5. Requires a summary for each block, and requires each removed line of code, test or configuration, but not documentation, to be covered by a removed item or a changed item's old range.
6. Requires each step's problem-first `why`.
7. Keeps generated lines in the review and refuses `verified` without command and evidence.
8. Requires an entry for a binary or mode-only change and reports it when not reviewed.
9. Reads a renamed file's original under its old path.
10. Refuses `diagrams` and `reviewerNotes`, and `serves` links to unknown steps.
11. Rejects a step that shows no changes.
12. Numbers diff lines correctly.
13. Passes related pull request links through to the page.
14. Checks items: known kind and status, lines shown in the block, `before` and `now` for changed items, `whyRemoved` for removed ones; refuses `explanation` and `notes`.
15. Checks test cases: scenario and output present, the title found in the file at the right revision, new, changed and removed tests in changed files, `before` and `whatChanged` for changed tests, `why` for relevant ones, and results limited to pass, fail or null.
16. Passes summaries, points, items and test reports through to the page in content format 2.
17. Checks types: text fields must be text, line numbers must be whole numbers, and lists must be lists.
18. Checks each test against both revisions: a test counts only where it is declared, not in a comment or a longer title; a new test is absent at the base; a removed test is absent at the head; a renamed test file is read under its old path; `line` and `baseLine` point at the declaration; an edited test cannot be listed as relevant, nor an untouched one as changed, including edits in a bracketed body or a decorator; a test whose end cannot be told is warned about, not passed as unchanged; a test is recognised in a call split over two lines and in `test.each` tables, but not inside a block comment; a test whose declaration changes (`test` to `test.skip`) cannot be listed as new or removed; a C# attribute edit counts as a change; a test body whose brace opens on the next line is compared; a new or removed test must be the occurrence without an unchanged counterpart, so a surviving test with the same title in another suite cannot be cited; a repeated title is matched across revisions through the diff or needs a line number; `baseLine` on a new test and `line` on a removed test are refused; and a cited file missing from the snapshot is reported with the `--source` fix.
19. Requires new and removed items to cover an added or removed line, and changed items an added line or a removed one in their old range. Requires a `tests` list for tested kinds, ranges inside the file, and paired `oldStart` and `oldEnd`, and refuses an old range in an added file.
20. Accepts results only with a recorded log and `verification.revision` matching the head, and checks the shape of `verification` and `result.evidence`.
21. Requires each step's verdict: `changes` lists at least one change, `approved` lists none, a change's file and draft are text, its file exists at the head and its line lies within it, and `checked`, `result`, `limits` and `finding` are refused.
22. Gives blocks and items anchors built from step, path, side and name, so they do not move when blocks are reordered, keeps them to a bounded length, and refuses two items with the same name and side in one block.
23. Requires simple step ids that do not take a page anchor, text step titles, labels and reasons, explanations with text step and file, a summary for a file that is only renamed, at most one explanation per step and file, and no explanation for a change without a text diff.
24. Encodes file paths with spaces, `#` and `%` in GitHub links.
25. Reports malformed purpose, step, group, ownership and nonText entries as problems instead of raising, and checks the type of every purpose field.
26. Ignores test declarations and brackets inside block comments and triple-quoted strings that open after code, refuses a `baseLine` that pairs a test with a different occurrence than the diff does, and refuses an `oldTitle` rename when either declaration survives unchanged.
27. Counts only real test calls (with modifiers such as `.skip`) as declarations, not other methods or lines inside multi-line backtick strings; warns about `do ... end` tests instead of comparing their first line; compares a `test.each(table)` whose title and body follow on the next line; refuses pairing a new duplicate with a surviving test of the same title; checks the shapes and types of generated and non-text entries and of `kinds`; accepts `Run` only on Go's `t`, `b` and `s`; and keeps comparing a Python test past an unindented comment line.
28. `app/reviewbook_actions.py` keeps each reviewed mark's full key and revision, gives marks from an earlier interface the old state's head, and refuses an overlong key rather than cutting it.

## Manual

Build the interface with the sample content and check, at desktop and phone widths:

1. Purpose, groups, steps and the file ledger render; every changed line appears once.
2. Step text opens with the problem; Needed by and Builds on links work.
3. Each file shows its bold summary and numbered points. Item notes appear above the first shown line of their code; changed items show Before this PR, then Now; removed items show why. The test report opens and closes and shows its groups and results; an empty report says no test exercises the item.
4. Mark reviewed and + Comment work on file explanations and item notes, and the file title bar stays at the top while its code scrolls.
5. Each step ends with its verdict: Approved, or Changes requested with numbered changes, file links and a suggested GitHub comment marked not posted. + Comment works on the verdict.
6. The arrow in a file's title bar collapses and expands it. Test, generated and documentation files start collapsed. Mark file reviewed at a file's end collapses it (only this step's part when the file appears in several steps, as `src/upload.py` does), shows Reviewed in its title bar and moves keyboard focus to the file's arrow; jumping to a line in a collapsed file opens it and lands below the title bar.
7. The generated file shows its verification and its lines; the binary change is flagged not reviewed.
8. A renamed file's complete-file view switches between the PR and original versions.
9. The + on a code line opens a comment box under that line.
10. Navigation highlights the current step and shows reviewed and comment counts.
11. Mark reviewed, theme, resolve, reopen and delete work and persist.
12. Send posts one message to the bot listing each comment with its code and revision.
13. A comment on a file explanation or item note made before the PR head changed shows Made on an earlier version. After the PR head changes, marks from the earlier revision show as not reviewed, with a notice and Mark reviewed again; changing the theme does not make them current.

Use a test bot for step 12 so a real review is not disturbed.

## Not claimed

The automated tests cover the assembler, not the interface or GitHub. Fetching from GitHub and sending comments need a live connection and are checked manually. The fictional sample has not been run against a real repository.
