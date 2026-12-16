# Writing a test

Read `rules.md` first. This file says where a test goes and what it looks like.

## 1. Choose the layer

| You want to check | Module and package | Base class | Tags |
|---|---|---|---|
| The behaviour of one service (status codes, validation, DB rows) | `component-tests/.../customers`, `.../vets`, `.../visits` | `BaseComponentTest` (or `BaseVisitsTest`) | `component` |
| Routing, fallback, retry, circuit breaker, owner aggregate of the gateway | `component-tests/.../gateway` | `BaseGatewayTest` | `component` |
| A flow through the whole stack, by API | `e2e-tests/.../e2e/api` | `BaseE2ETest` | `api` |
| A flow in the browser | `e2e-tests/.../e2e/ui` | `BaseUiE2ETest` | `ui` |
| UI, API and DB agree | `e2e-tests/.../e2e/hybrid` | `BaseUiE2ETest` | `hybrid` |

Add `negative` when the test checks a refusal or an error. Add `smoke` only for the two main flows. Add
`known-defect` only as described in section 5.

Before writing, open the nearest existing test of the same layer and copy its shape.

## 2. Shape of a test

An API E2E test (from `VisitsApiE2ETest`):

```java
@Epic("E2E Tests")
@Feature("Visits API")
@Tag("api")
public class VisitsApiE2ETest extends BaseE2ETest {

    @Test
    @Story("Visits per pet")
    @DisplayName("A pet without visits gets an empty list, not an error")
    void shouldReturnEmptyListForPetWithoutVisits() {
        int ownerId = createOwnerViaApi(TestDataGenerator.generateOwnerRequest());
        int petId = addPetViaApi(ownerId, TestDataGenerator.generatePetRequest(1));

        assertThat(petClinicClient.getVisitDtos(ownerId, petId)).isEmpty();
    }
}
```

- Setup goes through the helpers of the base class (`createOwnerViaApi`, `addPetViaApi`, `addVisitViaApi`). They
  check the status and register the owner for cleanup (V04).
- Arrange, act, assert, separated by blank lines. No comments that repeat the code.
- Assertions: AssertJ (`assertThat`) for objects and lists, REST Assured `then().statusCode(...)` for the response.
- Persistence is checked with the DAOs (`ownerDao`, `petDao`, `visitDao`), not with the API that is being tested.
- Names: the method says what is expected (`shouldReject...`, `...IsNotFound`); the `@DisplayName` says it for a reader
  of the report, in one sentence.
- Parameterized tests name each case: `@ParameterizedTest(name = "telephone \"{0}\" is rejected with 400")`.
- Waiting: Awaitility with a named condition (`await("the gateway gives up").atMost(...).until(...)`).

A UI test uses page objects from `e2e/pages`. Rules for pages: `rules.md` (R03, R04, R05, R09) and `CLAUDE.md`.
Pages never change test data and never hide a failing step. A new page object extends `BasePage`, or `FormPage` for a form.

## 3. Data

`TestDataGenerator.generateOwnerRequest()`, `generatePetRequest(typeId)`, `generateVisitRequest()`. Pet type ids
come from the seed data (1 cat, 2 dog, ...). Do not hard-code names or telephones. Invalid values are built from a
valid request with one field changed, so the test shows which field matters.

## 4. Before you call it done

1. `python tools/check_rules.py` is green.
2. The module compiles: `./mvnw -B test-compile -pl <module> -am`.
3. The new test ran, and you read its result: `python tools/allure_summary.py` (see `triage.md`).
4. The test was seen to fail for the right reason (V07). For a new assertion that is quick: change the expected value
   once, watch it go red, change it back. Say in the report that you did it.
5. The rest of the class still passes.

## 5. When the new test finds a defect

A red test that asserts the expected behaviour (`rules.md`, "Expected behaviour") is a finding, not a mistake. Do not
change the test to match the application (A02).

1. Reproduce it outside the test (a direct request to the API or a look at the database) and compare with the
   expected behaviour. Say which source says so. Two independent signals are enough.
2. Write the issue text (`triage.md`, "Issue draft"). Ask the user to create it; do not invent a number (A04).
3. When the number is known, mark the test:

```java
@Tag("known-defect")
@Test
@Story("Visit to a missing pet")
@Issue("https://github.com/igreukrnet/petclinic/issues/4")
@DisplayName("Issue #4: adding a visit to a pet that does not exist returns 404, not 500")
void shouldReturn404WhenVisitIsAddedToMissingPet() { ... }
```

4. Add a row to the defect table in `README.md`.
5. `check_rules.py` (R06) confirms the number in the name and in `@Issue` match.

`known-defect` tests are excluded from the main run (`-Dgroups=!known-defect`) and run as an informational step.
