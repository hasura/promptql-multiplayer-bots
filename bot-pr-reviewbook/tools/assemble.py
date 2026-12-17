#!/usr/bin/env python3
"""Assemble and validate the content a PR reviewbook displays.

Inputs:
  --snapshot  the pull request as fetched by tools/fetch_pr.py
  --authored  the review written by the bot (see CONTENT_FORMAT.md)

Output:
  --out       the content JSON that app/reviewbook.tsx renders
  --report    a coverage report (optional)

The command exits non-zero and lists every problem when a check fails. Checks:
every changed file is accounted for; every added and removed line belongs to
exactly one step; displayed line numbers and text match the real base and head
files; every block has a summary; items name real, displayed lines and carry
the text their status needs; removed executable lines are explained by a
removed or changed item; test cases are complete, name tests found at the
revisions their change implies, and report results only from a run recorded at
the head;
each step has a verdict;
generated and non-text changes are labelled. With --upload, the content is stored as the `reviewbook_content`
artifact and empty reviewer-state/comment artifacts are created if missing.

Python standard library only.
"""
import argparse
import collections
import difflib
import fnmatch
import hashlib
import json
import os
import re
import string
import sys
from urllib.parse import quote
import urllib.error
import urllib.request

HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
GENERATED_STATUSES = {"verified", "partly", "unverified"}
NON_TEXT_KINDS = {"binary", "mode", "symlink", "submodule", "other"}
# Removed lines in these kinds of file must be explained by a removed or changed item.
REMOVAL_NOTE_KINDS = {"Code", "Test", "Configuration"}
FILE_KINDS = {"Code", "Test", "Documentation", "Configuration", "Lockfile"}
ITEM_STATUSES = {"new", "changed", "removed"}
ITEM_KINDS = {"function", "method", "component", "hook", "class", "constant", "variable", "type",
              "test", "sql", "graphql", "setting", "other"}
TEST_CHANGES = {"new", "changed", "removed", "relevant"}
TEST_RESULTS = {"pass", "fail"}
VERDICTS = {"approved", "changes"}
# Items of these kinds must carry a test report, even an empty one.
TESTED_KINDS = {"function", "method", "component", "hook", "sql", "graphql"}
TRIVIAL_REMOVAL = re.compile(
    r"^\s*($|//|#|/\*|\*|--|<!--|[}\])]+[;,]?\s*$|import\s|from\s+\S+\s+import\s|export\s+\{)"
)

CONTENT_ID = "reviewbook_content"
STATE_ID = "reviewbook_state"
COMMENTS_ID = "reviewbook_comments"


def split_lines(text):
    """Split file text into lines the way a unified diff numbers them."""
    if text is None:
        return None
    out = text.split("\n")
    if out and out[-1] == "":
        out.pop()
    return out


def parse_patch(patch):
    hunks, old, new = [], 0, 0
    for line in patch.split("\n"):
        if line.startswith("@@"):
            m = HUNK.match(line)
            if not m:
                raise ValueError("unreadable hunk header: " + line)
            old, new = int(m[1]), int(m[3])
            hunks.append({"header": line, "rows": []})
            continue
        if not hunks or line.startswith("\\") or line == "" and False:
            continue
        if line == "":
            # A trailing empty string after the final newline is not a row.
            continue
        sign = line[0]
        if sign not in " +-":
            continue
        row = {
            "kind": {" ": "context", "+": "add", "-": "del"}[sign],
            "old": old if sign != "+" else None,
            "new": new if sign != "-" else None,
            "text": line[1:],
        }
        hunks[-1]["rows"].append(row)
        if sign != "+":
            old += 1
        if sign != "-":
            new += 1
    return hunks


def file_kind(path, override=None):
    if override:
        return override
    low = path.lower()
    name = low.rsplit("/", 1)[-1]
    if re.search(r"(^|/)(tests?|__tests__|spec)/", low) or re.search(r"[._-](test|spec)\.[a-z0-9]+$", name) or name.startswith("test_"):
        return "Test"
    if low.endswith((".md", ".mdx", ".rst", ".txt", ".adoc")) or low.startswith("docs/"):
        return "Documentation"
    if low.endswith((".yml", ".yaml", ".toml", ".ini", ".cfg", ".env.example")) or name in {"dockerfile", "makefile"}:
        return "Configuration"
    if name.endswith((".lock", "-lock.json", ".sum")) or name in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock", "go.sum", "uv.lock", "poetry.lock"}:
        return "Lockfile"
    return "Code"


def letters(index):
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = string.ascii_uppercase[rem] + out
    return out


def match_entry(entries, path):
    return [e for e in entries if e.get("file") == path
            or (isinstance(e.get("pattern"), str) and e["pattern"] and fnmatch.fnmatch(path, e["pattern"]))]


def entry_list(authored, key, problems):
    """The objects of a generated or nonText list, each naming a file or pattern as text; problems for the rest."""
    raw = authored.get(key) or []
    if not isinstance(raw, list):
        problems.append(f"{key} must be a list")
        return []
    out = []
    for i, e in enumerate(raw):
        if not isinstance(e, dict):
            problems.append(f"{key} entry {i + 1} must be an object")
        elif not (as_text(e.get("file")) or as_text(e.get("pattern"))):
            problems.append(f"{key} entry {i + 1} needs a file or pattern as text")
        else:
            out.append(e)
    return out


def in_ranges(n, ranges):
    return any(a <= n <= b for a, b in ranges)


def text(value):
    return str(value or "").strip()


def as_text(value):
    """The stripped value of a string; an empty string for anything else."""
    return value.strip() if isinstance(value, str) else ""


