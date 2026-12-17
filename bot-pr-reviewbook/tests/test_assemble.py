"""Tests for tools/assemble.py, using the fictional sample pull request.

Run from bot-pr-reviewbook/:  python3 -m unittest discover -s tests -v
"""
import copy
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import assemble  # noqa: E402


def load(name):
    with open(os.path.join(ROOT, "sample", name)) as fh:
        return json.load(fh)


class AssembleTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = load("snapshot.json")
        self.authored = load("authored.json")

    def run_assemble(self, snapshot=None, authored=None):
        return assemble.assemble(snapshot or self.snapshot, authored or self.authored, "00000000-0000-0000-0000-000000000000")

    def assertProblem(self, problems, fragment):
        self.assertTrue(any(fragment in p for p in problems), f"expected a problem containing {fragment!r}, got {problems}")

    def test_sample_passes_and_every_line_is_owned_once(self):
        content, report, problems = self.run_assemble()
        self.assertEqual(problems, [])
        self.assertEqual(content["coverage"]["files"], 7)
        self.assertEqual((content["coverage"]["add"], content["coverage"]["del"]), (29, 1))
        for f in self.snapshot["files"]:
            keys = [k for o in report["ownership"] if o["file"] == f["filename"] for k in o["keys"]]
            self.assertEqual(len(keys), len(set(keys)))
            if not f.get("binary"):
                self.assertEqual(len(keys), f["additions"] + f["deletions"])

    def test_labels_follow_groups(self):
        content, _, _ = self.run_assemble()
        self.assertEqual([s["label"] for s in content["steps"]], ["A.1", "B.1", "B.2", "C.1"])
        self.assertEqual([g["label"] for g in content["groups"]], ["A", "B", "C"])

    def test_steps_without_groups_are_numbered(self):
        authored = copy.deepcopy(self.authored)
        authored["groups"] = []
        for s in authored["steps"]:
            s.pop("group")
        content, _, problems = self.run_assemble(authored=authored)
        self.assertEqual(problems, [])
        self.assertEqual([s["label"] for s in content["steps"]], ["1", "2", "3", "4"])

    def test_unowned_line_fails(self):
        authored = copy.deepcopy(self.authored)
        authored["ownership"] = [e for e in authored["ownership"] if e["file"] != "src/config.py"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "src/config.py: new line 6 is not owned")

    def test_double_owned_line_fails(self):
        authored = copy.deepcopy(self.authored)
        authored["ownership"].append({"file": "src/upload.py", "step": "setting", "new": [[12, 12]]})
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "owned by more than one step")

    def test_wrong_line_text_fails(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["head_source"]["src/config.py"] = snapshot["head_source"]["src/config.py"].replace("max_upload_bytes", "max_bytes")
        _, _, problems = self.run_assemble(snapshot=snapshot)
        self.assertProblem(problems, "does not match the head file")

    def test_missing_file_fails(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["files"] = [f for f in snapshot["files"] if f["filename"] != "src/errors.py"]
        _, _, problems = self.run_assemble(snapshot=snapshot)
        self.assertProblem(problems, "GitHub reports 7 changed files but the snapshot lists 6")

    def explanation(self, authored, step, path):
        return next(e for e in authored["explanations"] if e["step"] == step and e["file"] == path)

    def first_test(self, authored):
        return self.explanation(authored, "reject", "src/upload.py")["items"][0]["tests"][0]

    def test_removed_line_needs_an_item(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "result-size", "src/upload.py")["items"][0]
        del item["oldStart"], item["oldEnd"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "removed line 8")

    def test_removed_item_explains_a_removed_line(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "result-size", "src/upload.py")["items"] = [
            {"start": 8, "end": 8, "kind": "other", "name": "old return", "status": "removed",
             "text": "Returned only the path.", "whyRemoved": "Replaced by a result that also gives the size."}]
        content, _, problems = self.run_assemble(authored=authored)
        self.assertEqual(problems, [])
        block = next(b for s in content["steps"] if s["id"] == "result-size" for b in s["blocks"] if b["file"] == "src/upload.py")
        self.assertEqual(block["items"][0]["side"], "old")

    def test_changed_item_needs_before_and_now(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "reject", "src/upload.py")["items"][0]["now"] = ""
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a changed item needs before and now")

    def test_removed_item_needs_why(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "result-size", "src/upload.py")["items"] = [
            {"start": 8, "end": 8, "kind": "other", "name": "old return", "status": "removed", "text": "Returned only the path."}]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a removed item needs whyRemoved")

    def test_item_must_point_at_shown_lines(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "result-size", "src/upload.py")["items"][0]
        item["start"], item["end"] = 2, 3
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "new lines 2-3 are not shown in this block")

    def test_item_range_must_exist_in_the_file(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "reject", "src/upload.py")["items"][0]
        item["end"] = 40
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "new line 40 is past the end of the head file")

    def test_item_needs_a_known_kind_and_status(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "reject", "src/upload.py")["items"][0]
        item["kind"], item["status"] = "widget", "edited"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "kind must be one of")
        self.assertProblem(problems, "status must be one of")

    def test_old_explanation_fields_are_refused(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "reject", "src/errors.py")["explanation"] = "Old style."
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "use summary, points and items")

    def test_items_and_tests_reach_the_content(self):
        content, _, problems = self.run_assemble()
        self.assertEqual(problems, [])
        self.assertEqual(content["format"], 2)
        block = next(b for s in content["steps"] if s["id"] == "reject" for b in s["blocks"] if b["file"] == "src/upload.py")
        self.assertTrue(block["summary"])
        self.assertEqual(len(block["points"]), 3)
        item = block["items"][0]
        self.assertEqual((item["name"], item["status"]), ("upload", "changed"))
        self.assertEqual(block["rows"][item["at"]].get("new"), item["start"])
        self.assertEqual([t["change"] for t in item["tests"]], ["new", "new"])
        self.assertEqual(item["testsHidden"], 0)

    def test_test_case_needs_scenario_and_output(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["output"] = ""
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "test 1: needs output")

    def test_test_title_must_be_in_the_file(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["test"] = "test_does_not_exist"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "'test_does_not_exist' is not declared in tests/test_upload.py at the head")

    def test_changed_test_needs_before_and_what_changed(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["change"] = "changed"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a changed test needs before.scenario and before.output")
        self.assertProblem(problems, "a changed test needs whatChanged")

    def test_relevant_test_needs_why(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["change"] = "relevant"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a relevant existing test needs why")

    def test_new_test_must_be_in_a_changed_file(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["file"] = "tests/test_storage.py"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a new test must be in a file this PR changes")

    def test_test_result_is_pass_fail_or_null(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["result"] = "ok"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "result must be pass, fail or null")

    def test_prose_must_be_text(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "reject", "src/upload.py")["items"][0]["text"] = 123
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "item 1 (upload): needs text as text")
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["scenario"] = ["not", "text"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "test 1: needs scenario as text")

    def test_malformed_items_are_reported_not_raised(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "reject", "src/errors.py")["items"] = {"start": 1}
        item = self.explanation(authored, "reject", "src/upload.py")["items"][0]
        item["status"], item["kind"] = ["changed"], {"a": 1}
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "src/errors.py in step reject: items must be a list")
        self.assertProblem(problems, "status must be one of")
        self.assertProblem(problems, "kind must be one of")

    def test_line_numbers_are_checked_strictly(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "result-size", "src/upload.py")["items"][0]
        del item["oldStart"]
        self.first_test(authored)["line"] = True
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "oldStart and oldEnd must both be line numbers")
        self.assertProblem(problems, "test 1: line must be a line number")

    def test_function_item_needs_a_test_list(self):
        authored = copy.deepcopy(self.authored)
        del self.explanation(authored, "reject", "src/upload.py")["items"][0]["tests"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a function item needs a tests list")

    def test_test_title_must_match_whole_words(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["test"] = "test_rejects_upload"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "'test_rejects_upload' is not declared in tests/test_upload.py at the head")

    def test_test_line_must_hold_the_title(self):
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["line"] = 14
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "line 14 of tests/test_upload.py is not where 'test_rejects_upload_over_limit' is declared (line 8)")

    def test_test_from_an_unfetched_file_is_refused(self):
        authored = copy.deepcopy(self.authored)
        t = self.first_test(authored)
        t.update(change="relevant", file="tests/test_storage.py", why="Calls upload().")
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "tests/test_storage.py at the head is not in the snapshot; fetch it with tools/fetch_pr.py --source")

    def test_test_change_must_match_both_revisions(self):
        authored = copy.deepcopy(self.authored)
        t = self.first_test(authored)
        t.update(change="relevant", why="Calls upload().")
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a relevant test must be in tests/test_upload.py at the base, and this PR adds that file")
        authored = copy.deepcopy(self.authored)
        self.first_test(authored)["change"] = "removed"
        self.first_test(authored)["result"] = None
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a removed test must be in tests/test_upload.py at the base")
        self.assertProblem(problems, "is still declared in tests/test_upload.py at the head, so it is not removed")

    def test_changed_test_in_a_renamed_file_links_its_old_path(self):
        ctx = {"head": {"tests/new.py": "def test_a():\n    assert f() == 2\n"},
               "base": {"tests/old.py": "def test_a():\n    assert f() == 1\n"},
               "status": {"tests/new.py": "renamed"}, "prev": {"tests/new.py": "tests/old.py"}, "results": []}
        case = {"change": "changed", "test": "test_a", "file": "tests/new.py", "line": 1, "baseLine": 1,
                "scenario": "Calls f().", "output": "2", "before": {"scenario": "Calls f().", "output": "1"},
                "whatChanged": "Expects the new value.", "result": "pass"}
        problems, out = assemble.check_test(case, "t", ctx)
        self.assertEqual(problems, [])
        self.assertEqual(out["baseFile"], "tests/old.py")

    def test_results_need_a_recorded_run_at_the_head(self):
        authored = copy.deepcopy(self.authored)
        del authored["verification"]["revision"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "test results need verification.revision")
        authored["verification"]["revision"] = "1111111"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "is not this PR's head")
        authored = copy.deepcopy(self.authored)
        authored["verification"]["logs"] = []
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "verification.logs records no test run")

    def test_explanations_have_stable_anchors(self):
        content, _, _ = self.run_assemble()
        block = next(b for s in content["steps"] if s["id"] == "reject" for b in s["blocks"] if b["file"] == "src/upload.py")
        self.assertEqual(block["anchor"], "reject:src%2Fupload.py")
        self.assertEqual(block["items"][0]["key"], "new:upload")
        authored = copy.deepcopy(self.authored)
        items = self.explanation(authored, "reject", "src/upload.py")["items"]
        items.append(copy.deepcopy(items[0]))
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "another item in this block has the same name and side")

    def test_removed_test_line_needs_a_note(self):
        snapshot = copy.deepcopy(self.snapshot)
        f = next(x for x in snapshot["files"] if x["filename"] == "tests/test_upload.py")
        f["status"] = "modified"
        head = snapshot["head_source"]["tests/test_upload.py"]
        snapshot["base_source"]["tests/test_upload.py"] = "assert old_behaviour()\n"
        f["patch"] = "@@ -1 +1,17 @@\n-assert old_behaviour()\n" + "\n".join("+" + l for l in head.split("\n")[:-1])
        f["deletions"] = 1
        snapshot["files"] = [x for x in snapshot["files"]]
        _, _, problems = self.run_assemble(snapshot=snapshot)
        self.assertProblem(problems, "tests/test_upload.py: removed line 1")

    def test_removed_documentation_line_needs_no_note(self):
        snapshot = copy.deepcopy(self.snapshot)
        f = next(x for x in snapshot["files"] if x["filename"] == "docs/limits.md")
        snapshot["base_source"]["docs/size-limits.md"] = "# Limits\n\nNotes can be up to 1 MB of text.\nOld line.\n"
        f["patch"] = f["patch"].replace("@@ -1,3 +1,6 @@", "@@ -1,4 +1,6 @@") + "\n-Old line."
        f["deletions"] = 1
        _, _, problems = self.run_assemble(snapshot=snapshot)
        self.assertEqual([p for p in problems if "removed line" in p], [])

    def test_code_needs_a_summary(self):
        authored = copy.deepcopy(self.authored)
        authored["explanations"] = [e for e in authored["explanations"] if e["file"] != "src/errors.py"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "src/errors.py in step reject: needs a summary")

    def test_step_needs_its_why(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][0]["why"] = ""
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "needs why as text")

    def test_step_needs_a_verdict(self):
        authored = copy.deepcopy(self.authored)
        del authored["steps"][0]["verdict"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step 'setting' needs a verdict")

    def test_changes_requested_lists_the_changes(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][1]["verdict"]["changes"] = []
        authored["steps"][0]["verdict"]["changes"] = [{"title": "t", "body": "b"}]
        authored["steps"][2]["verdict"]["status"] = "lgtm"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step 'reject' verdict: changes requested needs at least one change")
        self.assertProblem(problems, "step 'setting' verdict: an approved step lists no changes")
        self.assertProblem(problems, "step 'result-size' verdict: status must be one of")

    def test_old_step_fields_are_refused(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][0]["limits"] = "Old style."
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step 'setting': limits is not read; give the step a verdict instead")

    def test_verdicts_reach_the_content(self):
        content, _, problems = self.run_assemble()
        self.assertEqual(problems, [])
        verdicts = {s["id"]: s["verdict"] for s in content["steps"]}
        self.assertEqual(verdicts["setting"]["status"], "approved")
        self.assertEqual(verdicts["reject"]["status"], "changes")
        self.assertEqual(verdicts["reject"]["changes"][0]["line"], 9)
        self.assertNotIn("limits", content["steps"][0])

    def test_verified_generated_output_needs_evidence(self):
        authored = copy.deepcopy(self.authored)
        authored["generated"][0]["evidence"] = ""
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "'verified' generated output needs the command and the evidence")

    def test_generated_file_stays_in_the_review(self):
        content, _, _ = self.run_assemble()
        blocks = [b for s in content["steps"] for b in s["blocks"] if b["file"] == "src/generated/api_types.py"]
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["generated"]["status"], "verified")
        self.assertEqual(blocks[0]["add"], 1)

    def test_binary_change_needs_an_entry(self):
        authored = copy.deepcopy(self.authored)
        authored["nonText"] = []
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "docs/images/upload-limit.png: has no text diff")

    def test_mode_only_change_is_non_text(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["files"].append({"filename": "tools/run.sh", "status": "changed", "additions": 0, "deletions": 0, "changes": 0, "non_text": "mode"})
        snapshot["pr"]["changed_files"] += 1
        _, _, problems = self.run_assemble(snapshot=snapshot)
        self.assertProblem(problems, "tools/run.sh: has no text diff")
        authored = copy.deepcopy(self.authored)
        authored["nonText"].append({"file": "tools/run.sh", "kind": "mode", "step": "docs", "summary": "Made executable.", "reviewed": True, "evidence": "Mode 100644 to 100755."})
        content, _, problems = self.run_assemble(snapshot=snapshot, authored=authored)
        self.assertEqual(problems, [])
        self.assertEqual(content["coverage"]["files"], 8)

    def test_unreviewed_binary_is_reported(self):
        content, _, _ = self.run_assemble()
        self.assertEqual(content["coverage"]["notReviewed"], ["docs/images/upload-limit.png"])

    def test_rename_uses_the_old_path_for_the_original(self):
        content, _, problems = self.run_assemble()
        self.assertEqual(problems, [])
        self.assertIn("docs/size-limits.md", content["sourceBase"])
        ledger = {f["path"]: f for f in content["files"]}
        self.assertEqual(ledger["docs/limits.md"]["previous"], "docs/size-limits.md")

    def test_diagrams_and_reviewer_notes_are_refused(self):
        authored = copy.deepcopy(self.authored)
        authored["purpose"]["reviewerNotes"] = ["Weigh this."]
        authored["purpose"]["diagrams"] = []
        authored["groups"][0]["diagrams"] = []
        authored["steps"][0]["diagrams"] = []
        content, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "purpose.reviewerNotes is not read")
        self.assertProblem(problems, "purpose: diagrams are not read")
        self.assertProblem(problems, f"group {authored['groups'][0]['id']!r}: diagrams are not read")
        self.assertProblem(problems, f"step {authored['steps'][0]['id']!r}: diagrams are not read")
        content, _, _ = self.run_assemble()
        self.assertNotIn("diagrams", content["purpose"])
        self.assertNotIn("reviewerNotes", content["purpose"])
        self.assertTrue(all("diagrams" not in x for x in content["steps"] + content["groups"]))

    def test_serves_must_name_a_step(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][0]["serves"] = ["missing"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "serves unknown step 'missing'")

    def test_step_without_changes_fails(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"].append({"id": "empty", "group": "C", "title": "t", "why": "w",
                                   "verdict": {"status": "approved", "summary": "s"}})
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step 'empty' shows no changes")

    def test_related_links_reach_the_content(self):
        authored = copy.deepcopy(self.authored)
        authored["related"] = [{"label": "Backend PR", "url": "https://github.com/acme/api/pull/7"}]
        content, _, problems = self.run_assemble(authored=authored)
        self.assertEqual(problems, [])
        self.assertEqual(content["meta"]["related"], authored["related"])

    def test_parse_patch_numbers_lines(self):
        hunks = assemble.parse_patch("@@ -3,2 +3,3 @@\n a\n-b\n+c\n+d")
        rows = hunks[0]["rows"]
        self.assertEqual([(r["kind"], r["old"], r["new"]) for r in rows], [("context", 3, 3), ("del", 4, None), ("add", None, 4), ("add", None, 5)])

    # ------------------------------------------------------------------ review cycle 2
    def ctx(self, head, base, status="modified"):
        return {"head": head, "base": base, "status": {"t.py": status}, "prev": {}, "results": []}

    def case(self, change, **extra):
        c = {"change": change, "test": "test_a", "file": "t.py", "scenario": "Calls f().", "output": "1"}
        if change == "changed":
            c.update(before={"scenario": "Calls f().", "output": "0"}, whatChanged="Expects 1.")
        if change == "relevant":
            c["why"] = "Calls f()."
        c.update(extra)
        return c

    def test_a_test_counts_only_where_it_is_declared(self):
        commented = "# test_a was here\ndef test_b():\n    assert f() == 1\n"
        problems, _ = assemble.check_test(self.case("relevant"), "t", self.ctx({"t.py": commented}, {"t.py": commented}))
        self.assertProblem(problems, "'test_a' is not declared in t.py at the head")
        head = "def test_b():\n    assert f() == 1\n"
        base = "def test_a():\n    assert f() == 1\n\n# def test_a(): kept for reference\n"
        problems, _ = assemble.check_test(self.case("removed", result=None), "t", self.ctx({"t.py": base.replace("def test_a():\n    assert f() == 1\n\n", "") + head}, {"t.py": base}))
        self.assertEqual(problems, [])

    def test_quoted_titles_must_match_exactly(self):
        src = "it('rejects large files on retry', () => {\n  expect(f()).toBe(1)\n})\n"
        case = self.case("relevant", test="rejects large files")
        problems, _ = assemble.check_test(case, "t", self.ctx({"t.py": src}, {"t.py": src}))
        self.assertProblem(problems, "'rejects large files' is not declared in t.py at the head")
        case = self.case("relevant", test="rejects large files on retry", line=1, baseLine=1)
        problems, _ = assemble.check_test(case, "t", self.ctx({"t.py": src}, {"t.py": src}))
        self.assertEqual(problems, [])

    def test_edited_and_untouched_tests_cannot_swap_groups(self):
        base = "def test_a():\n    assert f() == 0\n\n\ndef test_b():\n    assert g() == 1\n"
        head = "def test_a():\n    assert f() == 1\n\n\ndef test_b():\n    assert g() == 1\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it: list it as changed, not relevant")
        problems, _ = assemble.check_test(self.case("changed", test="test_b"), "t", ctx)
        self.assertProblem(problems, "'test_b' is the same at the base and the head, so it is not changed")
        self.assertEqual(assemble.check_test(self.case("changed"), "t", ctx)[0], [])
        self.assertEqual(assemble.check_test(self.case("relevant", test="test_b"), "t", ctx)[0], [])

    def test_verification_is_normalised(self):
        authored = copy.deepcopy(self.authored)
        del authored["verification"]["summary"]
        content, _, problems = self.run_assemble(authored=authored)
        self.assertEqual(problems, [])
        self.assertEqual(content["verification"]["summary"], [])
        authored["verification"] = "ran the tests"
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "verification must be an object")
        authored["verification"] = {"summary": "x", "logs": [{"text": "no title"}], "revision": "HEAD"}
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "verification.summary must be a list of text")
        self.assertProblem(problems, "verification.logs must be a list of")
        self.assertProblem(problems, "verification.revision must be a commit hash")
        authored = copy.deepcopy(self.authored)
        authored["result"]["evidence"] = [{"value": 3}]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "result.evidence must be a list of")

    def test_removed_and_current_items_get_distinct_keys(self):
        self.assertNotEqual(assemble.item_key("old", "foo"), assemble.item_key("new", "old-foo"))
        self.assertEqual(assemble.item_key("new", "a b"), "new:a%20b")

    def test_long_anchors_are_bounded(self):
        path = "src/" + "é" * 200 + ".py"
        anchor = assemble.block_anchor("reject", path)
        self.assertLessEqual(len(anchor), assemble.MAX_ANCHOR)
        self.assertEqual(anchor, assemble.block_anchor("reject", path))
        self.assertNotEqual(anchor, assemble.block_anchor("reject", path + "x"))
        self.assertLessEqual(len(assemble.item_key("new", "n" * 500)), assemble.MAX_ITEM_KEY)
        self.assertEqual(assemble.block_anchor("reject", "src/upload.py"), "reject:src%2Fupload.py")

    def test_step_ids_are_simple(self):
        authored = json.loads(json.dumps(self.authored).replace('"setting"', '"has space"'))
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step ids must be unique, 1 to 80 characters")

    def test_added_file_has_no_old_range(self):
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "reject", "src/errors.py")["items"][0]
        item.update(status="changed", before="x", now="y", oldStart=1, oldEnd=2)
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "there is no base version of this file")

    def test_requested_change_points_at_real_head_code(self):
        authored = copy.deepcopy(self.authored)
        change = next(s for s in authored["steps"] if s["id"] == "reject")["verdict"]["changes"][0]
        change["line"] = 999
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "line 999 is past the end of src/upload.py at the head")
        change["file"], change["line"] = "src/elsewhere.py", 3
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "src/elsewhere.py at the head is not in the snapshot")
        snapshot = copy.deepcopy(self.snapshot)
        next(f for f in snapshot["files"] if f["filename"] == "src/upload.py")["status"] = "removed"
        change["file"], change["line"] = "src/upload.py", None
        _, _, problems = self.run_assemble(snapshot=snapshot, authored=authored)
        self.assertProblem(problems, "this PR deletes src/upload.py")

    def test_pure_rename_needs_a_summary(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["files"].append({"filename": "src/util2.py", "previous_filename": "src/util.py", "status": "renamed",
                                  "additions": 0, "deletions": 0, "changes": 0, "patch": ""})
        snapshot["pr"]["changed_files"] += 1
        snapshot["head_source"]["src/util2.py"] = "X = 1\n"
        snapshot["base_source"]["src/util.py"] = "X = 1\n"
        authored = copy.deepcopy(self.authored)
        authored["ownership"].append({"file": "src/util2.py", "step": "reject"})
        _, _, problems = self.run_assemble(snapshot=snapshot, authored=authored)
        self.assertProblem(problems, "src/util2.py in step reject: needs a summary")

    def test_github_links_encode_paths(self):
        weird = "src/my file #1 100%.py"
        snapshot = json.loads(json.dumps(self.snapshot).replace('"src/errors.py"', json.dumps(weird)))
        authored = json.loads(json.dumps(self.authored).replace('"src/errors.py"', json.dumps(weird)))
        content, _, problems = self.run_assemble(snapshot=snapshot, authored=authored)
        self.assertEqual(problems, [])
        url = next(f["url"] for f in content["files"] if f["path"] == weird)
        self.assertEqual(url, "https://github.com/acme/notes-service/blob/" + content["meta"]["head"]
                         + "/src/my%20file%20%231%20100%25.py")

    # ------------------------------------------------------------------ review cycle 3
    def test_edits_inside_a_bracketed_test_body_count(self):
        base = "it('adds', () => {\nexpect(f()).toBe(1)\n})\n"
        head = "it('adds', () => {\nexpect(f()).toBe(2)\n})\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="adds"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")
        self.assertEqual(assemble.check_test(self.case("changed", test="adds"), "t", ctx)[0], [])

    def test_decorator_edits_count(self):
        base = "@pytest.mark.parametrize('n', [1, 2])\ndef test_a(n):\n    assert f(n)\n"
        head = "@pytest.mark.parametrize('n', [1, 3])\ndef test_a(n):\n    assert f(n)\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")

    def test_unclear_test_end_is_a_warning_not_proof(self):
        src = "it 'adds' do\n  expect(f).to eq(1)\nend\n"
        ctx = self.ctx({"t.py": src}, {"t.py": src})
        problems, _ = assemble.check_test(self.case("changed", test="adds"), "t", ctx)
        self.assertEqual(problems, [])
        self.assertTrue(any("cannot tell where 'adds' ends" in w for w in ctx["warnings"]))

    def test_repeated_titles_in_separate_suites(self):
        one = "describe('a', () => {\n  it('returns null', () => {\n    expect(a()).toBe(null)\n  })\n})\n"
        two = one + "describe('b', () => {\n  it('returns null', () => {\n    expect(b()).toBe(null)\n  })\n})\n"
        new = self.case("new", test="returns null", line=7)
        self.assertEqual(assemble.check_test(new, "t", self.ctx({"t.py": two}, {"t.py": one}))[0], [])
        problems, _ = assemble.check_test(self.case("new", test="returns null", line=2), "t",
                                          self.ctx({"t.py": one}, {"t.py": one}))
        self.assertProblem(problems, "is already declared in t.py at the base, so it is not new")
        problems, _ = assemble.check_test(self.case("relevant", test="returns null"), "t",
                                          self.ctx({"t.py": two}, {"t.py": two}))
        self.assertProblem(problems, "is declared 2 times in t.py at the head (lines 2, 7); give line to say which")

    def test_line_fields_only_where_the_test_exists(self):
        head = "def test_a():\n    assert f() == 1\n"
        problems, _ = assemble.check_test(self.case("new", baseLine=9999), "t", self.ctx({"t.py": head}, {"t.py": ""}))
        self.assertProblem(problems, "a new test has no baseLine")
        problems, _ = assemble.check_test(self.case("removed", line=9999, result=None), "t",
                                          self.ctx({"t.py": ""}, {"t.py": head}))
        self.assertProblem(problems, "a removed test has no line")

    def test_step_ids_cannot_take_page_anchors(self):
        for bad in ("verdict-reject", "scope", "group-a"):
            authored = json.loads(json.dumps(self.authored).replace('"setting"', json.dumps(bad)))
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, f"step id {bad!r} is reserved")

    def test_explanations_are_never_silently_dropped(self):
        authored = copy.deepcopy(self.authored)
        authored["explanations"].append(copy.deepcopy(self.explanation(authored, "reject", "src/upload.py")))
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "more than one explanation for src/upload.py in step reject")
        authored = copy.deepcopy(self.authored)
        authored["explanations"].append({"step": "docs", "file": "docs/images/upload-limit.png", "summary": "A picture."})
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "has no text diff, so it has no code to explain")

    def test_step_prose_must_be_text(self):
        for value in ({"text": "x"}, None):
            authored = copy.deepcopy(self.authored)
            authored["steps"][0]["why"] = value
            authored["steps"][0]["title"] = value
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, "needs why as text")
            self.assertProblem(problems, "needs title as text")

    # ------------------------------------------------------------------ review cycle 4
    def test_brace_on_the_next_line_is_part_of_the_test(self):
        base = "public void TestUpload()\n{\n    Assert.Equal(1, F());\n}\n"
        head = "public void TestUpload()\n{\n    Assert.Equal(2, F());\n}\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="TestUpload"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")
        self.assertEqual(assemble.check_test(self.case("changed", test="TestUpload"), "t", ctx)[0], [])

    def test_new_or_removed_test_must_be_the_unmatched_occurrence(self):
        a = "describe('a', () => {\n  it('returns null', () => {\n    expect(a()).toBe(null)\n  })\n})\n"
        b = "describe('b', () => {\n  it('returns null', () => {\n    expect(b()).toBe(null)\n  })\n})\n"
        ctx = self.ctx({"t.py": a + b}, {"t.py": a})
        problems, _ = assemble.check_test(self.case("new", test="returns null", line=2), "t", ctx)
        self.assertProblem(problems, "is already declared in t.py at the base, so it is not new: line 2 is unchanged at line 2")
        self.assertEqual(assemble.check_test(self.case("new", test="returns null", line=7), "t", ctx)[0], [])
        ctx = self.ctx({"t.py": a}, {"t.py": a + b})
        problems, _ = assemble.check_test(self.case("removed", test="returns null", baseLine=2, result=None), "t", ctx)
        self.assertProblem(problems, "is still declared in t.py at the head, so it is not removed")
        self.assertEqual(assemble.check_test(self.case("removed", test="returns null", baseLine=7, result=None), "t", ctx)[0], [])

    def test_repeated_base_title_is_matched_through_the_diff(self):
        a = "describe('a', () => {\n  it('returns null', () => {\n    expect(a()).toBe(null)\n  })\n})\n"
        b = "describe('b', () => {\n  it('returns null', () => {\n    expect(b()).toBe(null)\n  })\n})\n"
        ctx = self.ctx({"t.py": a + b.replace("b()", "c()")}, {"t.py": a + b})
        self.assertEqual(assemble.check_test(self.case("relevant", test="returns null", line=2), "t", ctx)[0], [])
        problems, _ = assemble.check_test(self.case("relevant", test="returns null", line=7), "t", ctx)
        self.assertProblem(problems, "so this PR edits it: list it as changed, not relevant")

    def test_multiline_calls_count_and_block_comments_do_not(self):
        src = "test(\n  'adds one',\n  () => {\n    expect(f()).toBe(1)\n  },\n)\n"
        ctx = self.ctx({"t.py": src}, {"t.py": src})
        self.assertEqual(assemble.check_test(self.case("relevant", test="adds one", line=1), "t", ctx)[0], [])
        hidden = "/*\ntest('adds one', () => {\n  expect(f()).toBe(1)\n})\n*/\n"
        ctx = self.ctx({"t.py": hidden}, {"t.py": hidden})
        problems, _ = assemble.check_test(self.case("relevant", test="adds one"), "t", ctx)
        self.assertProblem(problems, "'adds one' is not declared in t.py at the head")

    def test_new_and_removed_items_cover_changed_lines(self):
        content, _, _ = self.run_assemble()
        block = next(b for s in content["steps"] if s["id"] == "reject" for b in s["blocks"] if b["file"] == "src/upload.py")
        context = next(r["new"] for r in block["rows"] if r.get("kind") == "context" and r.get("new"))
        authored = copy.deepcopy(self.authored)
        item = self.explanation(authored, "reject", "src/upload.py")["items"][0]
        item.update(status="new", start=context, end=context, tests=[])
        item.pop("before", None), item.pop("now", None), item.pop("oldStart", None), item.pop("oldEnd", None)
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "a new item must cover at least one added line")

    def test_verdict_file_and_draft_must_be_text(self):
        authored = copy.deepcopy(self.authored)
        change = next(s for s in authored["steps"] if s["id"] == "reject")["verdict"]["changes"][0]
        change.pop("line")
        change["file"], change["draft"] = ["src/upload.py"], {"text": "x"}
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "change 1: file and draft must be text")


    # ------------------------------------------------------------------ review cycle 5
    def test_a_skipped_test_is_changed_not_new_or_removed(self):
        base = "test('adds', () => {\n  expect(f()).toBe(1)\n})\n"
        head = "test.skip('adds', () => {\n  expect(f()).toBe(1)\n})\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("new", test="adds", line=1), "t", ctx)
        self.assertProblem(problems, "is already declared in t.py at the base, so it is not new")
        ctx = self.ctx({"t.py": base}, {"t.py": head})
        problems, _ = assemble.check_test(self.case("removed", test="adds", baseLine=1, result=None), "t", ctx)
        self.assertProblem(problems, "is still declared in t.py at the head, so it is not removed")
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        self.assertEqual(assemble.check_test(self.case("changed", test="adds"), "t", ctx)[0], [])

    def test_each_tables_are_declarations_and_their_edits_count(self):
        base = "test.each([[1, 2], [2, 3]])('adds one', (a, b) => {\n  expect(f(a)).toBe(b)\n})\n"
        head = "test.each([[1, 2], [5, 6]])('adds one', (a, b) => {\n  expect(f(a)).toBe(b)\n})\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="adds one"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it: list it as changed, not relevant")
        self.assertEqual(assemble.check_test(self.case("changed", test="adds one"), "t", ctx)[0], [])
        tagged = "test.each`\n  a | b\n  ${1} | ${2}\n`('adds one', ({a, b}) => {\n  expect(f(a)).toBe(b)\n})\n"
        ctx = self.ctx({"t.py": tagged}, {"t.py": tagged})
        self.assertEqual(assemble.check_test(self.case("relevant", test="adds one"), "t", ctx)[0], [])

    def test_attribute_edits_count(self):
        base = "[Fact]\npublic void TestUpload()\n{\n    Assert.Equal(1, F());\n}\n"
        head = "[Fact(Skip = \"flaky\")]\npublic void TestUpload()\n{\n    Assert.Equal(1, F());\n}\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="TestUpload"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")
        self.assertEqual(assemble.check_test(self.case("changed", test="TestUpload"), "t", ctx)[0], [])

    def test_step_label_must_be_text(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][0]["label"] = {"text": "1"}
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "label must be text")

    def test_explanation_step_and_file_must_be_text(self):
        authored = copy.deepcopy(self.authored)
        self.explanation(authored, "reject", "src/upload.py")["file"] = ["src/upload.py"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "each explanation needs step and file as text")


    def test_item_notes_sit_where_the_code_starts(self):
        content, _, _ = self.run_assemble()
        for step in content["steps"]:
            for block in step["blocks"]:
                for item in block.get("items", []):
                    row = block["rows"][item["at"]]
                    side = item["side"]
                    self.assertIsNotNone(row.get(side) if item.get("oldStart") is None else (row.get(side) or row.get("old")))
                    earlier = [r.get(side) for r in block["rows"][:item["at"]]]
                    self.assertFalse(any(v is not None and item["start"] <= v <= item["end"] for v in earlier))
        # A function that starts above the diff gets its note at the first row of it the diff shows.
        display = [{"kind": "hunk", "text": "@@"}, {"kind": "context", "old": 5, "new": 5, "text": "    a = 1"},
                   {"kind": "del", "old": 6, "new": None, "text": "    return a"},
                   {"kind": "add", "old": None, "new": 6, "text": "    return a + 1"}]
        base = [""] * 3 + ["def f():", "    x = 0", "    a = 1", "    return a"]
        head = base[:6] + ["    return a + 1"]
        raw = [{"kind": "function", "name": "f", "status": "changed", "start": 4, "end": 7, "text": "Adds one.",
                "before": "Returned a.", "now": "Returns a + 1.", "oldStart": 4, "oldEnd": 7, "tests": []}]
        problems = []
        items = assemble.build_items(raw, display, base, head, "s:f.py", "f.py", self.ctx({}, {}), problems)
        self.assertEqual(problems, [])
        self.assertEqual(items[0]["at"], 1)


    # ------------------------------------------------------------------ Astra review
    def test_declarations_skip_inline_block_comments_and_strings(self):
        js = "const x = 1; /*\ntest('adds', () => {\n  expect(f()).toBe(1)\n})\n*/\n"
        problems, _ = assemble.check_test(self.case("relevant", test="adds"), "t", self.ctx({"t.py": js}, {"t.py": js}))
        self.assertProblem(problems, "'adds' is not declared in t.py at the head")
        py = 'DOC = """\ndef test_a():\n    assert f() == 1\n"""\n'
        problems, _ = assemble.check_test(self.case("relevant"), "t", self.ctx({"t.py": py}, {"t.py": py}))
        self.assertProblem(problems, "'test_a' is not declared in t.py at the head")
        real = "x = 1  /* note */\ntest('adds', () => {\n  expect(f()).toBe(1)\n})\n"
        ctx = self.ctx({"t.py": real}, {"t.py": real})
        self.assertEqual(assemble.check_test(self.case("relevant", test="adds"), "t", ctx)[0], [])

    def test_brackets_in_comments_do_not_end_a_test(self):
        base = "it('adds', () => {\n  /* }) */\n  expect(f()).toBe(1)\n})\n"
        head = base.replace("toBe(1)", "toBe(2)")
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="adds"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it: list it as changed, not relevant")
        self.assertEqual(assemble.check_test(self.case("changed", test="adds"), "t", ctx)[0], [])
        base = 'def test_a():\n    """Checks f() ) ] }."""\n    assert f() == 1\n'
        ctx = self.ctx({"t.py": base.replace("== 1", "== 2")}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")

    def test_base_line_must_be_the_matching_occurrence(self):
        a = "describe('a', () => {\n  it('returns null', () => {\n    expect(a()).toBe(null)\n  })\n})\n"
        b = "describe('b', () => {\n  it('returns null', () => {\n    expect(b()).toBe(null)\n  })\n})\n"
        ctx = self.ctx({"t.py": a + b}, {"t.py": a + b})
        problems, _ = assemble.check_test(self.case("changed", test="returns null", line=2, baseLine=7), "t", ctx)
        self.assertProblem(problems, "baseLine 7 of t.py is not the base occurrence of 'returns null': "
                                     "head line 2 is unchanged at base line 2")
        case = self.case("relevant", test="returns null", line=2, baseLine=2)
        self.assertEqual(assemble.check_test(case, "t", ctx)[0], [])

    def test_a_rename_must_be_real(self):
        base = "def test_a():\n    assert f() == 1\n\n\ndef test_b():\n    assert g() == 1\n"
        head = base + "\n\ndef test_c():\n    assert h() == 1\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("changed", oldTitle="test_b"), "t", ctx)
        self.assertProblem(problems, "'test_a' at head line 1 is unchanged at base line 1, so it was not renamed from 'test_b'")
        problems, _ = assemble.check_test(self.case("changed", test="test_c", oldTitle="test_b"), "t", ctx)
        self.assertProblem(problems, "'test_b' at base line 5 is still at head line 5, so 'test_c' was not renamed from it")
        base = "def test_old():\n    assert f() == 0\n"
        head = "def test_new():\n    assert f() == 1\n"
        ctx = self.ctx({"t.py": head}, {"t.py": base})
        self.assertEqual(assemble.check_test(self.case("changed", test="test_new", oldTitle="test_old"), "t", ctx)[0], [])

    def test_malformed_purpose_is_reported(self):
        cases = [
            ({"summary": "A summary"}, "purpose.summary must be a list of text"),
            ({"heading": {"text": "x"}}, "purpose.heading is required, as text"),
            ({"should": "Do it."}, "purpose.should must be a list of text"),
            ({"shouldNot": [1]}, "purpose.shouldNot must be a list of text"),
            ({"quote": ["x"]}, "purpose.quote must be text"),
            ({"answered": [{"q": "Why?"}]}, 'purpose.answered must be a list of {"q": ..., "a": ...}'),
        ]
        for change, fragment in cases:
            authored = copy.deepcopy(self.authored)
            authored["purpose"].update(change)
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, fragment)
        authored = copy.deepcopy(self.authored)
        authored["purpose"] = ["x"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "purpose must be an object")
        content, _, _ = self.run_assemble()
        self.assertEqual(content["purpose"]["summary"], [t.strip() for t in self.authored["purpose"]["summary"]])

    def test_malformed_steps_and_groups_are_reported_not_raised(self):
        authored = copy.deepcopy(self.authored)
        authored["steps"][0]["id"] = ["setting"]
        authored["steps"][1]["group"] = {"id": "B"}
        authored["steps"].append("oops")
        authored["groups"][0]["id"] = ["A"]
        authored["groups"].append(7)
        authored["ownership"].append("x")
        authored["nonText"][0]["step"] = ["docs"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "step ids must be unique")
        self.assertProblem(problems, "group must be a group id as text")
        self.assertProblem(problems, "steps entry 5 must be an object")
        self.assertProblem(problems, "groups entry 4 must be an object")
        self.assertProblem(problems, "ownership entry 'x' must be an object naming its step as text")
        self.assertProblem(problems, "nonText entry names unknown step")
        authored = copy.deepcopy(self.authored)
        authored["steps"] = {"id": "setting"}
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "steps must be a list")


    # ------------------------------------------------------------------ Astra review 2
    def test_declarations_inside_backtick_strings_do_not_count(self):
        fake = "const example = `\ntest('adds', () => {})\n`;\n"
        problems, _ = assemble.check_test(self.case("relevant", test="adds"), "t", self.ctx({"t.py": fake}, {"t.py": fake}))
        self.assertProblem(problems, "'adds' is not declared in t.py at the head")
        real = "const example = `\nx\n`\ntest('adds', () => {\n  expect(`a ${f()}`).toBe('a 1')\n})\n"
        ctx = self.ctx({"t.py": real}, {"t.py": real})
        self.assertEqual(assemble.check_test(self.case("relevant", test="adds", line=4), "t", ctx)[0], [])

    def test_only_test_calls_are_declarations(self):
        for line in ("pattern.test('upload')", "test.setTimeout('upload')", "expect.it('upload')", "retest('upload')"):
            self.assertEqual(assemble.declarations([line], "upload"), [], line)
        for line in ("test.skip('upload', () => {", "RSpec.describe('upload') do", "test.describe.parallel('upload', () => {",
                     "Deno.test('upload', () => {", 't.Run("upload", func(t *testing.T) {', "it.only('upload', () => {"):
            self.assertEqual(assemble.declarations([line], "upload"), [0], line)

    def test_do_end_blocks_are_warned_about_not_compared(self):
        for decl in ("it('adds') do", "it 'adds' do", "it('adds') do |x|"):
            base = decl + "\n  expect(f).to eq(1)\nend\n"
            ctx = self.ctx({"t.py": base.replace("eq(1)", "eq(2)")}, {"t.py": base})
            problems, _ = assemble.check_test(self.case("relevant", test="adds"), "t", ctx)
            self.assertEqual(problems, [], decl)
            self.assertTrue(any("cannot tell where 'adds' ends" in w for w in ctx["warnings"]), decl)

    def test_non_text_entries_are_typed(self):
        for change, fragment in (({"summary": {"text": "Updated image"}}, "nonText entry needs a summary as text"),
                                 ({"reviewed": "false"}, "nonText reviewed must be true or false"),
                                 ({"evidence": ["x"]}, "nonText evidence must be text")):
            authored = copy.deepcopy(self.authored)
            authored["nonText"][0].update(change)
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, fragment)
        content, _, _ = self.run_assemble()
        info = next(b["nonText"] for s in content["steps"] for b in s["blocks"] if b["nonText"])
        self.assertIsInstance(info["summary"], str)
        self.assertIs(info["reviewed"], False)


    # ------------------------------------------------------------------ Astra review 3
    def test_a_new_duplicate_cannot_claim_a_surviving_test(self):
        a = "describe('a', () => {\n  it('returns null', () => {\n    expect(a()).toBe(null)\n  })\n})\n"
        b = "describe('b', () => {\n  it('returns null', () => {\n    expect(b()).toBe(null)\n  })\n})\n"
        for extra, change in ((b, "changed"), (a.replace("'a'", "'c'"), "relevant")):
            ctx = self.ctx({"t.py": a + extra}, {"t.py": a})
            problems, _ = assemble.check_test(self.case(change, test="returns null", line=7, baseLine=2), "t", ctx)
            self.assertProblem(problems, "base line 2 of t.py survives unchanged at head line 2, "
                                         "so it is not the earlier version of the test at head line 7")
        ctx = self.ctx({"t.py": a + b}, {"t.py": a})
        self.assertEqual(assemble.check_test(self.case("new", test="returns null", line=7), "t", ctx)[0], [])

    def test_each_called_on_the_next_line_is_compared_whole(self):
        base = "test.each([[1, 2]])\n('adds one', (a, b) => {\n  expect(f(a)).toBe(b)\n})\n"
        ctx = self.ctx({"t.py": base.replace("toBe(b)", "toBe(b + 1)")}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="adds one"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it: list it as changed, not relevant")
        self.assertEqual(assemble.check_test(self.case("changed", test="adds one"), "t", ctx)[0], [])

    def test_malformed_generated_and_non_text_entries_are_reported(self):
        cases = [
            ({"nonText": ["oops"]}, "nonText entry 1 must be an object"),
            ({"nonText": {"file": "x"}}, "nonText must be a list"),
            ({"generated": [{"pattern": ["*.py"]}]}, "generated entry 1 needs a file or pattern as text"),
        ]
        for change, fragment in cases:
            authored = copy.deepcopy(self.authored)
            authored.update(change)
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, fragment)
        authored = copy.deepcopy(self.authored)
        authored["nonText"][0]["kind"] = ["binary"]
        _, _, problems = self.run_assemble(authored=authored)
        self.assertProblem(problems, "nonText kind must be one of")


    # ------------------------------------------------------------------ Astra review 4
    def test_generated_fields_are_text(self):
        gen = self.authored["generated"][0]
        for change, fragment in (({"evidence": {"result": "ok"}}, "generated evidence must be text"),
                                 ({"status": "verified", "command": None, "evidence": None}, "needs the command and the evidence"),
                                 ({"source": ["x"]}, "(source, as text)"),
                                 ({"generator": 3}, "generated generator must be text")):
            authored = copy.deepcopy(self.authored)
            authored["generated"][0].update(change)
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, fragment)
        content, _, _ = self.run_assemble()
        out = next(f["generated"] for f in content["files"] if f["generated"])
        self.assertTrue(all(isinstance(v, str) for v in out.values()))
        self.assertEqual(out["source"], gen["source"].strip())

    def test_each_with_an_object_table_on_the_next_line(self):
        base = "test.each([{ input: 1 }])\n('adds one', ({ input }) => {\n  expect(f(input)).toBe(2)\n})\n"
        ctx = self.ctx({"t.py": base.replace("toBe(2)", "toBe(3)")}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant", test="adds one"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")
        self.assertEqual(assemble.check_test(self.case("changed", test="adds one"), "t", ctx)[0], [])

    def test_only_go_test_receivers_run_tests(self):
        self.assertEqual(assemble.declarations(["runner.Run('upload')"], "upload"), [])
        self.assertEqual(assemble.declarations(['  t.Run("upload", func(t *testing.T) {'], "upload"), [0])
        self.assertEqual(assemble.declarations(['  b.Run("upload", func(b *testing.B) {'], "upload"), [0])

    def test_kind_overrides_are_checked(self):
        for kinds, fragment in (({"src/upload.py": "code"}, "kinds: src/upload.py must be one of"),
                                ({"src/upload.py": ["Code"]}, "kinds: src/upload.py must be one of"),
                                (["Code"], "kinds must be an object")):
            authored = copy.deepcopy(self.authored)
            authored["kinds"] = kinds
            _, _, problems = self.run_assemble(authored=authored)
            self.assertProblem(problems, fragment)


    # ------------------------------------------------------------------ Astra review 5
    def test_unindented_comments_do_not_end_a_python_test(self):
        base = "def test_a():\n    value = f()\n# Check the result\n    assert value == 1\n# trailing note\n\ndef test_b():\n    pass\n"
        ctx = self.ctx({"t.py": base.replace("== 1", "== 2")}, {"t.py": base})
        problems, _ = assemble.check_test(self.case("relevant"), "t", ctx)
        self.assertProblem(problems, "so this PR edits it")
        self.assertEqual(assemble.check_test(self.case("changed"), "t", ctx)[0], [])
        span = assemble.test_span(base.split("\n"), 0)
        self.assertEqual(span[-1], "    assert value == 1")


