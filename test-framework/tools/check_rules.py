#!/usr/bin/env python3
"""Static check of the test-framework rules from docs/ai/rules.md.

It reads the Java sources, so it needs no build and runs in a second. The same script is used by
  * the Claude Code hook that runs after every edit of a Java file (--hook),
  * the Fast Checks workflow,
  * the write-test and run-and-triage skills.

Usage:
  python tools/check_rules.py                 check every module
  python tools/check_rules.py File.java ...   check some files
  python tools/check_rules.py --list-rules    print the rule catalog
  python tools/check_rules.py --json          machine-readable result

Exit code: 0 = no violations, 1 = violations, 2 = violations in --hook mode (Claude Code feeds stderr back).

A rule can be suppressed on one line with a comment that gives the reason:
    // rules:allow R03: the cleanup must not hide the real failure
The comment covers its own line, or the next line of code when it stands alone. A suppression without a
reason is itself a violation (R00).
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # test-framework/
MODULES = ("core", "ai-triage", "component-tests", "e2e-tests")
TEST_MODULES = ("component-tests", "e2e-tests")

KNOWN_TAGS = {"smoke", "api", "hybrid", "ui", "negative", "component", "known-defect"}
TEST_ANNOTATIONS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}

RULES = {
    "R00": "A rules:allow suppression must give a reason.",
    "R01": "No Thread.sleep. Wait for a condition (Playwright waits, Awaitility).",
    "R02": "No forced clicks (setForce(true)). A click that fails is an application defect.",
    "R03": "No swallowed exceptions: an empty catch is forbidden everywhere, and in page objects a catch must rethrow.",
    "R04": "Page objects do not change the page with scripts (noValidate, removeAttribute, dispatchEvent, style, value = ...).",
    "R05": "No networkidle waits. Wait for a sure signal.",
    "R06": "A known-defect test has @Issue and a DisplayName that starts with 'Issue #N:' with the same number.",
    "R07": "Every test method has a non-empty @DisplayName (or @ParameterizedTest(name = ...)).",
    "R08": "No mutable static state in e2e-tests and component-tests: test classes share nothing.",
    "R09": "Pages are reached by clicks: page.navigate is allowed only in BasePage.",
    "R10": "A test class has @Epic and @Feature.",
    "R11": "Tags come from the known list: " + ", ".join(sorted(KNOWN_TAGS)) + ".",
    "R12": "@Disabled gives a reason, and the reason names an issue or a cause.",
}


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.message}"


# ---------------------------------------------------------------- lexing

def lex(src: str) -> tuple[str, str]:
    """Return (masked, kept), both as long as src.

    masked: comments and the inside of string, char and text-block literals are blank.
    kept:   comments are blank, literals are intact.
    Newlines survive in both, so offsets and line numbers match the source.
    """
    n = len(src)
    masked: list[str] = []
    kept: list[str] = []
    i = 0

    def blank(text: str) -> str:
        return "".join(c if c == "\n" else " " for c in text)

    while i < n:
        two = src[i:i + 2]
        if two == "//":
            j = src.find("\n", i)
            j = n if j == -1 else j
            masked.append(blank(src[i:j]))
            kept.append(blank(src[i:j]))
            i = j
        elif two == "/*":
            j = src.find("*/", i + 2)
            j = n if j == -1 else j + 2
            masked.append(blank(src[i:j]))
            kept.append(blank(src[i:j]))
            i = j
        elif src.startswith('"""', i):
            j = i + 3
            while j < n and not (src.startswith('"""', j) and src[j - 1] != "\\"):
                j += 1
            j = min(n, j + 3)
            masked.append('"""' + blank(src[i + 3:j - 3]) + '"""')
            kept.append(src[i:j])
            i = j
        elif src[i] in "\"'":
            quote = src[i]
            j = i + 1
            while j < n and src[j] != quote and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(n, j + 1)
            masked.append(quote + blank(src[i + 1:j - 1]) + quote)
            kept.append(src[i:j])
            i = j
        else:
            masked.append(src[i])
            kept.append(src[i])
            i += 1
    return "".join(masked), "".join(kept)