def is_line(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def one_of(value, allowed):
    return isinstance(value, str) and value in allowed


def text_list(value, where, problems):
    """A list of non-empty strings, or a problem and an empty list."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(as_text(v) for v in value):
        problems.append(f"{where} must be a list of text")
        return []
    return [as_text(v) for v in value]


STEP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
# Step ids share the page's id and comment-anchor space with these sections and generated prefixes.
RESERVED_STEP_IDS = {"scope", "ledger", "review-result", "verification"}
RESERVED_STEP_PREFIXES = ("verdict-", "group-", "block-", "code-", "cmt-", "review-map")
MAX_ANCHOR = 300
MAX_ITEM_KEY = 200


def block_anchor(step, path):
    """The stable id of one step's lines in one file; a hash when the encoded path is very long."""
    anchor = f"{step}:{quote(path, safe='')}"
    return anchor if len(anchor) <= MAX_ANCHOR else "h-" + hashlib.sha1(anchor.encode()).hexdigest()


def item_key(side, name):
    """The stable id of an item within its block: its side and its encoded name."""
    key = side + ":" + quote(name, safe="")
    return key if len(key) <= MAX_ITEM_KEY else side + ":h-" + hashlib.sha1(name.encode()).hexdigest()


# A test counts as present only where it is declared, never where its name merely appears.
COMMENT_LINE = re.compile(r"^\s*(#|//|/\*|\*|--|;)")
# A test call: a test function, optionally on a test object (RSpec.describe, Deno.test, test.describe), with
# declaration modifiers such as .skip or .only; or Go's t.Run. Other methods (x.test(), test.setTimeout()) are not tests.
TEST_MODIFIERS = r"(?:\.(?:skip|only|todo|concurrent|sequential|fails|failing|serial|parallel|fixme|describe))*"
TEST_NAMES = r"(?:(?:RSpec|Deno|tap|t|test)\.)?(?:it|test|describe|context|specify|scenario|example|suite|bench)"
TEST_CALLS = r"(?:" + TEST_NAMES + TEST_MODIFIERS + r"|(?:t|b|s)\.Run)"  # Go: *testing.T, *testing.B, a testify suite
DECLARATION_HELP = ("a test counts only where it is declared: def, func, fn, fun, function, void or class followed by "
                    "its exact name, or it, test, describe, context, specify, scenario, example, suite, bench (with "
                    "modifiers such as .skip or .only) or t.Run called with its exact title in quotes; other methods "
                    "and lines inside comments or multi-line strings do not count")


def code_only(lines):
    """The lines with block comments, triple-quoted strings and the continuation lines of backtick strings blanked,
    wherever they open, so nothing in them is code."""
    out, state = [], None  # an open /* comment, triple-quoted string or backtick string
    for line in lines:
        chars, i, quote = list(line), 0, None
        carried = state == "`"  # a backtick string from an earlier line: its text is data, not code
        while i < len(line):
            if state in ("/*", '"""', "'''"):
                close = "*/" if state == "/*" else state
                j = line.find(close, i)
                stop = len(line) if j < 0 else j + len(close)
                chars[i:stop] = " " * (stop - i)
                i = stop
                if j >= 0:
                    state = None
                continue
            ch = line[i]
            if state == "`" or quote:
                blank = state == "`" and carried
                if ch == "\\":
                    if blank:
                        chars[i:i + 2] = " " * len(chars[i:i + 2])
                    i += 2
                    continue
                if ch == (state or quote):
                    if state:
                        state, carried = None, False
                    else:
                        quote = None
                elif blank:
                    chars[i] = " "
                i += 1
                continue
            if line.startswith(('"""', "'''"), i):
                state = line[i:i + 3]
                chars[i:i + 3] = "   "
                i += 3
            elif line.startswith("/*", i):
                state = "/*"
                chars[i:i + 2] = "  "
                i += 2
            elif line.startswith("//", i) or (ch == "#" and not line.startswith("#[", i)):
                break
            else:
                if ch == "`":
                    state = "`"
                elif ch in "'\"":
                    quote = ch
                i += 1
        out.append("".join(chars))
    return out


def declarations(lines, title):
    """0-based indices of the lines that declare the test titled `title`."""
    t = re.escape(title)
    patterns = [
        re.compile(r"^\s*(?:[\w@]+\s+)*(?:def|func|fn|fun|function|void|class)\s+(?:\([^)]*\)\s*)?" + t + r"\s*[(\[:<{]"),
        re.compile(r"^\s*(?:[\w@]+\s+)*fun\s+`" + t + "`"),
        re.compile(r"^\s*" + TEST_CALLS + r"\s*\(?\s*(['\"`])" + t + r"\1"),
    ]
    call_open = re.compile(r"^\s*" + TEST_CALLS + r"\s*\(\s*$")
    each_name = r"^\s*(?:(?:Deno|t|test)\.)?(?:it|test|describe)" + TEST_MODIFIERS + r"\.each\s*"
    each_start = re.compile(each_name + r"[(`]")
    each_call = re.compile(each_name +
                           r"(?:\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)|`[^`]*`)\s*\(\s*(['\"`])" + t + r"\1")
    title_next = re.compile(r"^\s*(['\"`])" + t + r"\1")
    out, code = [], code_only(lines)
    for i, line in enumerate(code):
        if not line.strip() or COMMENT_LINE.match(line):
            continue
        if any(p.match(line) for p in patterns):
            out.append(i)
        elif each_start.match(line) and each_call.match("\n".join(code[i:i + 200])):
            out.append(i)
        elif call_open.match(line):
            j = i + 1
            while j < len(code) and not code[j].strip():
                j += 1
            if j < len(code) and title_next.match(code[j]):
                out.append(i)
    return out


def line_map(a, b):
    """For each 0-based line of `a` left unchanged in `b`, its 0-based line in `b`."""
    out = {}
    for tag, i1, i2, j1, _ in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            out.update({i: j1 + i - i1 for i in range(i1, i2)})
    return out


OPEN, CLOSE = "([{", ")]}"
DO_BLOCK = re.compile(r"\bdo\s*(?:\|[^|]*\|)?$")


def scan(line, quote):
    """One line's bracket depth change, the quote still open at its end, and its code without a trailing comment."""
    depth, i, code_end = 0, 0, len(line)
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif line.startswith("//", i) or (ch == "#" and not line.startswith("#[", i)):
            code_end = i
            break
        elif ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth -= 1
        i += 1
    if quote in ("'", '"'):
        quote = None  # only a backtick string continues onto the next line
    return depth, quote, line[:code_end].rstrip()


def test_span(lines, i):
    """The lines of the test declared at 0-based line i: its decorators or attributes, its declaration and its body.

    A declaration ending in ':' (Python) owns the deeper-indented lines after it. Any other declaration ends
    where its brackets close. None when the end cannot be told, for example a Ruby `do ... end` block.
    """
    def indent(s):
        return len(s) - len(s.lstrip())

    base = indent(lines[i])
    start, j = i, i - 1
    while j >= 0:
        s = lines[j].strip()
        if not s:
            break
        if indent(lines[j]) == base and (s.startswith("@") or s.startswith("#[")
                                          or (s.startswith("[") and s.endswith("]"))):
            start = j
        elif not (indent(lines[j]) > base or (indent(lines[j]) == base and s[0] in CLOSE)):
            break  # lines deeper than the declaration, or closing brackets, may belong to a multi-line decorator
        j -= 1
    bare = code_only(lines)  # brackets inside comments and multi-line strings do not open or close anything
    depth, quote, seen = 0, None, False
    for k in range(i, len(lines)):
        change, quote, code = scan(bare[k], quote)
        depth += change
        seen = seen or any(c in OPEN for c in code)
        if depth > 0 or quote:
            continue
        if DO_BLOCK.search(code):
            return None  # a `do ... end` block, as in Ruby or Elixir
        if code.endswith(":"):
            end = k + 1
            def shallow_comment(n):  # Python ignores the indentation of a comment-only line
                return indent(lines[n]) <= base and bare[n].strip().startswith("#")

            while end < len(lines) and (not bare[end].strip() or indent(lines[end]) > base or shallow_comment(end)):
                end += 1
            while end > k + 1 and (not lines[end - 1].strip() or shallow_comment(end - 1)):
                end -= 1
            return lines[start:end]
        if not code.rstrip().endswith((";", ",")):
            n = k + 1
            while n < len(lines) and not bare[n].strip():
                n += 1
            following = bare[n].strip() if n < len(lines) else ""
            if "{" not in code and following.startswith("{"):
                continue  # the body opens on the next line, as in C# or Allman-style Java
            if ".each" in bare[i] and following.startswith("("):
                continue  # test.each(table) is called with its title and body on the next line
        return lines[start:k + 1] if seen and depth == 0 else None
    return None


# Where each kind of test case must and must not appear: (revision, which title, must be there).
TEST_PRESENCE = {
    "new": (("head", "title", True), ("base", "title", False)),
    "changed": (("head", "title", True), ("base", "oldTitle", True)),
    "removed": (("base", "title", True), ("head", "title", False)),
    "relevant": (("head", "title", True), ("base", "title", True)),
}


def check_test(t, label, ctx):
    """Problems with one test case in an item's test report, and the case as the page shows it."""
    if not isinstance(t, dict):
        return [f"{label}: each test case must be an object"], None
    bad = []
    change = t.get("change")
    if not one_of(change, TEST_CHANGES):
        bad.append(f"change must be one of {sorted(TEST_CHANGES)}")
    for key in ("test", "file", "scenario", "output"):
        if not as_text(t.get(key)):
            bad.append(f"needs {key} as text")
    before = t.get("before")
    if change == "changed":
        if not (isinstance(before, dict) and as_text(before.get("scenario")) and as_text(before.get("output"))):
            bad.append("a changed test needs before.scenario and before.output")
        if not as_text(t.get("whatChanged")):
            bad.append("a changed test needs whatChanged")
    if change == "relevant" and not as_text(t.get("why")):
        bad.append("a relevant existing test needs why")
    if t.get("oldTitle") is not None and (change != "changed" or not as_text(t["oldTitle"])):
        bad.append("oldTitle is text, and only a changed test has it")
    result = t.get("result")
    if change == "removed" and result is not None:
        bad.append("a removed test has no result")
    elif result is not None and not one_of(result, TEST_RESULTS):
        bad.append("result must be pass, fail or null")
    if "direct" in t and not isinstance(t["direct"], bool):
        bad.append("direct must be true or false")
    for key in ("line", "baseLine"):
        if t.get(key) is not None and not is_line(t[key]):
            bad.append(f"{key} must be a line number")
    if bad:
        return [f"{label}: {b}" for b in bad], None

    path, title = as_text(t["file"]), as_text(t["test"])
    titles = {"title": title, "oldTitle": as_text(t.get("oldTitle")) or title}
    status = ctx["status"].get(path)
    base_path = ctx["prev"].get(path, path)
    files = {
        "head": (path, status != "removed", ctx["head"].get(path)),
        "base": (base_path, status != "added", ctx["base"].get(base_path)),
    }
    found, counts = {}, {}
    wanted_sides = {side for side, _, wanted in TEST_PRESENCE[change] if wanted}
    if change != "relevant" and status is None:
        bad.append(f"a {change} test must be in a file this PR changes, and {path} is not")
    else:
        for side, which, wanted in TEST_PRESENCE[change]:
            name = titles[which]
            where, exists, source = files[side]
            rev = "the head" if side == "head" else "the base"
            if not exists:
                if wanted:
                    bad.append(f"a {change} test must be in {where} at {rev}, and this PR "
                               f"{'adds' if side == 'base' else 'deletes'} that file")
                counts[side] = 0
                continue
            if source is None:
                bad.append(f"{where} at {rev} is not in the snapshot; fetch it with tools/fetch_pr.py --source {where}")
                continue
            lines = split_lines(source)
            decls = declarations(lines, name)
            counts[side] = len(decls)
            if wanted and not decls:
                bad.append(f"test {name!r} is not declared in {where} at {rev} ({DECLARATION_HELP})")
            elif decls:
                found[side] = (lines, decls)
    declared = {side: len(found[side][1]) for side in found}
    for key, side, which in (("line", "head", "title"), ("baseLine", "base", "oldTitle")):
        n, where = t.get(key), files[side][0]
        if side not in wanted_sides:
            if n is not None:
                bad.append(f"a {change} test has no {key}: it is not declared at the {side}")
            continue
        if side not in found:
            continue  # a missing declaration or file is already reported
        lines, decls = found[side]
        if n is None:
            if len(decls) > 1 and side == "base" and len(found.get("head", (None, []))[1]) == 1:
                mapped = line_map(found["head"][0], lines).get(found["head"][1][0])
                if mapped in decls:
                    found["base"] = (lines, [mapped])
                    continue
            if len(decls) > 1:
                bad.append(f"test {titles[which]!r} is declared {len(decls)} times in {where} at the {side} "
                           f"(lines {', '.join(str(d + 1) for d in decls)}); give {key} to say which")
            continue
        if n - 1 not in decls:
            bad.append(f"{key} {n} of {where} is not where {titles[which]!r} is declared "
                       f"(line {', '.join(str(d + 1) for d in decls)})")
        else:
            found[side] = (lines, [n - 1])
    if change in ("changed", "relevant") and len(found.get("head", (None, []))[1]) == 1 \
            and len(found.get("base", (None, []))[1]) == 1:
        h, b = found["head"][1][0], found["base"][1][0]
        kept = line_map(found["head"][0], found["base"][0]).get(h)
        if kept not in declarations(found["base"][0], title):
            kept = None
        if titles["oldTitle"] != title:
            # A rename changes the declaration line, so neither declaration survives unchanged.
            back = line_map(found["base"][0], found["head"][0]).get(b)
            if back not in declarations(found["head"][0], titles["oldTitle"]):
                back = None
            if kept is not None:
                bad.append(f"test {title!r} at head line {h + 1} is unchanged at base line {kept + 1}, "
                           f"so it was not renamed from {titles['oldTitle']!r}")
            elif back is not None:
                bad.append(f"test {titles['oldTitle']!r} at base line {b + 1} is still at head line {back + 1}, "
                           f"so {title!r} was not renamed from it")
        elif kept is not None and kept != b:
            bad.append(f"baseLine {b + 1} of {files['base'][0]} is not the base occurrence of {title!r}: "
                       f"head line {h + 1} is unchanged at base line {kept + 1}")
        else:
            back = line_map(found["base"][0], found["head"][0]).get(b)
            if back is not None and back != h and back in declarations(found["head"][0], title):
                bad.append(f"base line {b + 1} of {files['base'][0]} survives unchanged at head line {back + 1}, "
                           f"so it is not the earlier version of the test at head line {h + 1}")
    if change in ("new", "removed"):
        # The cited test must be the one the PR adds or deletes: it has no unchanged counterpart at the other
        # revision, even when a test with the same title survives in another suite.
        keep, gone = ("head", "base") if change == "new" else ("base", "head")
        rev = "the base" if gone == "base" else "the head"
        stays = f"is {'already' if gone == 'base' else 'still'} declared in {files[gone][0]} at {rev}, so it is not {change}"
        if gone in found and keep not in found:
            bad.append(f"test {title!r} {stays}")
        elif gone in found and declared[gone] >= declared[keep]:
            # As many declarations at the other revision: every occurrence there survives, perhaps with an
            # edited declaration line such as test -> test.skip, so none of them is new or removed.
            bad.append(f"test {title!r} {stays} (declared {declared[keep]} time(s) at the {keep} and "
                       f"{declared[gone]} at the {gone}; an edited test is changed)")
        elif gone in found and len(found[keep][1]) == 1:
            mapped = line_map(found[keep][0], found[gone][0]).get(found[keep][1][0])
            if mapped in found[gone][1]:
                bad.append(f"test {title!r} {stays}: line {found[keep][1][0] + 1} is unchanged at line {mapped + 1}")
    same = None
    if not bad and change in ("changed", "relevant") and "head" in found and "base" in found:
        spans = [test_span(found[s][0], found[s][1][0]) for s in ("head", "base")]
        if None in spans:
            ctx.setdefault("warnings", []).append(
                f"{label}: cannot tell where {title!r} ends in {path}, so whether this PR edits it was not checked")
        else:
            same = spans[0] == spans[1]
        if same is False and change == "relevant":
            bad.append(f"test {title!r} differs between the base and the head, so this PR edits it: "
                       "list it as changed, not relevant")
        if same is True and change == "changed":
            bad.append(f"test {title!r} is the same at the base and the head, so it is not changed; "
                       "list it as relevant if it checks the changed behaviour")
    if bad:
        return [f"{label}: {b}" for b in bad], None

    case = {"change": change, "test": title, "file": path, "scenario": as_text(t["scenario"]),
            "output": as_text(t["output"]), "result": result}
    if base_path != path:
        case["baseFile"] = base_path
    for key in ("line", "baseLine", "direct"):
        if t.get(key) is not None:
            case[key] = t[key]
    if change == "changed":
        case.update(before={"scenario": as_text(before["scenario"]), "output": as_text(before["output"])},
                    whatChanged=as_text(t["whatChanged"]))
        if as_text(t.get("oldTitle")):
            case["oldTitle"] = as_text(t["oldTitle"])
    if change == "relevant":
        case["why"] = as_text(t["why"])
    return [], case


def build_items(raw_items, display, base_lines, head_lines, anchor, where, ctx, problems):
    """Validate the items of one block and place each above the first displayed row it covers."""
    if raw_items is None:
        return []
    if not isinstance(raw_items, list):
        problems.append(f"{where}: items must be a list")
        return []
    out, keys = [], set()
    for i, it in enumerate(raw_items):
        if not isinstance(it, dict):
            problems.append(f"{where}: item {i + 1} must be an object")
            continue
        name = as_text(it.get("name"))
        label = f"{where}: item {i + 1} ({name or 'unnamed'})"
        bad = []
        status, kind = it.get("status"), it.get("kind")
        if not one_of(status, ITEM_STATUSES):
            bad.append(f"status must be one of {sorted(ITEM_STATUSES)}")
        side = "old" if status == "removed" else "new"
        if it.get("side", side) != side:
            bad.append("a removed item points at old lines; a new or changed item points at new lines")
        if not one_of(kind, ITEM_KINDS):
            bad.append(f"kind must be one of {sorted(ITEM_KINDS)}")
        for key in ("name", "text"):
            if not as_text(it.get(key)):
                bad.append(f"needs {key} as text")
        start, end = it.get("start"), it.get("end", it.get("start"))
        lines = base_lines if side == "old" else head_lines
        hit = []
        if not (is_line(start) and is_line(end) and start <= end):
            bad.append("start and end must be line numbers with start <= end")
        elif lines is not None and end > len(lines):
            bad.append(f"{side} line {end} is past the end of the {'base' if side == 'old' else 'head'} file")
        else:
            hit = [r for r in display if r.get(side) is not None and start <= r[side] <= end]
            if not hit:
                bad.append(f"{side} lines {start}-{end} are not shown in this block")
            elif status == "new" and not any(r["kind"] == "add" for r in hit):
                bad.append(f"a new item must cover at least one added line, and new lines {start}-{end} are unchanged")
            elif status == "removed" and not any(r["kind"] == "del" for r in hit):
                bad.append(f"a removed item must cover at least one removed line, and old lines {start}-{end} are unchanged")
            elif status == "changed" and not any(r["kind"] == "add" for r in hit) and not (
                    is_line(it.get("oldStart")) and is_line(it.get("oldEnd")) and any(
                        r["kind"] == "del" and it["oldStart"] <= r["old"] <= it["oldEnd"] for r in display)):
                bad.append(f"a changed item must cover an added line, or give oldStart-oldEnd covering a removed line")
        if status == "changed" and not (as_text(it.get("before")) and as_text(it.get("now"))):
            bad.append("a changed item needs before and now")
        if status == "removed" and not as_text(it.get("whyRemoved")):
            bad.append("a removed item needs whyRemoved")
        old_start, old_end = it.get("oldStart"), it.get("oldEnd")
        if old_start is not None or old_end is not None:
            if status != "changed":
                bad.append("only a changed item has oldStart and oldEnd")
            elif not (is_line(old_start) and is_line(old_end) and old_start <= old_end):
                bad.append("oldStart and oldEnd must both be line numbers with oldStart <= oldEnd")
            elif base_lines is None:
                bad.append("there is no base version of this file, so a changed item has no oldStart-oldEnd")
            elif base_lines is not None and old_end > len(base_lines):
                bad.append(f"oldEnd {old_end} is past the end of the base file")
        tests = it.get("tests")
        if tests is not None and not isinstance(tests, list):
            bad.append("tests must be a list")
            tests = None
        elif tests is None and one_of(kind, TESTED_KINDS):
            bad.append(f"a {kind} item needs a tests list; an empty list means no test exercises it")
        hidden = it.get("testsHidden", 0)
        if not (isinstance(hidden, int) and not isinstance(hidden, bool) and hidden >= 0):
            bad.append("testsHidden must be a whole number")
        key = item_key(side, name)
        if name and key in keys:
            bad.append("another item in this block has the same name and side")
        keys.add(key)
        if bad:
            problems.extend(f"{label}: {b}" for b in bad)
            continue
        cases = []
        for j, t in enumerate(tests or []):
            errors, case = check_test(t, f"{label} test {j + 1}", ctx)
            problems.extend(errors)
            if case:
                cases.append(case)
                if case["result"] is not None:
                    ctx["results"].append(f"{label}: {case['test']}")
        # The note sits where the code starts: above its first shown line, which is the top of the diff
        # when the code starts above it. A changed item's removed old lines count too.
        at = min(i for i, r in enumerate(display)
                 if (r.get(side) is not None and start <= r[side] <= end)
                 or (status == "changed" and old_start is not None and r.get("kind") == "del"
                     and old_start <= r["old"] <= old_end))
        item = {"key": key, "side": side, "start": start, "end": end, "at": at,
                "kind": kind, "name": name, "status": status, "text": as_text(it["text"])}
        if status == "changed":
            item.update(before=as_text(it["before"]), now=as_text(it["now"]))
            if old_start is not None:
                item.update(oldStart=old_start, oldEnd=old_end)
        if status == "removed":
            item["whyRemoved"] = as_text(it["whyRemoved"])
        if tests is not None:
            item["tests"] = cases
            item["testsHidden"] = hidden
        out.append(item)
    return out


def check_verdict(v, where, ctx, problems):
    """Validate a step's verdict: approved, or changes requested with each change listed."""
    if not isinstance(v, dict):
        problems.append(f"{where} needs a verdict: {{\"status\": \"approved\" or \"changes\", \"summary\": ...}}")
        return None
    bad = []
    status, changes = v.get("status"), v.get("changes", [])
    if not one_of(status, VERDICTS):
        bad.append(f"status must be one of {sorted(VERDICTS)}")
    if not as_text(v.get("summary")):
        bad.append("needs summary as text")
    if not isinstance(changes, list):
        bad.append("changes must be a list")
        changes = []
    if status == "changes" and not changes:
        bad.append("changes requested needs at least one change")
    if status == "approved" and changes:
        bad.append("an approved step lists no changes")
    out = []
    for i, c in enumerate(changes):
        if not isinstance(c, dict) or not (as_text(c.get("title")) and as_text(c.get("body"))):
            bad.append(f"change {i + 1} needs title and body as text")
            continue
        wrong = [key for key in ("file", "draft") if c.get(key) is not None and not as_text(c[key])]
        if wrong:
            bad.append(f"change {i + 1}: {' and '.join(wrong)} must be text")
            continue
        if c.get("line") is not None and not (is_line(c["line"]) and as_text(c.get("file"))):
            bad.append(f"change {i + 1}: line needs a file and must be a line number")
            continue
        path = as_text(c.get("file"))
        if path:
            source = ctx["head"].get(path)
            if ctx["status"].get(path) == "removed":
                bad.append(f"change {i + 1}: this PR deletes {path}; point at a file that exists at the head")
                continue
            if source is None and (path not in ctx["status"] or c.get("line") is not None):
                bad.append(f"change {i + 1}: {path} at the head is not in the snapshot; "
                           f"fetch it with tools/fetch_pr.py --source {path}")
                continue
            if c.get("line") is not None and c["line"] > len(split_lines(source)):
                bad.append(f"change {i + 1}: line {c['line']} is past the end of {path} at the head")
                continue
        item = {"title": as_text(c["title"]), "body": as_text(c["body"])}
        for key in ("draft", "file"):
            if as_text(c.get(key)):
                item[key] = as_text(c[key])
        if c.get("line") is not None:
            item["line"] = c["line"]
        out.append(item)
    if bad:
        problems.extend(f"{where} verdict: {b}" for b in bad)
        return None
    return {"status": status, "summary": as_text(v["summary"]), "changes": out}


def explains(items, n):
    """Whether a removed base line n is explained by a removed item or a changed item's old range."""
    for it in items:
        if it["status"] == "removed" and it["start"] <= n <= it["end"]:
            return True
        if it["status"] == "changed" and it.get("oldStart") and it["oldStart"] <= n <= it["oldEnd"]:
            return True
    return False


def assemble(snapshot, authored, thread_id=None):
    problems = []
    warn = []
    pr = snapshot["pr"]
    repo = snapshot["repo"]
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    head_src = snapshot.get("head_source", {})
    base_src = snapshot.get("base_source", {})

    groups, steps = [], []
    for key, kept in (("groups", groups), ("steps", steps)):
        raw = authored.get(key) or []
        if not isinstance(raw, list):
            problems.append(f"{key} must be a list")
            raw = []
        for i, x in enumerate(raw):
            if isinstance(x, dict):
                kept.append(x)
            else:
                problems.append(f"{key} entry {i + 1} must be an object")
    if not steps:
        problems.append("authored.steps is empty: every review needs at least one step")
    group_ids = [g.get("id") for g in groups]
    named = [x for x in group_ids if isinstance(x, str)]
    if len(named) != len(set(named)):
        problems.append("group ids must be unique")
    step_ids = [s.get("id") for s in steps]
    named = [x for x in step_ids if isinstance(x, str)]
    if len(named) != len(step_ids) or len(named) != len(set(named)) or not all(STEP_ID.fullmatch(x) for x in named):
        problems.append("step ids must be unique, 1 to 80 characters of letters, digits, '-', '_' or '.', "
                        "starting with a letter or digit")
    for x in step_ids:
        if isinstance(x, str) and (x in RESERVED_STEP_IDS or x.startswith(RESERVED_STEP_PREFIXES)):
            problems.append(f"step id {x!r} is reserved: the page uses {sorted(RESERVED_STEP_IDS)} and ids starting "
                            f"with {', '.join(RESERVED_STEP_PREFIXES)}")
    verdict_ctx = {"head": head_src, "status": {f.get("filename"): f.get("status") for f in snapshot.get("files", [])}}

    # Labels: A, B, ... for groups; A.1, A.2 within each group; 1, 2 without groups.
    out_groups = []
    for gi, g in enumerate(groups):
        for key in ("id", "title", "why"):
            if not as_text(g.get(key)):
                problems.append(f"group {g.get('id')!r} needs {key} as text")
        out_groups.append({
            "id": g.get("id"),
            "label": as_text(g.get("label")) or letters(gi),
            "title": as_text(g.get("title")),
            "why": as_text(g.get("why")),
            "uses": text_list(g.get("uses"), f"group {g.get('id')!r} uses", problems),
        })
    glabel = {g["id"]: g["label"] for g in out_groups if isinstance(g["id"], str)}
    counters = collections.Counter()
    loose = 0
    out_steps, by_id = [], {}
    for s in steps:
        gid = s.get("group")
        if gid is not None and not isinstance(gid, str):
            problems.append(f"step {s.get('id')!r}: group must be a group id as text")
            gid = None
        elif gid is not None and gid not in glabel:
            problems.append(f"step {s.get('id')!r} names unknown group {gid!r}")
        if s.get("label") is not None and not as_text(s["label"]):
            problems.append(f"step {s.get('id')!r}: label must be text")
        if as_text(s.get("label")):
            label = as_text(s["label"])
        elif gid in glabel:
            counters[gid] += 1
            label = f"{glabel[gid]}.{counters[gid]}"
        else:
            loose += 1
            label = str(loose)
        for key in ("title", "why"):
            if not as_text(s.get(key)):
                problems.append(f"step {s.get('id')!r} needs {key} as text")
        serves = text_list(s.get("serves"), f"step {s.get('id')!r} serves", problems)
        for key in ("checked", "result", "limits", "finding"):
            if key in s:
                problems.append(f"step {s.get('id')!r}: {key} is not read; give the step a verdict instead")
        verdict = check_verdict(s.get("verdict"), f"step {s.get('id')!r}", verdict_ctx, problems)
        for target in serves:
            if target not in step_ids:
                problems.append(f"step {s.get('id')!r} serves unknown step {target!r}")
        item = {
            "id": s.get("id"), "label": label, "group": gid,
            "title": as_text(s.get("title")), "why": as_text(s.get("why")),
            "serves": serves, "verdict": verdict, "blocks": [],
        }
        out_steps.append(item)
        if isinstance(item["id"], str):
            by_id[item["id"]] = item
    if groups and any(s.get("group") is None for s in steps):
        problems.append("when groups are used, every step must name its group")
    for g in out_groups:
        for target in g["uses"]:
            if target not in glabel:
                problems.append(f"group {g['id']!r} uses unknown group {target!r}")
        if not any(s["group"] == g["id"] for s in out_steps):
            problems.append(f"group {g['id']!r} has no steps")

    raw_ownership = authored.get("ownership") or []
    if not isinstance(raw_ownership, list):
        problems.append("ownership must be a list")
        raw_ownership = []
    ownership = []
    for e in raw_ownership:
        if not (isinstance(e, dict) and isinstance(e.get("step"), str)):
            problems.append(f"ownership entry {e!r} must be an object naming its step as text")
            continue
        if e["step"] not in by_id:
            problems.append(f"ownership entry {e} names unknown step")
        ownership.append(e)
    generated = entry_list(authored, "generated", problems)
    non_text = entry_list(authored, "nonText", problems)
    kinds = authored.get("kinds") or {}
    if not isinstance(kinds, dict):
        problems.append("kinds must be an object of file path to kind")
        kinds = {}
    for p, k in list(kinds.items()):
        if not one_of(k, FILE_KINDS):
            problems.append(f"kinds: {p} must be one of {sorted(FILE_KINDS)}")
            kinds.pop(p)
    explanations = {}
    for x in authored.get("explanations") or []:
        if not isinstance(x, dict):
            problems.append("each explanation must be an object")
            continue
        if not (as_text(x.get("step")) and as_text(x.get("file"))):
            problems.append(f"each explanation needs step and file as text, got step={x.get('step')!r} file={x.get('file')!r}")
            continue
        key = (x["step"], x["file"])
        if key in explanations:
            problems.append(f"more than one explanation for {key[1]} in step {key[0]}; combine them into one")
            continue
        explanations[key] = x
    used_explanations = set()
    for (step_id, path), x in explanations.items():
        if "explanation" in x or "notes" in x:
            problems.append(f"explanation for {path} in step {step_id}: use summary, points and items; "
                            "explanation and notes are not read")
        if x.get("summary") is not None and not isinstance(x["summary"], str):
            problems.append(f"explanation for {path} in step {step_id}: summary must be text")
        if not isinstance(x.get("points", []), list) or not all(as_text(p) for p in x.get("points", [])):
            problems.append(f"explanation for {path} in step {step_id}: points must be a list of non-empty strings")
    test_ctx = {"head": head_src, "base": base_src,
                "status": {f["filename"]: f.get("status") for f in snapshot.get("files") or []}, "results": [],
                "prev": {f["filename"]: f["previous_filename"] for f in snapshot.get("files") or [] if f.get("previous_filename")}}

    ledger, coverage, serial = [], [], 0
    listed = snapshot.get("files") or []
    if pr.get("changed_files") is not None and pr["changed_files"] != len(listed):
        problems.append(f"GitHub reports {pr['changed_files']} changed files but the snapshot lists {len(listed)}")

    for f in listed:
        path = f["filename"]
        status = f.get("status", "modified")
        gen_entries = match_entry(generated, path)
        if len(gen_entries) > 1:
            problems.append(f"{path}: more than one generated entry matches")
        gen = gen_entries[0] if gen_entries else None
        if gen:
            if not one_of(gen.get("status"), GENERATED_STATUSES):
                problems.append(f"{path}: generated status must be one of {sorted(GENERATED_STATUSES)}")
            if not as_text(gen.get("source")):
                problems.append(f"{path}: generated entries must say how the file is known to be generated (source, as text)")
            for key in ("generator", "command", "evidence"):
                if gen.get(key) is not None and not isinstance(gen[key], str):
                    problems.append(f"{path}: generated {key} must be text")
            if gen.get("status") == "verified" and not (as_text(gen.get("command")) and as_text(gen.get("evidence"))):
                problems.append(f"{path}: 'verified' generated output needs the command and the evidence")
        gen_out = ({"status": as_text(gen.get("status")),
                    **{k: as_text(gen.get(k)) for k in ("source", "generator", "command", "evidence")}} if gen else None)
        kind = "Generated" if gen else file_kind(path, kinds.get(path))
        file_url = (f"https://github.com/{repo}/blob/{head}/{quote(path)}" if status != "removed"
                    else f"https://github.com/{repo}/blob/{base}/{quote(f.get('previous_filename') or path)}")
        patch = f.get("patch")
        nt_entries = match_entry(non_text, path)
        textual = patch is not None and not f.get("binary") and not f.get("non_text")
        if not textual:
            if len(nt_entries) != 1:
                problems.append(f"{path}: has no text diff, so exactly one nonText entry must describe and own it")
                continue
            nt = nt_entries[0]
            if not one_of(nt.get("kind"), NON_TEXT_KINDS):
                problems.append(f"{path}: nonText kind must be one of {sorted(NON_TEXT_KINDS)}")
            if not isinstance(nt.get("step"), str) or nt["step"] not in by_id:
                problems.append(f"{path}: nonText entry names unknown step")
                continue
            if not as_text(nt.get("summary")):
                problems.append(f"{path}: nonText entry needs a summary as text")
            if nt.get("reviewed") is not None and not isinstance(nt["reviewed"], bool):
                problems.append(f"{path}: nonText reviewed must be true or false")
            if nt.get("evidence") is not None and not isinstance(nt["evidence"], str):
                problems.append(f"{path}: nonText evidence must be text")
            serial += 1
            if (nt["step"], path) in explanations:
                used_explanations.add((nt["step"], path))
                problems.append(f"explanation for {path} in step {nt['step']}: {path} has no text diff, so it has no "
                                "code to explain; describe it in its nonText summary")
            info = {"kind": nt.get("kind"), "summary": as_text(nt.get("summary")), "reviewed": nt.get("reviewed") is True,
                    "evidence": as_text(nt.get("evidence"))}
            info["base"] = (snapshot.get("binary") or {}).get(path, {}).get("base")
            info["head"] = (snapshot.get("binary") or {}).get(path, {}).get("head")
            block = {"id": f"block-{serial}", "anchor": block_anchor(nt["step"], path), "file": path,
                     "previous": f.get("previous_filename"), "status": status, "add": f.get("additions", 0), "del": f.get("deletions", 0), "support": True, "kind": "Non-text",
                     "rows": [], "url": file_url, "contextStart": 0, "contextEnd": 0,
                     "summary": info["summary"], "points": [], "items": [], "nonText": info, "generated": gen_out}
            by_id[nt["step"]]["blocks"].append(block)
            ledger.append({"path": path, "previous": f.get("previous_filename"), "status": status,
                           "add": f.get("additions", 0), "del": f.get("deletions", 0), "owners": [nt["step"]],
                           "url": file_url, "kind": "Non-text", "generated": gen_out, "nonText": info})
            coverage.append({"file": path, "step": nt["step"], "block": block["id"], "add": 0, "del": 0, "keys": []})
            if not info["reviewed"]:
                warn.append(f"{path}: non-text change is marked not reviewed")
            continue

        try:
            hunks = parse_patch(patch)
        except ValueError as exc:
            problems.append(f"{path}: {exc}")
            continue
        rows = [r for h in hunks for r in h["rows"]]
        if status == "renamed" and not hunks:
            # Pure rename with no content change: owned as a whole file.
            pass
        entries = match_entry(ownership, path)
        defaults = [e for e in entries if not e.get("new") and not e.get("old")]
        specifics = [e for e in entries if e.get("new") or e.get("old")]
        for r in rows:
            if r["kind"] == "context":
                continue
            side, n = ("new", r["new"]) if r["kind"] == "add" else ("old", r["old"])
            hits = [e for e in specifics if in_ranges(n, e.get(side) or [])]
            if len(hits) > 1:
                problems.append(f"{path}: {side} line {n} is owned by more than one step ({', '.join(e['step'] for e in hits)})")
            elif hits:
                r["owner"] = hits[0]["step"]
            elif len(defaults) == 1:
                r["owner"] = defaults[0]["step"]
            elif len(defaults) > 1:
                problems.append(f"{path}: more than one whole-file ownership entry")
            else:
                problems.append(f"{path}: {side} line {n} is not owned by any step")
        if not hunks:
            if len(defaults) != 1:
                problems.append(f"{path}: a change with no line edits (for example a pure rename) needs one whole-file ownership entry")
                continue

        final = split_lines(head_src.get(path)) if status != "removed" else None
        before_path = f.get("previous_filename") or path
        before = split_lines(base_src.get(before_path)) if status != "added" else None
        for r in rows:
            if r["new"] is not None:
                if final is None:
                    problems.append(f"{path}: head source missing; cannot verify new line {r['new']}")
                    break
                if r["new"] > len(final) or final[r["new"] - 1] != r["text"]:
                    problems.append(f"{path}: new line {r['new']} does not match the head file")
                    break
        for r in rows:
            if r["old"] is not None:
                if before is None:
                    problems.append(f"{path}: base source missing; cannot verify old line {r['old']}")
                    break
                if r["old"] > len(before) or before[r["old"] - 1] != r["text"]:
                    problems.append(f"{path}: old line {r['old']} does not match the base file")
                    break
        counts = collections.Counter(r["kind"] for r in rows)
        if counts["add"] != f.get("additions", counts["add"]) or counts["del"] != f.get("deletions", counts["del"]):
            message = f"{path}: diff shows +{counts['add']}/-{counts['del']} but GitHub reports +{f.get('additions')}/-{f.get('deletions')}"
            (warn if f.get("patch_source") == "computed" else problems).append(message)

        owners = []
        for r in rows:
            if r.get("owner") and r["owner"] not in owners:
                owners.append(r["owner"])
        if not hunks:
            owners = [defaults[0]["step"]]
        order = list(by_id)
        owners.sort(key=lambda k: order.index(k) if k in order else 0)
        ledger.append({"path": path, "previous": f.get("previous_filename"), "status": status,
                       "add": counts["add"], "del": counts["del"], "owners": owners, "url": file_url,
                       "kind": kind, "generated": gen_out, "nonText": None})
        for own in owners:
            if own not in by_id:
                continue  # reported as an ownership entry naming an unknown step
            display, owned = [], []
            for h in hunks:
                rs = h["rows"]
                idx = [i for i, r in enumerate(rs) if r.get("owner") == own]
                if not idx:
                    continue
                chosen = set(idx)
                for i in idx:
                    for j in (i - 2, i - 1, i + 1, i + 2):
                        if 0 <= j < len(rs) and rs[j]["kind"] == "context":
                            chosen.add(j)
                display.append({"kind": "hunk", "text": "Diff excerpt · " + h["header"]})
                prev = -1
                for i in sorted(chosen):
                    if i > prev + 1:
                        display.append(gap_row(rs[prev + 1:i], by_id, "other changes are shown in "))
                    display.append({k: rs[i][k] for k in ("kind", "old", "new", "text")})
                    prev = i
                if prev < len(rs) - 1:
                    display.append(gap_row(rs[prev + 1:], by_id, "remaining changes are shown in "))
                owned += [r for r in rs if r.get("owner") == own]
            add = sum(r["kind"] == "add" for r in owned)
            delete = sum(r["kind"] == "del" for r in owned)
            serial += 1
            block_kind = kind
            support = block_kind in {"Test", "Documentation", "Lockfile", "Generated"}
            ns = [r["new"] for r in owned if r["new"]]
            length = len(final) if final else 0
            start = max(1, min(ns or [1]) - 8)
            end = min(length, max(ns or [1]) + 8) if length else 0
            exp = explanations.get((own, path))
            if exp:
                used_explanations.add((own, path))
            where = f"{path} in step {own}"
            exp = exp or {}
            anchor = block_anchor(own, path)
            items = build_items(exp.get("items"), display, before, final, anchor, where, test_ctx, problems)
            points = [as_text(p) for p in exp.get("points", []) if as_text(p)] if isinstance(exp.get("points", []), list) else []
            block = {"id": f"block-{serial}", "anchor": anchor, "file": path, "previous": f.get("previous_filename"), "status": status,
                     "add": add, "del": delete, "support": support, "kind": block_kind, "rows": display, "url": file_url,
                     "contextStart": start, "contextEnd": end, "summary": as_text(exp.get("summary")),
                     "points": points, "items": items, "generated": gen_out, "nonText": None}
            if not block["summary"] and not gen:
                problems.append(f"{where}: needs a summary of what this file does")
            if block_kind in REMOVAL_NOTE_KINDS:
                for r in owned:
                    if r["kind"] == "del" and not TRIVIAL_REMOVAL.match(r["text"]) and not explains(items, r["old"]):
                        problems.append(f"{path}: removed line {r['old']} (step {own}) needs a removed item with "
                                        "whyRemoved, or a changed item whose oldStart-oldEnd covers it")
            by_id[own]["blocks"].append(block)
            coverage.append({"file": path, "step": own, "block": block["id"], "add": add, "del": delete,
                             "keys": [("R" + str(r["new"])) if r["kind"] == "add" else ("L" + str(r["old"])) for r in owned]})

    for key in explanations:
        if key not in used_explanations:
            problems.append(f"explanation for {key[1]} in step {key[0]} matches no block")

    listed_paths = {f["filename"] for f in listed}
    ledger_paths = {f["path"] for f in ledger}
    for missing in sorted(listed_paths - ledger_paths):
        if not any(missing in p for p in problems):
            problems.append(f"{missing}: changed file is missing from the reviewbook")
    for f in ledger:
        keys = [k for c in coverage if c["file"] == f["path"] for k in c["keys"]]
        if len(keys) != len(set(keys)):
            problems.append(f"{f['path']}: some changed lines appear in more than one step")
        if f["nonText"] is None and len(keys) != f["add"] + f["del"]:
            problems.append(f"{f['path']}: {len(keys)} of {f['add'] + f['del']} changed lines are assigned")
    for s in out_steps:
        if not s["blocks"]:
            problems.append(f"step {s['id']!r} shows no changes; every step needs at least one change")

    purpose = authored.get("purpose")
    if not isinstance(purpose, dict):
        problems.append("purpose must be an object")
        purpose = {}
    if not as_text(purpose.get("heading")):
        problems.append("purpose.heading is required, as text")
    if purpose.get("summary") in (None, []):
        problems.append("purpose.summary is required, as a list of text")
    out_purpose = {
        "heading": as_text(purpose.get("heading")),
        "summary": text_list(purpose.get("summary"), "purpose.summary", problems),
        "should": text_list(purpose.get("should"), "purpose.should", problems),
        "shouldNot": text_list(purpose.get("shouldNot"), "purpose.shouldNot", problems),
        "quote": as_text(purpose.get("quote")),
        "answered": [],
    }
    if purpose.get("quote") is not None and not isinstance(purpose["quote"], str):
        problems.append("purpose.quote must be text")
    answered = purpose.get("answered")
    if answered is not None:
        if isinstance(answered, list) and all(isinstance(x, dict) and as_text(x.get("q")) and as_text(x.get("a"))
                                              for x in answered):
            out_purpose["answered"] = [{"q": as_text(x["q"]), "a": as_text(x["a"])} for x in answered]
        else:
            problems.append('purpose.answered must be a list of {"q": ..., "a": ...}')
    # Diagrams and reviewer notes are no longer part of a reviewbook; refuse them rather than drop them silently.
    if "reviewerNotes" in purpose:
        problems.append("purpose.reviewerNotes is not read; remove it")
    for owner, x in [("purpose", purpose)] + [(f"group {g.get('id')!r}", g) for g in groups if isinstance(g, dict)] \
            + [(f"step {s.get('id')!r}", s) for s in steps if isinstance(s, dict)]:
        if "diagrams" in x:
            problems.append(f"{owner}: diagrams are not read; remove them")

    raw_ver = authored.get("verification")
    if raw_ver is not None and not isinstance(raw_ver, dict):
        problems.append("verification must be an object")
    raw_ver = raw_ver if isinstance(raw_ver, dict) else {}
    verification = {"summary": text_list(raw_ver.get("summary"), "verification.summary", problems), "logs": []}
    raw_logs = raw_ver.get("logs", [])
    if not (isinstance(raw_logs, list) and all(isinstance(l, dict) and as_text(l.get("title")) and isinstance(l.get("text"), str)
                                               for l in raw_logs)):
        problems.append('verification.logs must be a list of {"title": ..., "text": ...}')
    else:
        verification["logs"] = [{"title": as_text(l["title"]), "text": l["text"]} for l in raw_logs]
    if raw_ver.get("revision") is not None:
        if not re.fullmatch(r"[0-9a-f]{7,40}", as_text(raw_ver["revision"])):
            problems.append("verification.revision must be a commit hash of 7 to 40 lowercase hex characters")
        else:
            verification["revision"] = as_text(raw_ver["revision"])
    if test_ctx["results"]:
        logs = verification["logs"]
        ran = verification.get("revision", "")
        count = len(test_ctx["results"])
        if not any(as_text(l["text"]) for l in logs):
            problems.append(f"{count} test case(s) report pass or fail, but verification.logs records no test run")
        if not ran:
            problems.append("test results need verification.revision: the commit the recorded tests ran on")
        elif not (len(ran) >= 7 and head.startswith(ran)):
            problems.append(f"verification.revision {ran} is not this PR's head {head}; "
                            "rerun the tests at the head or set the results to null")

    warn.extend(test_ctx.get("warnings", []))

    result = authored.get("result") or {}
    if not isinstance(result, dict):
        problems.append("result must be an object")
        result = {}
    if not as_text(result.get("headline")):
        problems.append("result.headline is required")
    evidence = result.get("evidence") or []
    if not (isinstance(evidence, list) and all(isinstance(e, dict) and as_text(e.get("value")) and as_text(e.get("label"))
                                               for e in evidence)):
        problems.append('result.evidence must be a list of {"value": ..., "label": ...}')
        evidence = []
    evidence = [{"value": as_text(e["value"]), "label": as_text(e["label"])} for e in evidence]

    total_add = sum(f["add"] for f in ledger)
    total_del = sum(f["del"] for f in ledger)
    summary = {
        "files": len(ledger), "listedFiles": len(listed), "add": total_add, "del": total_del, "blocks": serial,
        "unique": not problems,
        "generated": {s: sum(1 for f in ledger if f["generated"] and f["generated"]["status"] == s) for s in sorted(GENERATED_STATUSES)},
        "nonText": sum(1 for f in ledger if f["nonText"]),
        "notReviewed": [f["path"] for f in ledger if f["nonText"] and not f["nonText"].get("reviewed")],
        "warnings": warn,
    }
    text_paths = [f["path"] for f in ledger if f["nonText"] is None]
    content = {
        "format": 2,
        "meta": {
            "repo": repo, "number": pr["number"], "title": pr["title"], "url": pr["html_url"],
            "head": head, "base": base, "headRef": pr["head"].get("ref"), "baseRef": pr["base"].get("ref"),
            "state": "merged" if pr.get("merged") else pr.get("state", ""), "author": (pr.get("user") or {}).get("login"),
            "threadId": thread_id or authored.get("threadId") or "", "fetchedAt": snapshot.get("fetched_at"),
            "headline": authored.get("headline") or pr["title"], "dek": authored.get("dek", ""),
            "related": [{"label": str(r.get("label", "")), "url": str(r.get("url", ""))} for r in authored.get("related") or [] if r.get("url")],
        },
        "purpose": {**out_purpose, "description": pr.get("body") or ""},
        "groups": out_groups,
        "steps": out_steps,
        "files": ledger,
        "source": {p: head_src[p] for p in text_paths if p in head_src},
        "sourceBase": {(f.get("previous") or f["path"]): base_src[f.get("previous") or f["path"]] for f in ledger if f["nonText"] is None and (f.get("previous") or f["path"]) in base_src},
        "coverage": summary,
        "result": {"headline": as_text(result.get("headline")), "body": text_list(result.get("body"), "result.body", problems),
                   "evidence": evidence, "limits": as_text(result.get("limits"))},
        "verification": verification,
        "checks": snapshot.get("checks"),
    }
    report = {"head": head, "base": base, "summary": summary, "files": ledger, "ownership": coverage, "problems": problems}
    return content, report, problems


def gap_row(rows, by_id, prefix):
    owners = []
    for r in rows:
        if r.get("owner") and r["owner"] not in owners:
            owners.append(r["owner"])
    names = ", ".join(by_id[o]["label"] for o in owners if o in by_id)
    return {"kind": "gap", "text": "⋯ " + (prefix + names if names else "unchanged lines skipped") + " ⋯"}


def platform(method, path, body=None, headers=None):
    base = os.environ["PROMPTQL_PLATFORM_API_URL"].rstrip("/") + "/v1"
    request = urllib.request.Request(base + path, data=body, method=method)
    request.add_header("Authorization", "Bearer " + os.environ["PROMPTQL_USER_JWT"])
    for k, v in (headers or {}).items():
        request.add_header(k, v)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def upload(content):
    thread = os.environ["PROMPTQL_THREAD_ID"]
    def put(identifier, title, data):
        status, body = platform("PUT", f"/artifacts/threads/{thread}/{identifier}", json.dumps(data).encode(), {
            "X-PromptQL-Artifact-Type": "text", "Content-Type": "application/json",
            "X-PromptQL-Artifact-Title": title, "X-PromptQL-Artifact-Hidden": "false"})
        if status not in (200, 201):
            raise SystemExit(f"Could not store {identifier}: HTTP {status} {body[:300]!r}")
    put(CONTENT_ID, f"Reviewbook content · {content['meta']['repo']}#{content['meta']['number']}", content)
    for identifier, title, empty in ((STATE_ID, "Reviewbook reviewer state", {"theme": "light", "viewed": {}}),
                                     (COMMENTS_ID, "Reviewbook comments", {"comments": []})):
        status, _ = platform("GET", f"/artifacts/threads/{thread}/{identifier}")
        if status == 404:
            put(identifier, title, empty)
        elif status != 200:
            raise SystemExit(f"Could not read {identifier}: HTTP {status}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--authored", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--report")
    parser.add_argument("--thread-id", default=os.environ.get("PROMPTQL_THREAD_ID"))
    parser.add_argument("--upload", action="store_true", help="store the content and create empty state/comment artifacts if missing")
    args = parser.parse_args()
    with open(args.snapshot) as fh:
        snapshot = json.load(fh)
    with open(args.authored) as fh:
        authored = json.load(fh)
    content, report, problems = assemble(snapshot, authored, args.thread_id)
    if args.report:
        with open(args.report, "w") as fh:
            json.dump(report, fh, indent=2)
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        for p in problems:
            print(" - " + p)
        sys.exit(1)
    with open(args.out, "w") as fh:
        json.dump(content, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    s = content["coverage"]
    print(f"OK: {s['files']} files, +{s['add']}/-{s['del']} lines in {s['blocks']} blocks across {len(content['steps'])} steps; every changed line assigned once")
    for w in s["warnings"]:
        print(" warning: " + w)
    if args.upload:
        upload(content)
        print("Stored reviewbook_content; reviewer state and comments are ready")


if __name__ == "__main__":
    main()
