#!/usr/bin/env python3
"""Compact failure report from Allure results, written for a person or an AI agent (docs/ai/triage.md).

The Allure HTML report is built for people. This script reads the raw results (target/allure-results) and prints
what is needed to decide what to do with each red test: what failed, where, the evidence files, a hint about the
likely cause, and the command that runs just that test.

Usage:
  python tools/allure_summary.py [results_dir] [--json FILE] [--max-message N]

Only the latest result of every test is used (the results directory keeps old runs).

Exit code: 0 = nothing to do, 1 = new failures or a known-defect test that passed (the defect may be fixed),
           2 = no results found.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # test-framework/
RED = {"failed", "broken"}
TEST_PACKAGE = "org.springframework.samples.petclinic.test"
MODULE_BY_PACKAGE = {
    ".test.component.": "component-tests",
    ".test.e2e.": "e2e-tests",
    ".test.core.": "core",
    ".test.ai.": "ai-triage",
}
EVIDENCE = re.compile(r"screenshot|trace|browser|console|request|response|log", re.IGNORECASE)

# (category, pattern on message + exception, what it suggests). The first match wins. These are hints, not verdicts.
HINTS = [
    ("environment",
     r"Connection refused|ConnectException|UnknownHost|NoRouteToHost|Could not find a valid Docker|"
     r"No servers available|Communications link failure|Access denied for user|Cannot connect to the Docker",
     "The stack or Docker is probably not ready. Check the stack (docs/ai/triage.md, section 0); do not edit tests."),
    ("ui-click-blocked",
     r"intercepts pointer events",
     "Another element covers the target. Application defect candidate (see issue #1); never force the click."),
    ("ui-locator-or-timing",
     r"TimeoutError|Timeout \d+ms exceeded|waiting for locator|strict mode violation|"
     r"Target page, context or browser has been closed|PlaywrightException",
     "A locator, a wait or the page state. Open the screenshot and the trace before deciding."),
    ("await-timeout",
     r"ConditionTimeout",
     "An Awaitility condition did not come true. Is the condition wrong, or is the application slow or broken?"),
    ("http-status",
     r"Expected status code <(\d+)> but was <(\d+)>",
     "An HTTP status differs. Compare with the expected behaviour (docs/ai/rules.md): if the test follows it, "
     "this is an application defect; if not, the test is outdated."),
    ("assertion",
     r"AssertionError|Expecting|expected:|Expected ",
     "An assertion on data. Compare the expected and the actual value with the database and the API response."),
    ("test-code",
     r"NullPointerException|IllegalStateException|IllegalArgumentException|ClassCastException|NoSuchElement|"
     r"IndexOutOfBounds|JsonMappingException|UnrecognizedPropertyException",
     "An error in the test, in a page object or in a DTO. Read the first frame in the test code."),
]


@dataclass
class Result:
    name: str
    full_name: str
    status: str
    tags: list[str]
    issues: list[str]
    message: str
    exception: str
    frames: list[str]
    failed_steps: list[str]
    attachments: list[dict]
    module: str | None
    test_class: str
    method: str
    hint_category: str = ""
    hint: str = ""
    rerun: str = ""
    stop: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def known_defect(self) -> bool:
        return "known-defect" in self.tags

    @property
    def target(self) -> str:
        return f"{self.test_class}#{self.method}" if self.method else self.test_class


def module_of(full_name: str) -> str | None:
    for marker, module in MODULE_BY_PACKAGE.items():
        if marker in full_name:
            return module
    return None


def failed_step_chain(steps: list[dict]) -> list[str]:
    for step in steps or []:
        if step.get("status") in RED:
            return [step.get("name", "?")] + failed_step_chain(step.get("steps", []))
    return []


def collect_attachments(node: dict, results_dir: Path) -> list[dict]:
    found = []
    for att in node.get("attachments", []) or []:
        found.append({"name": att.get("name", ""), "type": att.get("type", ""),
                      "path": str(results_dir / att.get("source", ""))})
    for step in node.get("steps", []) or []:
        found.extend(collect_attachments(step, results_dir))
    return found


def classify(message: str, trace: str) -> tuple[str, str]:
    text = message + "\n" + trace[:600]
    for category, pattern, suggestion in HINTS:
        mt = re.search(pattern, text)
        if not mt:
            continue
        if category == "http-status":
            suggestion = f"Expected {mt.group(1)}, got {mt.group(2)}. " + suggestion
        return category, suggestion
    return "unknown", "No pattern matched. Read the trace and the attachments."


def parse(raw: dict, results_dir: Path, max_message: int) -> Result:
    details = raw.get("statusDetails") or {}
    trace = (details.get("trace") or "").replace("\r", "")
    full_message = re.sub(r"\s+", " ", (details.get("message") or "")).strip()
    message = full_message
    playwright = re.match(r"Error \{ message='(.*?)'? name=", message)  # Playwright wraps its own message
    if playwright:
        message = playwright.group(1).rstrip(".") + "."
    if len(message) > max_message:
        message = message[:max_message] + "..."
    full_name = raw.get("fullName", "")
    labels = {lb["name"]: lb["value"] for lb in raw.get("labels", []) if lb.get("name") in ("testClass", "testMethod")}
    if "testClass" in labels:
        # A failure in @BeforeAll or @AfterAll is reported on the class and has no testMethod.
        test_class, method = labels["testClass"].rsplit(".", 1)[-1], labels.get("testMethod", "")
    else:
        parts = full_name.rsplit(".", 2)
        test_class, method = (parts[-2], parts[-1]) if len(parts) >= 2 else (full_name, "")
    tags = [lb["value"] for lb in raw.get("labels", []) if lb.get("name") == "tag"]
    issues = [lk.get("url") or lk.get("name", "") for lk in raw.get("links", []) if lk.get("type") == "issue"]
    frames = []
    for line in trace.split("\n"):
        mt = re.match(rf"\s*at ({re.escape(TEST_PACKAGE)}\.[\w.$]+)\(([^)]+)\)", line)
        if mt and len(frames) < 3:
            frames.append(f"{mt.group(1).rsplit('.', 2)[-2]}.{mt.group(1).rsplit('.', 1)[-1]} ({mt.group(2)})")
    exception = trace.split("\n", 1)[0].split(":", 1)[0].strip() if trace else ""
    module = module_of(full_name)
    result = Result(
        name=raw.get("name", full_name), full_name=full_name, status=raw.get("status", "unknown"), tags=tags,
        issues=issues, message=message, exception=exception, frames=frames,
        failed_steps=failed_step_chain(raw.get("steps", [])),
        attachments=[], module=module, test_class=test_class, method=method, stop=int(raw.get("stop", 0) or 0),
    )
    if result.status in RED:
        attachments = collect_attachments(raw, results_dir)
        relevant = [a for a in attachments if EVIDENCE.search(a["name"])] or attachments
        result.attachments = relevant[:8]
        result.hint_category, result.hint = classify(full_message, trace)
    if module in ("component-tests", "e2e-tests"):
        target = f"{test_class}#{method}" if method else test_class
        result.rerun = f"./mvnw -B test -pl {module} -Dtest={target}"
        if not method:
            result.name += " (setup or teardown of the whole class)"
    return result


def load_results(results_dir: Path, max_message: int) -> tuple[list[Result], list[str]]:
    latest: dict[str, Result] = {}
    warnings: list[str] = []
    for path in sorted(results_dir.glob("*-result.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            warnings.append(f"{path.name}: cannot read ({error})")
            continue
        result = parse(raw, results_dir, max_message)
        key = raw.get("historyId") or result.full_name
        if key not in latest or result.stop >= latest[key].stop:
            latest[key] = result
    return sorted(latest.values(), key=lambda r: (r.module or "", r.test_class, r.method)), warnings


def render(results: list[Result], results_dir: Path, warnings: list[str]) -> str:
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    new_failures = [r for r in results if r.status in RED and not r.known_defect]
    known_red = [r for r in results if r.status in RED and r.known_defect]
    fixed = [r for r in results if r.status == "passed" and r.known_defect]
    skipped = [r for r in results if r.status == "skipped"]

    out = [f"# Allure summary: {results_dir}", ""]
    out.append("Tests (latest result of each): " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    out.append(f"New failures: {len(new_failures)} | known defects still red: {len(known_red)} | "
               f"known-defect tests that passed: {len(fixed)} | skipped: {len(skipped)}")
    for w in warnings:
        out.append(f"WARNING: {w}")
    out.append("")

    out.append(f"## New failures that need triage ({len(new_failures)})")
    out.append("")
    if not new_failures:
        out.append("None.")
        out.append("")
    for i, r in enumerate(new_failures, start=1):
        out.append(f"### {i}. {r.name}")
        out.append(f"- status: {r.status} | module: {r.module or '?'} | test: {r.target}")
        out.append(f"- tags: {', '.join(r.tags) or '-'}")
        if r.failed_steps:
            out.append(f"- failed step: {' > '.join(r.failed_steps)}")
        out.append(f"- exception: {r.exception or '-'}")
        out.append(f"- message: {r.message or '-'}")
        if r.frames:
            out.append("- test code frames: " + "; ".join(r.frames))
        for a in r.attachments:
            out.append(f"- evidence: {a['name']} -> {a['path']}")
        out.append(f"- hint ({r.hint_category}, a hint and not a verdict): {r.hint}")
        if r.rerun:
            out.append(f"- rerun: `cd test-framework && {r.rerun}`")
        out.append("")

    if fixed:
        out.append(f"## Known-defect tests that PASSED: the defect may be fixed ({len(fixed)})")
        out.append("")
        out.append("Check the issue. If it is fixed, remove the known-defect tag and the Issue prefix, then close the issue.")
        out.append("")
        for r in fixed:
            out.append(f"- {r.name} ({r.target}) {', '.join(r.issues)}")
        out.append("")

    if known_red:
        out.append(f"## Known defects, red as expected ({len(known_red)})")
        out.append("")
        out.append("| issue | test | message |")
        out.append("|---|---|---|")
        for r in known_red:
            issue = ", ".join(i.rsplit("/", 1)[-1] for i in r.issues) or "?"
            out.append(f"| #{issue} | {r.target} | {r.message[:110].replace('|', '/')} |")
        out.append("")

    if skipped:
        out.append(f"## Skipped ({len(skipped)})")
        out.append("")
        out.extend(f"- {r.target}" for r in skipped)
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results_dir", nargs="?", default=str(ROOT / "target" / "allure-results"))
    parser.add_argument("--json", metavar="FILE", help="also write the full result as JSON")
    parser.add_argument("--max-message", type=int, default=300)
    args = parser.parse_args(argv)

    results_dir = Path(args.results_dir)
    if not results_dir.is_dir():
        print(f"No such directory: {results_dir}", file=sys.stderr)
        return 2
    results, warnings = load_results(results_dir, args.max_message)
    if not results:
        print(f"No *-result.json files in {results_dir}. Did the tests run?", file=sys.stderr)
        return 2

    print(render(results, results_dir, warnings))
    if args.json:
        payload = [{k: v for k, v in r.__dict__.items() if k != "extra"} | {"known_defect": r.known_defect}
                   for r in results]
        Path(args.json).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    needs_action = any(r.status in RED and not r.known_defect for r in results) or \
        any(r.status == "passed" and r.known_defect for r in results)
    return 1 if needs_action else 0


if __name__ == "__main__":
    sys.exit(main())
