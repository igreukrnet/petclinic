# Working with an AI agent on this framework

An AI agent (Claude Code) writes and repairs tests here under rules that code can check. The idea: the model is
free to write, but nothing it writes is accepted on its word. Rules are checked by a script, results are read from
Allure, and a short list of limits keeps it from "fixing" a failure by hiding it.

```
 request ──> write-test skill ──> rules.md + test-writing.md
                 │
                 ▼
          write the test ──> tools/check_rules.py ──> compile ──> run that test
                 ▲                  │ violations                       │
                 └──────────────────┘                                  ▼
                                                      tools/allure_summary.py (Allure results)
                                                                       │
                                 run-and-triage skill <────────────────┘
                                         │
        ┌──────────────┬────────────────┼─────────────────────┐
        ▼              ▼                ▼                     ▼
   test bug       environment     application defect    known defect fixed
   fix the test   fix the setup   known-defect test +   remove the tag,
   (max 3 tries)  rerun           issue draft (user     update README
                                  creates the issue)
```

## Files

| File | For |
|---|---|
| [`rules.md`](rules.md) | Rules with ids: `R` checked by script, `V` checked by review, `A` limits for the agent. |
| [`test-writing.md`](test-writing.md) | Which module and base class, the shape of a test, data, the done checklist, what to do when a new test finds a defect. |
| [`triage.md`](triage.md) | How to run, read the Allure results, classify a failure, act, and report. |
| `../../tools/check_rules.py` | Static check of the `R` rules. Runs after every edit (hook), in Fast Checks, and in the skills. |
| `../../tools/allure_summary.py` | Compact report of the latest Allure results with evidence, hints and rerun commands. |
| `../../tools/tests/` | Tests of both tools (`python -I tools/tests/test_check_rules.py`). |
| `.claude/skills/write-test`, `.claude/skills/run-and-triage` (repo root) | The two skills that tie it together. |
| `.claude/settings.json` (repo root) | The hook that runs `check_rules.py` after an edit of a Java file. |

## Use

```
/write-test the visits API rejects a visit date in the future      # write, check, run, report
/run-and-triage e2e api                                            # run a scope, triage, repair
```

Without the skills, point the agent at `docs/ai/rules.md` and `docs/ai/triage.md`.

## What is checked by code, and what is not

| Check | By |
|---|---|
| Forbidden constructs (sleep, forced click, swallowed exception, scripts on the page, networkidle, deep links, static state) | `check_rules.py` after every edit and in CI |
| Every known-defect test names its issue, in the code and in the report | `check_rules.py` (R06), `@Issue` in Allure |
| The checker itself | `tools/tests/` (runs in CI) |
| Compiles, the test passes or fails as expected | Maven, Allure |
| The test is meaningful, the layer is right, the data is right | review (`V` rules), a person decides |
| Creating an issue, committing, pushing, merging | the user, always (A04, A07) |

## Why the limits

The expensive failure of an automatic repair loop is a green test that proves nothing: an expectation bent to match a
bug, a retry that hides a race, a forced click over a real defect. The `A` rules forbid these, the `R` rules catch the
common forms in code, and the triage tree sends a real defect to a `known-defect` test with an issue instead of
a quiet edit.

The `ai-triage` module is a different thing: it asks a model to explain a failure inside the test run and attaches
the text to the Allure report. It only explains; it changes nothing.
