"""Tests of tools/check_rules.py: every rule fires on a violation and stays quiet on clean code."""
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_rules  # noqa: E402

CLEAN_TEST = """
    package p;
    @Epic("E")
    @Feature("F")
    @Tag("api")
    class FooE2ETest {
        @Test
        @DisplayName("Something is true")
        void something() {
        }
    }
"""


def test_class(body: str, class_annotations: str = '@Epic("E") @Feature("F") @Tag("api")') -> str:
    return f"""
        package p;
        {class_annotations}
        class FooE2ETest {{
            {body}
        }}
    """


class CheckRulesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def rules(self, rel: str, src: str) -> list[str]:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(src), encoding="utf-8")
        return [v.rule for v in check_rules.check_files([path], self.root)]

    TEST_FILE = "e2e-tests/src/test/java/p/FooE2ETest.java"
    PAGE_FILE = "e2e-tests/src/main/java/p/pages/FooPage.java"

    def test_clean_class_has_no_violations(self):
        self.assertEqual(self.rules(self.TEST_FILE, CLEAN_TEST), [])

    def test_r01_thread_sleep(self):
        src = test_class('@Test @DisplayName("x") void a() throws Exception { Thread.sleep(10); }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R01"])

    def test_r01_ignores_comments_and_strings(self):
        src = test_class('''
            // Thread.sleep(10) is forbidden
            @Test @DisplayName("x") void a() { String s = "Thread.sleep(1)"; }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_r02_forced_click(self):
        src = test_class('@Test @DisplayName("x") void a() { link.click(new ClickOptions().setForce(true)); }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R02"])

    def test_r03_empty_catch(self):
        src = test_class('@Test @DisplayName("x") void a() { try { f(); } catch (Exception e) { } }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R03"])

    def test_r03_catch_with_only_a_comment_is_empty(self):
        src = test_class('@Test @DisplayName("x") void a() { try { f(); } catch (Exception e) { /* later */ } }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R03"])

    def test_r03_ignored_variable(self):
        src = test_class('@Test @DisplayName("x") void a() { try { f(); } catch (Exception ignored) { log(); } }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R03"])

    def test_r03_page_catch_must_rethrow(self):
        page = """
            package p.pages;
            class FooPage {
                void a() { try { f(); } catch (RuntimeException e) { log(e); } }
            }
        """
        self.assertEqual(self.rules(self.PAGE_FILE, page), ["R03"])

    def test_r03_page_catch_that_rethrows_is_fine(self):
        page = """
            package p.pages;
            class FooPage {
                void a() { try { f(); } catch (RuntimeException e) { throw new AssertionError("more context", e); } }
            }
        """
        self.assertEqual(self.rules(self.PAGE_FILE, page), [])

    def test_r04_script_that_changes_the_page(self):
        page = """
            package p.pages;
            class FooPage {
                void a() { form.evaluate("f => f.noValidate = true"); }
            }
        """
        self.assertEqual(self.rules(self.PAGE_FILE, page), ["R04"])

    def test_r04_writing_value_with_script(self):
        page = """
            package p.pages;
            class FooPage {
                void a() { input.evaluate("el => { el.value = 'x'; }"); }
            }
        """
        self.assertEqual(self.rules(self.PAGE_FILE, page), ["R04"])

    def test_r04_reading_is_fine(self):
        page = """
            package p.pages;
            class FooPage {
                String a() { return String.valueOf(input.evaluate("el => el.validationMessage")); }
                boolean b() { return input.evaluate("el => el.value == ''") != null; }
            }
        """
        self.assertEqual(self.rules(self.PAGE_FILE, page), [])

    def test_r05_networkidle(self):
        src = test_class('@Test @DisplayName("x") void a() { page.waitForLoadState(LoadState.NETWORKIDLE); }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R05"])

    def test_r06_known_defect_without_issue(self):
        src = test_class('@Tag("known-defect") @Test @DisplayName("Issue #4: a visit is 404") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R06"])

    def test_r06_known_defect_without_number_in_name(self):
        src = test_class('@Tag("known-defect") @Test @Issue("4") @DisplayName("A visit is 404") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R06"])

    def test_r06_numbers_must_match(self):
        src = test_class('''
            @Tag("known-defect") @Test
            @Issue("https://github.com/o/r/issues/5")
            @DisplayName("Issue #4: a visit is 404")
            void a() { }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R06"])

    def test_r06_complete_known_defect_is_fine(self):
        src = test_class('''
            @Tag("known-defect") @Test
            @Issue("https://github.com/o/r/issues/4")
            @DisplayName("Issue #4: a visit is 404")
            void a() { }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_r06_class_level_tag_covers_every_method(self):
        src = test_class(
            '''
            @Test @Issue("4") @DisplayName("Issue #4: first") void a() { }
            @Test @DisplayName("Second") void b() { }''',
            '@Epic("E") @Feature("F") @Tag("known-defect")')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R06", "R06"])

    def test_r07_missing_display_name(self):
        src = test_class('@Test void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R07"])

    def test_r07_parameterized_name_counts(self):
        src = test_class('@ParameterizedTest(name = "value {0}") @ValueSource(ints = {1, 2}) void a(int v) { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_r08_mutable_static_field(self):
        src = test_class('static int counter = 0; @Test @DisplayName("x") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R08"])

    def test_r08_constants_and_static_methods_are_fine(self):
        src = test_class('''
            private static final int LIMIT = 3;
            static String helper() { return "x"; }
            @Test @DisplayName("x") void a() { }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_r09_navigate_in_a_test(self):
        src = test_class('@Test @DisplayName("x") void a() { page.navigate("/owners/details/1"); }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R09"])

    def test_r09_base_page_may_navigate(self):
        page = """
            package p.pages;
            class BasePage {
                void open() { page.navigate(baseUrl + "/"); }
            }
        """
        self.assertEqual(self.rules("e2e-tests/src/main/java/p/pages/BasePage.java", page), [])

    def test_r10_missing_epic_and_feature(self):
        src = test_class('@Test @DisplayName("x") void a() { }', '@Tag("api")')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R10", "R10"])

    def test_r10_abstract_base_without_tests_is_fine(self):
        base = """
            package p;
            abstract class BaseE2ETest {
                void helper() { }
            }
        """
        self.assertEqual(self.rules("e2e-tests/src/test/java/p/BaseE2ETest.java", base), [])

    def test_r11_unknown_tag(self):
        src = test_class('@Tag("flaky") @Test @DisplayName("x") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R11"])

    def test_r12_disabled_without_reason(self):
        src = test_class('@Disabled @Test @DisplayName("x") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R12"])

    def test_r12_disabled_with_reason_is_fine(self):
        src = test_class('@Disabled("Issue #9: the circuit is shared") @Test @DisplayName("x") void a() { }')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_suppression_with_reason(self):
        src = test_class('''
            @Test @DisplayName("x") void a() throws Exception {
                // rules:allow R01: the stub needs a real delay
                Thread.sleep(10);
            }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_suppression_on_the_same_line(self):
        src = test_class('''
            @Test @DisplayName("x") void a() throws Exception {
                Thread.sleep(10); // rules:allow R01: the stub needs a real delay
            }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), [])

    def test_suppression_without_reason_is_a_violation(self):
        src = test_class('''
            @Test @DisplayName("x") void a() throws Exception {
                // rules:allow R01
                Thread.sleep(10);
            }''')
        self.assertEqual(sorted(self.rules(self.TEST_FILE, src)), ["R00", "R01"])

    def test_suppression_covers_only_the_named_rule(self):
        src = test_class('''
            @Test @DisplayName("x") void a() throws Exception {
                // rules:allow R02: not this one
                Thread.sleep(10);
            }''')
        self.assertEqual(self.rules(self.TEST_FILE, src), ["R01"])

    def test_core_module_is_not_held_to_test_class_rules(self):
        src = """
            package p;
            class FooTest {
                @Test void a() { }
            }
        """
        self.assertEqual(self.rules("core/src/test/java/p/FooTest.java", src), [])

    def test_hook_payload(self):
        payload = '{"tool_input": {"file_path": "/x/Foo.java"}}'
        self.assertEqual(check_rules.hook_target(payload), Path("/x/Foo.java"))
        self.assertIsNone(check_rules.hook_target('{"tool_input": {"file_path": "/x/readme.md"}}'))
        self.assertIsNone(check_rules.hook_target("not json"))


if __name__ == "__main__":
    unittest.main()
