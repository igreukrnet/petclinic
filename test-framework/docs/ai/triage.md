# Running tests and triaging failures

The goal: every red test ends in one of four places, with evidence. The agent never "makes it green" by weakening a
test (A02, A03).

## 0. Prepare

- JDK 21 in `JAVA_HOME` (the build stops at `validate` otherwise).
- Component tests: Docker is running and the app JARs are built (`cd app && mvn -B clean package -DskipTests spring-boot:repackage`).
- E2E tests: the stack is up and ready. `docker compose -f docker-compose.test.yml up -d --wait`, then the gateway
  answers 200 on `/api/customer/owners`, `/api/vet/vets`, `/api/visit/owners/1/pets/1/visits` and
  `/api/gateway/owners/1` (the last one needs visits-service in Eureka). If visits-service crashed with
  `Failed to open the referenced table 'pets'`, start it again. For a clean baseline: `docker compose ... down -v`.
- Remove old results first, so that the summary shows this run only: delete `test-framework/target/allure-results`.

## 1. Run

From `test-framework/` (use `mvnw.cmd` on Windows):

```
./mvnw -B test -pl component-tests "-Dgroups=!known-defect"
./mvnw -B test -pl e2e-tests "-Dgroups=!known-defect"
./mvnw -B test -pl e2e-tests -Dtest=VisitsApiE2ETest#shouldReturnEmptyListForPetWithoutVisits   # one test
```

`!known-defect` must be fully green. Run `-Dgroups=known-defect` to see the known defects.

**`BUILD SUCCESS` with `Skipped: N` is not a pass.** Component tests are skipped, not failed, when Docker is not
running (Testcontainers finds no Docker environment). Read the `Tests run` line: the test counts only when `Skipped: 0`
for it. `allure_summary.py` also prints the skipped count.

## 2. Read the result

```
python tools/allure_summary.py            # Markdown report of the latest results
python tools/allure_summary.py --json out.json
```

It lists new failures with the failed step, the message, the first frames in the test code, the evidence files
(screenshot, trace, request and response), a hint about the cause, and the command to rerun that test. Known
defects that are red are in a table. A `known-defect` test that **passed** is reported too: the defect may be fixed.

Read the evidence before deciding: for a UI test open the screenshot and look at the page; for an API test read the
request and the response attachments.

## 3. Classify each new failure

```
red test
 |
 +-- the stack or Docker is not ready (connection refused, no servers available, pool init failed)?
 |        -> ENVIRONMENT: fix the setup (section 0), rerun. Do not touch tests.
 |
 +-- does the test assert the expected behaviour (rules.md, "Expected behaviour")?
 |     |
 |     +-- yes, and the application answers differently (confirmed outside the test)
 |     |        -> APPLICATION DEFECT: section 4b.
 |     |
 |     +-- no: no source of expected behaviour supports the test, or the behaviour was changed on purpose
 |              -> TEST IS OUTDATED: fix the assertion to the expected behaviour (and say why).
 |
 +-- the failure is in the test code: wrong locator, missing wait, bad data, state left by another test, DTO mismatch
          -> TEST BUG: section 4a.
```

A failure is an application defect only with evidence: the same wrong behaviour reproduced without the test (direct
request, database), and a statement of which source says what is expected. A timeout on a click is a candidate: check what
covers the element in the screenshot (issue #1 is a chat box that intercepts clicks).

If you cannot tell, say so: list what was checked and what would settle it.

## 4. Act

### 4a. Test bug or outdated test

Allowed: a better locator (role, label, text; not a position), a Playwright wait for a sure signal, Awaitility with a
named condition, correct test data, cleanup, a DTO fix, a corrected expectation that follows the expected behaviour.

Forbidden: everything in `rules.md` R01 to R05 and A02, A03. No retries, no longer timeouts as the only fix, no
`@Disabled`, no `try/catch` around the failing line.

After the change: `python tools/check_rules.py`, then rerun that test with the command from the summary, then the
whole class, then the module with `-Dgroups=!known-defect`. At most 3 attempts per test (A05).

### 4b. Application defect

1. Do not change the test's expectation.
2. Check that the defect is not already known: the table in `README.md` and the open issues.
3. Known: add `@Tag("known-defect")`, `@Issue` and the `Issue #N:` name prefix (see `test-writing.md`, section 5).
4. New: write the issue draft below and ask the user to create it. After the number exists, mark the test.

Issue draft:

```
Title: <the wrong behaviour in one line>
Found by: <test class#method, module>
Steps: <the request or clicks, with data>
Expected: <what should happen, with the source: validation rule, HTTP semantics, ...>
Actual: <status, body or screen>
Evidence: <screenshot, trace, request/response, SQL result>
```

### 4c. Environment

Fix or report the setup. Say which URL or container was not ready.

### 4d. A known-defect test passed

Check the issue. If it is fixed, remove `known-defect`, the `Issue #N:` prefix and `@Issue`; update the table in
`README.md`; tell the user so the issue can be closed.

## 5. Report

Open with what is stuck or skipped (A08). Then, for each failure: classification, evidence, the change made or the
issue draft, and the result of the rerun. End with the result of the full `!known-defect` run, and the list of
changed files. Do not commit unless asked (A07).

Changes beyond the direct cause go under their own heading, "Additional changes", each with the reason and the
evidence (A06). Never fold them into the description of the fix. When the flaw may exist elsewhere, say how the other
tests were checked (the search used) and which ones are affected.