def find_matching(text: str, open_idx: int) -> int:
    pairs = {"(": ")", "{": "}", "[": "]"}
    open_ch = text[open_idx]
    close_ch = pairs[open_ch]
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def member_start(masked: str, pos: int) -> int:
    """Start of the member (class, method, field) that holds pos: just after the previous ; { or }."""
    depth = 0
    for i in range(pos - 1, -1, -1):
        c = masked[i]
        if c == ")":
            depth += 1
        elif c == "(":
            depth = max(0, depth - 1)
        elif depth == 0 and c in ";{}":
            return i + 1
    return 0


def body_start(masked: str, pos: int) -> int:
    depth = 0
    for i in range(pos, len(masked)):
        c = masked[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and c in "{;":
            return i
    return len(masked)


STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')


def strings(text: str) -> list[str]:
    return [m.group(1) for m in STRING.finditer(text)]


@dataclass
class Annotation:
    name: str
    args: str


def annotations(masked_header: str, kept_header: str) -> list[Annotation]:
    found: list[Annotation] = []
    for mt in re.finditer(r"@([A-Za-z_][\w.]*)", masked_header):
        name = mt.group(1).split(".")[-1]
        j = mt.end()
        while j < len(masked_header) and masked_header[j] in " \t\r\n":
            j += 1
        args = ""
        if j < len(masked_header) and masked_header[j] == "(":
            close = find_matching(masked_header, j)
            args = kept_header[j + 1:close]
        found.append(Annotation(name, args))
    return found


# ---------------------------------------------------------------- the checker

@dataclass
class SourceFile:
    rel: str
    parts: tuple[str, ...]
    src: str
    masked: str
    kept: str
    line_starts: list[int] = field(default_factory=list)

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.line_starts, offset)


def load(path: Path, root: Path) -> SourceFile:
    src = path.read_text(encoding="utf-8")
    masked, kept = lex(src)
    starts = [0] + [m.end() for m in re.finditer("\n", src)]
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    return SourceFile(rel, tuple(rel.split("/")), src, masked, kept, starts)


def suppressions(sf: SourceFile) -> tuple[dict[int, set[str]], list[Violation]]:
    """Map line -> rule ids that are allowed there. Also report suppressions without a reason."""
    allowed: dict[int, set[str]] = {}
    problems: list[Violation] = []
    lines = sf.src.split("\n")
    masked_lines = sf.masked.split("\n")
    pattern = re.compile(r"//\s*rules:allow\s+([R0-9, ]+?)\s*(?::\s*(\S.*))?$")
    for idx, text in enumerate(lines, start=1):
        mt = pattern.search(text)
        if not mt:
            continue
        rules = {r.strip() for r in mt.group(1).split(",") if r.strip()}
        if not mt.group(2):
            problems.append(Violation(sf.rel, idx, "R00", "rules:allow needs a reason after the colon"))
            continue
        target = idx
        if masked_lines[idx - 1].strip() == "":  # the comment stands alone: it covers the next line of code
            target = idx + 1
            while target <= len(masked_lines) and masked_lines[target - 1].strip() == "":
                target += 1
        allowed.setdefault(target, set()).update(rules)
    return allowed, problems


