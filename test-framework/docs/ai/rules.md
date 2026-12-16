# Rules for tests and for the agent that writes them

Every rule has an id. `tools/check_rules.py` finds the `R` rules in the source; a reviewer finds the `V` rules; the
`A` rules limit what an AI agent may do on its own. A violation message names the id, so the fix can be looked up here.

The long form of the Page Object rules is in the root `CLAUDE.md` (section "Page Object rules"). This file is the
short, checkable form.

## R: checked by `tools/check_rules.py`

| Id | Rule | Why |
|---|---|---|
| R00 | A `// rules:allow Rnn: reason` comment must give a reason. | An unexplained exception is a hole in the rules. |
| R01 | No `Thread.sleep`. Wait for a condition: Playwright `waitFor` or `PlaywrightAssertions`, Awaitility. | A sleep is either too short (flaky) or too long (slow) and hides what is awaited. |
| R02 | No forced clicks (`setForce(true)`). | If a click fails, the application is wrong. Forcing it hides the defect (issue #1 is such a case). |
| R03 | No empty `catch`, no variable called `ignored`. In page objects a `catch` must rethrow with more context. | A failed wait must fail the test with its own message. |
| R04 | Page objects do not change the page with scripts: no `noValidate`, `removeAttribute`, `dispatchEvent`, `.style`, `setCustomValidity`, `input.value = ...`. Reading with `evaluate` is fine. | The test must show what a user sees. |
| R05 | No `networkidle` wait. | It waits for something that may never come. Wait for a sure signal, such as a heading. |
| R06 | A `known-defect` test has `@Issue` and a `@DisplayName` that starts with `Issue #N:`, with the same `N`. The tag may be on the class. | The report and the code say which defect the test is for. |
| R07 | Every test method has a `@DisplayName` (or `@ParameterizedTest(name = ...)`). | The Allure report is read by people. |
| R08 | No mutable `static` fields in `e2e-tests` and `component-tests`. | Test classes share no state. |
| R09 | `page.navigate` only in `BasePage`. Pages are reached by clicks. | Deep links answer 404 (a known defect); a user clicks. |
| R10 | A test class has `@Epic` and `@Feature`. | The report is grouped by them. |
| R11 | Tags come from the list: `smoke`, `api`, `hybrid`, `ui`, `negative`, `component`, `known-defect`. | `-Dgroups=...` relies on them. |
| R12 | `@Disabled` gives a reason. | A skipped test is a hidden gap. |

A rule may be suppressed on one line, with the reason, when the code is right and the rule is not:

```java
// rules:allow R03: the screenshot is a diagnostic; a failure to take it must not hide the test failure
```

Use it rarely. The reviewer asks about every suppression.

## Expected behaviour

The application has no formal API contract. "What it should do" comes from, in this order:

1. The rules the application states itself: validation annotations and constraints in the service sources, the schema
   (`app/` may be read, never changed), `app/README.md`.
2. HTTP semantics: 404 for a missing resource, 400 for invalid input, 503 when a dependency is down, 201 on create.
3. What a user sees and expects in the UI.
4. The existing, passing tests of the same area (they record decisions already made).

When these disagree or say nothing, the behaviour is undefined: ask the user, do not pick one (issue #13 is such a case).

## V: checked by a reviewer (a person, or the self-review step of the `write-test` skill)

| Id | Rule |
|---|---|
| V01 | The test asserts the behaviour the application should have (see "Expected behaviour"), not the behaviour it has now. |
| V02 | One behaviour per test. The `@DisplayName` states it in one sentence a user could read. |
| V03 | Test data comes from `TestDataGenerator`; no hard-coded owners, no ids that exist only on one machine. Seed data of the application (for example owner 6, pet 7) only where the test says so. |
| V04 | Data a test creates is removed: `createOwnerViaApi` or `trackOwner` right after creation. A test never depends on the order of tests. |
| V05 | State is checked at the right level: the response for API tests, the database through the DAOs for persistence, the page for UI. A hybrid test compares two levels. |
| V06 | Assertions say what they compare (`as(...)`, AssertJ `extracting`). A test that cannot fail is not a test. |
| V07 | A new test fails for the right reason: before it is accepted, it was seen red against a wrong value or a broken precondition, or it covers a known defect and fails on purpose. |
| V08 | Layer and module are right: behaviour of one service -> `component-tests`; whole stack, API -> `e2e-tests/api`; browser -> `e2e-tests/ui`; consistency of UI, API and DB -> `e2e-tests/hybrid`. |
| V09 | A `catch` that does not rethrow (diagnostics, cleanup) explains why in a comment and cannot hide a test failure. |

## A: limits for an AI agent

| Id | Limit |
|---|---|
| A01 | Never change `app/`. The application is the system under test. |
| A02 | Never change an expected value to match what the application does now. A wrong application is a defect: a failing test is correct. |
| A03 | Never hide a failure: no `try/catch`, retry loops, forced clicks, scripts, sleeps or `@Disabled` to make a test pass. |
| A04 | A confirmed application defect becomes a `known-defect` test with an issue. The agent writes the issue text; the user approves creating it. Never invent an issue number. |
| A05 | At most 3 fix attempts for one test. After that, stop and report what was tried and what is known. |
| A06 | Fix only what the evidence points at. Do not refactor, rename or reformat code that is not part of the failure. A change beyond the direct cause (a second weakness found on the way, the same flaw in another test) is allowed only when it is reported under its own heading with the reason, and it goes in its own commit. |
| A07 | Do not commit, push, or create issues and pull requests unless the user asks. Never commit keys or passwords. |
| A08 | Report honestly: a skipped step, a test that was not run, a guess. Say it in the first lines of the report. |
