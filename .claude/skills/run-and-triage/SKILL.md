---
name: run-and-triage
description: Run petclinic test-framework tests, read the Allure results, classify every red test (test bug, outdated test, environment, application defect, fixed defect) and repair test bugs without hiding defects. Use when asked to run the tests, check why tests fail, or fix failing tests.
---

Run and triage: $ARGUMENTS

If no scope is given, use the E2E and component tests without `known-defect`. Work from the repo root. The full
procedure, the decision tree and the report format are in `test-framework/docs/ai/triage.md`; read it first, with
`test-framework/docs/ai/rules.md` (the A rules apply to everything you do here).

## Steps

1. **Prepare** (`triage.md`, section 0). JDK 21 in `JAVA_HOME`. Docker for component tests. For E2E, the stack up and
   the four gateway URLs answering 200. Delete `test-framework/target/allure-results`. If something is missing and
   you cannot fix it, say so first and run what you can.
2. **Run** the scope from `test-framework/`:
   - `./mvnw -B test -pl component-tests "-Dgroups=!known-defect"`
   - `./mvnw -B test -pl e2e-tests "-Dgroups=!known-defect"`
   - one test: `-Dtest=<Class>#<method>`
   Use `-Dgroups=known-defect` only when asked about known defects. `BUILD SUCCESS` with `Skipped: N` is not a pass
   (no Docker means skipped component tests): check the skipped count.
3. **Summarize.** `python test-framework/tools/allure_summary.py`. Work from this report. For each new failure open
   the evidence it lists (screenshot, trace, request and response) before you decide anything.
4. **Classify** each new failure with the tree in `triage.md`, section 3. A failure is an application defect only
   with evidence reproduced outside the test.
5. **Act** (`triage.md`, section 4):
   - test bug or outdated test: fix the test, then `python test-framework/tools/check_rules.py`, rerun that test
     (the summary prints the command), then its class, then the module. At most 3 attempts per test (A05).
   - environment: fix or report the setup, rerun.
   - application defect: no change to the expectation. Write the issue draft and ask the user to create it. After
     the number exists, mark the test (`test-writing.md`, section 5).
   - a known-defect test passed: check the issue and report it as possibly fixed.
6. **Finish with a clean run** of the scope with `-Dgroups=!known-defect`, and read the summary again. It must show
   no new failures. If it does not, say what is left and why.
7. **Report** as in `triage.md`, section 5: stuck or skipped first, then each failure with class, evidence, action
   and rerun result, then the changed files. Anything beyond the direct cause goes under its own heading,
   "Additional changes", with the reason (A06). Do not commit unless asked (A07).

Never: change `app/`, bend an expectation to the current behaviour, add retries, sleeps, `@Disabled`, forced clicks
or swallowed exceptions to get green (A01 to A03).