class Checker:
    def __init__(self, sf: SourceFile):
        self.sf = sf
        self.violations: list[Violation] = []
        self.allowed, problems = suppressions(sf)
        self.violations.extend(problems)

    def add(self, rule: str, offset: int, message: str, anchor_offsets: tuple[int, ...] = ()) -> None:
        line = self.sf.line(offset)
        lines = {line} | {self.sf.line(a) for a in anchor_offsets}
        if any(rule in self.allowed.get(ln, ()) for ln in lines):
            return
        self.violations.append(Violation(self.sf.rel, line, rule, message))

    # ---- token rules

    def token_rules(self) -> None:
        sf, m, k = self.sf, self.sf.masked, self.sf.kept
        in_pages = sf.parts[0] == "e2e-tests" and "pages" in sf.parts
        module = sf.parts[0]

        for mt in re.finditer(r"\bThread\s*\.\s*sleep\s*\(", m):
            self.add("R01", mt.start(), "Thread.sleep: wait for a condition instead")
        for mt in re.finditer(r"\bsetForce\s*\(\s*true", m):
            self.add("R02", mt.start(), "forced click: report the application defect and let the test fail")
        for mt in re.finditer(r"(?i)networkidle", k):
            self.add("R05", mt.start(), "networkidle wait: wait for a sure signal such as a heading")

        for mt in re.finditer(r"\bcatch\s*\(([^)]*)\)\s*\{", m):
            open_idx = mt.end() - 1
            body = m[open_idx + 1:find_matching(m, open_idx)]
            variable = mt.group(1).split()[-1] if mt.group(1).split() else ""
            if body.strip() == "":
                self.add("R03", mt.start(), "empty catch block swallows the exception")
            elif re.fullmatch(r"ignored?|unused", variable):
                self.add("R03", mt.start(), f"catch variable '{variable}' says the exception is ignored")
            elif in_pages and not re.search(r"\bthrow\b", body):
                self.add("R03", mt.start(), "a catch in a page object must rethrow with more context")

        if in_pages:
            forbidden = [
                (r"noValidate", "form.noValidate"),
                (r"removeAttribute\s*\(", "removeAttribute"),
                (r"dispatchEvent", "synthetic events"),
                (r"\.style\b", "style changes"),
                (r"setCustomValidity", "setCustomValidity"),
                (r"reportValidity\s*=", "reportValidity override"),
                (r"(?<![=!<>])\.value\s*=(?!=)", "writing input.value"),
            ]
            for pattern, what in forbidden:
                for mt in re.finditer(pattern, k):
                    self.add("R04", mt.start(), f"{what}: do not make the UI look valid with scripts")

        if module == "e2e-tests" and sf.parts[-1] != "BasePage.java":
            for mt in re.finditer(r"\.\s*navigate\s*\(", m):
                self.add("R09", mt.start(), "page.navigate: reach the page by clicks (BasePage.clickNavigation)")

        if module in TEST_MODULES:
            field_pattern = re.compile(
                r"^[ \t]*(?:(?:private|protected|public)[ \t]+)?static[ \t]+"
                r"(?!final\b|class\b|interface\b|enum\b|record\b)"
                r"[\w<>\[\],.? \t]+?[ \t]+\w+[ \t]*(?:=[^;]*)?;",
                re.MULTILINE,
            )
            for mt in field_pattern.finditer(m):
                self.add("R08", mt.start(), "mutable static field: keep state in instance fields")

        for mt in re.finditer(r"@Disabled\b(?!\s*\(\s*\"\s*\S)", k):
            self.add("R12", mt.start(), "@Disabled without a reason")

    # ---- test classes and methods

    def test_rules(self) -> None:
        sf = self.sf
        if sf.parts[0] not in TEST_MODULES or "test" not in sf.parts[:3]:
            return
        m, k = sf.masked, sf.kept

        class_match = None
        for mt in re.finditer(r"\b(?:class|interface|enum|record)\s+(\w+)", m):
            if m.count("{", 0, mt.start()) - m.count("}", 0, mt.start()) == 0:
                class_match = mt
                break
        class_anns: list[Annotation] = []
        if class_match:
            start = member_start(m, class_match.start())
            class_anns = annotations(m[start:class_match.start()], k[start:class_match.start()])
        class_tags = {s for a in class_anns if a.name == "Tag" for s in strings(a.args)[:1]}

        tests = []
        for mt in re.finditer(r"@(?:[A-Za-z_]\w*\.)*(" + "|".join(TEST_ANNOTATIONS) + r")\b", m):
            start = member_start(m, mt.start())
            end = body_start(m, mt.start())
            header_m, header_k = m[start:end], k[start:end]
            if any(t[0] == start for t in tests):  # two test annotations on one method
                continue
            name_match = None
            for nm in re.finditer(r"(\w+)\s*\(", header_m):
                if nm.start() > 0 and header_m[nm.start() - 1] == "@":
                    continue
                before = header_m[:nm.start()]
                if re.search(r"@[\w.]*\s*$", before):
                    continue
                name_match = nm
                break
            name_offset = start + (name_match.start(1) if name_match else 0)
            tests.append((start, name_offset, annotations(header_m, header_k)))

        for start, name_offset, anns in tests:
            first_code = start + len(m[start:]) - len(m[start:].lstrip())
            anchors = (first_code,)
            display = next((" ".join(strings(a.args)) for a in anns if a.name == "DisplayName"), None)
            if display is None:  # @ParameterizedTest(name = "...") names the test too
                display = next((n.group(1) for a in anns if a.name in ("ParameterizedTest", "RepeatedTest")
                                if (n := re.search(r'\bname\s*=\s*"((?:[^"\\\n]|\\.)*)"', a.args))), None)
            method_tags = {s for a in anns if a.name == "Tag" for s in strings(a.args)[:1]}
            tags = class_tags | method_tags

            if display is None or display.strip() == "":
                self.add("R07", name_offset, "test method has no @DisplayName", anchors)

            for tag in sorted(method_tags - KNOWN_TAGS):
                self.add("R11", name_offset, f"unknown tag '{tag}'", anchors)

            if "known-defect" in tags:
                issues = [v for a in anns if a.name == "Issue" for v in strings(a.args)[:1]]
                numbers = {n.group(1) for v in issues if (n := re.search(r"(\d+)\s*$", v))}
                if not issues:
                    self.add("R06", name_offset, "known-defect test has no @Issue", anchors)
                title = re.match(r"\s*Issue #(\d+):", display or "")
                if not title:
                    self.add("R06", name_offset, "DisplayName of a known-defect test must start with 'Issue #N:'", anchors)
                elif numbers and title.group(1) not in numbers:
                    self.add("R06", name_offset,
                             f"DisplayName says #{title.group(1)} but @Issue points to #{', #'.join(sorted(numbers))}",
                             anchors)

        if class_match:
            class_offset = class_match.start()
            for tag in sorted(class_tags - KNOWN_TAGS):
                self.add("R11", class_offset, f"unknown tag '{tag}'")
            if tests:
                names = {a.name for a in class_anns}
                for needed in ("Epic", "Feature"):
                    if needed not in names:
                        self.add("R10", class_offset, f"test class has no @{needed}")

    def run(self) -> list[Violation]:
        self.token_rules()
        self.test_rules()
        return sorted(set(self.violations), key=lambda v: (v.path, v.line, v.rule))