class ActionsStateTest(unittest.TestCase):
    def setUp(self):
        import types
        sys.modules.setdefault("executor", types.SimpleNamespace(aio=None, print=print))
        sys.path.insert(0, os.path.join(ROOT, "app"))
        import reviewbook_actions
        self.actions = reviewbook_actions

    def test_marks_keep_their_revision_and_full_key(self):
        key = "item:" + "step:" + "%C3%A9" * 150 + ":new:name"
        state = self.actions.clean_state({"theme": "dark", "viewed": {key: "abcdef1", "step-a": "", "bad": "HEAD"}})
        self.assertEqual(state["viewed"], {key: "abcdef1", "step-a": ""})

    def test_marks_from_an_earlier_interface_take_its_head(self):
        state = self.actions.clean_state({"viewed": {"step-a": True, "step-b": False}, "head": "abcdef1"})
        self.assertEqual(state, {"theme": "light", "viewed": {"step-a": "abcdef1"}})

    def test_overlong_keys_are_refused_not_cut(self):
        with self.assertRaises(RuntimeError):
            self.actions.clean_state({"viewed": {"k" * (self.actions.MAX_KEY + 1): "abcdef1"}})


    def test_comments_on_an_earlier_version_say_so(self):
        meta = {"head": "bbbbbbb"}
        old = {"anchor": "item-reject-new-upload", "head": "aaaaaaa", "body": "Why?"}
        self.assertIn("  - Written on an earlier version of the PR", self.actions.describe(old, meta))
        same = dict(old, head="bbbbbbb")
        self.assertNotIn("  - Written on an earlier version of the PR", self.actions.describe(same, meta))


if __name__ == "__main__":
    unittest.main()
