"""Tests of tools/allure_summary.py with small synthetic Allure results."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import allure_summary  # noqa: E402

E2E = "org.springframework.samples.petclinic.test.e2e.api.FooE2ETest"
COMPONENT = "org.springframework.samples.petclinic.test.component.gateway.BarComponentTest"


def result(method, status="passed", cls=E2E, tags=(), issue=None, message=None, trace=None,
           steps=None, attachments=None, history=None, stop=1, with_method_label=True):
    labels = [{"name": "tag", "value": t} for t in tags]
    labels.append({"name": "testClass", "value": cls})
    if with_method_label:
        labels.append({"name": "testMethod", "value": method})
    body = {
        "historyId": history or f"{cls}.{method}",
        "fullName": f"{cls}.{method}",
        "name": f"name of {method}",
        "status": status,
        "labels": labels,
        "links": [{"name": issue, "type": "issue"}] if issue else [],
        "steps": steps or [],
        "attachments": attachments or [],
        "stop": stop,
    }
    if message is not None:
        body["statusDetails"] = {"message": message, "trace": trace or message}
    return body


class AllureSummaryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.counter = 0

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, body):
        self.counter += 1
        (self.dir / f"r{self.counter}-result.json").write_text(json.dumps(body), encoding="utf-8")

    def run_main(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = allure_summary.main([str(self.dir)])
        return code, out.getvalue()

    def test_all_green_exits_zero(self):
        self.put(result("ok"))
        code, text = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("New failures: 0", text)

    def test_no_results_exits_two(self):
        code, _ = self.run_main()
        self.assertEqual(code, 2)

    def test_only_the_latest_result_of_a_test_counts(self):
        self.put(result("flip", "failed", message="boom", stop=1, history="h"))
        self.put(result("flip", "passed", stop=2, history="h"))
        code, text = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("1 passed", text)

    def test_new_failure_needs_triage_and_has_a_rerun_command(self):
        self.put(result("bad", "failed", message="Expected status code <404> but was <500>."))
        code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("## New failures that need triage (1)", text)
        self.assertIn("Expected 404, got 500", text)
        self.assertIn("./mvnw -B test -pl e2e-tests -Dtest=FooE2ETest#bad", text)

    def test_known_defect_that_is_red_is_expected(self):
        self.put(result("known", "failed", tags=["known-defect"], issue="https://github.com/o/r/issues/4",
                        message="Expected status code <404> but was <500>."))
        code, text = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("| #4 |", text)
        self.assertIn("New failures: 0", text)

    def test_known_defect_that_passed_needs_attention(self):
        self.put(result("fixed", "passed", tags=["known-defect"], issue="https://github.com/o/r/issues/4"))
        code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("the defect may be fixed", text)

    def test_environment_hint(self):
        self.put(result("db", "broken", message="Failed to initialize pool: Communications link failure"))
        _, text = self.run_main()
        self.assertIn("(environment,", text)

    def test_click_blocked_hint_survives_a_long_message(self):
        long_message = "Timeout 30000ms exceeded. " + "x " * 400 + "<div class=chatbox> intercepts pointer events"
        self.put(result("click", "broken", message=long_message))
        _, text = self.run_main()
        self.assertIn("(ui-click-blocked,", text)

    def test_playwright_message_is_unwrapped(self):
        wrapped = "Error { message='Timeout 30000ms exceeded.\n name='TimeoutError stack='noise"
        self.put(result("pw", "broken", message=wrapped))
        _, text = self.run_main()
        self.assertIn("- message: Timeout 30000ms exceeded.", text)
        self.assertNotIn("stack='noise", text)

    def test_failed_step_and_evidence(self):
        steps = [{"name": "open page", "status": "passed"},
                 {"name": "click Add Visit", "status": "broken", "steps": [{"name": "wait", "status": "failed"}]}]
        attachments = [{"name": "Screenshot", "type": "image/png", "source": "shot.png"},
                       {"name": "something else", "type": "text/plain", "source": "x.txt"}]
        self.put(result("ui", "broken", message="boom", steps=steps, attachments=attachments))
        _, text = self.run_main()
        self.assertIn("failed step: click Add Visit > wait", text)
        self.assertIn("evidence: Screenshot ->", text)
        self.assertNotIn("something else", text)

    def test_class_level_failure_reruns_the_class(self):
        self.put(result("ignored", "broken", message="Communications link failure", with_method_label=False))
        _, text = self.run_main()
        self.assertIn("-Dtest=FooE2ETest`", text)
        self.assertIn("setup or teardown of the whole class", text)

    def test_component_tests_use_the_component_module(self):
        self.put(result("gw", "failed", cls=COMPONENT, message="boom"))
        _, text = self.run_main()
        self.assertIn("-pl component-tests -Dtest=BarComponentTest#gw", text)

    def test_json_output(self):
        self.put(result("bad", "failed", message="boom"))
        out_file = self.dir / "summary.json"
        with contextlib.redirect_stdout(io.StringIO()):
            allure_summary.main([str(self.dir), "--json", str(out_file)])
        data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(data[0]["method"], "bad")
        self.assertFalse(data[0]["known_defect"])

    def test_broken_json_file_is_reported_not_hidden(self):
        self.put(result("ok"))
        (self.dir / "broken-result.json").write_text("{not json", encoding="utf-8")
        _, text = self.run_main()
        self.assertIn("WARNING: broken-result.json: cannot read", text)


if __name__ == "__main__":
    unittest.main()