def java_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for module in MODULES:
        base = root / module / "src"
        if base.is_dir():
            files.extend(sorted(base.rglob("*.java")))
    return files


def check_files(paths: list[Path], root: Path) -> list[Violation]:
    violations: list[Violation] = []
    for path in paths:
        try:
            sf = load(path, root)
        except ValueError:  # outside the root
            continue
        if sf.parts[0] not in MODULES:
            continue
        violations.extend(Checker(sf).run())
    return violations


def check_tree(root: Path) -> list[Violation]:
    return check_files(java_files(root), root)


def hook_target(stdin_text: str) -> Path | None:
    try:
        payload = json.loads(stdin_text)
        file_path = payload.get("tool_input", {}).get("file_path")
    except (ValueError, AttributeError):
        return None
    if not file_path or not str(file_path).endswith(".java"):
        return None
    return Path(file_path)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="Java files to check (default: every module)")
    parser.add_argument("--root", default=str(ROOT), help="test-framework directory")
    parser.add_argument("--hook", action="store_true", help="read a Claude Code hook payload from stdin")
    parser.add_argument("--json", action="store_true", help="print violations as JSON")
    parser.add_argument("--list-rules", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)

    if args.list_rules:
        for rule, text in RULES.items():
            print(f"{rule}  {text}")
        return 0

    if args.hook:
        target = hook_target(sys.stdin.read())
        if target is None or not target.is_file():
            return 0
        violations = check_files([target], root)
        if violations:
            print("Rule violations (see test-framework/docs/ai/rules.md):", file=sys.stderr)
            for v in violations:
                print(f"  {v}", file=sys.stderr)
            return 2
        return 0

    paths = [Path(f) for f in args.files] if args.files else java_files(root)
    violations = check_files(paths, root)
    if args.json:
        print(json.dumps([v.__dict__ for v in violations], indent=2))
    else:
        for v in violations:
            print(v)
        checked = len(paths)
        print(f"\n{len(violations)} violation(s) in {checked} file(s)." if violations
              else f"OK: {checked} file(s) follow the rules.")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
