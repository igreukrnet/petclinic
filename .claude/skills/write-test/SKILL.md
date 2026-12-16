---
name: write-test
description: Write a new automated test for the petclinic test framework (test-framework/) under the project rules, check it with tools/check_rules.py, run it and read the Allure result. Use when asked to add, write or cover something with a test (API, UI, hybrid or component).
---

Write a test for this request: $ARGUMENTS

Work from the repo root. The rules and the reasons are in `test-framework/docs/ai/`; read the files before you write,
because the code check only catches part of them.

## Steps

1. **Read the rules.** `test-framework/docs/ai/rules.md` and `test-framework/docs/ai/test-writing.md`. For a UI test
   also the "Page Object rules" in `CLAUDE.md`.
2. **Place the test.** Choose the module, package and base class from the table in `test-writing.md`. Open the
   nearest existing test of that layer and follow its shape. If the request is unclear about the expected behaviour,
   use the order in `rules.md` ("Expected behaviour"). If those sources disagree, ask the user.
3. **Write it.** One behaviour per test, data from `TestDataGenerator`, setup through the base-class helpers,
   `@Epic`, `@Feature`, `@Story`, `@DisplayName`, tags from the allowed list. Do not touch `app/` (A01).
4. **Check the rules.** `python test-framework/tools/check_rules.py`. Fix every violation in the code. A
   `rules:allow` comment is for code that is right and a rule that does not fit; it needs a reason.
5. **Compile and run only this test.** From `test-framework/`, with `JAVA_HOME` set to a JDK 21:
   `./mvnw -B test -pl <module> -Dtest=<Class>#<method>` (`mvnw.cmd` on Windows). E2E needs the stack, component
   tests need Docker and the app JARs (`docs/ai/triage.md`, "Prepare"). If the environment is missing, say that the
   test was not run (A08); do not claim it passes. Component tests are skipped without Docker and Maven still
   prints `BUILD SUCCESS`: check that the `Tests run` line shows `Skipped: 0`.
6. **Read the result.** `python test-framework/tools/allure_summary.py`. A green test is not yet proof (next step).
7. **See it fail for the right reason (V07).** Change the expected value once, run, confirm the failure message is the
   one you expect, change it back, run again. If the test is a known-defect test, it must already be red with the
   message that shows the defect.
8. **Self-review** against V01 to V09 in `rules.md`. Write one line per rule that is not obviously met.
9. **If the test is red and the expectation is right**, this is a finding, not an error in the test: follow
   `triage.md` 4b. Do not change the expectation (A02). Do not invent an issue number (A04).
10. **Report.** What was added (files, test names), the rule check result, the run result, the step 7 evidence, the
    review notes. Open with anything that was not done. Do not commit unless asked (A07).
