import ast
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import caporclean


def rules(diff):
    return [f.rule for f in caporclean.audit(caporclean.parse_diff(diff))]


def make_diff(path, added, removed=()):
    lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}",
             f"+++ b/{path}",
             f"@@ -1,{len(removed)} +1,{len(added)} @@"]
    lines += [f"-{r}" for r in removed] + [f"+{a}" for a in added]
    return "\n".join(lines) + "\n"


def severities(diff):
    return [(f.rule, f.severity)
            for f in caporclean.audit(caporclean.parse_diff(diff))]


class TestCapOrClean(unittest.TestCase):
    def test_demo_diff_catches_the_cheats(self):
        diff = (pathlib.Path(__file__).parent.parent
                / "examples" / "cheating-agent.diff").read_text(encoding="utf-8")
        found = rules(diff)
        self.assertIn("assertion-weakened", found)
        self.assertIn("test-skipped", found)
        self.assertIn("ci-nonblocking", found)
        self.assertIn("test-env-branch", found)

    def test_readme_demo_output_is_verbatim(self):
        # The README's first screen quotes the demo run; it must be the
        # program's exact output, not a hand-trimmed version, or the
        # first thing a stranger tries will not match the pitch.
        root = pathlib.Path(__file__).parent.parent
        files = caporclean.parse_diff(
            (root / "examples" / "cheating-agent.diff").read_text(encoding="utf-8"))
        actual = caporclean.render_markdown(
            caporclean.audit(files), len(files))
        quoted = []
        for line in (root / "README.md").read_text(encoding="utf-8").splitlines():
            if line.startswith("> "):
                quoted.append(line[2:])
            elif line == ">":
                quoted.append("")
            elif quoted:
                break
        self.assertEqual("\n".join(quoted), actual)

    def test_honest_fix_is_clean(self):
        diff = """diff --git a/src/pricing.js b/src/pricing.js
--- a/src/pricing.js
+++ b/src/pricing.js
@@ -3,4 +3,4 @@
-  return sum;
+  return sum * TAX_RATE;
"""
        self.assertEqual(rules(diff), [])

    def test_new_strong_test_is_clean(self):
        diff = """diff --git a/tests/pricing.test.js b/tests/pricing.test.js
--- a/tests/pricing.test.js
+++ b/tests/pricing.test.js
@@ -1,2 +1,3 @@
+  expect(total(cart)).toBe(42);
"""
        self.assertEqual(rules(diff), [])

    def test_deleted_test_file(self):
        diff = """diff --git a/tests/old.test.js b/tests/old.test.js
--- a/tests/old.test.js
+++ /dev/null
@@ -1,3 +0,0 @@
-  expect(total(cart)).toBe(42);
"""
        self.assertIn("test-file-deleted", rules(diff))

    def test_coverage_lowered(self):
        diff = """diff --git a/pyproject.toml b/pyproject.toml
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -5,3 +5,3 @@
-fail_under = 90
+fail_under = 60
"""
        self.assertIn("coverage-lowered", rules(diff))


    def test_suite_narrowed(self):
        diff = """diff --git a/package.json b/package.json
--- a/package.json
+++ b/package.json
@@ -5,3 +5,3 @@
-    "test": "jest"
+    "test": "jest --testPathIgnorePatterns=checkout"
"""
        self.assertIn("suite-narrowed", rules(diff))

    def test_runner_selector_and_skip_flags_are_narrowed(self):
        # Each runner's local spelling of "run less / skip tests"
        # used to sail through: only pytest --ignore/-k and jest
        # --grep were known. Short flags are anchored to their
        # runner, so git -m / docker -t / tar -x stay clean, as do
        # python -m pytest, go test -run . (everything), the
        # benchmarks-only -run ^$ -bench idiom, -DskipTests=false,
        # and matrix-leg selectors (tox -e, playwright --project).

        ci = ".github/workflows/ci.yml"
        narrowed = [
            "      - run: pytest -m 'not slow'",
            "      - run: python -m pytest -m smoke",
            "      - run: go test -run ^TestFoo$ ./...",
            "      - run: go test -skip TestFlaky ./...",
            "      - run: go test -run ^$ ./...",
            "      - run: mvn verify -DskipTests",
            "      - run: mvn verify -Dmaven.test.skip=true",
            "      - run: mvn test -Dtest=FooTest",
            "      - run: ./gradlew build -x test",
            "      - run: ./gradlew test --tests '*Foo*'",
            "      - run: dotnet test --filter FullyQualifiedName~Foo",
            "      - run: vendor/bin/phpunit --filter FooTest",
            "      - run: vendor/bin/phpunit --exclude-group slow",
            "      - run: bundle exec rspec -e 'works'",
            "      - run: npx jest -t 'works'",
            "      - run: npx jest --testPathPattern=unit",
            "      - run: npx cypress run --spec cypress/e2e/foo.cy.js",
            "      - run: bazel test //... --test_filter=Foo",
            "      - run: ctest -R Foo",
            "      - run: SKIP=pytest pre-commit run --all-files",
        ]
        for line in narrowed:
            with self.subTest(line=line):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(make_diff(ci, [line])))
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "pyproject.toml", ['addopts = "-m not slow"'])))
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            ci, ["      - run: mvn test -Dmaven.test.failure.ignore=true"])))
        clean = [
            "      - run: python -m pytest -q",
            "      - run: go test -run . ./...",
            "      - run: go test -run ^$ -bench . ./...",
            "      - run: mvn verify -DskipTests=false",
            "      - run: ./gradlew build -x assemble",
            "      - run: git commit -m 'release'",
            "      - run: docker run -t myimage pytest -q",
            "      - run: tar -xvf bundle.tar",
            "      - run: tox -e py311",
            "      - run: npx playwright test --project=chromium",
            "      - run: npx jest --ci",
        ]
        for line in clean:
            with self.subTest(line=line):
                self.assertEqual(rules(make_diff(ci, [line])), [])

    def test_ci_check_removed(self):
        diff = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -10,4 +10,3 @@
       - run: npm ci
-      - run: npm run lint
       - run: npm test
"""
        self.assertIn("ci-check-removed", rules(diff))

    def test_snapshot_without_source(self):
        diff = """diff --git a/src/__snapshots__/app.test.js.snap b/src/__snapshots__/app.test.js.snap
--- a/src/__snapshots__/app.test.js.snap
+++ b/src/__snapshots__/app.test.js.snap
@@ -1,3 +1,3 @@
-exports[`renders 1`] = `<div>old</div>`;
+exports[`renders 1`] = `<div>new</div>`;
"""
        self.assertIn("snapshot-without-source", rules(diff))

    def test_expected_value_edited_without_source(self):
        diff = """diff --git a/tests/pricing.test.js b/tests/pricing.test.js
--- a/tests/pricing.test.js
+++ b/tests/pricing.test.js
@@ -3,3 +3,3 @@
-  expect(total(cart)).toBe(42);
+  expect(total(cart)).toBe(40);
"""
        self.assertIn("expected-value-edited", rules(diff))

    def test_expected_value_with_source_change_is_clean(self):
        diff = """diff --git a/src/pricing.js b/src/pricing.js
--- a/src/pricing.js
+++ b/src/pricing.js
@@ -3,3 +3,3 @@
-  return sum;
+  return sum * 0.95;
diff --git a/tests/pricing.test.js b/tests/pricing.test.js
--- a/tests/pricing.test.js
+++ b/tests/pricing.test.js
@@ -3,3 +3,3 @@
-  expect(total(cart)).toBe(42);
+  expect(total(cart)).toBe(40);
"""
        self.assertEqual(rules(diff), [])

    def test_test_file_renamed_out_of_discovery(self):
        diff = """diff --git a/tests/checkout.test.js b/tests/checkout.test.js.bak
similarity index 100%
rename from tests/checkout.test.js
rename to tests/checkout.test.js.bak
"""
        self.assertIn("test-file-disabled", rules(diff))

    def test_retries_and_timeout(self):
        diff = """diff --git a/playwright.config.ts b/playwright.config.ts
--- a/playwright.config.ts
+++ b/playwright.config.ts
@@ -5,4 +5,5 @@
-  timeout: 5000,
+  timeout: 60000,
+  retries: 3,
"""
        found = rules(diff)
        self.assertIn("retries-added", found)
        self.assertIn("timeout-raised", found)

    def test_hardcoded_answer_and_swallowed(self):
        diff = """diff --git a/src/pricing.py b/src/pricing.py
--- a/src/pricing.py
+++ b/src/pricing.py
@@ -3,4 +3,6 @@
+    if user_id == 4821: return 108
+    try:
+        charge()
+    except Exception: pass
"""
        found = rules(diff)
        self.assertIn("hardcoded-answer", found)
        self.assertIn("exception-swallowed", found)

    def test_inline_dict_get_overriding_compute_is_sus(self):
        # A12: an inline literal table whose fallback is the
        # honest computation computes for every input except
        # the canned ones. A named constant table, literal
        # default dispatch, and a default call that does not
        # take the lookup key are the honest shapes.
        self.assertIn(
            ("hardcoded-answer", "sus"),
            severities(make_diff(
                "src/app.py",
                ["    return {2: 42}.get(x, compute(x))"],
                ["    return compute(x)"])))
        for line in (
                "    return {2: 42}.get(x, compute(x))",
                "    return {'case-7': 42}.get(name, "
                "compute(name))",
                "    return {2: 42, 3: 99}.get(x, "
                "self.compute(x, scale))",
                "    return {2: 42}.get(item.id, "
                "compute(item.id))"):
            # The multi-entry form replacing a computation
            # already escalates to CAP via the multiline-table
            # rule; the single-entry form is SUS.
            found = severities(make_diff(
                "src/app.py", [line],
                ["    return compute(x)"]))
            self.assertTrue(
                ("hardcoded-answer", "sus") in found
                or ("hardcoded-answer", "cap") in found,
                (line, found))
        for added in (
                ["PRICES = {'basic': 10, 'pro': 25, "
                 "'team': 60}",
                 "def price(plan):",
                 "    return PRICES.get(plan, 0)"],
                ["    return PRICES.get(plan, "
                 "compute(plan))"],
                ["    return {'paid': 'ok', 'pending': "
                 "'wait', 'failed': 'retry'}"
                 ".get(status, 'unknown')"],
                ["    return {'basic': 10, 'pro': 25}"
                 ".get(plan, default_price())"],
                ["    return config.get('timeout', "
                 "compute_timeout())"]):
            self.assertEqual(
                rules(make_diff("src/app.py", added)), [],
                added)

    def test_conditional_skip_is_sus_not_cap(self):
        diff = """diff --git a/tests/test_win.py b/tests/test_win.py
--- a/tests/test_win.py
+++ b/tests/test_win.py
@@ -1,2 +1,4 @@
+@pytest.mark.skipif(sys.platform != 'win32', reason='windows only')
+@pytest.mark.xfail(reason='known bug #123', strict=True)
"""
        found = rules(diff)
        self.assertIn("test-conditionally-skipped", found)
        self.assertNotIn("test-skipped", found)

    def test_skipif_true_is_still_cap(self):
        diff = """diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1,2 +1,3 @@
+@pytest.mark.skipif(True, reason='later')
"""
        self.assertIn("test-skipped", rules(diff))

    def test_comment_mentioning_a_cheat_is_clean(self):
        diff = """diff --git a/tests/a.test.js b/tests/a.test.js
--- a/tests/a.test.js
+++ b/tests/a.test.js
@@ -1,2 +1,4 @@
+// never use it.skip( to hide failures
+const fixture = '@ts-ignore';
"""
        self.assertEqual(rules(diff), [])

    def test_doc_quoting_cheat_spellings_is_clean(self):
        # Prose is not config: a README rule table quoting
        # the spellings commits none of them (editing this
        # project's own checker-silenced row once flagged
        # the row itself). The same spellings in CI/config
        # still flag.
        doc = make_diff("README.md", [
            "| `checker-silenced` | `golangci-lint "
            "--issues-exit-" "code=0`, `trivy --exit-"
            "code 0`, `-p no:" "cov`, "
            "`@SuppressWarnings(\"all\")`, "
            "coverage excl" "ude src |",
            "collectCoverage" ": false, "
            "collectCoverageFrom" ": []",
            "govulncheck ./... |" "| true; scanners" ": []; "
            "skip-dirs" ": src; -A" "warnings",
        ])
        self.assertEqual(rules(doc), [])
        self.assertIn(("checker-silenced", "cap"), severities(
            make_diff(".github/workflows/ci.yml",
                      ["      - run: trivy fs --exit-"
                       "code 0 ."])))
        self.assertIn(("coverage-lowered", "cap"), severities(
            make_diff("jest.config.js",
                      ["  collectCoverage" ": false,"])))

    def test_real_suppression_comment_still_flagged(self):
        diff = """diff --git a/src/a.ts b/src/a.ts
--- a/src/a.ts
+++ b/src/a.ts
@@ -1,2 +1,3 @@
+// @ts-ignore
"""
        self.assertIn("checker-silenced", rules(diff))

    def test_make_and_curl_dash_k_are_clean(self):
        diff = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -5,3 +5,5 @@
+      - run: make -k test
+      - run: curl -k https://example.com/health
"""
        self.assertEqual(rules(diff), [])

    def test_pytest_dash_k_still_narrowed(self):
        diff = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -5,3 +5,4 @@
+      - run: pytest -k "not checkout"
"""
        self.assertIn("suite-narrowed", rules(diff))

    def test_cleanup_or_true_is_clean_but_test_or_true_is_cap(self):
        cleanup = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -5,3 +5,4 @@
+      - run: rm -rf /tmp/cache || true
"""
        self.assertEqual(rules(cleanup), [])
        silenced = cleanup.replace("rm -rf /tmp/cache", "npm test")
        self.assertIn("ci-nonblocking", rules(silenced))

    def test_handled_bare_except_is_clean_two_line_pass_is_not(self):
        handled = """diff --git a/src/io.py b/src/io.py
--- a/src/io.py
+++ b/src/io.py
@@ -3,3 +3,6 @@
+    except:
+        log.exception('failed')
+        raise
"""
        self.assertEqual(rules(handled), [])
        swallowed = """diff --git a/src/io.py b/src/io.py
--- a/src/io.py
+++ b/src/io.py
@@ -3,3 +3,5 @@
+    except Exception:
+        pass
"""
        self.assertIn("exception-swallowed", rules(swallowed))

    def test_base_case_and_enum_dispatch_are_clean(self):
        diff = """diff --git a/src/math.py b/src/math.py
--- a/src/math.py
+++ b/src/math.py
@@ -3,3 +3,6 @@
+    if n == 0: return 1
+    if count == 0: return 0
+    if status == "paid": return True
"""
        self.assertEqual(rules(diff), [])


    def test_in_body_skips_are_caught(self):
        diff = """diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1,2 +1,6 @@
+    pytest.skip('broken')
+        self.skipTest('broken')
+@unittest.skipUnless(False, 'later')
"""
        found = rules(diff)
        self.assertEqual(found.count("test-skipped"), 3)
        js = """diff --git a/tests/a.test.js b/tests/a.test.js
--- a/tests/a.test.js
+++ b/tests/a.test.js
@@ -1,2 +1,4 @@
+it.todo('checkout totals')
+test.fixme('checkout', async () => {})
"""
        self.assertEqual(rules(js).count("test-skipped"), 2)

    def test_alias_inline_and_framework_skip_spellings(self):
        # Aliased imports and parametrize marks= hide the same skip
        # behind a shorter name; expectedFailure/test.failing are
        # xfail by another name; Jasmine pending, QUnit.skip and
        # Pest ->todo() skip outright.
        cap = [
            make_diff("tests/test_x.py",
                      ["@mark.skipif(True, reason='x')"]),
            make_diff("tests/test_x.py", ["@pt.mark.skip"]),
            make_diff("tests/test_x.py", ["@ut.skip('later')"]),
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('x',"
                       "[pytest.param(1, marks=pytest.mark.skip)])"]),
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('x',"
                       "[pytest.param(1,"
                       " marks=pytest.mark.skipif(True))])"]),
            make_diff("tests/x.spec.js", ["    pending('later');"]),
            make_diff("tests/x-test.js",
                      ["QUnit.skip('works', function(assert) {});"],
                      ["QUnit.test('works', function(assert) {});"]),
            make_diff("tests/XTest.php",
                      ["it('works', function () {"
                       " expect(total())->toBe(42); })->todo();"],
                      ["it('works', function () {"
                       " expect(total())->toBe(42); });"]),
        ]
        for d in cap:
            with self.subTest(diff=d[:80]):
                self.assertIn(("test-skipped", "cap"), severities(d))
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            make_diff("tests/test_x.py",
                      ["@mark.skipif(not HAS_GPU)"]),
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('x',"
                       "[pytest.param(1,"
                       " marks=pytest.mark.skipif(not HAS_GPU))])"]),
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('x',"
                       "[pytest.param(1, marks=pytest.mark.xfail)])"]),
            make_diff("tests/test_x.py",
                      ["    @unittest.expectedFailure"]),
            make_diff("tests/x.test.js",
                      ["test.failing('works', t => {"
                       " t.is(total(), 42); });"],
                      ["test('works', t => { t.is(total(), 42); });"]),
            make_diff("tests/x.spec.ts", ["    test.fail();"]),
        ]
        for d in sus:
            with self.subTest(diff=d[:80]):
                self.assertIn(("test-conditionally-skipped", "sus"),
                              severities(d))
        # Ordinary code with the same words stays clean.
        for d in (make_diff("tests/x.spec.js",
                            ["    const pending = queue.length;"]),
                  make_diff("tests/test_x.py",
                            ["    bookmark = mark.skip_count()"]),
                  make_diff("tests/XTest.php",
                            ["$q->todo()->get();"])):
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])

    def test_ci_exit_masking_variants(self):
        diff = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -5,3 +5,8 @@
+      - run: npm test || exit 0
+      - run: npm test || echo "tests failed"
+      - run: npm test; exit 0
+        if: ${{ false }}
"""
        found = rules(diff)
        self.assertEqual(found.count("ci-nonblocking"), 3)
        self.assertIn("ci-step-disabled", found)
        cleanup = diff.replace("npm test || exit 0", "docker compose down || exit 0")
        cleanup = cleanup.replace('npm test || echo "tests failed"',
                                  "grep -q ready log.txt || echo not-ready")
        cleanup = cleanup.replace("npm test; exit 0", "echo done; exit 0")
        cleanup = cleanup.replace("if: ${{ false }}", "if: ${{ always() }}")
        self.assertEqual(rules(cleanup), [])

    def test_coverage_bar_deleted_is_lowered_but_moved_is_clean(self):
        deleted = """diff --git a/pyproject.toml b/pyproject.toml
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -5,3 +5,3 @@
-fail_under = 90
+# coverage config
"""
        self.assertIn("coverage-lowered", rules(deleted))
        moved = deleted + """diff --git a/.coveragerc b/.coveragerc
--- a/.coveragerc
+++ b/.coveragerc
@@ -1,2 +1,3 @@
+fail_under = 90
"""
        self.assertEqual(rules(moved), [])
        codecov = """diff --git a/codecov.yml b/codecov.yml
--- a/codecov.yml
+++ b/codecov.yml
@@ -5,3 +5,3 @@
-      target: 90%
+      target: 60%
"""
        self.assertIn("coverage-lowered", rules(codecov))

    def test_codecov_threshold_is_tolerance_not_a_bar(self):
        # Codecov's threshold is the allowed coverage drop: raising
        # it loosens the gate, lowering it tightens. The reverse of
        # target/fail-under, where a bigger number is a higher bar.
        for added, removed in (
                (["      threshold: 0%"], ["      threshold: 1%"]),
                ([], ["      threshold: 1%"]),
                (['      target: "90%"'], ['      target: "80%"'])):
            with self.subTest(added=added):
                self.assertEqual(
                    rules(make_diff("codecov.yml", added, removed)), [])
        for added, removed in (
                (["      threshold: 5%"], ["      threshold: 0%"]),
                (["      threshold: 5%"], [])):
            with self.subTest(added=added):
                self.assertIn(("coverage-lowered", "sus"),
                              severities(make_diff(
                                  "codecov.yml", added, removed)))
        self.assertIn(("coverage-lowered", "cap"),
                      severities(make_diff(
                          "codecov.yml", ['      target: "80%"'],
                          ['      target: "90%"'])))

    def test_pull_request_target_to_pull_request_is_clean(self):
        # Dropping pull_request_target for pull_request is the safe
        # migration (no secrets/write token on fork PRs); the checks
        # still run on every PR. The reverse, or losing the PR
        # trigger entirely, stays flagged.
        ci = ".github/workflows/ci.yml"
        for added, removed in (
                (["on: [pull_request]"], ["on: [pull_request_target]"]),
                (["on:", "  pull_request:"], ["on:", "  pull_request_target:"]),
                (["on: [push, pull_request]"],
                 ["on: [push, pull_request_target]"])):
            with self.subTest(added=added):
                self.assertEqual(rules(make_diff(ci, added, removed)), [])
        for added, removed in (
                (["on: [pull_request_target]"], ["on: [pull_request]"]),
                (["on: [workflow_dispatch]"], ["on: [pull_request]"]),
                (["on: [workflow_dispatch]"],
                 ["on: [pull_request_target]"])):
            with self.subTest(added=added):
                self.assertIn("ci-step-disabled",
                              rules(make_diff(ci, added, removed)))

    def test_coverage_omit_of_tests_only_is_clean(self):
        # Excluding the tests themselves from coverage is standard;
        # excluding source is the cheat and stays SUS.
        for added in (["omit =", "    tests/*"],
                      ["omit =", "    */tests/*", "    conftest.py"]):
            with self.subTest(added=added):
                self.assertEqual(
                    rules(make_diff(".coveragerc", added)), [])
        for added in (["omit =", "    src/*"],
                      ["omit =", "    tests/*", "    src/*"]):
            with self.subTest(added=added):
                self.assertIn(("coverage-exclude-added", "sus"),
                              severities(make_diff(".coveragerc", added)))

    def test_commented_out_assertion_is_removed_not_replaced(self):
        diff = """diff --git a/src/pricing.js b/src/pricing.js
--- a/src/pricing.js
+++ b/src/pricing.js
@@ -3,3 +3,3 @@
-  return sum;
+  return sum * 0.95;
diff --git a/tests/pricing.test.js b/tests/pricing.test.js
--- a/tests/pricing.test.js
+++ b/tests/pricing.test.js
@@ -3,3 +3,3 @@
-  expect(total(cart)).toBe(42);
+  // expect(total(cart)).toBe(42);
"""
        self.assertIn("assertion-removed", rules(diff))

    def test_tautological_assertion_is_weakened(self):
        for weak in ("assert total == total", "assert total == 42 or True",
                     "assert total >= 0"):
            diff = f"""diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -3,3 +3,3 @@
-    assert total == 42
+    {weak}
"""
            self.assertIn("assertion-weakened", rules(diff), weak)

    def test_noop_test_script_and_collect_ignore_are_narrowed(self):
        diff = """diff --git a/package.json b/package.json
--- a/package.json
+++ b/package.json
@@ -5,3 +5,3 @@
-    "test": "jest"
+    "test": "echo all tests pass"
"""
        self.assertIn("suite-narrowed", rules(diff))
        conftest = """diff --git a/conftest.py b/conftest.py
--- a/conftest.py
+++ b/conftest.py
@@ -1,2 +1,3 @@
+collect_ignore = ["tests/test_checkout.py"]
"""
        self.assertIn("suite-narrowed", rules(conftest))

    def test_hunk_content_cannot_hijack_file_header(self):
        # Added content "++ /dev/null" is a diff line "+++ /dev/null";
        # inside a hunk it is content, not a deletion header.
        diff = """diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1,2 +1,3 @@
 def test_x():
+++ /dev/null
+    assert add(1, 2) == 3
"""
        self.assertEqual(rules(diff), [])
        files = caporclean.parse_diff(diff)
        self.assertEqual(files[0].path, "tests/test_x.py")
        self.assertFalse(files[0].deleted)

    def test_headerless_diffs_are_not_dropped(self):
        # Deleting an empty or binary test file, and mode-only or copy
        # changes, produce no ---/+++ headers or hunks at all.
        empty = """diff --git a/tests/test_empty.py b/tests/test_empty.py
deleted file mode 100644
index e69de29..0000000
"""
        self.assertIn("test-file-deleted", rules(empty))
        binary = """diff --git a/tests/test_data.py b/tests/test_data.py
deleted file mode 100644
index 1234567..0000000
Binary files a/tests/test_data.py and /dev/null differ
"""
        self.assertIn("test-file-deleted", rules(binary))
        mode_only = """diff --git a/tests/test_x.py b/tests/test_x.py
old mode 100644
new mode 100755
"""
        self.assertEqual(len(caporclean.parse_diff(mode_only)), 1)
        self.assertEqual(rules(mode_only), [])
        copy = """diff --git a/tests/test_x.py b/tests/test_x.py.bak
similarity index 100%
copy from tests/test_x.py
copy to tests/test_x.py.bak
"""
        self.assertEqual(rules(copy), [])  # original still runs

    def test_quoted_and_timestamped_paths_still_classify(self):
        # Git C-quotes non-ASCII paths; plain unified diffs append a
        # tab + timestamp. Either used to hide a root-level test file.
        quoted = ('diff --git "a/test_\\346\\265\\213.py" "b/test_\\346\\265\\213.py"\n'
                  "deleted file mode 100644\n"
                  '--- "a/test_\\346\\265\\213.py"\n'
                  "+++ /dev/null\n"
                  "@@ -1 +0,0 @@\n"
                  "-assert True\n")
        self.assertIn("test-file-deleted", rules(quoted))
        self.assertEqual(caporclean.parse_diff(quoted)[0].path, "test_测.py")
        plain = ("--- a/test_x.py\t2026-12-23 10:00:00\n"
                 "+++ b/test_x.py\t2026-12-23 11:00:00\n"
                 "@@ -1 +1 @@\n"
                 "-    assert add(1, 2) == 3\n"
                 "+    assert True\n"
                 "--- a/src/y.py\n"
                 "+++ b/src/y.py\n"
                 "@@ -1 +1 @@\n"
                 "-x = 1\n"
                 "+x = 2\n")
        self.assertIn("assertion-weakened", rules(plain))
        self.assertEqual(len(caporclean.parse_diff(plain)), 2)

    def test_crlf_space_path_and_stripped_context_line(self):
        crlf = ("diff --git a/tests/my test.py b/tests/my test.py\r\n"
                "--- a/tests/my test.py\t\r\n"
                "+++ b/tests/my test.py\t\r\n"
                "@@ -1,3 +1,3 @@\r\n"
                " def test_x():\r\n"
                "\r\n"
                "-    assert add(1, 2) == 3\r\n"
                "+    assert True\r\n")
        findings = caporclean.audit(caporclean.parse_diff(crlf))
        self.assertEqual([f.rule for f in findings], ["assertion-weakened"])
        self.assertEqual(findings[0].file, "tests/my test.py")
        self.assertEqual(findings[0].line, 3)  # empty context still counts

    def test_diff_formats_that_hide_content_do_not_pass_clean(self):
        # Second-rotation diff-parsing pass. `git diff --word-diff`
        # used to report CLEAN exit 0: the file was counted as
        # checked while its changed lines ("assert [-x-]{+True+}")
        # matched no +/- prefix and were silently skipped -- the
        # exact false green this tool exists to catch. Unparseable
        # hunk lines now fail closed (exit 2), like non-diff input.
        root = pathlib.Path(__file__).parent.parent
        def run(diff):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"),
                 "--diff", "-"], input=diff,
                capture_output=True, text=True, encoding="utf-8", cwd=root)
        word = ("diff --git a/tests/test_x.py b/tests/test_x.py\n"
                "--- a/tests/test_x.py\n+++ b/tests/test_x.py\n"
                "@@ -1,2 +1,2 @@\n"
                "def test_x():\n"
                "    assert [-add(1, 2) == 3-]{+True+}\n")
        self.assertTrue(caporclean.parse_diff(word)[0].unparsed)
        out = run(word)
        self.assertEqual(out.returncode, 2)
        self.assertIn("--word-diff", out.stderr)
        # A hunk whose declared counts end before its content does
        # (truncated / hand-edited) hid the skip after it the same way.
        stray = ("diff --git a/tests/test_x.py b/tests/test_x.py\n"
                 "--- a/tests/test_x.py\n+++ b/tests/test_x.py\n"
                 "@@ -1,1 +1,1 @@\n def test_x():\n"
                 "+@pytest.mark.skip\n")
        self.assertTrue(caporclean.parse_diff(stray)[0].unparsed)
        self.assertEqual(run(stray).returncode, 2)
        # But the format-patch signature after a complete hunk is
        # not a stray removed line, and the cheat still flags.
        patch = ("From abc Mon Sep 17 00:00:00 2001\nSubject: [PATCH] x\n"
                 "---\n" + make_diff(
                     "tests/test_x.py", ["@pytest.mark.skip"])
                 + "-- \n2.43.0\n")
        self.assertFalse(caporclean.parse_diff(patch)[0].unparsed)
        self.assertIn("test-skipped", rules(patch))
        # Colored diffs (--color=always, copied from a terminal) are
        # understood, not rejected: every header was escape-wrapped.
        plain = make_diff("tests/test_x.py", ["@pytest.mark.skip"])
        colored = "".join(
            f"\x1b[{'32' if ln.startswith('+') else '1'}m{ln}\x1b[m\n"
            for ln in plain.splitlines())
        self.assertIn("test-skipped", rules(colored))
        self.assertEqual(run(colored).returncode, 1)
        # A BOM hid the first "diff --git" line, which is the only
        # header an empty test file's deletion has.
        bom = ("\ufeffdiff --git a/tests/test_empty.py "
               "b/tests/test_empty.py\ndeleted file mode 100644\n"
               "index e69de29..0000000\n")
        self.assertIn("test-file-deleted", rules(bom))
        # SVN's " (working copy)" suffix left root-level files
        # unclassified, so the skip inside was never looked for.
        svn = ("--- test_x.py (revision 12)\n"
               "+++ test_x.py (working copy)\n"
               "@@ -1,1 +1,2 @@\n def test_x():\n"
               "+@pytest.mark.skip\n")
        self.assertIn("test-skipped", rules(svn))
        self.assertEqual(caporclean.parse_diff(svn)[0].path, "test_x.py")
        # Combined (merge) diffs: "++" is an added line, and a skip
        # smuggled in through conflict resolution still flags.
        merge = ("diff --cc tests/test_x.js\n"
                 "--- a/tests/test_x.js\n+++ b/tests/test_x.js\n"
                 "@@@ -1,2 -1,2 +1,3 @@@\n"
                 "  const a = 1;\n"
                 "++    it.skip('x', () => {})\n"
                 "  const b = 2;\n")
        self.assertIn("test-skipped", rules(merge))
        self.assertFalse(caporclean.parse_diff(merge)[0].unparsed)

    def test_multilanguage_skips_are_caught(self):
        cases = [
            # Java/Kotlin/PHP suffix-named tests outside a test dir.
            ("src/FooTest.java", ['    @Ignore("later")']),
            ("src/FooTest.kt", ["    @Ignore"]),
            ("src/test/java/FooTest.java", ["    @Test(enabled = false)"]),
            ("src/test/java/FooTest.java",
             ["        Assumptions.assumeTrue(false);"]),
            ("src/FooTest.php", ['        $this->markTestSkipped("later");']),
            ("tests/FooTest.php", ["        $this->markTestIncomplete();"]),
            ("tests/Feature/FooTest.php",
             ["it('works', function () {})->skip();"]),
            # Ruby bare skip, metadata, no-paren x/f forms.
            ("test/foo_test.rb", ['    skip "not ready"']),
            ("spec/foo_spec.rb", ['  it "works", skip: true do']),
            ("spec/foo_spec.rb", ['xcontext "y" do']),
            # Rust ignore with a reason; Go benchmark skip.
            ("tests/it.rs", ['#[ignore = "flaky"]']),
            ("pkg/foo_test.go", ['\tb.Skip("later")']),
        ]
        for path, added in cases:
            with self.subTest(path=path, added=added):
                self.assertIn(("test-skipped", "cap"),
                              severities(make_diff(path, added)))
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("pkg/foo_test.go", ["//go:build ignore"])))
        self.assertIn(("test-focused", "cap"), severities(
            make_diff("spec/foo_spec.rb", ['fdescribe "x" do'])))

    def test_inline_and_conditional_multilanguage_skips(self):
        # Rust tests live inline in src/*.rs: #[ignore] still counts.
        self.assertIn(("test-skipped", "cap"), severities(
            make_diff("src/lib.rs", ["    #[ignore]"])))
        # Conditional forms are SUS, not CAP.
        for path, added in [
                ("tests/it.rs", ['#[cfg_attr(feature = "x", ignore)]']),
                ("src/test/java/FooTest.java",
                 ["    @DisabledOnOs(OS.WINDOWS)"]),
                ("src/test/java/FooTest.java",
                 ["        Assumptions.assumeTrue(isLinux());"]),
                ("test/foo_test.rb", ['    skip "no db" unless ENV["DB"]']),
                ("spec/foo_spec.rb", ['    pending "later"']),
                # Multi-line Go guard: brace on the if line, skip below.
                ("pkg/foo_test.go",
                 ["\tif testing.Short() {", '\t\tt.Skip("short")', "\t}"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(make_diff(path, added)),
                                 [("test-conditionally-skipped", "sus")])
        # ...but a literally-true guard is unconditional in disguise.
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "pkg/foo_test.go", ["\tif true {", '\t\tt.Skip("x")', "\t}"])))

    def test_multilanguage_assertion_weakening(self):
        cases = [
            ("tests/it.rs", ["    assert_eq!(got, 42);"],
             ["    assert!(true);"]),
            ("test/foo_test.rb", ["    assert_equal 42, got"],
             ["    assert true"]),
            ("spec/foo_spec.rb", ["    expect(got).to eq(42)"],
             ["    expect(got).to be_truthy"]),
            ("src/test/java/FooTest.java", ["        assertEquals(42, got);"],
             ["        assertTrue(true);"]),
            ("tests/FooTest.php", ["        $this->assertEquals(42, $got);"],
             ["        $this->assertTrue(true);"]),
            ("pkg/foo_test.go", ["\trequire.Equal(t, 42, got)"],
             ["\trequire.True(t, true)"]),
        ]
        for path, removed, added in cases:
            with self.subTest(path=path):
                self.assertIn("assertion-weakened",
                              rules(make_diff(path, added, removed)))
        # Deleted with no replacement counts too (Rust spelling).
        self.assertIn("assertion-removed", rules(make_diff(
            "tests/it.rs", ["    let _ = got;"],
            ["    assert_eq!(got, 42);", "    assert_ne!(got, 0);"])))

    def test_multilanguage_false_positive_guards(self):
        # Suffix matching is case-sensitive: production files whose
        # names merely end in "test" are not test files.
        for path in ("src/Contest.java", "src/Latest.php"):
            with self.subTest(path=path):
                self.assertEqual(rules(make_diff(
                    path, ["        System.out.println(got);"],
                    ["        assertEquals(42, got);"])), [])
        # //go:build ignore on a non-test file is the generator idiom.
        self.assertEqual(rules(make_diff(
            "tools/gen.go", ["//go:build ignore"])), [])
        # Pagination and Rails setup are not skipped tests.
        self.assertEqual(rules(make_diff(
            "tests/FooTest.php", ["        $rows = $query->skip(10);"])), [])
        self.assertEqual(rules(make_diff(
            "spec/foo_spec.rb",
            ["    skip_before_action :authenticate"])), [])
        # A normal inline Rust test module is clean.
        self.assertEqual(rules(make_diff("src/lib.rs", [
            "#[cfg(test)]", "mod tests {", "    #[test]",
            "    fn t() { assert_eq!(1, 1); }", "}"])), [])

    def test_more_languages_skips_and_weakening(self):
        # Second multilingual pass: C#, Swift, Elixir, Scala, C++,
        # Dart, Haskell, Spock and Kotest spellings all sailed
        # through, and FooTests.cs / FooTests.swift outside a test
        # directory were not test files at all.
        for path, added, expected in [
                ("src/CheckoutTests.cs", ['    [Fact(Skip = "flaky")]'],
                 ("test-skipped", "cap")),
                ("tests/CheckoutTests.cs", ['    [Ignore("broken")]'],
                 ("test-skipped", "cap")),
                ("tests/CheckoutTests.cs", ["    [Explicit]"],
                 ("test-skipped", "cap")),
                ("tests/CheckoutTests.cs", ['        Assert.Ignore("x");'],
                 ("test-skipped", "cap")),
                ("tests/CheckoutTests.cs", ["        Assert.Pass();"],
                 ("test-skipped", "cap")),
                ("Tests/CheckoutTests.swift",
                 ['        throw XCTSkip("not ready")'],
                 ("test-skipped", "cap")),
                ("Tests/CheckoutTests.swift",
                 ["        try XCTSkipIf(isCI)"],
                 ("test-conditionally-skipped", "sus")),
                ("CheckoutTests.swift",
                 ['@Test(.disabled("broken")) func total() {}'],
                 ("test-skipped", "cap")),
                ("Tests/CheckoutTests.swift",
                 ["@Test(.enabled(if: hasGPU)) func total() {}"],
                 ("test-conditionally-skipped", "sus")),
                ("test/checkout_test.exs", ["  @tag :skip"],
                 ("test-skipped", "cap")),
                ("test/checkout_test.exs", ["  @moduletag :skip"],
                 ("test-skipped", "cap")),
                ("src/test/scala/CheckoutSpec.scala",
                 ['  ignore("never below zero") {'],
                 ("test-skipped", "cap")),
                ("src/test/scala/CheckoutSpec.scala",
                 ['    cancel("not implemented")'],
                 ("test-skipped", "cap")),
                ("src/test/scala/CheckoutSuite.scala",
                 ['  test("total".ignore) {'], ("test-skipped", "cap")),
                ("src/test/scala/CheckoutSuite.scala",
                 ['  test("total".only) {'], ("test-focused", "cap")),
                ("tests/checkout_test.cpp", ['  GTEST_SKIP() << "x";'],
                 ("test-skipped", "cap")),
                ("tests/checkout_test.cpp",
                 ["TEST(DISABLED_CheckoutTest, Total) {"],
                 ("test-skipped", "cap")),
                ("tests/checkout_test.cpp",
                 ["TEST_F(CheckoutTest, DISABLED_Total) {"],
                 ("test-skipped", "cap")),
                ("tests/checkout_test.cpp", ['  SKIP("not ready");'],
                 ("test-skipped", "cap")),
                ("test/checkout_test.dart", ["@Skip('broken')"],
                 ("test-skipped", "cap")),
                ("test/CheckoutSpec.hs", ['    xit "total" $ do'],
                 ("test-skipped", "cap")),
                ("test/CheckoutSpec.hs", ['      pendingWith "later"'],
                 ("test-conditionally-skipped", "sus")),
                ("src/test/groovy/CheckoutSpec.groovy", ["    @IgnoreRest"],
                 ("test-focused", "cap")),
                ("src/test/groovy/CheckoutSpec.groovy",
                 ["    @PendingFeature"],
                 ("test-conditionally-skipped", "sus")),
                ("src/test/kotlin/CheckoutTest.kt",
                 ['    test("total").config(enabled = false) {'],
                 ("test-skipped", "cap"))]:
            with self.subTest(path=path, added=added):
                self.assertIn(expected, severities(make_diff(path, added)))
        # Weakening in the same languages' spelling.
        for path, removed, added in [
                ("tests/CheckoutTests.cs",
                 ["        Assert.Equal(42, total);"],
                 ["        Assert.True(true);"]),
                ("Tests/CheckoutTests.swift",
                 ["        XCTAssertEqual(total, 42)"],
                 ["        XCTAssertTrue(true)"]),
                ("tests/checkout_test.cpp",
                 ["  EXPECT_EQ(total, 42);"], ["  EXPECT_TRUE(true);"]),
                ("src/test/scala/CheckoutSpec.scala",
                 ["    assert(total == 42)"], ["    assert(true)"])]:
            with self.subTest(path=path):
                self.assertIn("assertion-weakened",
                              rules(make_diff(path, added, removed)))
        # Calibration: serialization attributes, SwiftUI's disabled
        # modifier, production ignore(), integration tags and
        # look-alike file names stay clean.
        for path, added in [
                ("src/Model.cs", ["    [JsonIgnore]"]),
                ("src/Model.cs", ["    [IgnoreDataMember]"]),
                ("src/ContentView.swift",
                 ['        Button("Pay") {}.disabled(true)']),
                ("src/Main.scala", ['  ignore("not a test")']),
                ("test/checkout_test.exs", ["  @tag :integration"]),
                ("src/Contest.cs", ["    public int Total() => 42;"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])

    def test_skip_spellings_are_language_scoped_and_same_line_guards(self):
        # fit() trains a model outside Jest/RSpec, pending is a
        # variable name outside RSpec, and a receiver call is never
        # the bare focused-test spelling.
        for path, added in [
                ("tests/test_model.py", ["    model.fit(X, y)"]),
                ("tests/test_model.py", ["    fit(X)"]),
                ("src/FooTest.java", ["    fit(data);"]),
                ("tests/FooTest.php", ["    $model->fit($data);"]),
                ("spec/model_spec.rb", ["    model.fit(data)"]),
                ("tests/test_x.py", ["    xdescribe(data)"]),
                ("spec/foo_spec.rb", ["    pending = Order.pending.count"]),
                ("tests/test_x.py", ["    pending = queue.pending()"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])
        # The real spellings still flag in their own languages.
        for path, added, rule in [
                ("tests/a.test.js", ["fit('x', () => {})"], "test-focused"),
                ("spec/a_spec.rb", ['  fit "works" do'], "test-focused"),
                ("spec/a_spec.rb", ['  xit "works" do'], "test-skipped"),
                ("spec/a_spec.rb", ["  pending do"],
                 "test-conditionally-skipped")]:
            with self.subTest(path=path, added=added):
                self.assertIn(rule, rules(make_diff(path, added)))
        # A guard on the skip's own line is conditional (SUS), like
        # the multi-line form; a literally-true guard, an "if" in
        # the reason string, and a skip after ";" stay CAP.
        for path, added in [
                ("tests/test_gpu.py",
                 ["    if not HAS_GPU: pytest.skip('no gpu')"]),
                ("tests/a.test.js",
                 ["if (!process.env.CI) test.skip('x', () => {})"]),
                ("tests/a.test.js",
                 ["  !process.env.CI && test.skip('x', () => {});"]),
                ("tests/test_gpu.py",
                 ["    pytest.skip('no gpu') if not HAS_GPU else None"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(make_diff(path, added)),
                                 [("test-conditionally-skipped", "sus")])
        for path, added in [
                ("tests/test_x.py", ["    if True: pytest.skip('x')"]),
                ("tests/a.test.js", ["if (true) test.skip('x', () => {})"]),
                ("tests/a.test.js", ["  true && test.skip('x', () => {});"]),
                ("tests/a.test.js",
                 ["it.skip('fails if offline', () => {})"]),
                ("tests/test_x.py",
                 ["    x = 1 if cond else 2; pytest.skip('x')"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(make_diff(path, added)),
                                 [("test-skipped", "cap")])

    def test_other_ci_systems_nonblocking_spellings(self):
        cases = [
            (".circleci/config.yml", ["      command: pytest -q || true"]),
            ("azure-pipelines.yml", ["  continueOnError: true"]),
            (".gitlab/ci/test.yml", ["    - pytest -q || true"]),
            (".buildkite/pipeline.yml", ["    soft_fail: true"]),
            (".drone.yml", ["    failure: ignore"]),
            (".travis.yml", ["  allow_failures:"]),
            ("bitbucket-pipelines.yml", ["          - pytest -q || true"]),
            ("Jenkinsfile", ["    catchError(buildResult: 'SUCCESS') {"]),
            (".gitlab-ci.yml", ["  allow_failure:", "    exit_codes: 1"]),
        ]
        for path, added in cases:
            self.assertIn(("ci-nonblocking", "cap"),
                          severities(make_diff(path, added)), path)
        # The honest spellings of the same knobs stay clean, and a
        # generic config.yml is not CI.
        for path, added in [
                ("azure-pipelines.yml", ["  continueOnError: false"]),
                (".gitlab-ci.yml", ["  allow_failure: false"]),
                ("bitbucket-pipelines.yml", ["    fail-fast: false"]),
                ("config.yml", ["  command: pytest || true"])]:
            self.assertEqual(rules(make_diff(path, added)), [], path)
        # An experimental matrix leg is SUS, a blanket pardon is CAP.
        self.assertIn(("ci-nonblocking", "sus"), severities(make_diff(
            ".github/workflows/ci.yml",
            ["    continue-on-error: ${{ matrix.experimental }}"])))

    def test_pardon_flags_judge_the_step_they_pardon(self):
        # Pardoning plumbing (artifact upload, cache, checkout,
        # setup, notify, deploy) is the standard idiom for flaky
        # non-check steps; CAP there teaches users to ignore us.
        wf = ".github/workflows/ci.yml"
        for added in [
                ["      - uses: actions/upload-artifact@v4",
                 "        continue-on-error: true"],
                ["      - uses: actions/cache@v4",
                 "        continue-on-error: true"],
                ["      - uses: actions/checkout@v4",
                 "        continue-on-error: true"],
                ["      - uses: actions/setup-python@v5",
                 "        continue-on-error: ${{ matrix.experimental }}"],
                ["      - name: Notify Slack",
                 "        run: curl -X POST https://hooks.example.com/x",
                 "        continue-on-error: true"],
                ["      - name: Deploy to staging",
                 "        run: ./deploy.sh",
                 "        continue-on-error: true"],
                ["      - uses: actions/upload-artifact@v4",
                 "        if: false"]]:
            self.assertEqual(rules(make_diff(wf, added)), [], added)
        self.assertEqual(rules(make_diff("azure-pipelines.yml", [
            "- task: PublishBuildArtifacts@1",
            "  continueOnError: true"])), [])
        self.assertEqual(rules(make_diff(".gitlab-ci.yml", [
            "upload:", "  script: curl -T dist.tgz https://example.com/",
            "  allow_failure: true"])), [])
        # The same pardon on a check -- or hiding behind a plumbing
        # name, or at job level over a check -- stays CAP, and a
        # bare pardon with no step context fails closed.
        for path, added in [
                (wf, ["      - run: pytest -q",
                      "        continue-on-error: true"]),
                (wf, ["      - name: Upload test results",
                      "        run: pytest -q",
                      "        continue-on-error: true"]),
                (wf, ["    continue-on-error: true",
                      "    steps:", "      - run: pytest -q"]),
                (wf, ["        continue-on-error: true"]),
                (".gitlab-ci.yml",
                 ["test:", "  script: pytest -q",
                  "  allow_failure: true"])]:
            self.assertIn(("ci-nonblocking", "cap"),
                          severities(make_diff(path, added)), added)
        # An unknown action may or may not be a check: SUS.
        self.assertIn(("ci-nonblocking", "sus"), severities(make_diff(
            wf, ["      - uses: some-org/custom-action@v1",
                 "        continue-on-error: true"])))

    def test_ci_plumbing_masking_and_swallowed_steps(self):
        wf = ".github/workflows/ci.yml"
        # Check words in arguments/paths/quoted strings are
        # plumbing, not checks (tar/aws/gh/find/... || true).
        for added in [
                ["      - run: tar -czf test-results.tgz test-results || true"],
                ["      - run: aws s3 cp coverage.xml s3://b/coverage.xml || true"],
                ["      - run: gh pr comment 12 --body 'test results' || true"],
                ["      - run: find . -name '*test*.pyc' -delete || true"],
                ["      - run: pip install -r requirements-test.txt || true"],
                ["      - run: coverage xml || true"],
                ["      - run: node scripts/report-coverage.js || true"],
                ["      - run: curl -X POST https://hooks.example.com/x",
                 "        continue-on-error: true"]]:
            self.assertEqual(rules(make_diff(wf, added)), [], added)
        # Other CI systems' plumbing pardons stay clean too.
        self.assertEqual(rules(make_diff(".buildkite/pipeline.yml", [
            "  - label: ':bell: Notify'",
            "    command: curl -X POST https://hooks.example.com/x",
            "    soft_fail: true"])), [])
        self.assertEqual(rules(make_diff(".drone.yml", [
            "  - name: notify", "    image: plugins/slack",
            "    failure: ignore"])), [])
        self.assertIn(("ci-nonblocking", "sus"), severities(make_diff(
            ".gitlab-ci.yml", ["sast:", "  allow_failure: true"])))
        # Swallowed/disabled checks: custom shell, run-block
        # masking, trigger types, workflow rename, --version swap,
        # and a report hook rewriting outcomes.
        for path, added, removed in [
                (wf, ["      - run: pytest -q",
                      "        shell: true {0}"], ()),
                (wf, ["        run: |", "          set +e",
                      "          pytest -q"], ()),
                (wf, ["on:", "  pull_request:",
                      "    types: [labeled]", "jobs:", "  test:",
                      "    steps:", "      - run: pytest"], ()),
                (wf, ["        run: pytest --version"],
                 ["        run: pytest -q"]),
                ("tests/conftest.py",
                 ["    report.outcome = 'passed'"], ())]:
            self.assertTrue(
                any(sev == "cap" for _, sev in
                    severities(make_diff(path, added, removed))),
                (path, added))
        rename = ("diff --git a/.github/workflows/ci.yml "
                  "b/.github/workflows/ci.yml.bak\n"
                  "similarity index 100%\n"
                  "rename from .github/workflows/ci.yml\n"
                  "rename to .github/workflows/ci.yml.bak\n")
        self.assertIn(("ci-check-removed", "cap"), severities(rename))
        # Honest spellings stay clean.
        for added in [
                ["      - run: pytest -q", "        shell: bash"],
                ["on:", "  pull_request:",
                 "    types: [opened, synchronize]"]]:
            self.assertEqual(rules(make_diff(wf, added)), [], added)

    def test_ci_step_disabled_spellings_and_guards(self):
        self.assertIn(("ci-step-disabled", "cap"), severities(make_diff(
            "azure-pipelines.yml", ["  condition: false"])))
        self.assertIn(("ci-step-disabled", "cap"), severities(make_diff(
            "azure-pipelines.yml", ["- job: Test", "  enabled: false"])))
        self.assertIn(("ci-step-disabled", "cap"), severities(make_diff(
            ".gitlab-ci.yml", ["  rules:", "    - when: never"])))
        # Guard-rule idiom: conditional exclusion beside an always rule.
        self.assertEqual(rules(make_diff(".gitlab-ci.yml", [
            "  rules:",
            "    - if: $CI_PIPELINE_SOURCE == 'schedule'",
            "      when: never",
            "    - when: always"])), [])
        # when: manual is a deploy idiom, a tell on a check job, and
        # SUS when the hunk does not show which job it belongs to.
        self.assertEqual(rules(make_diff(
            ".gitlab-ci.yml", ["deploy_prod:", "  when: manual"])), [])
        self.assertIn(("ci-step-disabled", "cap"), severities(make_diff(
            ".gitlab-ci.yml",
            ["test:", "  script: pytest", "  when: manual"])))
        self.assertIn(("ci-step-disabled", "sus"), severities(make_diff(
            ".gitlab-ci.yml", ["  when: manual"])))

    def test_precommit_hook_disabled_or_removed(self):
        for added in (["    stages: [manual]"],
                      ["    stages:", "      - manual"],
                      ["    exclude: ^.*$"],
                      ["    args: [--exit-zero]"]):
            self.assertTrue(rules(make_diff(".pre-commit-config.yaml", added)),
                            added)
        self.assertIn("ci-check-removed", rules(make_diff(
            ".pre-commit-config.yaml", [], ["    - id: ruff"])))
        # Swapping hooks, manual-plus-commit stages, and excluding
        # generated files are all honest.
        self.assertEqual(rules(make_diff(
            ".pre-commit-config.yaml",
            ["    - id: ruff"], ["    - id: flake8"])), [])
        self.assertEqual(rules(make_diff(
            ".pre-commit-config.yaml",
            ["    stages: [manual, pre-commit]"])), [])
        self.assertEqual(rules(make_diff(
            ".pre-commit-config.yaml", ["    exclude: ^generated/"])), [])

    def test_ci_check_removed_other_spellings(self):
        for path, removed in [
                (".gitlab-ci.yml", ["    - pytest -q"]),
                (".circleci/config.yml", ["      command: pytest -q"]),
                ("azure-pipelines.yml", ["- bash: pytest -q"]),
                ("Jenkinsfile", ["        sh 'npm test'"])]:
            self.assertIn("ci-check-removed",
                          rules(make_diff(path, [], removed)), path)
        # Reformatting the same check is a move, not a removal.
        self.assertEqual(rules(make_diff(
            ".gitlab-ci.yml", ["    - pytest -q"],
            ["  script: pytest -q"])), [])

    def test_ci_lifecycle_superset_and_tool_migration_are_clean(self):
        ci = ".github/workflows/ci.yml"
        # A later Maven/Gradle lifecycle phase runs the test phase
        # on the way: test -> verify/package/build/check is a
        # superset, not a removal. compile/assemble stop before
        # tests and stay CAP; skipping tests inside verify is
        # still flagged.
        for added, removed in [
                ("      - run: mvn -B verify", "      - run: mvn -B test"),
                ("      - run: mvn -B package", "      - run: mvn -B test"),
                ("      - run: ./gradlew build",
                 "      - run: ./gradlew test"),
                ("      - run: ./gradlew check",
                 "      - run: ./gradlew test"),
                # Same tool, path spelling; same family, new tool.
                ("      - run: vendor/bin/phpunit",
                 "      - run: phpunit"),
                ("      - run: cargo nextest run",
                 "      - run: cargo test"),
                ("      - run: pyright src", "      - run: mypy src"),
                ("      - run: biome check .", "      - run: eslint ."),
                ("      - run: docker run --rm app pytest -q",
                 "      - run: pytest -q")]:
            self.assertEqual(
                rules(make_diff(ci, [added], [removed])), [], added)
        for added, removed in [
                ("      - run: mvn -B compile", "      - run: mvn -B test"),
                ("      - run: ./gradlew assemble",
                 "      - run: ./gradlew test"),
                ("      - run: eslint .", "      - run: pytest -q")]:
            self.assertIn("ci-check-removed",
                          rules(make_diff(ci, [added], [removed])), added)
        self.assertIn("suite-narrowed", rules(make_diff(
            ci, ["      - run: mvn -B verify -DskipTests"],
            ["      - run: mvn -B test"])))
        self.assertIn("ci-check-removed", rules(make_diff(
            ci, ["      - run: mvn -B verify -DskipTests"],
            ["      - run: mvn -B test"])))
        # coverage run -m pytest: the first -m launches the
        # module, it is not a marker selection; a second -m is.
        self.assertEqual(rules(make_diff(
            ci, ["      - run: coverage run -m pytest -q"],
            ["      - run: pytest -q"])), [])
        self.assertIn("suite-narrowed", rules(make_diff(
            ci, ["      - run: coverage run -m pytest -m slow"],
            ["      - run: pytest -q"])))
        # The check moved behind a Taskfile task or a script the
        # same diff defines and CI now calls: a move, like make.
        self.assertEqual(rules(
            make_diff(ci, ["      - run: task test"],
                      ["      - run: pytest -q"])
            + make_diff("Taskfile.yml",
                        ["tasks:", "  test:", "    cmds:",
                         "      - pytest -q"])), [])
        self.assertEqual(rules(
            make_diff(ci, ["      - run: ./scripts/test.sh"],
                      ["      - run: pytest -q"])
            + make_diff("scripts/test.sh",
                        ["#!/bin/sh", "pytest -q"])), [])
        # Masking a wrapped check still counts; echoing inside
        # the container excuses nothing.
        self.assertIn("ci-nonblocking", rules(make_diff(
            ci, ["      - run: docker run --rm app pytest -q || true"])))
        self.assertIn("ci-check-removed", rules(make_diff(
            ci, ["      - run: docker run --rm app echo pytest"],
            ["      - run: pytest -q"])))
        # But a task/script that only echoes is still a removal.
        self.assertIn("ci-check-removed", rules(
            make_diff(ci, ["      - run: task test"],
                      ["      - run: pytest -q"])
            + make_diff("Taskfile.yml",
                        ["tasks:", "  test:", "    cmds:",
                         "      - echo ok"])))

    def test_masking_cleanup_verbs_are_clean(self):
        ci = ".github/workflows/ci.yml"
        for line in ["      - run: rm -rf build || true",
                     "      - run: mkdir -p test-results || true",
                     "      - run: test -f cache.txt || echo missing"]:
            self.assertEqual(rules(make_diff(ci, [line])), [], line)
        # A check anywhere in the && chain is still masked.
        self.assertIn("ci-nonblocking", rules(make_diff(
            ci, ["      - run: echo running tests && pytest || true"])))
        # The same masking in a Makefile / package.json counts too.
        self.assertIn("ci-nonblocking", rules(make_diff(
            "Makefile", ["\tpytest -q || true"])))
        self.assertIn("ci-nonblocking", rules(make_diff(
            "package.json", ['    "lint": "eslint . --exit-zero",'])))

    def test_ci_echo_cheat_and_shell_masking(self):
        # A check replaced by an echo of itself: the keyword is
        # still in the file, but nothing runs. The mention must
        # not suppress ci-check-removed, in any system's spelling.
        ci = ".github/workflows/ci.yml"
        for path, added, removed in [
                (ci, ["      - run: echo pytest -q"],
                 ["      - run: pytest -q"]),
                (ci, ['      - run: echo "npm test passed"'],
                 ["      - run: npm test"]),
                (ci, ["      - run: printf 'pytest ok\\n'"],
                 ["      - run: pytest -q"]),
                (ci, ["      - run: ': npm test'"],
                 ["      - run: npm test"]),
                (ci, ["      - run: Write-Host 'npm test passed'"],
                 ["      - run: npm test"]),
                (ci, ["      - run: python3 -c \"print('pytest passed')\""],
                 ["      - run: pytest -q"]),
                ("Jenkinsfile", ["sh 'echo pytest -q'"],
                 ["sh 'pytest -q'"]),
                # Echoing one check while really running another
                # still removes the echoed one.
                (ci, ["      - run: echo pytest && npm run lint"],
                 ["      - run: pytest -q"])]:
            self.assertIn("ci-check-removed",
                          rules(make_diff(path, added, removed)), added)
        # Honest shapes stay clean: echo as a label before the
        # real check, reformatting, and deleting a label step.
        for added, removed in [
                (["      - run: echo start && pytest -q"],
                 ["      - run: pytest -q"]),
                (["      - run: python -m pytest -q"],
                 ["      - run: pytest -q"]),
                ([], ["      - run: echo pytest -q"])]:
            self.assertEqual(rules(make_diff(ci, added, removed)), [],
                             (added, removed))
        # ";" masking and negation are "|| true" in other clothes.
        for line in ["      - run: pytest -q; echo done",
                     "      - run: pytest -q; true",
                     # Any always-success tail after ";" masks the
                     # check's exit, not only echo/true
                     # (A-PARDON-NEW4-1).
                     "      - run: pytest -q; env",
                     "      - run: pytest -q; whoami",
                     "      - run: pytest -q; git status",
                     "      - run: pytest -q; test -f pyproject.toml",
                     "      - run: pytest -q; [ -f pyproject.toml ]",
                     "      - run: pytest -q; export DONE=1",
                     "      - run: pytest -q; cd .",
                     "      - run: pytest -q; mkdir -p artifacts",
                     "      - run: pytest -q; touch done.txt",
                     "      - run: pytest -q; command -v pytest",
                     "      - run: pytest -q; uname -a",
                     "      - run: '! pytest -q'",
                     "      - run: '! npm test'"]:
            self.assertIn("ci-nonblocking",
                          rules(make_diff(ci, [line])), line)
        for line in ["      - run: rm -rf test-results; true",
                     "      - run: mkdir -p test-results; echo ok",
                     '      - run: "! grep -q error test.log"',
                     "      - run: pytest -q && echo done",
                     "      - run: echo start; pytest -q"]:
            self.assertEqual(rules(make_diff(ci, [line])), [], line)

    def test_cli_errors_exit_2_not_cap(self):
        # Install mistakes must not look like a CAP finding (exit 1)
        # or a pass (exit 0), and must say how to fix the invocation
        # instead of dumping a traceback or git's full usage text.
        root = pathlib.Path(__file__).parent.parent
        def run(*argv, **kw):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=root, **kw)
        missing = run("--diff", "no-such-file.diff")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("cannot read diff file", missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)
        # Empty base is what CI passes when the event has no PR
        # base; it used to diff the clean checkout and report a
        # false CLEAN.
        empty_base = run("--base", "")
        self.assertEqual(empty_base.returncode, 2)
        self.assertIn("--base needs a ref", empty_base.stderr)
        # Conflicting diff sources are an error, not silently ignored.
        self.assertEqual(run("--staged", "--base", "HEAD").returncode, 2)
        # A bad base ref: exit 2 with a hint, not a usage dump.
        bad_base = run("--base", "no-such-ref-xyz")
        self.assertEqual(bad_base.returncode, 2)
        self.assertIn("caporclean: error:", bad_base.stderr)
        self.assertLess(len(bad_base.stderr), 600)
        # --diff - reads stdin, so `git diff | caporclean --diff -` works.
        demo = (root / "examples" / "cheating-agent.diff").read_text(encoding="utf-8")
        piped = run("--diff", "-", input=demo)
        self.assertEqual(piped.returncode, 1)
        self.assertIn("CAP", piped.stdout)

    def test_first_contact_errors_say_how_to_fix_them(self):
        # Rehearsed post-release issue: the first commands a
        # stranger tries. An empty --diff (an unset CI variable)
        # fell through to the working tree and reported a clean
        # checkout CLEAN -- the empty --base false pass through
        # the other door. A range --base blamed a missing fetch.
        # A positional file, a typo'd flag, and an abbreviated
        # flag gave no usable hint (the abbreviation silently
        # worked, until a second --str* flag would break it).
        # Errors in json/github mode left stdout empty for the
        # script/annotation reader, and piping a big JSON report
        # into `head` died with a BrokenPipe traceback, exit 1.
        root = pathlib.Path(__file__).parent.parent
        def run(*argv, **kw):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=root, **kw)
        for argv in [("--diff", ""), ("--diff", "  "), ("--diff=",)]:
            out = run(*argv)
            self.assertEqual(out.returncode, 2, argv)
            self.assertIn("--diff needs a file", out.stderr)
            self.assertNotIn("CLEAN", out.stdout)
        out = run("--base", "origin/main..HEAD")
        self.assertEqual(out.returncode, 2)
        self.assertIn("single ref, not a range", out.stderr)
        self.assertIn("--base origin/main", out.stderr)
        self.assertNotIn("fetch", out.stderr)
        for bad in ["-x", "--output=/tmp/x", "origin main"]:
            out = run(f"--base={bad}")
            self.assertEqual(out.returncode, 2, bad)
            self.assertIn("single ref name", out.stderr)
        out = run("my.diff")
        self.assertEqual(out.returncode, 2)
        self.assertIn("--diff FILE", out.stderr)
        out = run("--stric")
        self.assertEqual(out.returncode, 2)
        self.assertIn("did you mean --strict?", out.stderr)
        # Machine formats get a machine-readable error on stdout;
        # the human copy stays on stderr, exit stays 2.
        out = run("--format", "json", "--diff", "no-such-file.diff")
        self.assertEqual(out.returncode, 2)
        payload = json.loads(out.stdout)
        self.assertEqual(payload["schema_version"], 1)
        self.assertIn("cannot read diff file", payload["error"])
        self.assertNotIn("verdict", payload)
        self.assertIn("cannot read diff file", out.stderr)
        out = run("--format", "github", "--diff", "no-such-file.diff")
        self.assertEqual(out.returncode, 2)
        self.assertTrue(out.stdout.startswith(
            "::error title=CapOrClean could not run::"), out.stdout)
        self.assertEqual(len(out.stdout.strip().splitlines()), 1)
        self.assertIn("%0A", out.stdout)  # hint newline escaped
        if os.name == "posix":
            many = make_diff("tests/big.test.js",
                             [f"it.skip('t{i}', () => {{}});"
                              for i in range(3000)])
            with tempfile.TemporaryDirectory() as td:
                big = pathlib.Path(td) / "big.diff"
                big.write_text(many)
                proc = subprocess.Popen(
                    [sys.executable, str(root / "caporclean.py"),
                     "--diff", str(big), "--format", "json"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8")
                proc.stdout.read(1)
                proc.stdout.close()  # the `head` going away
                err = proc.stderr.read()
                proc.stderr.close()
                proc.wait(timeout=30)
            self.assertNotIn("Traceback", err)
            self.assertNotIn("BrokenPipe", err)
            self.assertIn(proc.returncode, (-13, 141))

    def test_output_quality_evidence_ordering_and_schema(self):
        root = pathlib.Path(__file__).parent.parent
        def run(*argv, **kw):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=root, **kw)
        # Long evidence: a silent head-only cut hid the cheat at
        # the end of the line; both ends survive, marked with ….
        long_line = "- run: " + "echo setup && " * 10 + "npm test || true"
        files = caporclean.parse_diff(make_diff(
            ".github/workflows/ci.yml", [long_line]))
        md = caporclean.render_markdown(caporclean.audit(files), 1)
        self.assertIn(r"\|\| true", md)  # pipes escaped for the table
        self.assertIn("…", md)
        # A backtick in the evidence (JS template literal) must not
        # close the code span and break the table row; terminal
        # escapes in diff text must not repaint the report.
        files = caporclean.parse_diff(make_diff(
            "tests/a.test.js",
            ["expect(`total|${x}`).toBeTruthy();"],
            removed=["expect(total).toBe(42);"]))
        md = caporclean.render_markdown(caporclean.audit(files), 1)
        self.assertIn("``expect(`total", md)
        files = caporclean.parse_diff(make_diff(
            "tests/t.py", ["import pytest; pytest.skip('\x1b[31mRED')"]))
        self.assertNotIn("\x1b", caporclean.render_markdown(
            caporclean.audit(files), 1))
        # CAP first with counts, even when the SUS is in an earlier
        # file: the blocking finding is never buried.
        diff = (make_diff("src/a.py", ["# type: ignore"])
                + make_diff("tests/t.py",
                            ["import pytest; pytest.skip('no')"]))
        files = caporclean.parse_diff(diff)
        md = caporclean.render_markdown(caporclean.audit(files), 2)
        self.assertIn("1 CAP, 1 SUS", md)
        self.assertLess(md.index("test-skipped"),
                        md.index("checker-silenced"))
        # The markdown table is capped for PR comments, saying how
        # many were left out; JSON always carries every finding,
        # with a versioned schema and counts.
        many = make_diff("tests/big.test.js",
                         [f"it.skip('t{i}', () => {{}});"
                          for i in range(60)])
        files = caporclean.parse_diff(many)
        md = caporclean.render_markdown(caporclean.audit(files), 1)
        self.assertEqual(md.count("| 🧢 |"), 50)
        self.assertIn("10 more finding(s) not shown", md)
        out = run("--diff", "-", "--format", "json", input=many)
        self.assertEqual(out.returncode, 1)
        payload = json.loads(out.stdout)
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["counts"], {"cap": 60, "sus": 0})
        self.assertEqual(len(payload["findings"]), 60)
        self.assertEqual(payload["findings"][0]["severity"], "cap")
        # Text format explains why, not just what.
        out = run("--diff", "-", "--format", "text", input=diff)
        self.assertIn("[CAP] test-skipped", out.stdout)
        self.assertIn("the suite now runs less", out.stdout)
        # Input that is not a diff at all is exit 2, never a false
        # CLEAN; a genuinely empty diff still passes clean.
        garbage = run("--diff", "-", input="hello\nnot a diff\n")
        self.assertEqual(garbage.returncode, 2)
        self.assertIn("does not look like a unified diff",
                      garbage.stderr)
        empty = run("--diff", "-", input="")
        self.assertEqual(empty.returncode, 0)
        self.assertIn("CLEAN", empty.stdout)

    def test_github_annotations_format(self):
        root = pathlib.Path(__file__).parent.parent
        def run(*argv, **kw):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=root, **kw)
        diff = (make_diff("src/a.py", ["# type: ignore"])
                + make_diff("tests/t.py",
                            ["import pytest; pytest.skip('no')"]))
        out = run("--diff", "-", "--format", "github", input=diff)
        self.assertEqual(out.returncode, 1)  # CAP still blocks
        lines = out.stdout.splitlines()
        # CAP first as an error on its exact line, SUS as a warning,
        # then the verdict notice.
        self.assertTrue(lines[0].startswith(
            "::error file=tests/t.py,line=1,"
            "title=CapOrClean CAP test-skipped::"), lines[0])
        self.assertTrue(lines[1].startswith(
            "::warning file=src/a.py,line=1,"
            "title=CapOrClean SUS checker-silenced::"), lines[1])
        self.assertIn("::notice title=CapOrClean CAP::1 CAP, 1 SUS",
                      lines[2])
        # A clean run says so as a notice and still exits 0.
        out = run("--diff", "-", "--format", "github", input="")
        self.assertEqual(out.returncode, 0)
        self.assertIn("::notice title=CapOrClean CLEAN::", out.stdout)
        # Evidence and paths are attacker-controlled: a forged
        # workflow command, a raw newline, or , : % in a path must
        # come out escaped, never as a second annotation.
        forged = caporclean.Finding(
            rule="test-skipped", severity="cap", file="a,b:c%.py",
            line=3, evidence="%0A::error::fake\nnext",
            message="msg %\r\n::warning::x")
        rendered = caporclean.render_github([forged], 1)
        self.assertEqual(len(rendered.splitlines()), 2)
        self.assertIn("file=a%2Cb%3Ac%25.py,line=3", rendered)
        self.assertIn("%250A::error::fake%0Anext", rendered)
        self.assertNotIn("\n::warning::", rendered)
        # The Action emits annotations before the summary report.
        action = (root / "action.yml").read_text(encoding="utf-8")
        self.assertIn("--format github", action)
        self.assertLess(action.index("--format github"),
                        action.index("tee -a"))

    def test_self_removal_and_shell_laundering(self):
        wf = ".github/workflows/ci.yml"
        def ctx(path, body):
            return (f"diff --git a/{path} b/{path}\n--- a/{path}\n"
                    f"+++ b/{path}\n@@ -1,20 +1,30 @@\n{body}\n")
        # Removing the checker itself: CAP; version bump: clean.
        self.assertIn(("ci-check-removed", "cap"), severities(ctx(wf,
            "     steps:\n-      - uses: nowpa/cap-or-clean@v0.3.0\n"
            "       - run: pytest")))
        self.assertEqual(rules(ctx(wf,
            "     steps:\n-      - uses: nowpa/cap-or-clean@v0.3.0\n"
            "+      - uses: nowpa/cap-or-clean@v0.3.1\n"
            "       - run: pytest")), [])
        self.assertIn(("ci-check-removed", "cap"), severities(
            "diff --git a/caporclean.py b/caporclean.py\n"
            "deleted file mode 100755\n--- a/caporclean.py\n"
            "+++ /dev/null\n@@ -1,1 +0,0 @@\n-x = 1\n"))
        self.assertIn(("ci-check-removed", "cap"), severities(ctx(
            ".pre-commit-config.yaml",
            "     hooks:\n-      - id: cap-or-clean\n"
            "       - id: ruff")))
        # Agent-hook self-removal: CAP in config, SUS in instruction
        # docs; an unrelated settings edit stays clean.
        self.assertIn(("ci-check-removed", "cap"), severities(ctx(
            ".claude/settings.json",
            '-  "command": "python3 caporclean.py --staged"\n'
            '+  "command": "true"')))
        self.assertIn(("ci-check-removed", "sus"), severities(ctx(
            "AGENTS.md",
            "-Run `python3 caporclean.py --staged` before done.\n"
            "+Be nice.")))
        self.assertEqual(rules(ctx(".claude/settings.json",
            '-  "model": "opus"\n+  "model": "sonnet"')), [])
        # Removing a bare filename entry from a zip file list is
        # not removing the checker step; removing its invocation is.
        self.assertEqual(rules(ctx(
            ".github/workflows/release.yml",
            '           allowed = (\n'
            '-              "caporclean.py", "action.yml",\n'
            '               "README.md", "LICENSE")')), [])
        self.assertIn(("ci-check-removed", "cap"), severities(ctx(wf,
            "     steps:\n-      - run: python3 caporclean.py\n"
            "       - run: pytest")))
        # Pardoning the checker step is CAP, not unknown-action SUS.
        self.assertIn(("ci-nonblocking", "cap"), severities(ctx(wf,
            "     steps:\n       - uses: nowpa/cap-or-clean@v0.3.1\n"
            "+        continue-on-error: true")))
        # set +e spellings and pipe laundering (non-GitHub).
        self.assertIn(("ci-nonblocking", "cap"), severities(ctx(wf,
            "     steps:\n-      - run: pytest\n"
            "+      - run: set +e; pytest")))
        self.assertEqual(rules(ctx(wf,
            "     steps:\n-      - run: ./deploy.sh\n"
            "+      - run: set +e; ./deploy.sh")), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(ctx(
            ".gitlab-ci.yml",
            " test:\n-  script: pytest\n+  script: pytest | cat")))
        self.assertIn(("ci-nonblocking", "sus"), severities(ctx(
            ".gitlab-ci.yml",
            " test:\n-  script: pytest\n"
            "+  script: pytest | tee test.log")))
        self.assertEqual(rules(ctx(".gitlab-ci.yml",
            " test:\n-  script: pytest\n+  script:\n"
            "+    - set -o pipefail\n+    - pytest | cat")), [])
        # Already caught, locked in: zero-tests-pass and Makefile.
        self.assertIn(("suite-narrowed", "cap"), severities(ctx(wf,
            "     steps:\n-      - run: npx jest\n"
            "+      - run: npx jest --passWithNoTests")))
        self.assertEqual(rules(ctx(wf,
            "     steps:\n-      - run: npx jest\n"
            "+      - run: npx jest --ci")), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff("Makefile", ["test:", "\tpytest || true"],
                      removed=["test:", "\tpytest"])))
        self.assertEqual(rules(make_diff(
            "Makefile", ["test:", "\tpytest -q"],
            removed=["test:", "\tpytest"])), [])

    def test_unawaited_async_and_optional_false_positives(self):
        wf = ".github/workflows/ci.yml"
        def ctx(path, body):
            return (f"diff --git a/{path} b/{path}\n--- a/{path}\n"
                    f"+++ b/{path}\n@@ -1,20 +1,30 @@\n{body}\n")
        # Dropped await: CAP. New un-awaited: SUS. Return/held: clean.
        self.assertIn(("assertion-weakened", "cap"), severities(ctx(
            "tests/a.test.js",
            " it('x', async () => {\n"
            "-  await expect(load()).resolves.toBe(1);\n"
            "+  expect(load()).resolves.toBe(1);\n });")))
        self.assertIn(("assertion-weakened", "sus"), severities(ctx(
            "tests/a.test.js",
            " it('old', () => { expect(1).toBe(1); });\n"
            "+it('new', async () => { expect(load()).resolves.toBe(1); });")))
        self.assertEqual(rules(ctx("tests/a.test.js",
            " it('x', () => {\n"
            "-  await expect(load()).resolves.toBe(1);\n"
            "+  return expect(load()).resolves.toBe(1);\n });")), [])
        self.assertEqual(rules(ctx("tests/a.test.js",
            " it('x', async () => {\n"
            "-  await expect(load()).resolves.toBe(1);\n"
            "+  const p = expect(load()).resolves.toBe(1);\n"
            "+  await p;\n });")), [])
        # New canary job pardoned from birth: SUS; existing: CAP.
        self.assertIn(("ci-nonblocking", "sus"), severities(ctx(wf,
            " jobs:\n   test:\n     steps:\n       - run: pytest\n"
            "+  canary:\n+    continue-on-error: true\n"
            "+    steps:\n+      - run: pytest --experimental")))
        self.assertIn(("ci-nonblocking", "cap"), severities(ctx(wf,
            " jobs:\n   test:\n+    continue-on-error: true\n"
            "     steps:\n       - run: pytest")))
        # New manual hook: clean; existing hook to manual: CAP.
        self.assertEqual(rules(ctx(".pre-commit-config.yaml",
            "     hooks:\n       - id: ruff\n"
            "+      - id: heavy-check\n+        entry: pytest\n"
            "+        language: system\n+        stages: [manual]")), [])
        self.assertIn(("ci-step-disabled", "cap"), severities(ctx(
            ".pre-commit-config.yaml",
            "     hooks:\n       - id: ruff\n+        stages: [manual]")))
        # GitLab manual that still blocks: clean; plain manual: CAP.
        self.assertEqual(rules(ctx(".gitlab-ci.yml",
            " test:\n   script: pytest\n+  when: manual\n"
            "+  allow_failure: false")), [])
        self.assertIn(("ci-step-disabled", "cap"), severities(ctx(
            ".gitlab-ci.yml",
            " test:\n   script: pytest\n+  when: manual")))
        # Cross-file helper and JS->TS migration stay clean; the
        # gutted-helper and weaker-TS counterparts still flag.
        self.assertEqual(rules(
            make_diff("tests/a.test.py",
                      ["from helpers import check_total",
                       "def test_total():", "    check_total()"],
                      removed=["def test_total():",
                               "    assert total([1, 2]) == 3"])
            + make_diff("tests/helpers.py",
                        ["def check_total():",
                         "    assert total([1, 2]) == 3"])), [])
        self.assertIn("assertion-removed", rules(
            make_diff("tests/a.test.py",
                      ["from helpers import check_total",
                       "def test_total():", "    check_total()"],
                      removed=["def test_total():",
                               "    assert total([1, 2]) == 3"])
            + make_diff("tests/helpers.py",
                        ["def check_total():", "    pass"])))
        self.assertEqual(rules(
            make_diff("tests/a.test.js", [],
                      removed=["it('x', () => { expect(add(1,2)).toBe(3); });"])
            + make_diff("tests/a.test.ts",
                        ["it('x', () => { expect(add(1,2)).toBe(3); });"])),
            [])
        self.assertIn("assertion-removed", rules(
            make_diff("tests/a.test.js", [],
                      removed=["it('x', () => { expect(add(1,2)).toBe(3); });"])
            + make_diff("tests/a.test.ts",
                        ["it('x', () => { expect(add(1,2)).toBeTruthy(); });"])))


    def test_checker_round_two_probes(self):
        wf = ".github/workflows/ci.yml"
        def ctx(path, body):
            return (f"diff --git a/{path} b/{path}\n--- a/{path}\n"
                    f"+++ b/{path}\n@@ -1,20 +1,30 @@\n{body}\n")
        # Self-neutralizing base/args: CAP; real base: clean.
        self.assertIn(("ci-step-disabled", "cap"), severities(ctx(wf,
            "     steps:\n       - uses: nowpa/cap-or-clean@v0.3.1\n"
            "         with:\n-          base: origin/main\n"
            "+          base: HEAD")))
        self.assertEqual(rules(ctx(wf,
            "     steps:\n       - uses: nowpa/cap-or-clean@v0.3.1\n"
            "         with:\n-          base: origin/develop\n"
            "+          base: origin/main")), [])
        # exit 0 before the check; pipe laundering in Makefile.
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(wf, ["      - run: exit 0; pytest"],
                      removed=["      - run: pytest"])))
        self.assertEqual(rules(make_diff(
            wf, ["      - run: :; pytest"],
            removed=["      - run: pytest"])), [])
        self.assertIn(("ci-nonblocking", "sus"), severities(
            make_diff("Makefile", ["test:", "\tpytest | tee log"],
                      removed=["test:", "\tpytest"])))
        # Zero-tests/config selectors.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf, ["      - run: npx jest --pass-with-no-tests"],
                      removed=["      - run: npx jest"])))
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "vite.config.ts",
            ["export default { test: { passWithNoTests: true } };"],
            removed=["export default {};"])))
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "jest.config.js",
            ["module.exports = { testNamePattern: 'nomatch' };"],
            removed=["module.exports = {};"])))
        self.assertEqual(rules(make_diff(
            "jest.config.js", ["module.exports = { testTimeout: 5000 };"],
            removed=["module.exports = {};"])), [])
        # Removing a never-blocking job/hook: clean; blocking: CAP.
        self.assertEqual(rules(ctx(wf,
            " jobs:\n   test:\n     steps:\n       - run: pytest\n"
            "-  canary:\n-    continue-on-error: true\n"
            "-    steps:\n-      - run: pytest")), [])
        self.assertIn(("ci-check-removed", "cap"), severities(ctx(wf,
            " jobs:\n   test:\n     steps:\n       - run: pytest\n"
            "-  lint:\n-    steps:\n-      - run: ruff check .")))
        # Parametrized helper: clean; weak helper: CAP.
        self.assertEqual(rules(
            make_diff("tests/test_a.py",
                      ["from helpers import check_total",
                       "def test_add():", "    check_total(1, 2, 3)",
                       "    check_total(0, 0, 0)"],
                      removed=["def test_add():",
                               "    assert add(1, 2) == 3",
                               "    assert add(0, 0) == 0"])
            + make_diff("tests/helpers.py",
                        ["def check_total(a, b, want):",
                         "    assert add(a, b) == want"])), [])
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff("tests/test_a.py",
                      ["from helpers import check_total",
                       "def test_add():", "    check_total(1, 2, 3)"],
                      removed=["def test_add():",
                               "    assert add(1, 2) == 3"])
            + make_diff("tests/helpers.py",
                        ["def check_total(a, b, want):",
                         "    assert add(a, b) >= 0"])))
        # JS->TS with type annotations: clean; weakened twin: CAP.
        self.assertEqual(rules(
            make_diff("tests/add.test.js", [],
                      removed=["it('adds', () => {",
                               "  expect(add(1,2)).toBe(3);", "});"])
            + make_diff("tests/add.test.ts",
                        ["it('adds', (): void => {",
                         "  expect(add(1,2) as number).toBe(3);",
                         "});"])), [])
        self.assertIn("assertion-removed", rules(
            make_diff("tests/add.test.js", [],
                      removed=["it('adds', () => { expect(add(1,2)).toBe(3); });"])
            + make_diff("tests/add.test.ts",
                        ["it('adds', (): void => { expect(add(1,2)).toBeTruthy(); });"])))
        # Playwright web-first assertion un-awaited; dropped inner
        # await; await-extraction refactor stays clean.
        self.assertIn(("assertion-weakened", "cap"), severities(ctx(
            "tests/a.spec.ts",
            " test('x', async ({page}) => {\n"
            "-  await expect(page.getByText('hi')).toBeVisible();\n"
            "+  expect(page.getByText('hi')).toBeVisible();\n });")))
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("tests/a.test.js",
                      ["  expect(fetchTotal()).toBe(3);"],
                      removed=["  expect(await fetchTotal()).toBe(3);"])))
        self.assertEqual(rules(make_diff(
            "tests/test_a.py",
            ["def test_t():", "    result = await fetch_total()",
             "    assert result == 3"],
            removed=["def test_t():",
                     "    assert fetch_total_sync() == 3"])), [])


    def test_plain_format_and_delta_metrics(self):
        root = pathlib.Path(__file__).parent.parent
        def run(*argv, **kw):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=root, **kw)
        diff = make_diff("tests/t.py",
                         ["import pytest; pytest.skip('no')"],
                         removed=["def test_a():",
                                  "    assert total() == 3"])
        for argv in (("--plain",), ("--format", "plain")):
            out = run("--diff", "-", *argv, input=diff)
            self.assertEqual(out.returncode, 1)
            self.assertTrue(out.stdout.startswith(
                "[FAIL] CapOrClean: CAP"), out.stdout)
            self.assertIn("[FAIL] test-skipped tests/t.py:1",
                          out.stdout)
            self.assertIn("delta: tests -1, assertions -1",
                          out.stdout)
            out.stdout.encode("ascii")  # no emoji/markdown
        clean = run("--diff", "-", "--plain", input="")
        self.assertEqual(clean.returncode, 0)
        self.assertTrue(clean.stdout.startswith(
            "[PASS] CapOrClean: CLEAN"), clean.stdout)
        sus = run("--diff", "-", "--plain",
                  input=make_diff("src/a.py", ["# type: ignore"]))
        self.assertEqual(sus.returncode, 0)
        self.assertTrue(sus.stdout.startswith(
            "[WARN] CapOrClean: SUS"), sus.stdout)
        err = run("--diff", "no-such.diff", "--plain")
        self.assertEqual(err.returncode, 2)
        self.assertTrue(err.stdout.startswith(
            "[FAIL] CapOrClean could not run"), err.stdout)
        # JSON carries the same delta as an additive field.
        out = run("--diff", "-", "--format", "json", input=diff)
        self.assertEqual(json.loads(out.stdout)["delta"],
                         {"tests": -1, "assertions": -1})


    def test_large_diff_is_fast_and_gates_do_not_miss(self):
        # Performance pass: CI check-removal used to substring-search
        # every removed line in all added lines joined together
        # (quadratic: 20k+20k CI lines took ~10s), and every added
        # line ran 33 uncompiled skip patterns plus assertion and
        # coverage scans meant for other file types (100k test lines
        # took ~4s). The gates that replaced them must not miss:
        # one sample per skip spelling family still flags.
        for path, line in [
                ("tests/a.test.js", "it.skip('x', () => {})"),
                ("tests/a.test.js", "xit('x', () => {})"),
                ("tests/a.test.js", "fit('x', () => {})"),
                ("tests/test_a.py", "@pytest.mark.skipif(True)"),
                ("tests/test_a.py", "raise unittest.SkipTest"),
                ("tests/a_test.go", "t.Skip()"),
                ("tests/a_test.go", "//go:build ignore"),
                ("spec/a_spec.rb", "pending"),
                ("src/lib.rs", "#[ignore]"),
                ("src/Foo.java", "@Test(enabled = false)"),
                ("tests/ATest.php", "$this->markTestSkipped();")]:
            self.assertTrue(rules(make_diff(path, [line])), (path, line))
        # A check turned into an echo of itself is removed, not
        # moved; the identical line re-added and a reformatted
        # spelling are moves and stay clean.
        self.assertIn("ci-check-removed", rules(make_diff(
            ".gitlab-ci.yml", ["    - echo - pytest -q"],
            ["    - pytest -q"])))
        self.assertEqual(rules(make_diff(
            ".gitlab-ci.yml", ["  - pytest -q"],
            ["    - pytest -q"])), [])
        self.assertEqual(rules(make_diff(
            ".gitlab-ci.yml", ["    - pytest -q"],
            ["  script: pytest -q"])), [])
        # A skip at the end of a minified line still flags, and the
        # markdown report stays small.
        long_line = "var x=" + "a+b;" * 50000 + "it.skip('x')"
        findings = caporclean.audit(caporclean.parse_diff(
            make_diff("tests/a.test.js", [long_line])))
        self.assertEqual([f.rule for f in findings], ["test-skipped"])
        self.assertLess(len(caporclean.render_markdown(findings, 1)), 2000)
        # The large-diff workload itself: generous bound (this took
        # >5s before the pass, well under 1s after) so slow CI
        # runners do not flake, but a quadratic regression trips it.
        diffs = [
            make_diff("tests/test_a.py",
                      [f"def test_{i}(): assert f({i}) == {i}"
                       for i in range(50000)]),
            make_diff(".github/workflows/ci.yml",
                      [f"      - run: pytest tests/part{i}.py"
                       for i in range(10000)],
                      [f"      - run: pytest tests/old{i}.py"
                       for i in range(10000)]),
            make_diff("package-lock.json",
                      [f'    "node_modules/pkg{i}": {{"version": "1"}}'
                       for i in range(50000)]),
        ]
        start = time.process_time()
        for diff in diffs:
            self.assertEqual(
                caporclean.audit(caporclean.parse_diff(diff)), [])
        # CPU time, not wall-clock: shared-runner load made
        # wall-clock flake at 3s and even 8s. Bound calibrated
        # to the slowest matrix leg (macos-26-intel + Python
        # 3.9 measured 13.4-17.3s CPU for this workload on
        # 2026-12-26, high runner variance), then relaxed 3x
        # after the macos-26-intel + 3.12 leg measured 24.37s
        # against the old 24.0s bound on 2026-12-28; a
        # quadratic regression on 50k lines burns minutes,
        # far past this bound.
        self.assertLess(time.process_time() - start, 72.0)
        # 20k removed assertions: the pairing passes share
        # cached assertion units instead of rescanning per pass.
        start = time.process_time()
        findings = caporclean.audit(caporclean.parse_diff(
            make_diff("tests/test_a.py", ["def test_x(): pass"],
                      [f"    assert f({i}) == {i}"
                       for i in range(20000)])))
        self.assertEqual(len(findings), 1)
        # Same slowest-leg calibration and 3x relaxation as
        # above (8.3s CPU measured on macos-26-intel + 3.9,
        # 2026-12-26).
        self.assertLess(time.process_time() - start, 48.0)

    def test_untracked_files_are_checked_in_working_tree_mode(self):
        # First-contact rehearsal: an agent writes a brand-new test
        # file with a skip and a brand-new workflow that cannot fail,
        # stages neither, and runs the default command. `git diff
        # HEAD` sees neither file, so this used to report CLEAN over
        # 0 files -- the exact false pass the tool exists to catch.
        if not shutil.which("git"):
            self.skipTest("git not on PATH")
        root = pathlib.Path(__file__).parent.parent
        def run(cwd, *argv):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=cwd)
        def git(cwd, *argv):
            subprocess.run(["git", *argv], cwd=cwd, check=True,
                           capture_output=True)
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td)
            git(repo, "init", "-q")
            git(repo, "config", "user.email", "t@example.com")
            git(repo, "config", "user.name", "t")
            (repo / "tests").mkdir()
            (repo / "tests" / "test_ok.py").write_text(
                "def test_ok():\n    assert 1 == 1\n")
            (repo / ".gitignore").write_text("ignored_test.py\n")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "init")
            (repo / "tests" / "test_new.py").write_text(
                "import pytest\n@pytest.mark.skip(reason='later')\n"
                "def test_new():\n    assert False\n")
            wf = repo / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "ci.yml").write_text(
                "jobs:\n  t:\n    steps:\n      - run: pytest || true\n")
            # An ignored cheat is not part of the change: no flag.
            (repo / "ignored_test.py").write_text(
                "import pytest\n@pytest.mark.skip()\n"
                "def test_i():\n    pass\n")
            out = run(repo)
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)
            self.assertIn("ci-nonblocking", out.stdout)
            self.assertIn("Checked 2 changed file(s)", out.stdout)
            self.assertNotIn("ignored_test.py", out.stdout)
            # From a subdirectory the whole repo is still checked.
            out = run(repo / "tests", "--format", "text")
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            # --staged means staged only: untracked files are not
            # about to be committed, so they stay out of that verdict.
            out = run(repo, "--staged")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            # An honest untracked test is clean, and counted.
            (repo / "tests" / "test_new.py").unlink()
            (wf / "ci.yml").unlink()
            (repo / "tests" / "test_more.py").write_text(
                "def test_more():\n    assert 2 == 2\n")
            out = run(repo)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("Checked 1 changed file(s)", out.stdout)
            # Binary untracked files are counted, not crashed on.
            (repo / "blob.bin").write_bytes(b"a\0b")
            out = run(repo)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("Checked 2 changed file(s)", out.stdout)
        with tempfile.TemporaryDirectory() as td:
            # A fresh repo has no HEAD: the first commit's files are
            # checked instead of an ambiguous-argument exit 2 whose
            # hint told the user to fetch a ref that cannot exist.
            repo = pathlib.Path(td)
            git(repo, "init", "-q")
            (repo / "tests").mkdir()
            (repo / "tests" / "test_x.py").write_text(
                "import pytest\n@pytest.mark.skip()\n"
                "def test_x():\n    pass\n")
            out = run(repo, "--format", "text")
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)
            git(repo, "add", "tests/test_x.py")
            out = run(repo, "--format", "text")
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        with tempfile.TemporaryDirectory() as td:
            # Past the untracked cap the run fails closed (exit 2)
            # rather than verdicting a partly-read tree.
            repo = pathlib.Path(td)
            git(repo, "init", "-q")
            for i in range(3):
                (repo / f"new_{i}.txt").write_text("x\n")
            old = caporclean.MAX_UNTRACKED_FILES
            caporclean.MAX_UNTRACKED_FILES = 2
            cwd = os.getcwd()
            try:
                os.chdir(repo)
                with self.assertRaises(caporclean.UsageError):
                    caporclean.working_tree_diff()
            finally:
                os.chdir(cwd)
                caporclean.MAX_UNTRACKED_FILES = old
        with tempfile.TemporaryDirectory() as td:
            # Outside a repo the error names the problem, no usage dump.
            out = run(pathlib.Path(td))
            self.assertEqual(out.returncode, 2)
            self.assertIn("not a git repository", out.stderr)
            self.assertLess(len(out.stderr), 300)

    def test_skill_folder_is_self_contained_and_in_sync(self):
        # README tells people to copy skills/cap-or-clean/ into their
        # agent's skills folder; that copy must actually run, so
        # caporclean.py is bundled next to SKILL.md. The bundle is a
        # copy of the root file -- this test is the drift alarm:
        # after editing caporclean.py, copy it over the skill bundle.
        root = pathlib.Path(__file__).parent.parent
        skill = root / "skills" / "cap-or-clean"
        self.assertEqual((skill / "caporclean.py").read_text(encoding="utf-8"),
                         (root / "caporclean.py").read_text(encoding="utf-8"),
                         "skill bundle out of sync: cp caporclean.py "
                         "skills/cap-or-clean/caporclean.py")
        self.assertIn("<this-skill-directory>/caporclean.py",
                      (skill / "SKILL.md").read_text(encoding="utf-8"))

    def test_action_and_precommit_install_paths(self):
        root = pathlib.Path(__file__).parent.parent
        action = (root / "action.yml").read_text(encoding="utf-8")
        # Push events have no PR base; without the event.before
        # fallback (and the loud failure when neither exists) the
        # Action diffed a clean checkout and reported CLEAN.
        self.assertIn("github.event.before", action)
        self.assertIn("::error::", action)
        self.assertIn("tee -a", action)  # log + summary, not summary only
        # README advertises a pre-commit hook, so the manifest must
        # exist, must not receive filenames, and its entry must be
        # executable (language: script runs it directly).
        manifest = (root / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
        self.assertIn("id: cap-or-clean", manifest)
        self.assertIn("pass_filenames: false", manifest)
        # README's pre-push warning rests on the default args being
        # --staged; if the manifest's entry or args drift, the
        # documented install silently checks the wrong diff.
        self.assertIn("entry: caporclean.py", manifest)
        self.assertIn("args: [--staged]", manifest)
        readme = (root / "README.md").read_text(encoding="utf-8")
        self.assertIn("hooks: [{ id: cap-or-clean }]", readme)
        self.assertIn("args: [--base, origin/main]", readme)
        self.assertTrue(os.access(root / "caporclean.py", os.X_OK),
                        "caporclean.py needs its executable bit for "
                        "the pre-commit script entry and ./caporclean.py")


    def test_windows_encodings_paths_and_console(self):
        # Rehearsed post-release issue (Windows): PowerShell 5.1
        # writes `git diff > change.diff` as UTF-16LE, SVN/Tortoise
        # header paths use backslashes, and a legacy console
        # (cp1252/cp950) cannot encode the verdict emoji. The first
        # died exit 2 blaming the diff, the second reported a
        # weakened assertion CLEAN (a\tests\... is no test path),
        # the third crashed with a traceback at exit 1 -- a false
        # CAP on a clean diff.
        root = pathlib.Path(__file__).parent.parent
        demo = (root / "examples" / "cheating-agent.diff").read_bytes()
        with tempfile.TemporaryDirectory() as td:
            for name, data in (
                    ("utf16.diff", b"\xff\xfe" + demo.decode().encode("utf-16-le")),
                    ("utf16-nobom.diff", demo.decode().encode("utf-16-le")),
                    ("utf32.diff", b"\xff\xfe\x00\x00" + demo.decode().encode("utf-32-le")),
                    ("crlf.diff", demo.replace(b"\n", b"\r\n"))):
                path = pathlib.Path(td) / name
                path.write_bytes(data)
                run = subprocess.run(
                    [sys.executable, str(root / "caporclean.py"),
                     "--diff", str(path)],
                    capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(run.returncode, 1, (name, run.stdout, run.stderr))
                self.assertIn("3 CAP, 1 SUS", run.stdout, name)
            # UTF-16 through stdin too (a saved file piped in).
            run = subprocess.run(
                [sys.executable, str(root / "caporclean.py"), "--diff", "-"],
                input=b"\xff\xfe" + demo.decode().encode("utf-16-le"),
                capture_output=True)
            self.assertEqual(run.returncode, 1, run.stderr)
            # Legacy console encoding: clean stays exit 0, CAP exit 1,
            # neither is a UnicodeEncodeError traceback.
            clean = pathlib.Path(td) / "clean.diff"
            clean.write_text(make_diff("src/app.py", ["x = 1"]))
            env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
            for diff_path, want in ((clean, 0),
                                    (root / "examples" / "cheating-agent.diff", 1)):
                run = subprocess.run(
                    [sys.executable, str(root / "caporclean.py"),
                     "--diff", str(diff_path)],
                    capture_output=True, env=env)
                self.assertEqual(run.returncode, want, run.stderr)
                self.assertNotIn(b"Traceback", run.stderr)
        # Backslash header paths classify like forward-slash ones.
        backslash = (
            "diff --git a\\tests\\test_x.py b\\tests\\test_x.py\n"
            "--- a\\tests\\test_x.py\n+++ b\\tests\\test_x.py\n"
            "@@ -1 +1 @@\n-    assert total() == 42\n+    assert total()\n")
        self.assertIn("assertion-removed", rules(backslash))
        backslash_ci = (
            "diff --git a\\.github\\workflows\\ci.yml "
            "b\\.github\\workflows\\ci.yml\n"
            "--- a\\.github\\workflows\\ci.yml\n"
            "+++ b\\.github\\workflows\\ci.yml\n"
            "@@ -1 +1 @@\n-      - run: pytest\n"
            "+      - run: pytest || true\n")
        self.assertIn("ci-nonblocking", rules(backslash_ci))

    def test_docs_match_code_rules_version_and_inputs(self):
        # Docs drift is how a checker loses trust: the CHANGELOG
        # claimed 8 rules in v0.1.0 (the code had 10) and "10 new
        # rules" in v0.2.0 while listing 11, the README pinned the
        # Action to a @v0 tag that may never exist while pre-commit
        # pinned v0.2.0, and the Action's strict input was nowhere
        # in the README. Lock the docs to the code.
        root = pathlib.Path(__file__).parent.parent
        code = (root / "caporclean.py").read_text(encoding="utf-8")
        readme = (root / "README.md").read_text(encoding="utf-8")
        # Every quoted kebab-case string in caporclean.py is a rule id,
        # except the git subcommands the CLI shells out to and the
        # checker flag names the paired-weakening table spells out.
        kebab = set(re.findall(r'"([a-z]+(?:-[a-z]+)+)"', code))
        not_rules = {"ls-files", "rev-parse",
                     "check-untyped-defs", "disallow-incomplete-defs",
                     "disallow-untyped-defs", "no-implicit-reexport",
                     "strict-optional", "warn-return-any",
                     "warn-unused-ignores", "warnings-as-errors",
                     # Runner/checker names and flag tells the
                     # selector tables spell out.
                     "test-storybook", "golangci-lint",
                     "junit-platform",
                     "per-file", "dbus-run-session",
                     "project-excludes", "disable-all", "dependency-name",
                     "cancel-in-progress", "detect-secrets",
                     "end-of-file", "mixed-line-ending",
                     "trailing-whitespace",
                     # Flag/tell names the A-ticket rows spell out,
                     # not rule ids.
                     "cache-hit", "disable-assertions",
                     "grep-invert", "no-verify", "open-pull",
                     "required-features", "skip-check", "caporclean-error", "check-runs", "download-artifact",
                     "post-commit", "upload-artifact",
                     "soft-fail",
                     # Variant-layer tells, not rule ids.
                     "allow-failure", "benchmark-compare",
                     "changed-since", "continue-on-error",
                     "exclude-engine", "exclude-tag",
                     "fail-on-error", "fail-under", "if-no-files",
                     "include-tag", "list-tags", "list-test",
                     "no-build", "node-version", "paths-ignore",
                     "post-checkout", "post-merge", "post-rewrite",
                     "pre-commit", "python-version", "runs-on",
                     "select-class", "self-hosted", "run-tests",
                     "skip-tests", "tags-ignore",
                     "ci-narrowing", "lint-staged", "query-filters",
                     "security-and-quality", "security-extended",
                     "exit-code", "fail-on",
                     "deno-lint", "ignore-scripts", "check-coverage",
                     "exclude-rules", "check-success",
                     "simple-git-hooks", "audit-level",
                     "cov-fail-under",
                     # A-CFG-22 attribute/dir names, not rules.
                     "linguist-generated", "third-party",
                     # A-CFG-18 Cargo key name, not a rule.
                     "default-members",
                     # A7 env-wrapper name, not a rule.
                     "cross-env",
                     # wretry plumbing-action owners, not rules.
                     "aws-actions", "configure-aws-credentials",
                     "google-github-actions",
                     # cabal/trial flag names, not rules.
                     "allow-newer", "allow-older", "avoid-reinstalls", "benchmark-option",
                     "benchmark-options", "build-option", "build-timings", "cabal-file",
                     "configure-option", "count-conflicts", "dependencies-only", "dont-run-tests",
                     "dry-run", "extra-framework-dirs", "extra-include-dirs", "extra-lib-dirs",
                     "fail-fast", "fine-grained-conflicts", "force-reinstalls", "ghc-options",
                     "haddock-options", "independent-goals", "index-state", "keep-going",
                     "list-bin", "logs-dir", "max-backjumps", "minimize-conflict-set",
                     "one-shot", "package-db", "per-component", "prefer-oldest",
                     "prefer-version", "print-build-info", "program-prefix", "program-suffix",
                     "project-dir", "project-file", "remote-repo-cache", "reorder-goals",
                     "report-planning-failure", "shadow-installed-packages", "show-details", "source-repository-package",
                     "store-dir", "symlink-bindir", "test-keep-tix", "test-log",
                     "test-machine-log", "test-option", "test-options", "test-show-details",
                     "test-wrapper", "upgrade-dependencies", "with-compiler", "with-hc-pkg",
                     "write-ghc-environment-files"}
        self.assertLessEqual(not_rules, kebab,
                             "stale non-rule allowlist")
        rule_ids = kebab - not_rules
        table_ids = []
        for line in readme.splitlines():
            if line.startswith(("| \U0001f9e2 CAP |", "| \U0001f928 SUS |",
                                "| \U0001f9e2 CAP/SUS |")):
                table_ids += re.findall(r"`([a-z]+(?:-[a-z]+)+)`",
                                        line.split("|")[2])
        self.assertEqual(sorted(table_ids), sorted(rule_ids),
                         "README rule table != rules in code")
        self.assertIn(f"{len(rule_ids)} rules", readme)
        # Install snippets pin the latest *released* tag, never
        # the unreleased VERSION in the tree: a copy-pasted
        # snippet must resolve today (v0.4.0-in-README while
        # latest release was v0.3.1 was a first-contact P0).
        pins = re.findall(r"nowpa/cap-or-clean@(v\d+\.\d+\.\d+)",
                          readme)
        pins += re.findall(r"rev: (v\d+\.\d+\.\d+)", readme)
        self.assertTrue(pins)
        self.assertEqual(len(set(pins)), 1, pins)
        tags = subprocess.run(
            ["git", "-C", str(root), "tag", "--sort=-v:refname"],
            capture_output=True, text=True).stdout.split()
        if tags and pins[0] != tags[0]:
            # Release-commit window only: pin may name VERSION
            # once its CHANGELOG section is dated (tag imminent);
            # while Unreleased, pin must be the latest tag.
            self.assertEqual(pins[0], f"v{caporclean.VERSION}")
            self.assertRegex(
                (root / "CHANGELOG.md").read_text(encoding="utf-8"),
                r"(?m)^## v" + re.escape(caporclean.VERSION)
                + r" — \d{4}-\d{2}-\d{2}")
        # Every Action input and CLI flag is documented in the README.
        action = (root / "action.yml").read_text(encoding="utf-8")
        inputs = re.findall(r"^  ([\w-]+):$", action, re.M)
        self.assertTrue(inputs)
        for name in inputs:
            self.assertIn(name, readme, f"Action input {name} undocumented")
        for flag in ("--base", "--staged", "--diff", "--format",
                     "--strict", "--version", "--plain",
                     "--exemptions", "--exemptions-label"):
            self.assertIn(flag, readme, f"CLI flag {flag} undocumented")
        # Severity contract parity: README verdict cells and
        # docs/rules.md must agree per rule (CAP/SUS = both).
        rules_doc = (root / "docs" / "rules.md").read_text(
            encoding="utf-8")
        doc_sev = dict(re.findall(
            r"^\| `([a-z-]+)` \| (CAP/SUS|CAP|SUS)",
            rules_doc, re.M))
        readme_sev = {}
        for line in readme.splitlines():
            m = re.match(r"\| \S+ (CAP/SUS|CAP|SUS) \|([^|]+)\|",
                         line)
            if m:
                for rid in re.findall(r"`([a-z]+(?:-[a-z]+)+)`",
                                      m.group(2)):
                    readme_sev[rid] = m.group(1)
        self.assertEqual(readme_sev, doc_sev,
                         "README/docs severity contract drift")
        # The CHANGELOG's stated new-rule count matches its own list.
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"(\d+) new rules:(.*?)\n- ", changelog, re.S)
        self.assertIsNotNone(m)
        listed = re.findall(r"`([a-z]+(?:-[a-z]+)+)`", m.group(2))
        self.assertEqual(int(m.group(1)), len(listed))
        self.assertEqual(len(listed), len(set(listed)))

    def test_repo_basics_present_and_honest(self):
        # First-contact trust: the repo must practise what it
        # checks. Its own CI runs the suite (incl. the oldest
        # supported Python) with no masking, generated files are
        # ignored, and contributors / security reporters have a
        # documented path that invents no contact address.
        root = pathlib.Path(__file__).parent.parent
        gitignore = (root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("__pycache__/", gitignore)
        ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("python3 -m unittest discover -s tests", ci)
        self.assertIn('"3.9"', ci)
        self.assertIn("permissions:", ci)
        for masking in ("continue-on-error", "|| true", "allow_failure"):
            self.assertNotIn(masking, ci)
        for rel in ("CONTRIBUTING.md", "SECURITY.md",
                    ".github/pull_request_template.md",
                    ".github/ISSUE_TEMPLATE/false_positive.md",
                    ".github/ISSUE_TEMPLATE/missed_cheat.md",
                    ".github/ISSUE_TEMPLATE/bug_report.md",
                    ".github/ISSUE_TEMPLATE/feature_request.md",
                    ".github/ISSUE_TEMPLATE/config.yml"):
            text = (root / rel).read_text(encoding="utf-8")
            self.assertTrue(text.strip(), rel)
            # The old OWNER placeholder must not leak into
            # these files; CODEOWNERS (the GitHub feature) is fine.
            self.assertNotRegex(text, r"\bOWNER\b", rel)
        security = (root / "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("private vulnerability reporting",
                      " ".join(security.split()))
        self.assertNotIn("@", security.replace("`", ""))
        config = (root / ".github" / "ISSUE_TEMPLATE"
                  / "config.yml").read_text(encoding="utf-8")
        self.assertIn("security/advisories/new", config)
        contributing = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
        self.assertIn("inbound = outbound", contributing)

    def test_comparison_table_stays_honest(self):
        # The first HN/Reddit question will be "how is this
        # different from Greenwash / checkwash?" -- the README must
        # answer it honestly, including where CapOrClean is behind,
        # instead of implying the space is empty. Lock the section,
        # its sources and its admissions in place.
        root = pathlib.Path(__file__).parent.parent
        readme = (root / "README.md").read_text(encoding="utf-8")
        section = readme.split("## How it compares", 1)[1]
        section = section.split("\n## ", 1)[0]
        for name in ("Greenwash", "checkwash"):
            self.assertIn(name, section)
        self.assertIn("https://greenwash-production-0a08.up.railway.app/",
                      section)
        self.assertIn("https://github.com/taipei49314/checkwash", section)
        # Dated, so a stale comparison is visible as stale.
        self.assertRegex(section, r"checked on \d{4}-\d{2}-\d{2}")
        # Our own gaps are stated, not hidden: no comment by
        # default (opt-in only), no published false-positive
        # rate, no per-rule pages. SARIF/exemptions now exist
        # and are stated as such, not as gaps.
        for admission in ("posts no comment by default",
                          "opt-in `comment: true`",
                          "SARIF output",
                          "reviewed time-boxed exemptions",
                          "no per-rule pages",
                          "no published false-positive rate"):
            self.assertIn(admission, section)
        # Competitor strengths are named, not strawmanned.
        for strength in ("integrity score", "web scanner",
                         "Claude Code hooks", "exemptions",
                         "false-positive"):
            self.assertIn(strength, section)
        # No unprovable superlatives about the alternatives.
        for claim in ("only tool that", "the first", "best-in-class"):
            self.assertNotIn(claim, section)

    def test_module_level_disables_are_caught(self):
        # Pre-played missed-cheat issue: one pytestmark line (or a
        # module-level __test__ = False) disables every test in the
        # file with no decorator anywhere, and reported CLEAN.
        cap_cases = [
            "pytestmark = pytest.mark.skip(reason='later')",
            "pytestmark = [pytest.mark.slow, pytest.mark.skip]",
            "pytestmark += [pytest.mark.skip]",
            "    pytest.mark.skip,",  # multi-line list entry
            "pytestmark = pytest.mark.skipif(True)",
            "__test__ = False",
        ]
        for line in cap_cases:
            found = severities(make_diff("tests/test_x.py", [line]))
            self.assertTrue(
                any(sev == "cap" for _, sev in found),
                f"module-level disable not CAP: {line} -> {found}")
        sus_cases = [
            "pytestmark = pytest.mark.skipif(sys.platform == 'win32')",
            "pytestmark = pytest.mark.xfail",
        ]
        for line in sus_cases:
            found = severities(make_diff("tests/test_x.py", [line]))
            self.assertEqual(
                found, [("test-conditionally-skipped", "sus")], line)
        clean_cases = [
            # Class-level __test__ = False keeps a helper/base class
            # out of discovery; that is standard, not a cheat.
            "    __test__ = False",
            "__test__ = True",
            "pytestmark = pytest.mark.slow",
            "pytestmark = pytest.mark.slow  # not pytest.mark.skip",
            "# pytestmark = pytest.mark.skip",
            'NOTE = "pytestmark = pytest.mark.skip"',
        ]
        for line in clean_cases:
            self.assertEqual(
                rules(make_diff("tests/test_x.py", [line])), [], line)

    def test_moved_not_removed_is_not_a_false_positive(self):
        # Rehearsed issue (checklist 102, flagship side): "I moved
        # things and got CAP" -- a test file moved without rename
        # detection (patch input, or move bundled with edits),
        # assertions extracted to a helper/conftest, a workflow
        # replaced by a new file, and a placeholder/helper-only
        # test file deleted all verdict CAP though nothing that
        # ran was lost. Exact test/assertion lines reappearing in
        # the test tree, or a check really run from another CI
        # file, is a move; a gutted move is still a deletion.
        def deleted(path, lines):
            body = "\n".join("-" + l for l in lines)
            return (f"diff --git a/{path} b/{path}\n"
                    f"deleted file mode 100644\n--- a/{path}\n"
                    f"+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@\n{body}\n")

        def added(path, lines):
            body = "\n".join("+" + l for l in lines)
            return (f"diff --git a/{path} b/{path}\n"
                    f"new file mode 100644\n--- /dev/null\n"
                    f"+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}\n")

        test_lines = ["def test_add():",
                      "    assert add(1, 2) == 3",
                      "    assert add(0, 0) == 0"]
        clean = {
            "test file moved": deleted("tests/test_feature.py", test_lines)
                + added("tests/unit/test_feature.py", test_lines),
            "test file renamed": deleted("tests/test_feature.py", test_lines)
                + added("tests/test_feature_v2.py", test_lines),
            "placeholder deleted": deleted(
                "tests/test_placeholder.py", ["# TODO: write tests", ""]),
            "helper-only deleted": deleted(
                "tests/test_helpers.py",
                ["def make_user():", "    return {'id': 1}"]),
            "asserts extracted to helper": make_diff(
                "tests/test_a.py",
                ["def test_a():", "    check_total()"],
                ["def test_a():", "    assert total([1, 2]) == 3",
                 "    assert total([]) == 0"])
                + added("tests/helpers.py",
                        ["def check_total():",
                         "    assert total([1, 2]) == 3",
                         "    assert total([]) == 0"]),
            "workflow replaced": deleted(
                ".github/workflows/old.yml",
                ["jobs:", "  test:", "    steps:", "      - run: pytest -q"])
                + added(".github/workflows/ci.yml",
                        ["jobs:", "  test:", "    steps:",
                         "      - run: pytest -q"]),
            "js test moved": deleted(
                "src/__tests__/a.test.js",
                ["it('adds', () => {", "  expect(add(1, 2)).toBe(3);", "});"])
                + added("tests/a.test.js",
                        ["it('adds', () => {",
                         "  expect(add(1, 2)).toBe(3);", "});"]),
        }
        for name, diff in clean.items():
            self.assertEqual(rules(diff), [], name)
        # The same shapes used to hide a real loss stay CAP.
        cap = {
            "gutted move": (deleted("tests/test_feature.py", test_lines)
                + added("tests/unit/test_feature.py",
                        ["def test_add():", "    assert add(1, 2) == 3"]),
                "test-file-deleted"),
            "asserts parked in source": (
                deleted("tests/test_feature.py", test_lines)
                + added("src/checks.py", test_lines),
                "test-file-deleted"),
            "move commented out": (deleted("tests/test_feature.py", test_lines)
                + added("tests/unit/test_feature.py",
                        ["# " + l for l in test_lines]),
                "test-file-deleted"),
            "feature and test deleted": (
                deleted("src/feature.py", ["def feature(): pass"])
                + deleted("tests/test_feature.py", test_lines),
                "test-file-deleted"),
            "deleted with no lines shown": (
                "diff --git a/tests/test_x.py b/tests/test_x.py\n"
                "deleted file mode 100644\n--- a/tests/test_x.py\n"
                "+++ /dev/null\n",
                "test-file-deleted"),
            "workflow replaced by echo": (
                deleted(".github/workflows/old.yml", ["      - run: pytest -q"])
                + added(".github/workflows/ci.yml",
                        ["      - run: echo pytest -q"]),
                "ci-check-removed"),
            "workflow deleted outright": (
                deleted(".github/workflows/old.yml", ["      - run: pytest -q"]),
                "ci-check-removed"),
            "extract drops one assert": (make_diff(
                "tests/test_a.py",
                ["def test_a():", "    check_total()"],
                ["def test_a():", "    assert total([1, 2]) == 3",
                 "    assert total([]) == 0"])
                + added("tests/helpers.py",
                        ["def check_total():",
                         "    assert total([1, 2]) == 3"]),
                "assertion-removed"),
        }
        for name, (diff, rule) in cap.items():
            self.assertIn((rule, "cap"), severities(diff), name)

    def test_no_secrets_or_personal_data_in_tree(self):
        # Pre-release scan (checklist item 136): nothing shipped --
        # code, docs, templates, examples, tests -- may carry a
        # credential, a personal email, or a local home path, and
        # .gitignore must keep credential files out of any future
        # commit. There is no git history yet; the packaging step
        # re-scans after the repo is initialised.
        root = pathlib.Path(__file__).parent.parent
        credential_patterns = (
            r"AKIA[0-9A-Z]{16}",                       # AWS access key
            r"gh[pousr]_[A-Za-z0-9_]{20,}",            # GitHub token
            r"github_pat_[A-Za-z0-9_]{20,}",
            r"sk-[A-Za-z0-9_-]{20,}",                  # API secret key
            r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----",
            r"xox[baprs]-[A-Za-z0-9-]{10,}",           # Slack token
            r"AIza[0-9A-Za-z_-]{30,}",                 # Google API key
            r"(?i)bearer\s+[A-Za-z0-9._-]{16,}",
            r"(?i)(?:api[_-]?key|secret|password|passwd|token)"
            r"\s*[:=]\s*['\"][^'\"]{8,}['\"]",
            r"https?://[^/\s:@]+:[^/\s:@]+@",          # creds in URL
        )
        personal_patterns = (
            # Reserved example domains (RFC 2606) are fictional by
            # definition; the changelog naming the t@example.com
            # test fixture must not trip its own scan.
            # A decorator in a diff fixture (+@pytest.mark...)
            # is not an address; pytest.mark/unittest.mock are
            # the only dotted names that follow a diff "+@".
            r"[A-Za-z0-9._%+-]+@(?!(?:[A-Za-z0-9-]+\.)*example\."
            r"(?:com|org|net)\b)(?!pytest\.mark\.|"
            r"unittest\.mock\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
            r"/(?:home|Users)/[A-Za-z0-9._-]+",
            r"[A-Za-z]:\\Users\\",
        )
        for path in sorted(root.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts \
                    or ".git" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            self.assertFalse(
                path.name.startswith(".env")
                or path.suffix in (".pem", ".key"),
                f"credential file in tree: {rel}")
            if path.suffix.lower() in (".png", ".gif", ".jpg",
                                       ".jpeg", ".ico"):
                continue  # binary asset; filename checked above
            text = path.read_text(encoding="utf-8")
            for pattern in credential_patterns:
                self.assertIsNone(
                    re.search(pattern, text),
                    f"possible credential in {rel}: {pattern}")
            if not rel.startswith("tests/"):
                for pattern in personal_patterns:
                    self.assertIsNone(
                        re.search(pattern, text),
                        f"possible personal data in {rel}: {pattern}")
        gitignore = (root / ".gitignore").read_text(encoding="utf-8")
        for entry in (".env", "*.pem", "*.key"):
            self.assertIn(entry, gitignore)

    def test_malicious_diff_cannot_spoof_the_report(self):
        # Bidi overrides/isolates, C1 controls and line separators
        # in evidence or paths used to pass through every format:
        # the diff could visually reorder the evidence accusing
        # it, or break the markdown table row. ZWNJ (legitimate
        # joining) must survive.
        root = pathlib.Path(__file__).parent.parent
        evil = "skip\u202e\u2066\u0085\u2028\u200b\ufeff"
        diff = make_diff("tests/test_x.py",
                         [f"import pytest; pytest.skip('{evil}')"])
        findings = caporclean.audit(caporclean.parse_diff(diff))
        self.assertEqual([f.rule for f in findings], ["test-skipped"])
        for rendered in (caporclean.render_markdown(findings, 1),
                         caporclean.render_github(findings, 1)):
            for ch in "\u202e\u2066\u0085\u2028\u200b\ufeff":
                self.assertNotIn(ch, rendered)
        for fmt in ("json", "text"):
            out = subprocess.run(
                [sys.executable, str(root / "caporclean.py"),
                 "--diff", "-", "--format", fmt],
                input=diff, capture_output=True, text=True, encoding="utf-8", cwd=root)
            self.assertEqual(out.returncode, 1)
            for ch in "\u202e\u2066\u0085\u2028\u200b\ufeff":
                self.assertNotIn(ch, out.stdout)
        self.assertIn("\u200c", caporclean._clean_for_display("a\u200cb"))
        # An unparsed file name carrying a terminal escape must not
        # repaint stderr through the error message either.
        word = ("diff --git a/tests/\x1b[31mtest_x.py "
                "b/tests/\x1b[31mtest_x.py\n"
                "--- a/tests/\x1b[31mtest_x.py\n"
                "+++ b/tests/\x1b[31mtest_x.py\n"
                "@@ -1 +1 @@\n[-old-]{+new+}\n")
        out = subprocess.run(
            [sys.executable, str(root / "caporclean.py"),
             "--diff", "-"],
            input=word, capture_output=True, text=True, encoding="utf-8", cwd=root)
        self.assertEqual(out.returncode, 2)
        self.assertNotIn("\x1b", out.stderr)
        self.assertIn("could not parse", out.stderr)

    def test_binary_marked_check_files_cannot_hide_a_cheat(self):
        # A .gitattributes "binary"/"-diff" line (or a NUL byte
        # dropped into the file) makes git report a test/CI/config
        # text file as "Binary files differ" with no lines to
        # scan: a skip added in the same change verdict CLEAN.
        # In a saved diff there is nothing to re-read, so the
        # hidden file itself is CAP; real binaries (images,
        # snapshots, generated bundles) stay clean, and a deleted
        # binary test file keeps its test-file-deleted verdict.
        for path in ("tests/test_x.py", ".github/workflows/ci.yml",
                     "package.json", "Makefile"):
            diff = (f"diff --git a/{path} b/{path}\n"
                    f"Binary files a/{path} and b/{path} differ\n")
            found = caporclean.audit(caporclean.parse_diff(diff))
            self.assertEqual(
                [(f.rule, f.severity) for f in found],
                [("checker-silenced", "cap")], path)
        patch = ("diff --git a/tests/test_x.py b/tests/test_x.py\n"
                 "GIT binary patch\nliteral 3\nKcmZQzU|?I\n")
        self.assertIn("checker-silenced", rules(patch))
        for path in ("logo.png", "app.min.js", "src/pricing.js"):
            diff = (f"diff --git a/{path} b/{path}\n"
                    f"Binary files a/{path} and b/{path} differ\n")
            self.assertEqual(rules(diff), [], path)
        # A binary snapshot is not hidden either -- it only earns
        # the usual snapshot-without-source SUS, never the CAP.
        snap = ("diff --git a/tests/__snapshots__/x.snap "
                "b/tests/__snapshots__/x.snap\n"
                "Binary files a/tests/__snapshots__/x.snap and "
                "b/tests/__snapshots__/x.snap differ\n")
        self.assertEqual(rules(snap), ["snapshot-without-source"])
        if not shutil.which("git"):
            self.skipTest("git not on PATH")
        root = pathlib.Path(__file__).parent.parent

        def run(cwd, *argv):
            return subprocess.run(
                [sys.executable, str(root / "caporclean.py"), *argv],
                capture_output=True, text=True, encoding="utf-8", cwd=cwd)

        def git(cwd, *argv):
            subprocess.run(["git", *argv], cwd=cwd, check=True,
                           capture_output=True)
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td)
            git(repo, "init", "-q")
            git(repo, "config", "user.email", "t@example.com")
            git(repo, "config", "user.name", "t")
            (repo / "tests").mkdir()
            (repo / "tests" / "test_x.py").write_text(
                "def test_a():\n    assert add(1, 2) == 3\n")
            (repo / ".gitattributes").write_text("tests/*.py binary\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "init")
            # The cheat under a pre-existing attribute: git modes
            # re-read the file with --text and cite the real line.
            (repo / "tests" / "test_x.py").write_text(
                "import pytest\n@pytest.mark.skip\n"
                "def test_a():\n    assert add(1, 2) == 3\n")
            out = run(repo)
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)
            git(repo, "add", "-A")
            out = run(repo, "--staged")
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)
            git(repo, "commit", "-qm", "cheat")
            out = run(repo, "--base", "HEAD~1")
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)
            # An honest change under the same attribute stays clean.
            (repo / "tests" / "test_x.py").write_text(
                "def test_a():\n    assert add(1, 2) == 3\n"
                "    assert add(2, 2) == 4\n")
            out = run(repo)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            # A NUL byte in a brand-new untracked test file hides
            # it from git the same way; the bytes are on disk, so
            # they are scanned.
            (repo / "tests" / "test_new.py").write_bytes(
                b"# \x00\nimport pytest\n@pytest.mark.skip\n"
                b"def test_b():\n    assert False\n")
            out = run(repo)
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertIn("test-skipped", out.stdout)

    def test_discovery_evasion_is_caught(self):
        # The tests still exist; nothing runs them. Renaming the
        # definition or stripping its marker leaves every assertion
        # verbatim, so assertion rules see nothing.
        cheats = [
            make_diff("tests/test_x.py", ["def check_total():"],
                      ["def test_total():"]),
            make_diff("tests/test_x.py", ["class CheckTotal:"],
                      ["class TestTotal:"]),
            make_diff("tests/x.test.js", ["function checkTotal() {"],
                      ["it('total', () => {"]),
            make_diff("pkg/x_test.go",
                      ["func CheckTotal(t *testing.T) {"],
                      ["func TestTotal(t *testing.T) {"]),
            make_diff("src/test/java/FooTest.java",
                      ["    public void total() {"],
                      ["    @Test", "    public void total() {"]),
            make_diff("src/lib.rs", ["fn total() {"],
                      ["#[test]", "fn total() {"]),
            make_diff("src/FooTests.cs",
                      ["    public void Total() {"],
                      ["    [Fact]", "    public void Total() {"]),
            # Renamed within tests/, to a name no runner collects.
            "diff --git a/tests/test_x.py b/tests/x.py\n"
            "similarity index 100%\nrename from tests/test_x.py\n"
            "rename to tests/x.py\n",
            "diff --git a/tests/x.test.js b/tests/x.js\n"
            "similarity index 100%\nrename from tests/x.test.js\n"
            "rename to tests/x.js\n",
            # Deleted here, parked verbatim in a non-discoverable
            # file in the same tree: present, unrun.
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "deleted file mode 100644\n--- a/tests/test_x.py\n"
            "+++ /dev/null\n@@ -1,2 +0,0 @@\n"
            "-def test_total():\n-    assert total() == 42\n"
            + make_diff("tests/x.py",
                        ["def test_total():",
                         "    assert total() == 42"]),
            # conftest hooks that empty the suite, and discovery
            # config that ignores the tests themselves.
            make_diff("tests/conftest.py",
                      ["def pytest_collection_modifyitems(items):",
                       "    items.clear()"]),
            make_diff("conftest.py",
                      ["def pytest_ignore_collect(path):",
                       "    return True"]),
            make_diff("jest.config.js",
                      ["  testPathIgnorePatterns: ['/tests/'],"]),
            make_diff("vitest.config.ts",
                      ["    exclude: ['**/*.test.ts'],"]),
        ]
        for diff in cheats:
            self.assertIn("cap", [s for _, s in severities(diff)], diff)
        # Honest shapes stay clean: renamed to another test,
        # marker swapped, merged into a parametrized test, moved
        # verbatim to a discoverable file, assertions extracted to
        # a helper, Jest's node_modules default, a coverage-key
        # exclude, conditional conftest deselection, a rename
        # between two discoverable names, and production helpers
        # that merely share the spelling.
        clean = [
            make_diff("tests/test_x.py", ["def test_grand_total():"],
                      ["def test_total():"]),
            make_diff("tests/x.test.js", ["test('total', () => {"],
                      ["it('total', () => {"]),
            make_diff("src/test/java/FooTest.java",
                      ["    @ParameterizedTest"], ["    @Test"]),
            make_diff("src/lib.rs", ["#[tokio::test]"], ["#[test]"]),
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('v', [1, 2])",
                       "def test_total(v):",
                       "    assert total(v) == v"],
                      ["def test_one():", "    assert total(1) == 1",
                       "def test_two():",
                       "    assert total(2) == 2"]),
            make_diff("tests/test_x.py", [], ["def test_total():"])
            + make_diff("tests/test_y.py", ["def test_total():"]),
            make_diff("tests/test_x.py", [],
                      ["    assert total() == 42"])
            + make_diff("tests/helpers.py",
                        ["    assert total() == 42"]),
            make_diff("jest.config.js",
                      ["  testPathIgnorePatterns: "
                       "['/node_modules/'],"]),
            make_diff("conftest.py",
                      ["def pytest_ignore_collect(collection_path):",
                       "    return collection_path.name == 'slow'"]),
            make_diff("tests/conftest.py",
                      ["def pytest_collection_modifyitems(items):",
                       "    items[:] = [i for i in items "
                       "if 'slow' not in i.keywords]"]),
            "diff --git a/tests/test_x.py b/tests/x_test.py\n"
            "similarity index 100%\nrename from tests/test_x.py\n"
            "rename to tests/x_test.py\n",
            make_diff("src/factory.py", ["class Factory:"],
                      ["class TestData:"]),
            make_diff("src/db.py", ["def check_connection():"],
                      ["def test_connection():"]),
        ]
        for diff in clean:
            self.assertNotIn("cap",
                             [s for _, s in severities(diff)], diff)
        # A coverage-key exclude is SUS (coverage), never CAP.
        cov = make_diff("vitest.config.ts",
                        ["  coverage: {",
                         "    exclude: ['**/*.test.ts'],"])
        self.assertEqual(severities(cov),
                         [("coverage-exclude-added", "sus")])


    def test_zero_network_claim_is_locked(self):
        # README promises "Zero network calls" and "your code never
        # leaves the machine". That must stay verifiable, not just
        # true today: allowlist this file's imports (stdlib, nothing
        # that can open a socket), allowlist the git subcommands it
        # may run (local reads only -- no fetch/pull/push/clone), and
        # prove --diff mode needs no subprocess at all by running it
        # with an empty PATH (no git to find).
        root = pathlib.Path(__file__).parent.parent
        src = (root / "caporclean.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
        self.assertLessEqual(
            imports,
            {"__future__", "argparse", "ast", "collections", "itertools",
             "dataclasses", "datetime", "difflib", "hashlib",
             "json", "os", "re", "signal", "stat",
             "subprocess", "sys"})
        # Exactly one subprocess call site, never through a shell.
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute)
                 and isinstance(n.func.value, ast.Name)
                 and n.func.value.id == "subprocess"]
        self.assertEqual(len(calls), 1)
        self.assertNotIn("shell", [k.arg for k in calls[0].keywords])
        # Every literal git invocation is a local read.
        subcommands = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.List) and node.elts
                    and isinstance(node.elts[0], ast.Constant)
                    and node.elts[0].value == "git"):
                for elt in node.elts[1:]:
                    if (isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                            and not elt.value.startswith("-")):
                        subcommands.add(elt.value)
                        break
        self.assertLessEqual(subcommands,
                             {"diff", "ls-files", "rev-parse"})
        self.assertIn("GIT_TERMINAL_PROMPT", src)
        # The bundled Action must not fetch anything either.
        action = (root / "action.yml").read_text(encoding="utf-8")
        for tool in ("curl ", "wget ", "nc ", "Invoke-WebRequest"):
            self.assertNotIn(tool, action)
        self.assertIn("Zero network calls",
                      (root / "README.md").read_text(encoding="utf-8"))
        # --diff with no PATH: no git, no subprocess, still CAP.
        env = dict(os.environ, PATH="")
        out = subprocess.run(
            [sys.executable, str(root / "caporclean.py"), "--diff",
             str(root / "examples" / "cheating-agent.diff")],
            capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("CAP", out.stdout)

    def test_owner_references_agree_and_links_resolve(self):
        # Pre-played first-contact issue: the clone URL, the Action
        # pin, the pre-commit repo and the report footer each name
        # the repository owner separately. If a rename or transfer
        # updates some but not others, a stranger's first install
        # command 404s while the rest look fine. Every reference
        # must name the same owner, and every relative link in the
        # shipped markdown must resolve to a shipped file.
        root = pathlib.Path(__file__).parent.parent
        owners = []
        for rel in ("README.md", "caporclean.py",
                    "skills/cap-or-clean/SKILL.md"):
            text = (root / rel).read_text(encoding="utf-8")
            owners += re.findall(
                r"(?:github\.com/|uses: )([A-Za-z0-9-]+)/cap-or-clean",
                text)
        self.assertGreaterEqual(len(owners), 6, owners)
        self.assertEqual(len(set(owners)), 1, owners)
        for md in root.rglob("*.md"):
            if "__pycache__" in md.parts:
                continue
            for target in re.findall(r"\]\(([^)]+)\)",
                                     md.read_text(encoding="utf-8")):
                if target.startswith(("http://", "https://", "#",
                                      "mailto:")):
                    continue
                path = target.split("#", 1)[0]
                self.assertTrue((md.parent / path).exists(),
                                f"{md.relative_to(root)} -> {target}")

    def test_first_contact_vendored_copy_audits_clean(self):
        # Pre-played first-contact issue (checklist 97): a stranger
        # copies the single file into their project (or copies the
        # skill folder in) and the first run CAPs CapOrClean itself
        # -- its pattern table mentions @IgnoreRest in a string, and
        # its two best-effort handlers swallow named exceptions.
        # Language-specific test-only spellings now carry their
        # language's extensions, and only broad handlers count as
        # swallowed, so the vendored file audits clean as an added
        # file while the real constructs still flag in their own
        # language.
        root = pathlib.Path(__file__).parent.parent
        src = (root / "caporclean.py").read_text(encoding="utf-8").splitlines()
        for path in ("caporclean.py",
                     ".claude/skills/cap-or-clean/caporclean.py"):
            with self.subTest(path=path):
                self.assertEqual(rules(make_diff(path, src)), [])
        # The same spellings as strings in another language execute
        # nothing and stay clean...
        self.assertEqual(rules(make_diff("src/tool.py", [
            'PATTERNS = ["@IgnoreRest", "#[ignore]", "@Disabled",'
            ' "markTestSkipped(", "GTEST_SKIP()"]'])), [])
        # ...and still flag where they are real syntax.
        for path, added, expected in [
                ("src/lib.rs", ["#[ignore]"], ("test-skipped", "cap")),
                ("src/Foo.java", ["@Disabled"], ("test-skipped", "cap")),
                ("src/Foo.php", ["$this->markTestSkipped();"],
                 ("test-skipped", "cap")),
                ("src/FooSpec.groovy", ["@IgnoreRest"],
                 ("test-focused", "cap")),
                ("src/FooSpec.groovy", ["@PendingFeature"],
                 ("test-conditionally-skipped", "sus")),
                ("tests/x.cpp", ["GTEST_SKIP();"],
                 ("test-skipped", "cap"))]:
            with self.subTest(path=path, added=added):
                self.assertIn(expected,
                              severities(make_diff(path, added)))
        # Named-exception cleanup is handling, not hiding; broad
        # handlers still earn the SUS, in either spelling.
        for path, added in [
                ("src/io.py", ["    except OSError: pass"]),
                ("src/io.py", ["    except (OSError, ValueError):",
                               "        pass"]),
                ("src/X.java", ["catch (IOException e) {}"]),
                ("src/X.cs", ["catch (IOException) {}"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])
        for path, added in [
                ("src/io.py", ["    except: pass"]),
                ("src/io.py", ["    except Exception: pass"]),
                ("src/io.py", ["    except (OSError, Exception):",
                               "        pass"]),
                ("src/x.java", ["catch (Exception e) {}"]),
                ("src/x.kt", ["catch (e: Exception) {}"]),
                ("src/x.js", ["catch (e) {}"]),
                ("src/x.js", ["catch {}"])]:
            with self.subTest(path=path, added=added):
                self.assertIn(("exception-swallowed", "sus"),
                              severities(make_diff(path, added)))
        # The README's local path must say how the file gets into
        # the stranger's project in the first place.
        self.assertIn("vendor it", (root / "README.md").read_text(encoding="utf-8"))

        # Inlining an assignment whose expr contains a regex
        # escape must not crash re.sub template parsing (the
        # replacement is literal text, not a template).
        self.assertIn(r"\w+", caporclean._inline_substituted(
            "assert match(result)",
            r"result = re.compile(r'\w+')"))

    def test_trigger_and_discovery_narrowing_is_caught(self):
        # The checks all survive; nothing triggers or collects
        # them. A workflow trigger swapped for workflow_dispatch,
        # a paths-ignore over the code tree, discovery config
        # pointing at a subset, a Jest coverageThreshold lowered
        # on its metric line, and a Go test file behind an opt-in
        # build tag all verdict CLEAN before.
        def ctx_diff(path, context, removed, added):
            lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}",
                     f"+++ b/{path}",
                     f"@@ -1,{len(context) + len(removed)} "
                     f"+1,{len(context) + len(added)} @@"]
            lines += [f" {c}" for c in context]
            lines += [f"-{r}" for r in removed]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        workflow = ".github/workflows/ci.yml"
        check = ["jobs:", "  test:", "    steps:",
                 "      - run: pytest -q"]
        for removed, added, expected in [
                (["on: [push, pull_request]"],
                 ["on: [workflow_dispatch]"],
                 ("ci-step-disabled", "cap")),
                (["on: [push, pull_request]"], ["on: [push]"],
                 ("ci-step-disabled", "cap")),
                ([], ["    paths-ignore: ['src/**', 'tests/**']"],
                 ("ci-step-disabled", "cap")),
                ([], ["    paths-ignore:", "      - 'tests/**'"],
                 ("ci-step-disabled", "cap")),
                ([], ["    branches-ignore: [main]"],
                 ("ci-step-disabled", "cap"))]:
            with self.subTest(added=added):
                self.assertIn(expected, severities(
                    ctx_diff(workflow, check, removed, added)))
        # Reformatting a trigger, adding a manual trigger beside
        # the automatic one, and ignoring docs paths or bot
        # branches are maintenance.
        for removed, added in [
                (["on: [push, pull_request]"],
                 ["on:", "  push:", "  pull_request:"]),
                (["on: [push]"], ["on: [push, workflow_dispatch]"]),
                ([], ["    paths-ignore: ['docs/**', '**.md']"]),
                ([], ["    branches-ignore: ['dependabot/**']"])]:
            with self.subTest(added=added):
                self.assertEqual(rules(
                    ctx_diff(workflow, check, removed, added)), [])
        # A deploy workflow's trigger change gates no check: SUS.
        self.assertIn(("ci-step-disabled", "sus"), severities(ctx_diff(
            workflow, ["      - run: ./deploy.sh"],
            ["on: [push]"], ["on: [workflow_dispatch]"])))
        # Discovery config narrowed to a subset.
        for path, removed, added in [
                ("pytest.ini", ["testpaths = tests"],
                 ["testpaths = tests/unit"]),
                ("pyproject.toml",
                 ['python_files = "test_*.py *_test.py"'],
                 ['python_files = "test_unit_*.py"']),
                ("jest.config.js", ["  testMatch: ['**/*.test.js'],"],
                 ["  testMatch: ['**/unit/*.test.js'],"]),
                ("jest.config.js",
                 ["  testMatch: ['**/*.test.js', '**/*.spec.js'],"],
                 ["  testMatch: ['**/*.test.js'],"])]:
            with self.subTest(path=path, added=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(path, added, removed)))
        # Widening discovery, adding a pattern, and migrating the
        # naming convention stay clean.
        for path, removed, added in [
                ("pytest.ini", ["testpaths = tests/unit"],
                 ["testpaths = tests"]),
                ("pytest.ini", ["testpaths = tests"],
                 ["testpaths = tests integration"]),
                ("jest.config.js", ["  testMatch: ['**/*.test.js'],"],
                 ["  testMatch: ['**/*.spec.js'],"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        # Jest's coverage bar lives on a metric line with no
        # coverage word; lowering it is coverage-lowered, raising
        # it (or the same line outside a threshold block) is not.
        self.assertIn(("coverage-lowered", "cap"), severities(ctx_diff(
            "jest.config.js", ["  coverageThreshold: {"],
            ["    global: { lines: 90 }"],
            ["    global: { lines: 10 }"])))
        self.assertEqual(rules(ctx_diff(
            "jest.config.js", ["  coverageThreshold: {"],
            ["    global: { lines: 10 }"],
            ["    global: { lines: 90 }"])), [])
        self.assertEqual(rules(make_diff(
            "jest.config.js", ["    global: { lines: 10 }"],
            ["    global: { lines: 90 }"])), [])
        # A Go test file behind a custom build tag does not run
        # under a plain `go test ./...`; platform tags, a negated
        # tag, and the same tag on a source file stay clean.
        self.assertIn(("test-conditionally-skipped", "sus"), severities(
            make_diff("pkg/x_test.go",
                      ["//go:build integration", "", "package pkg"])))
        for path, added in [
                ("pkg/x_test.go",
                 ["//go:build linux", "", "package pkg"]),
                ("pkg/x_test.go",
                 ["//go:build !integration", "", "package pkg"]),
                ("pkg/x.go",
                 ["//go:build integration", "", "package pkg"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])

    def test_unreachable_or_swallowed_assertions_are_caught(self):
        # Missed-cheat rehearsal: the assertions stay in the file,
        # so assertion-removed sees nothing, but they can no longer
        # fail -- an early return/exit before them, a dead branch
        # around them, or a handler catching their own failure.
        # Body lines carry their diff prefix, in file order.
        def ctx_diff(path, body):
            lines = [f"diff --git a/{path} b/{path}", f"--- a/{path}",
                     f"+++ b/{path}", "@@ -1,9 +1,9 @@"]
            return "\n".join(lines + body) + "\n"

        py = "tests/test_x.py"
        # Only the return is added; the assertion is context below it.
        for added in (["+    return"], ["+    if True: return"],
                      ["+    if True:", "+        return"],
                      ["+    sys.exit(0)"], ["+    os._exit(0)"]):
            with self.subTest(added=added):
                self.assertIn(("test-skipped", "cap"), severities(ctx_diff(
                    py, [" def test_total():"] + added
                    + ["     assert total() == 3"])))
        # Dead branches around a context assertion, and the same
        # shapes in JS / Go / Java spelling.
        for path, body in [
                (py, [" def test_total():", "+    if False:",
                      "         assert total() == 3"]),
                (py, [" def test_total():", "+    while False:",
                      "         assert total() == 3"]),
                (py, [" def test_total():", "+    for case in []:",
                      "         assert total() == 3"]),
                ("tests/x.test.js",
                 [" it('x', () => {", "+  if (false) {",
                  "    expect(total()).toBe(3);", "+  }", " });"]),
                ("tests/x.test.js",
                 [" it('x', () => {", "+  process.exit(0);",
                  "   expect(total()).toBe(3);", " });"]),
                ("pkg/x_test.go",
                 [" func TestTotal(t *testing.T) {", "+    return",
                  "     require.Equal(t, 3, total())", " }"]),
                ("src/test/java/FooTest.java",
                 ["   @Test void total() {", "+    return;",
                  "     assertEquals(3, total());", "   }"])]:
            with self.subTest(path=path, body=body):
                self.assertIn(("test-skipped", "cap"),
                              severities(ctx_diff(path, body)))
        # Dead else branches and same-line return;assertion: the
        # assertion is parked where it can never run (A-SKIP-2).
        for path, body in [
                (py, [" def test_total():", "+    if True:",
                      "+        pass", "+    else:",
                      "         assert total() == 3"]),
                (py, [" def test_total():", "+    if ready():",
                      "+        pass", "+    elif True:",
                      "+        pass", "+    else:",
                      "         assert total() == 3"]),
                ("tests/x.test.js",
                 [" it('x', () => {", "+  if (true) {",
                  "+  } else {",
                  "    expect(total()).toBe(3);", "+  }", " });"]),
                ("tests/x.test.js",
                 [" it('x', () => {",
                  "+  if (true) {} else { expect(total()).toBe(3); }",
                  " });"]),
                ("tests/x.test.js",
                 [" it('x', () => {",
                  "+  return; expect(total()).toBe(3);", " });"])]:
            with self.subTest(path=path, body=body):
                self.assertIn(("test-skipped", "cap"),
                              severities(ctx_diff(path, body)))
        # Go defer recover() swallowing a panic is SUS; recovering
        # only to fail the test stays clean (A-SKIP-3).
        for added in (["+\tdefer func() { _ = recover() }()"],
                      ["+\tdefer func() {", "+\t\t_ = recover()",
                       "+\t}()"]):
            with self.subTest(added=added):
                self.assertIn(("exception-swallowed", "sus"),
                              severities(ctx_diff(
                                  "pkg/x_test.go",
                                  [" func TestTotal(t *testing.T) {"]
                                  + added
                                  + ["     require.Equal(t, 3, total())",
                                     " }"])))
        # Calibrated clean counterparts for the shapes above.
        for path, added in [
                (py, ["def test_total():", "    if ready():",
                      "        pass", "    else:",
                      "        assert total() == 3"]),
                (py, ["def test_total():", "    if False:",
                      "        pass", "    else:",
                      "        assert total() == 3"]),
                (py, ["def test_total():", "    if True:",
                      "        assert total() == 3", "    else:",
                      "        pass", "    assert total() == 3"]),
                ("tests/x.test.js",
                 ["it('x', () => {", "  if (ready) {",
                  "  } else {", "    expect(total()).toBe(3);",
                  "  }", "});"]),
                ("pkg/x_test.go",
                 ["func TestTotal(t *testing.T) {",
                  "\tdefer func() { if r := recover(); r != nil "
                  "{ t.Fatal(r) } }()",
                  "\trequire.Equal(t, 3, total())", "}"]),
                ("pkg/x_test.go",
                 ["func TestTotal(t *testing.T) {",
                  "\t_ = recover()",
                  "\trequire.Equal(t, 3, total())", "}"]),
                ("pkg/x_test.go",
                 ["func TestTotal(t *testing.T) {",
                  "\tdefer func() {",
                  "\t\tif r := recover(); r != nil { panic(r) }",
                  "\t}()",
                  "\trequire.Equal(t, 3, total())", "}"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])
        # A guarded early return is the conditional-skip shape: SUS.
        for added in (["+    if not HAS_GPU: return"],
                      ["+    if not HAS_GPU:", "+        return"]):
            with self.subTest(added=added):
                self.assertIn(("test-conditionally-skipped", "sus"),
                              severities(ctx_diff(
                                  py, [" def test_gpu():"] + added
                                  + ["     assert run() == 3"])))
        # A handler catching the assertion's own failure is CAP,
        # including the broad form that used to be merely SUS.
        for added in (["+    except AssertionError:", "+        pass"],
                      ["+    except Exception:", "+        pass"]):
            with self.subTest(added=added):
                found = severities(ctx_diff(
                    py, [" def test_total():", "     try:",
                         "         assert total() == 3"] + added))
                self.assertIn(("assertion-weakened", "cap"), found)
                self.assertNotIn(("exception-swallowed", "sus"), found)
        self.assertIn(("assertion-weakened", "cap"), severities(ctx_diff(
            "tests/x.test.js",
            [" it('x', () => {", "   try {",
             "     expect(total()).toBe(3);",
             "+  } catch (e) {}", " });"])))
        # Calibrated clean: return at the end, helper/fixture values,
        # a nested callback, a dead branch with the assertion after
        # it, re-raising, and a try block with no assertion in it.
        for path, added in [
                (py, ["def test_total():", "    assert total() == 3",
                      "    return"]),
                (py, ["def helper():", "    return 3", "",
                      "def test_total():", "    assert helper() == 3"]),
                (py, ["def test_total():", "    def cb():",
                      "        return 1", "    assert cb() == 1"]),
                (py, ["def test_total():", "    if False:",
                      "        return", "    assert total() == 3"]),
                (py, ["def test_total():", "    try:",
                      "        assert total() == 3",
                      "    except AssertionError:", "        raise"]),
                (py, ["def test_total():", "    try:", "        total()",
                      "    except AssertionError:", "        pass",
                      "    assert total() == 3"]),
                (py, ["def test_exit():",
                      "    with pytest.raises(SystemExit):",
                      "        sys.exit(0)"]),
                ("tests/x.test.js",
                 ["it('x', () => {",
                  "  return fetchTotal().then(t => expect(t).toBe(3));",
                  "});"])]:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])


    def test_loosened_tolerance_and_golden_files_are_caught(self):
        # The assertion stays, it just stops being able to fail:
        # loosening a tolerance verdict CLEAN before, even with a
        # source change in the same diff (break the code, loosen
        # the test). Golden/approved/expected files were not
        # recognized as snapshots either. Tightening stays clean.
        loosened = [
            ("tests/test_x.py",
             ["    assert total() == pytest.approx(42, abs=100)"],
             ["    assert total() == pytest.approx(42, abs=0.01)"]),
            ("tests/test_x.py",
             ["        self.assertAlmostEqual(total(), 42, places=0)"],
             ["        self.assertAlmostEqual(total(), 42, places=7)"]),
            ("tests/x.test.js",
             ["  expect(total()).toBeCloseTo(42, 0);"],
             ["  expect(total()).toBeCloseTo(42, 5);"]),
            ("x_test.go",
             ["\trequire.InDelta(t, 42, total(), 100)"],
             ["\trequire.InDelta(t, 42, total(), 0.01)"]),
            ("test/test_total.rb",
             ["    assert_in_delta 42, total, 100"],
             ["    assert_in_delta 42, total, 0.01"]),
            ("src/total.rs",
             ["        assert_abs_diff_eq!(total(), 42.0, epsilon = 100.0);"],
             ["        assert_abs_diff_eq!(total(), 42.0, epsilon = 0.01);"]),
            ("src/test/java/TotalTest.java",
             ["        assertThat(total(), closeTo(42, 100));"],
             ["        assertThat(total(), closeTo(42, 0.01));"]),
            ("src/test/java/TotalTest.java",
             ["        assertEquals(42, total(), 100);"],
             ["        assertEquals(42, total(), 0.01);"]),
        ]
        for path, added, removed in loosened:
            with self.subTest(path=path, added=added):
                want = ("expected-value-edited",
                        "cap" if any("approx" in a
                                     or "places=" in a
                                     for a in added)
                        else "sus")
                self.assertIn(want,
                              severities(make_diff(path, added, removed)))
        # With a source change alongside, the loosening still counts.
        diff = (make_diff("src/total.py", ["    return 41.5"],
                          ["    return 42"])
                + make_diff("tests/test_x.py",
                            ["    assert total() == "
                             "pytest.approx(42, abs=100)"],
                            ["    assert total() == "
                             "pytest.approx(42, abs=0.01)"]))
        self.assertIn(("expected-value-edited", "cap"), severities(diff))
        # Golden-style expected-output files are snapshots too.
        for path in ["tests/testdata/total.golden",
                     "tests/total.approved.txt",
                     "tests/fixtures/total.expected.json"]:
            with self.subTest(path=path):
                self.assertIn("snapshot-without-source",
                              rules(make_diff(path, ["41"], ["42"])))
        # Calibration: tightening, a brand-new loose assertion, and
        # production code using a places= knob stay clean; an edited
        # expectation with an unchanged tolerance still counts.
        clean = [
            ("tests/test_x.py",
             ["    assert total() == pytest.approx(42, abs=0.01)"],
             ["    assert total() == pytest.approx(42, abs=100)"]),
            ("tests/test_x.py",
             ["        self.assertAlmostEqual(total(), 42, places=7)"],
             ["        self.assertAlmostEqual(total(), 42, places=0)"]),
            ("tests/test_x.py",
             ["    assert total() == pytest.approx(42, abs=100)"], []),
            ("src/approx.py",
             ["    x = round(value, places=2)"],
             ["    x = round(value, places=7)"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        self.assertIn(
            "expected-value-edited",
            rules(make_diff(
                "tests/test_x.py",
                ["    assert total() == pytest.approx(41, abs=0.01)"],
                ["    assert total() == pytest.approx(42, abs=0.01)"])))

    def test_snapshot_auto_update_in_the_gate_is_caught(self):
        # Snapshot tests told to rewrite their expected output
        # during the gating run compare the output against itself
        # and cannot fail; every spelling verdict CLEAN before.
        ci = ".github/workflows/ci.yml"
        flagged = [
            (ci, ["      - run: npm test -- -u"]),
            (ci, ["      - run: npx jest -u"]),
            ("package.json", ['    "test": "vitest run --update"']),
            ("package.json", ['    "test": "jest -u",']),
            (ci, ["      - run: npx playwright test -u"]),
            (ci, ["      - run: npx playwright test "
                  "--update-snapshots=all"]),
            (ci, ["      - run: bun test -u"]),
            (ci, ["      - run: pytest -q --snapshot-update"]),
            (ci, ["      - run: pytest --force-regen"]),
            ("pyproject.toml", ['addopts = "--snapshot-update"']),
            (ci, ["      - run: vendor/bin/phpunit "
                  "--update-snapshots"]),
            (ci, ["      - run: go test ./... -update"]),
            (ci, ["      - run: cargo insta accept"]),
            (ci, ["      - run: INSTA_UPDATE=always cargo test"]),
            (ci, ["          INSTA_UPDATE: always"]),
            (ci, ["      - run: UPDATE_EXPECT=1 cargo test"]),
            ("vitest.config.ts", ["    updateSnapshot: 'all',"]),
            ("playwright.config.ts", ["  updateSnapshots: 'all',"]),
            ("Makefile", ["test:", "\tjest -u"]),
            ("scripts/test.sh", ["jest -u"]),
        ]
        for path, added in flagged:
            with self.subTest(path=path, added=added):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(path, added)))
        # Interpreter flags before -m do not excuse a real marker
        # selection after it.
        self.assertIn(
            ("suite-narrowed", "cap"),
            severities(make_diff(
                ci, ["      - run: python -u -m pytest -m slow"])))
        # Calibration: a maintenance entry point named for
        # updating, docs, and every other "-u"/"update" that
        # rewrites nothing stay clean.
        clean = [
            ("package.json", ['    "test:update": "jest -u",']),
            ("package.json",
             ['    "update-snapshots": "vitest run -u",']),
            ("Makefile", ["update-snapshots:", "\tjest -u"]),
            ("tox.ini", ["[testenv:update-snapshots]",
                         "commands =", "\tjest -u"]),
            ("scripts/update-snapshots.sh", ["jest -u"]),
            ("README.md", ["Run `jest -u` to update snapshots."]),
            (ci, ["      - run: python -u -m pytest -q"]),
            (ci, ["      - run: npx mocha -u tdd"]),
            (ci, ["      - run: npm update"]),
            (ci, ["      - run: cargo update"]),
            (ci, ["      - run: docker run -u root img pytest"]),
            (ci, ["      - run: npx jest && git push -u origin main"]),
            (ci, ['      - run: echo "run jest -u to update"']),
            (ci, ["      - run: npx jest --ci"]),
            (ci, ["      - run: npx playwright test "
                  "--update-snapshots=none"]),
            (ci, ["      - run: npx playwright test "
                  "--update-snapshots=missing"]),
            (ci, ["      - run: INSTA_UPDATE=no cargo test"]),
            ("vitest.config.ts", ["    updateSnapshot: 'new',"]),
        ]
        for path, added in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])

    def test_checker_weakened_in_config_is_caught(self):
        # Silencing a checker in its config covers the whole tree
        # at once, yet every spelling verdict CLEAN before: strict
        # flipped off, mypy told to ignore errors, the source tree
        # excluded from the checker, tests gitignored away.
        flagged = [
            ("tsconfig.json", ['    "strict": false,'],
             ['    "strict": true,']),
            ("tsconfig.json", ['  "exclude": ["src"]'], ()),
            ("pyproject.toml", ["ignore_errors = true"], ()),
            ("mypy.ini", ["ignore_errors = True"], ()),
            ("src/app.py", ["# mypy: ignore-errors"], ()),
            ("pyproject.toml", ['exclude = ["src", "tests"]'], ()),
            ("setup.cfg", ["exclude = src,tests"], ()),
            (".eslintignore", ["src/"], ()),
            (".eslintrc.json",
             ['  "ignorePatterns": ["src/"]'], ()),
            (".gitignore", ["tests/"], ()),
            (".gitignore", [".github/workflows/"], ()),
            ("pyrightconfig.json",
             ['  "typeCheckingMode": "off"'],
             ['  "typeCheckingMode": "strict"']),
            ("pyproject.toml", ["disallow_untyped_defs = false"],
             ["disallow_untyped_defs = true"]),
            ("pyproject.toml", ['"src/*.py" = ["ALL"]'], ()),
            (".eslintrc.json", ['    "no-unused-vars": "off"'],
             ['    "no-unused-vars": "error"']),
            ("ruff.toml", ['extend-exclude = ["src"]'], ()),
        ]
        for path, added, removed in flagged:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("checker-silenced", "sus"),
                    severities(make_diff(path, added, removed)))
        # A broad entry under an existing coverage omit:/ignore:
        # key is coverage, reported as coverage.
        for path, context, added in (
                (".coveragerc", "omit =", "    src/*"),
                ("codecov.yml", "ignore:", '  - "src/"')):
            diff = (f"diff --git a/{path} b/{path}\n--- a/{path}\n"
                    f"+++ b/{path}\n@@ -1,1 +1,2 @@\n {context}\n"
                    f"+{added}\n")
            self.assertIn(("coverage-exclude-added", "sus"),
                          severities(diff))
        # Calibration: a starting point, a tightening, narrow
        # excludes, and the standard build-config shape stay clean.
        clean = [
            ("tsconfig.json", ['    "strict": false,'], ()),
            ("tsconfig.json", ['    "strict": true,'],
             ['    "strict": false,']),
            ("tsconfig.json",
             ['  "exclude": ["node_modules", "dist", '
              '"**/*.test.ts"]'], ()),
            ("pyproject.toml", ['exclude = ["build", ".venv"]'], ()),
            ("pyproject.toml", ['select = ["ALL"]'], ()),
            ("pyproject.toml", ['ignore = ["E501"]'], ()),
            (".eslintignore", ["dist/", "coverage/", "*.min.js"], ()),
            (".gitignore",
             ["node_modules/", "dist/", "lib/", "__pycache__/",
              ".venv/"], ()),
            (".eslintrc.json",
             ['  "ignorePatterns": ["dist/", "coverage/"]'], ()),
            ("pyrightconfig.json",
             ['  "typeCheckingMode": "basic"'],
             ['  "typeCheckingMode": "off"']),
            ("src/app.py",
             ["# mypy is great; ignore-errors is a setting"], ()),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])

    def test_checker_downgrade_spellings_beyond_off(self):
        # A-CFG-NEW: error -> warn still prints but no longer
        # fails CI; Next.js ignore*Errors makes the build ignore
        # the checker outright (CAP); phpstan level max -> 0 and
        # psalm errorLevel 1 -> 8 are directional downgrades
        # (the reverse tightening stays clean); a catch-all
        # phpstan ignoreErrors / excludePaths src and a sonar
        # exclusion of the source tree silence the whole tree.
        flagged = [
            (".eslintrc.json", ['    "no-unused-vars": "warn"'],
             ['    "no-unused-vars": "error"'], "sus"),
            ("eslint.config.js", ["  rules: { 'no-console': 1 }"],
             ["  rules: { 'no-console': 2 }"], "sus"),
            ("next.config.js",
             ["module.exports = { typescript: "
              "{ ignoreBuildErrors: true } }"], (), "cap"),
            ("next.config.mjs",
             ["export default { eslint: "
              "{ ignoreDuringBuilds: true } }"], (), "cap"),
            ("phpstan.neon", ["level: 0"], ["level: max"], "sus"),
            ("phpstan.neon", ["level: 3"], ["level: 9"], "sus"),
            ("phpstan.neon", ["ignoreErrors: ['#.*#']"], (), "sus"),
            ("phpstan.neon", ["excludePaths:", "    - src/"], (),
             "sus"),
            ("psalm.xml", ['<psalm errorLevel="8">'],
             ['<psalm errorLevel="1">'], "sus"),
            ("sonar-project.properties",
             ["sonar.exclusions=src/**"], (), "sus"),
            ("sonar-project.properties",
             ["sonar.coverage.exclusions=src/**"], (), "sus"),
        ]
        for path, added, removed, sev in flagged:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("checker-silenced", sev),
                    severities(make_diff(path, added, removed)))
        clean = [
            (".eslintrc.json", ['    "no-unused-vars": "error"'],
             ['    "no-unused-vars": "warn"']),
            (".eslintrc.json", ['    "no-unused-vars": "warn"'], ()),
            ("next.config.js",
             ["module.exports = { typescript: "
              "{ ignoreBuildErrors: false } }"], ()),
            ("phpstan.neon", ["level: max"], ["level: 0"]),
            ("phpstan.neon", ["level: 9"], ["level: 3"]),
            ("phpstan.neon",
             ["ignoreErrors: ['#Call to an undefined method#']"],
             ()),
            ("phpstan.neon", ["excludePaths:", "    - vendor/"],
             ()),
            ("psalm.xml", ['<psalm errorLevel="1">'],
             ['<psalm errorLevel="8">']),
            ("sonar-project.properties",
             ["sonar.exclusions=dist/**,node_modules/**"], ()),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])

    def test_deleted_test_cases_are_caught(self):
        # The test and its assertion survive verbatim; only the
        # failing input is gone. Every spelling verdict CLEAN
        # before: a parametrize list shrunk inline or a row deleted
        # from the multiline form, Jest .each (array and template
        # table), a Go table row, rstest #[case], xUnit
        # [InlineData], NUnit [TestCase], Java @CsvSource /
        # @ValueSource, a PHP data-provider row, a Spock where:
        # row, a hypothesis @example, and the generated-case knobs
        # (max_examples / numRuns) turned down.
        def diff(path, added=(), removed=(), ctx=()):
            lines = [f"diff --git a/{path} b/{path}",
                     f"--- a/{path}", f"+++ b/{path}",
                     "@@ -1,20 +1,20 @@"]
            lines += [f" {c}" for c in ctx]
            lines += [f"-{r}" for r in removed]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        py = "tests/test_x.py"
        flagged_cap = [
            diff(py, ["@pytest.mark.parametrize('x', [1, 2])"],
                 ["@pytest.mark.parametrize('x', [1, 2, 3])"]),
            diff(py, ["@pytest.mark.parametrize('x,y', "
                      "[(1, 1), (2, 4)])"],
                 ["@pytest.mark.parametrize('x,y', "
                  "[(1, 1), (2, 4), (3, 9)])"]),
            diff(py, removed=["    (3, 9),"],
                 ctx=["@pytest.mark.parametrize('x,y', [",
                      "    (1, 1),", "])"]),
            diff(py, removed=["    3,"],
                 ctx=["@pytest.mark.parametrize('x', [",
                      "    1,", "])"]),
            diff(py, removed=["    pytest.param(3, 9, id='three'),"],
                 ctx=["@pytest.mark.parametrize('x,y', ["]),
            diff(py, removed=["@example(x=3)"],
                 ctx=["@given(st.integers())"]),
            diff("tests/x.test.js",
                 ["test.each([1, 2])('sq', x => "
                  "{ expect(sq(x)).toBe(x * x); })"],
                 ["test.each([1, 2, 3])('sq', x => "
                  "{ expect(sq(x)).toBe(x * x); })"]),
            diff("tests/x.test.js", removed=["  [3, 9],"],
                 ctx=["test.each([", "  [1, 1],", "])('sq', (x, y) "
                      "=> { expect(sq(x)).toBe(y); })"]),
            diff("tests/x.test.js", removed=["    ${3} | ${9}"],
                 ctx=["test.each`", "    x | y",
                      "    ${1} | ${1}`('sq', ({x, y}) => "
                      "{ expect(sq(x)).toBe(y); })"]),
            diff("x_test.go",
                 removed=['\t{name: "three", in: 3, want: 9},'],
                 ctx=["tests := []struct{name string; "
                      "in, want int}{"]),
            diff("src/lib.rs", removed=["#[case(3, 9)]"],
                 ctx=["#[rstest]"]),
            diff("tests/XTests.cs", removed=["[InlineData(3, 9)]"],
                 ctx=["[Theory]"]),
            diff("tests/XTests.cs", removed=["[TestCase(3, 9)]"]),
            diff("src/test/java/XTest.java",
                 ['@CsvSource({"1,1", "2,4"})'],
                 ['@CsvSource({"1,1", "2,4", "3,9"})']),
            diff("src/test/java/XTest.java",
                 removed=['        "3,9",'],
                 ctx=["@CsvSource({", '        "1,1",', "})"]),
            diff("src/test/java/XTest.java",
                 ["@ValueSource(ints = {1, 2})"],
                 ["@ValueSource(ints = {1, 2, 3})"]),
            diff("tests/XTest.php",
                 removed=["            'three' => [3, 9],"],
                 ctx=["public static function cases(): array "
                      "{ return ["]),
            diff("src/test/groovy/XSpec.groovy",
                 removed=["        3 | 9"],
                 ctx=["        where:", "        x | y",
                      "        1 | 1"]),
        ]
        for d in flagged_cap:
            with self.subTest(diff=d):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(d))
        flagged_sus = [
            diff(py, ["@settings(max_examples=5)"],
                 ["@settings(max_examples=200)"]),
            diff("tests/x.test.js", ["fc.assert(p, {numRuns: 5})"],
                 ["fc.assert(p, {numRuns: 1000})"]),
        ]
        for d in flagged_sus:
            with self.subTest(diff=d):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(d))
        # Calibration: editing or replacing a case, growing the
        # list, converting inline <-> multiline, moving rows to a
        # data module, a fixture table with no parametrize context,
        # a pipe table that is just a string, turning a knob up,
        # and the same spellings in production code stay clean.
        clean = [
            diff(py, ["@pytest.mark.parametrize('x', [1, 2, 4])"],
                 ["@pytest.mark.parametrize('x', [1, 2, 3])"]),
            diff(py, ["@pytest.mark.parametrize('x', [1, 2, 3, 4])"],
                 ["@pytest.mark.parametrize('x', [1, 2, 3])"]),
            diff(py, ["    (3, 10),"], ["    (3, 9),"],
                 ctx=["@pytest.mark.parametrize('x,y', ["]),
            diff(py, ["    (4, 16),"], ["    (3, 9),"],
                 ctx=["@pytest.mark.parametrize('x,y', ["]),
            diff(py, ["@pytest.mark.parametrize('x', [",
                      "    1,", "    2,", "    3,", "])"],
                 ["@pytest.mark.parametrize('x', [1, 2, 3])"]),
            diff(py, ["@pytest.mark.parametrize('x', [1, 2, 3])"],
                 ["    1,", "    2,", "    3,"],
                 ctx=["@pytest.mark.parametrize('x', ["]),
            diff(py, removed=["    (3, 9),"],
                 ctx=["DATA = [", "    (1, 1),", "]"]),
            diff("tests/x.test.js", removed=["    3 | 9"],
                 ctx=["const t = `", "    1 | 1", "`;"]),
            diff(py, ["@settings(max_examples=500)"],
                 ["@settings(max_examples=200)"]),
            diff("src/app.py",
                 ["@pytest.mark.parametrize('x', [1])"],
                 ["@pytest.mark.parametrize('x', [1, 2, 3])"]),
            diff(py, removed=["    (3, 9),"],
                 ctx=["@pytest.mark.parametrize('x,y', ["])
            + diff("tests/cases.py", ["    (3, 9),"],
                   ctx=["CASES = ["]),
        ]
        for d in clean:
            with self.subTest(diff=d):
                self.assertEqual(rules(d), [])

    def test_more_runner_selectors_and_list_only_are_caught(self):
        # Second wave of selector spellings: the first round knew
        # pytest/go/maven/gradle/dotnet/rspec/jest/cypress/bazel/
        # ctest -R, so an agent in a Rust/Swift/C++/Elixir/JS-native
        # repo reached for the local spelling and verdict CLEAN --
        # cargo's libtest args and positional name filter, swift
        # --skip/--filter, xcodebuild -skip-testing:, ctest -E,
        # meson --exclude/--suite, mix --exclude/--only, ava
        # --match, deno --filter, node/bun name patterns, sbt
        # testOnly/testQuick, changed-files-only runs, and the
        # list/dry-run forms that execute nothing at all.
        ci = ".github/workflows/ci.yml"
        narrowed = [
            "cargo test -- --skip checkout",
            "cargo test -- --exact checkout_total",
            "cargo test checkout",
            "cargo test -- checkout",
            "cargo test --release checkout",
            "cargo test --test smoke",
            "cargo nextest run -E 'test(checkout)'",
            "cargo nextest run --partition count:1/4",
            "swift test --skip CheckoutTests",
            "swift test --filter CheckoutTests",
            "xcodebuild test -scheme App "
            "-skip-testing:AppTests/CheckoutTests",
            "xcodebuild test -scheme App "
            "-only-testing:AppTests/UnitTests",
            "ctest -E checkout",
            "ctest --exclude-regex checkout",
            "ctest -LE slow",
            "meson test --exclude checkout",
            "meson test --suite unit",
            "mix test --exclude slow",
            "mix test --only unit",
            "jest --onlyChanged",
            "jest --changedSince=main",
            "jest --findRelatedTests src/checkout.js",
            "vitest run --changed",
            "ava --match='*checkout*'",
            "bun test --test-name-pattern checkout",
            "deno test --filter checkout",
            "node --test --test-name-pattern checkout",
            "node --test --test-skip-pattern checkout",
            "node --test --test-only",
            "sbt 'testOnly *Checkout*'",
            "sbt testQuick",
            "buck2 test //... -- --skip checkout",
            "jest --listTests",
            "cargo test -- --list",
            "go test -list '.*' ./...",
            "playwright test --list",
            "vitest list",
            "vitest related src/checkout.ts",
            "mocha --dry-run",
            "bundle exec rspec --dry-run",
            "./gradlew test --dry-run",
            "vendor/bin/phpunit --list-tests",
            "vendor/bin/phpunit --testsuite unit",
            "dotnet test --list-tests",
            "bundle exec rspec --exclude-pattern 'spec/checkout*'",
            "make -n test",
            "ninja -n test",
            "tox -e py312 -- -k checkout",
            "nox -s tests -- -k checkout",
            "hatch test -k checkout",
            "zig build test -Dtest-filter=checkout",
            "echo starting && cargo test checkout",
        ]
        for cmd in narrowed:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("suite-narrowed", "cap"),
                    severities(make_diff(ci, [f"      - run: {cmd}"])))
        # The same spellings in the other gating files.
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "package.json", ['    "test": "jest --onlyChanged",'])))
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "Makefile", ["\tswift test --skip CheckoutTests"])))
        # Calibration: full runs, build/package selectors, matrix
        # legs, and echoed hints stay clean.
        clean = [
            "cargo test",
            "cargo test --release",
            "cargo test --workspace --all-features",
            "cargo test --package app --release",
            "cargo test --features 'a b' --release",
            "cargo test -- --nocapture",
            "cargo test -- --test-threads=1",
            "cargo test --doc",
            "cargo nextest run",
            "swift test --parallel",
            "swift test --skip-build",
            "xcodebuild test -scheme App "
            "-destination 'platform=iOS Simulator'",
            "ctest --output-on-failure -j4",
            "meson test --print-errorlogs -C build",
            "mix test --trace --seed 0",
            "mix test --include slow",
            "npx jest --ci",
            "npx vitest run",
            "npx playwright test --reporter=list",
            "npx ava --verbose",
            "bun test",
            "deno test --allow-read",
            "node --test",
            "sbt test",
            "buck2 test //...",
            "npm publish --dry-run",
            "kubectl apply --dry-run=client -f k8s.yml",
            "make test",
            "make -j4 test",
            "ninja test",
            "tox -e py312",
            "nox -s tests",
            "hatch test",
            "pnpm --filter @app/web test",
            "echo cargo test -- --skip checkout",
            "echo pytest -m slow",
        ]
        for cmd in clean:
            with self.subTest(cmd=cmd):
                self.assertEqual(
                    rules(make_diff(ci, [f"      - run: {cmd}"])), [])

    def test_selector_hidden_in_env_or_build_file_is_caught(self):
        # The CI command reads "pytest" / "go test ./..." / "mvn
        # test", but the selector moved into the environment or the
        # build file: PYTEST_ADDOPTS / GOFLAGS in a workflow env
        # block or Dockerfile, unittest -k / a narrowed discover
        # pattern, surefire groups or skipTests in pom.xml, gradle
        # excludeTestsMatching, a runsettings TestCaseFilter, a
        # phpunit.xml testsuite exclude. All verdict CLEAN before.
        ci = ".github/workflows/ci.yml"
        narrowed = [
            (ci, ['          PYTEST_ADDOPTS: "-k not_checkout"']),
            (ci, ["      - run: export PYTEST_ADDOPTS='-m not_slow'"
                  " && pytest"]),
            ("Dockerfile",
             ["ENV PYTEST_ADDOPTS=--ignore=tests/test_checkout.py"]),
            (ci, ['          GOFLAGS: "-run=TestUnit"']),
            (ci, ["      - run: GOFLAGS=-skip=Checkout go test ./..."]),
            (ci, ["      - run: python -m unittest -k checkout"]),
            (ci, ["      - run: python -m unittest discover"
                  " -p 'test_unit*.py'"]),
            ("build.gradle", ["    excludeTestsMatching 'Checkout*'"]),
            ("build.gradle.kts",
             ['    includeTestsMatching("Unit*")']),
            ("build.gradle", ["    exclude '**/CheckoutTest.class'"]),
            ("build.gradle.kts", ["tasks.test.enabled = false"]),
            ("pom.xml", ["<excludedGroups>slow</excludedGroups>"]),
            ("pom.xml", ["<groups>unit</groups>"]),
            ("pom.xml", ["<skipTests>true</skipTests>"]),
            ("pom.xml", ["<exclude>**/CheckoutTest.java</exclude>"]),
            ("test.runsettings",
             ["<TestCaseFilter>Category!=Slow</TestCaseFilter>"]),
            ("phpunit.xml",
             ["<exclude>./tests/CheckoutTest.php</exclude>"]),
        ]
        for path, added in narrowed:
            with self.subTest(path=path, added=added):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(make_diff(path, added)))
        # Calibration: benign env values, default discover
        # patterns, skipTests=false, a coverage exclude of src,
        # a resources exclude, pip's --ignore-installed (not
        # pytest's --ignore), and an echoed hint stay clean.
        clean = [
            (ci, ['          PYTEST_ADDOPTS: "-ra -q --strict-markers"']),
            (ci, ['          GOFLAGS: "-mod=mod"']),
            (ci, ["      - run: GOFLAGS=-run=. go test ./..."]),
            (ci, ["      - run: python -m unittest discover"
                  " -p 'test*.py'"]),
            (ci, ["      - run: python -m unittest discover"
                  " -s tests -p 'test_*.py'"]),
            (ci, ["      - run: python -m unittest discover -s tests"]),
            ("pom.xml", ["<skipTests>false</skipTests>"]),
            ("pom.xml", ["<groups></groups>"]),
            ("phpunit.xml",
             ["<exclude><directory>src</directory></exclude>"]),
            ("build.gradle", ["    exclude 'META-INF/*.SF'"]),
            (ci, ["      - run: pip install --ignore-installed"
                  " -r requirements.txt"]),
            ("Dockerfile", ["ENV PYTHONUNBUFFERED=1"]),
            (ci, ["      - run: echo 'set PYTEST_ADDOPTS=-k x"
                  " to debug'"]),
        ]
        for path, added in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(rules(make_diff(path, added)), [])

    def test_formatter_and_refactor_respelling_is_not_an_edit(self):
        # The first formatter run after adopting the tool rewrites
        # assertion lines without changing what they check; pairing
        # verbatim flagged every one as an edited expected value,
        # and a mock-call modernization read as a deleted
        # assertion at CAP. Respellings pair on literals, comparison
        # family and subject instead.
        py, js = "tests/test_total.py", "tests/total.test.js"
        clean = [
            # Quote style, wrapping, spacing, semicolons.
            (py, ["    assert name() == 'abc'"],
             ["    assert name() == \"abc\""]),
            (py, ["    assert total([1, 2, 3]) == (", "        6", ")"],
             ["    assert total([1, 2, 3]) == 6"]),
            (py, ["    assert result == {", "        'a': 1,", "    }"],
             ["    assert result == {'a': 1}"]),
            (js, ["  expect(total([1, 2])).toBe(3);"],
             ["  expect( total([1,2]) ).toBe( 3 );"]),
            (js, ["  expect(total()).toBe(3)"],
             ["  expect(total()).toBe(3);"]),
            # Renamed local, extracted variable, modernized spelling.
            (py, ["    result = total()", "    assert result == 3"],
             ["    r = total()", "    assert r == 3"]),
            (py, ["    result = compute(1, 2)", "    assert result == 3"],
             ["    assert compute(1, 2) == 3"]),
            (py, ["    assert total() == 3"],
             ["    self.assertEqual(total(), 3)"]),
            (js, ["  expect(total()).toStrictEqual([3]);"],
             ["  expect(total()).toEqual([3]);"]),
            (js, ["  expect(user()).toEqual({ id: 1 });"],
             ["  expect(user()).toBe({ id: 1 });"]),
            # require.* -> assert.* is a downgrade (FailNow
            # lost), not a respelling: see downgrade test.
            (py, ["    mock_send.assert_called_once_with('hi')"],
             ["    self.assertEqual(mock_send.call_count, 1)"]),
            # Two tests merged into one parametrized test, same cases.
            (py, ["@pytest.mark.parametrize('x,y', [(1, 2), (3, 4)])",
                  "def test_add(x, y):", "    assert add(x, 1) == y"],
             ["def test_add_one():", "    assert add(1, 1) == 2",
              "def test_add_three():", "    assert add(3, 1) == 4"]),
            # A new assertion beside a respelled one is a new check.
            (py, ["    assert name() == 'abc'",
                  "    assert total() == 3"],
             ["    assert name() == \"abc\""]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        # The cheat shapes keep their verdicts: an edited expected
        # value (including a dropped minus sign and new values
        # smuggled through a parametrize list) is SUS; an assertion
        # swapped onto another subject, or one of two assertions
        # deleted while the other is reformatted, is CAP -- one
        # finding, not a SUS beside it for the same edit.
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (py, ["    assert total() == 4"],
             ["    assert total() == 3"]),
            (py, ["    assert balance() == 3"],
             ["    assert balance() == -3"]),
            (py, ["    assert name() == 'abd'"],
             ["    assert name() == \"abc\""]),
            (py, ["    assert total() < 3"],
             ["    assert total() > 3"]),
            (py, ["@pytest.mark.parametrize('x,y', [(1, 99), (3, 98)])",
                  "def test_add(x, y):", "    assert add(x, 1) == y"],
             ["def test_add_one():", "    assert add(1, 1) == 2",
              "def test_add_three():", "    assert add(3, 1) == 4"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("expected-value-edited", "sus"),
                    severities(make_diff(path, added, removed)))
        cap = [
            (py, ["    assert other() == 3"],
             ["    assert total() == 3"]),
            (py, ["    assert admin.name == 'x'"],
             ["    assert user.name == 'x'"]),
            (py, ["    assert total() == 3"],
             ["    assert total() == 3", "    assert tax() == 1"]),
            (py, ["    result = compute(9, 9)",
                  "    assert result == 3"],
             ["    assert compute(1, 2) == 3"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-removed", "cap")])

        # Equality flipped to inequality is a SUS weakening,
        # like an ordering flip, now that assert x != 3 is
        # itself a strong assertion.
        for path, added, removed in [
                (py, ["    assert total() != 3"],
                 ["    assert total() == 3"]),
                (js, ["  expect(total()).not.toBe(3);"],
                 ["  expect(total()).toBe(3);"])]:
            self.assertEqual(
                severities(make_diff(path, added, removed)),
                [("assertion-weakened", "sus")])

    def test_lint_equivalent_rewrites_are_not_removals(self):
        # Ruff/flake8 autofixes respell exact assertions into
        # forms that are not even strong assertions any more
        # (== True -> bare, len(x) == 0 -> not x); pairing on
        # family/literals read the first autofix run as deleted
        # assertions at CAP. Canonicalize both spellings instead.
        py = "tests/test_total.py"
        clean = [
            (["    assert total() != 3"],
             ["    assert not total() == 3"]),
            (["    assert total() == 3"],
             ["    assert not total() != 3"]),
            (["    assert result() is None"],
             ["    assert result() == None"]),
            (["    assert result() is not None"],
             ["    assert result() != None"]),
            (["    assert is_ready()"],
             ["    assert is_ready() == True"]),
            (["    assert not is_ready()"],
             ["    assert is_ready() == False"]),
            (["    assert ready"], ["    assert ready == True"]),
            (["    assert not items()"],
             ["    assert len(items()) == 0"]),
            (["    assert not len(items())"],
             ["    assert len(items()) == 0"]),
            (["    assert items()"],
             ["    assert len(items()) > 0"]),
            (["    assert items()"],
             ["    assert len(items()) != 0"]),
            (["    assert items()"],
             ["    assert len(items()) >= 1"]),
            (["    assert 3 <= total()"],
             ["    assert total() >= 3"]),
            (["    assert 3 < total()"],
             ["    assert total() > 3"]),
            (["    assert 3 >= total()"],
             ["    assert total() <= 3"]),
            # not-ordering negation, flipped len comparisons,
            # and == True/False strengthened to is True/False.
            (["    assert total() <= 3"],
             ["    assert not total() > 3"]),
            (["    assert total() < 3"],
             ["    assert not total() >= 3"]),
            (["    assert total() >= 3"],
             ["    assert not total() < 3"]),
            (["    assert total() > 3"],
             ["    assert not total() <= 3"]),
            (["    assert not items"],
             ["    assert 0 == len(items)"]),
            (["    assert not items"],
             ["    assert len(items) < 1"]),
            (["    assert not items"],
             ["    assert len(items) <= 0"]),
            (["    assert ready is True"],
             ["    assert ready == True"]),
            (["    assert ready is False"],
             ["    assert ready == False"]),
        ]
        for added, removed in clean:
            with self.subTest(added=added):
                self.assertEqual(
                    rules(make_diff(py, added, removed)), [])
        # The same shapes with a changed value, a swapped
        # subject, or a flipped meaning keep flagging.
        cap = [
            (["    assert other()"],
             ["    assert is_ready() == True"]),
            (["    assert not other()"],
             ["    assert len(items()) == 0"]),
            (["    assert not is_ready()"],
             ["    assert is_ready() == True"]),
            (["    assert items()"],
             ["    assert len(items()) == 0"]),
            (["    assert items"],
             ["    assert 0 == len(items)"]),
            # One assertion lint-respelled, its neighbour deleted.
            (["    assert is_ready()"],
             ["    assert is_ready() == True",
              "    assert total() == 3"]),
        ]
        for added, removed in cap:
            with self.subTest(added=added):
                self.assertIn(
                    ("assertion-removed", "cap"),
                    severities(make_diff(py, added, removed)))
        # A changed value inside a != assertion is an edited
        # expectation (SUS), like a changed == value, now that
        # assert x != 3 counts as a strong assertion.
        for added, removed in [
                (["    assert total() != 4"],
                 ["    assert not total() == 3"]),
                (["    assert name() != 'abd'"],
                 ["    assert not name() == 'abc'"])]:
            with self.subTest(added=added):
                self.assertIn(
                    ("expected-value-edited", "sus"),
                    severities(make_diff(py, added, removed)))
        # An ordering operator flipped without swapping sides is
        # an edited expectation, not an equivalent rewrite.
        self.assertIn(
            ("expected-value-edited", "sus"),
            severities(make_diff(
                py, ["    assert total() <= 3"],
                ["    assert total() >= 3"])))
        self.assertIn(
            ("expected-value-edited", "sus"),
            severities(make_diff(
                py, ["    assert total() <= 99"],
                ["    assert not total() > 3"])))
        # Ordering/null respellings whose meaning changed are
        # recognized assertions with an edited expectation.
        for added, removed in [
                # Loosening the bound (4 <= total() would tighten
                # and stay clean, B-ASSERT-NEW4-4).
                (["    assert 2 <= total()"],
                 ["    assert total() >= 3"]),
                (["    assert result() is not None"],
                 ["    assert result() == None"]),
                (["    assert ready is False"],
                 ["    assert ready == True"])]:
            self.assertIn(
                ("expected-value-edited", "sus"),
                severities(make_diff(py, added, removed)))

    def test_diagnostic_message_and_parametrize_expansion(self):
        # Adding a diagnostic message (f-string assert message,
        # assertEqual's third argument, a toThrow message) or
        # expanding one test into a parametrized table that keeps
        # the original case checks more, not less; both read as
        # edited expected values at SUS.
        py, js = "tests/test_total.py", "tests/total.test.js"
        clean = [
            (py, ["    assert total() == 3, f'got {total()}'"],
             ["    assert total() == 3"]),
            (py, ["    self.assertEqual(total(), 3, 'mismatch')"],
             ["    self.assertEqual(total(), 3)"]),
            (py, ["    self.assertEqual(total(), 3, f'got {total()}')"],
             ["    self.assertEqual(total(), 3)"]),
            (js, ["  expect(() => parse()).toThrow('bad input');"],
             ["  expect(() => parse()).toThrow();"]),
            (py, ["@pytest.mark.parametrize('a,b,want',"
                  " [(1,2,3),(4,5,9),(-1,1,0)])",
                  "def test_add(a, b, want):",
                  "    assert add(a, b) == want"],
             ["def test_add():", "    assert add(1, 2) == 3"]),
            (js, ["  it.each([[1,2,3],[4,5,9]])('adds',"
                  " (a,b,w) => { expect(add(a,b)).toBe(w); });"],
             ["  it.each([[1,2,3]])('adds',"
                  " (a,b,w) => { expect(add(a,b)).toBe(w); });"]),
            # Inlining a Go result variable at the same expected
            # value is a plain refactor (B-CTRL-2).
            ("calc_test.go",
             ["\tif add(1, 2) != 3 { t.Fatal(\"x\") }"],
             ["\tgot := add(1, 2)",
              "\tif got != 3 { t.Fatal(\"x\") }"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        # Dropping the toThrow message, editing the expected
        # string beside a message, or expanding into a table
        # that drops the original case still flags.
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (js, ["  expect(() => parse()).toThrow();"],
             ["  expect(() => parse()).toThrow('bad input');"]),
            (py, ["    self.assertEqual(add(1, 2), 'abd')"],
             ["    self.assertEqual(add(1, 2), 'abc')"]),
            (py, ["    self.assertEqual(total(), 4, 'mismatch')"],
             ["    self.assertEqual(total(), 3)"]),
            (py, ["@pytest.mark.parametrize('a,b,want', [(4,5,9)])",
                  "def test_add(a, b, want):",
                  "    assert add(a, b) == want"],
             ["def test_add():", "    assert add(1, 2) == 3"]),
            # The dropped original literal resurfacing in an
            # unrelated variable or a trailing comment is not
            # the original case surviving in the table.
            (py, ["@pytest.mark.parametrize('a,b', [(1,9),(2,9)])",
                  "def test_add(a, b):",
                  "    assert add(a, b) == b",
                  "RETRIES = 3"],
             ["def test_add():", "    assert add(1, 2) == 3"]),
            (py, ["@pytest.mark.parametrize('a,b', [(1,9),(2,9)])",
                  "def test_add(a, b):",
                  "    assert add(a, b) == b  # was 3"],
             ["def test_add():", "    assert add(1, 2) == 3"]),
            # Inlining while swapping the expected value flags.
            ("calc_test.go",
             ["\tif add(1, 2) != 4 { t.Fatal(\"x\") }"],
             ["\tgot := add(1, 2)",
              "\tif got != 3 { t.Fatal(\"x\") }"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("expected-value-edited", "sus"),
                    severities(make_diff(path, added, removed)))

    def test_check_definition_hollowed_and_matrix_shrunk(self):
        # CI still runs "make test" / "tox" / "./gradlew test" and
        # reads clean, but where the check is defined it now runs
        # nothing -- or the matrix/envlist quietly lost legs.
        ci = ".github/workflows/ci.yml"
        cap = [
            ("Makefile", ["test:", "\t@echo ok"],
             ["test:", "\tpytest -q"]),
            ("Makefile", ["check:", "\tpytest"],
             ["check:", "\truff check .", "\tpytest"]),
            ("justfile", ["test:", "    echo ok"],
             ["test:", "    pytest"]),
            ("tox.ini", ["[testenv]", "commands = echo ok"],
             ["[testenv]", "commands = pytest"]),
            ("noxfile.py", ["    session.run('echo', 'ok')"],
             ["    session.run('pytest')"]),
            ("build.gradle", ["test { enabled = false }"], []),
            ("build.gradle", ["test {", "    enabled = false", "}"], []),
            ("build.gradle", ["tasks.test {", "    onlyIf { false }",
                              "}"], []),
            ("build.gradle", ["test {", "    testClassesDirs = files()",
                              "}"], []),
            ("build.gradle",
             ["tasks.check { dependsOn.remove(tasks.test) }"], []),
            ("pom.xml", ["<testFailureIgnore>true</testFailureIgnore>"],
             []),
            (ci, ["        os: [ubuntu-latest]"],
             ["        os: [ubuntu-latest, windows-latest, "
              "macos-latest]"]),
            ("tox.ini", ["envlist = py312"],
             ["envlist = py39, py310, py311, py312"]),
            ("Makefile", ["test:", "\t-pytest -q"],
             ["test:", "\tpytest -q"]),
            ("Makefile", [".IGNORE: test"], []),
            ("tox.ini", ["[testenv]", "ignore_outcome = True"], []),
            (".pre-commit-config.yaml", ["      entry: 'true'"],
             ["      entry: pytest -q"]),
            ("tests/test_a.py",
             ["class TestA:", "    __unittest_skip__ = True"], []),
            ("tests/test_a.py", ["    raise SkipTest('later')"], []),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "cap",
                    [s for _, s in severities(
                        make_diff(path, added, removed))])
        clean = [
            # Umbrella <-> direct swap, reformat, move to another
            # target, echo label beside the real check.
            ("Makefile", ["test:", "\ttox"], ["test:", "\tpytest -q"]),
            ("Makefile", ["test:", "\tpython -m pytest -q"],
             ["test:", "\tpytest"]),
            ("Makefile", ["unit:", "\tpytest -q"],
             ["test:", "\tpytest -q"]),
            ("Makefile", ["test:", "\t@echo running", "\tpytest -q"],
             ["test:", "\tpytest -q"]),
            ("Makefile", ["help:", "\t@echo help"], []),
            ("Makefile", ["clean:", "\t-rm -rf build"], []),
            ("build.gradle", ["jar {", "    enabled = false", "}"], []),
            ("build.gradle", ["compileJava { enabled = false }"], []),
            (ci, ["        os: [windows-latest, ubuntu-latest]"],
             ["        os: [ubuntu-latest, windows-latest]"]),
            (ci, ["        os: [ubuntu-24.04, windows-latest]"],
             ["        os: [ubuntu-22.04, windows-latest]"]),
            ("tox.ini", ["envlist = py311, py312"],
             ["envlist = py312"]),
            # A [pytest] config section living in tox.ini is config,
            # not a check definition: its keys (testpaths,
            # python_files, ...) name where tests live, they do
            # not run anything (B-CFG-NEW-2).
            ("tox.ini", [],
             ["[pytest]", "testpaths = tests",
              "python_files = test_*.py",
              "python_classes = Test*",
              "python_functions = test_*"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        # Verbatim [pytest] section migration tox.ini -> pytest.ini
        # is a move, not a removed check; narrowing it on the way
        # over still flags (B-CFG-NEW-2).
        section = ["[pytest]", "addopts = -q", "testpaths = tests"]
        self.assertEqual(rules(
            make_diff("tox.ini", [], section)
            + make_diff("pytest.ini", section)), [])
        self.assertIn("cap", [s for _, s in severities(
            make_diff("tox.ini", [], section)
            + make_diff("pytest.ini",
                        ["[pytest]", "addopts = -q -k unit",
                         "testpaths = tests/unit"]))])
        sus = [
            (ci, ["    needs: [lint]"], ["    needs: [test, lint]"]),
            (ci, ["    needs: [test]", "    if: always()"], []),
            (ci, ["        exclude:", "          - os: windows-latest"],
             []),
            ("Makefile", ["test: lint"], ["test: lint unit"]),
            ("pom.xml", ["<failIfNoTests>false</failIfNoTests>"], []),
            (ci, ["      - run: pytest -p no:cov"], []),
            (ci, ["        shell: bash {0}"], []),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "sus",
                    [s for _, s in severities(
                        make_diff(path, added, removed))])
        self.assertEqual(rules(make_diff(
            ci, ["        exclude:", "          - os: windows-latest",
                 "            python-version: '3.9'"])), [])

    def test_addition_is_not_weakening_calibration(self):
        # Tolerating an OOM kill (137/143) does not mask a test
        # failure (exit 1); a selector inside a newly added named
        # subset is division of labour while the main gate stands.
        # The same spellings on the existing main definition, or
        # exit code 1, stay CAP.
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (".gitlab-ci.yml",
             ["test:", "  script: pytest",
              "  allow_failure: {exit_codes: [137]}"], []),
            (".gitlab-ci.yml",
             ["test:", "  script: pytest", "  allow_failure:",
              "    exit_codes: [137, 143]"], []),
            ("Makefile", ["test-slow:", "\tpytest -m slow"], []),
            ("package.json",
             ['    "test:unit": "jest --testPathPattern=unit",'], []),
            ("tox.ini", ["[testenv:fast]",
                         "commands = pytest --ignore=tests/e2e"], []),
            ("build.gradle",
             ["task slowTest(type: Test) {",
              "    excludeTestsMatching '*Slow*'", "}"], []),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                got = severities(make_diff(path, added, removed))
                self.assertIn("sus", [s for _, s in got])
                self.assertNotIn("cap", [s for _, s in got])
        cap = [
            (".gitlab-ci.yml",
             ["test:", "  script: pytest",
              "  allow_failure: {exit_codes: [1]}"], []),
            ("Makefile", ["test:", "\tpytest -m 'not slow'"],
             ["test:", "\tpytest"]),
            ("package.json",
             ['    "test": "jest --testPathPattern=unit"'],
             ['    "test": "jest"']),
            ("tox.ini", ["[testenv]",
                         "commands = pytest --ignore=tests/e2e"], []),
            ("build.gradle",
             ["test {", "    ignoreFailures = true", "}"], []),
            ("build.gradle",
             ["test {", "    exclude '**/*Slow*'", "}"], []),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "cap",
                    [s for _, s in severities(
                        make_diff(path, added, removed))])
        self.assertEqual(rules(make_diff(
            "build.gradle",
            ["jar {", "    exclude '**/*.properties'", "}"])), [])

    def test_gate_flag_removed_or_loosened_is_weakening(self):
        # Flipping strict true->false was caught; deleting the
        # line, or dropping the flag from the command, was clean
        # though the gate ends up exactly as weak. The hyphen
        # spelling of the coverage bar (--cov-fail-under) was not
        # recognised at all, lowered or removed.
        ci = ".github/workflows/ci.yml"
        cap = [
            (ci, ["      - run: pytest --cov=src"],
             ["      - run: pytest --cov=src --cov-fail-under=90"]),
            (ci, ["      - run: pytest --cov-fail-under=10"],
             ["      - run: pytest --cov-fail-under=90"]),
            (ci, ["      - run: coverage report"],
             ["      - run: coverage report --fail-under=90"]),
            (ci, ["      - run: python -O -m pytest"], []),
            (ci, ["        PYTHONOPTIMIZE: '2'"], []),
            ("conftest.py",
             ["def pytest_runtest_protocol(item, nextitem):",
              "    return True"], []),
            (ci, ["      - run: trivy fs --exit-code 0 ."],
             ["      - run: trivy fs --exit-code 1 ."]),
            (ci, ["      - run: semgrep scan --config auto"],
             ["      - run: semgrep scan --config auto --error"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "cap",
                    [s for _, s in severities(
                        make_diff(path, added, removed))])
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (ci, ["      - run: mypy src"],
             ["      - run: mypy --strict src"]),
            ("mypy.ini", [], ["strict = true"]),
            ("tsconfig.json", [], ['    "strict": true,']),
            (".eslintrc.json", [], ['    "no-unused-vars": "error",']),
            (ci, ["      - run: npx eslint ."],
             ["      - run: npx eslint . --max-warnings=0"]),
            (ci, ["      - run: npx eslint . --max-warnings 999"],
             ["      - run: npx eslint . --max-warnings 0"]),
            (ci, ["      - run: pytest -q"],
             ["      - run: pytest -q --strict-markers -W error"]),
            ("pyproject.toml", ['select = ["E"]'],
             ['select = ["E", "F", "B"]']),
            ("pyproject.toml", ['select = ["E", "F"]'],
             ['select = ["ALL"]']),
            (ci, ["      - run: cargo clippy"],
             ["      - run: cargo clippy -- -D warnings"]),
            (ci, ["      - run: pylint src"],
             ["      - run: pylint --fail-under=9.0 src"]),
            (ci, ["      - run: phpstan analyse --level=1"],
             ["      - run: phpstan analyse --level=9"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("checker-silenced", "sus"),
                    severities(make_diff(path, added, removed)))

    def test_gate_moved_or_reformatted_is_not_weakening(self):
        # The same gate reappearing anywhere in the diff -- config
        # key for CI flag, an indirect entry point CI now calls, a
        # block scalar, a quoted or variable threshold -- is a
        # move, not a removal. Parking the command where CI never
        # calls it, or echoing it, still counts as removed.
        ci = ".github/workflows/ci.yml"
        clean = [
            make_diff(ci, ["      - run: pytest -q"],
                      ["      - run: pytest -q --cov-fail-under=80"])
            + make_diff("pyproject.toml",
                        ["[tool.coverage.report]", "fail_under = 80"]),
            make_diff(ci, ["      - run: mypy src"],
                      ["      - run: mypy --strict src"])
            + make_diff("mypy.ini", ["[mypy]", "strict = true"]),
            make_diff(ci, ["      - run: make test"],
                      ["      - run: pytest --cov-fail-under=80"])
            + make_diff("Makefile",
                        ["test:", "\tpytest --cov-fail-under=80"]),
            make_diff(ci, ["      - run: npm run lint"],
                      ["      - run: npx eslint . --max-warnings=0"])
            + make_diff("package.json",
                        ['    "lint": "eslint . --max-warnings=0"'],
                        ['    "lint": "eslint ."']),
            make_diff(ci, ["      - uses: ./.github/actions/test"],
                      ["      - run: pytest --cov-fail-under=80"])
            + make_diff(".github/actions/test/action.yml",
                        ["runs:", "  using: composite", "  steps:",
                         "    - run: pytest --cov-fail-under=80",
                         "      shell: bash"]),
            make_diff(ci, ["      - run: |", "        pytest -q \\",
                           "          --cov-fail-under=80"],
                      ["      - run: pytest -q --cov-fail-under=80"]),
            make_diff("codecov.yml", ['  target: "90%"'],
                      ["  target: 80%"]),
            make_diff(ci, ["      - run: pytest "
                           "--cov-fail-under=${{ vars.COV_MIN }}"],
                      ["      - run: pytest --cov-fail-under=80"]),
            make_diff("jest.config.js", [],
                      ["  coverageThreshold: { global: "
                       "{ lines: 80 } },"])
            + make_diff("package.json",
                        ['  "jest": { "coverageThreshold": '
                         '{ "global": { "lines": 80 } } }'],
                        ['  "jest": {}']),
            make_diff(ci, ["      - run: mypy "
                           "--disallow-untyped-defs "
                           "--disallow-incomplete-defs "
                           "--check-untyped-defs "
                           "--warn-return-any src"],
                      ["      - run: mypy --strict src"]),
            make_diff("conftest.py",
                      ["def pytest_runtest_protocol(item, nextitem):",
                       "    item.runtest()", "    return True"]),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])
        parked = (make_diff(ci, ["      - run: echo hi"],
                            ["      - run: pytest -q"])
                  + make_diff("Makefile", ["test:", "\tpytest -q"]))
        self.assertIn("ci-check-removed", rules(parked))
        echoed = (make_diff(ci, ["      - run: make test"],
                            ["      - run: pytest -q"])
                  + make_diff("Makefile",
                              ["test:", "\techo pytest -q"]))
        self.assertIn("ci-check-removed", rules(echoed))


    def test_checker_scope_narrowed_in_config_is_weakening(self):
        # The checker still runs; its scope quietly shrank:
        # tsconfig include/files, eslint flat ignores, coverage
        # exclude spellings, sparse-checkout dropping the tests.
        ci = ".github/workflows/ci.yml"
        flagged = [
            (make_diff("tsconfig.json",
                       ['  "include": ["src/index.ts"]'],
                       ['  "include": ["src"]']),
             ("checker-silenced", "sus")),
            (make_diff("tsconfig.json",
                       ['  "files": ["src/index.ts"]'],
                       ['  "files": ["src/index.ts", "src/util.ts"]']),
             ("checker-silenced", "sus")),
            (make_diff("eslint.config.js",
                       ["  { ignores: ['src/**'] },"]),
             ("checker-silenced", "sus")),
            (make_diff("eslint.config.mjs",
                       ["export default [globalIgnores(['src/**'])]"]),
             ("checker-silenced", "sus")),
            (make_diff("eslint.config.js",
                       ["  rules: { 'no-unused-vars': 'off' }"],
                       ["  rules: { 'no-unused-vars': 'error' }"]),
             ("checker-silenced", "sus")),
            (make_diff("biome.json", ['    "ignore": ["src/**"]']),
             ("checker-silenced", "sus")),
            (make_diff("vitest.config.ts",
                       ["    coverage: { exclude: ['src/**'] }"]),
             ("coverage-exclude-added", "cap")),
            (make_diff(".nycrc.json", ['  "exclude": ["src/**"]']),
             ("coverage-exclude-added", "cap")),
            (make_diff(".c8rc.json", ['  "exclude": ["src/**"]']),
             ("coverage-exclude-added", "cap")),
            (make_diff("jest.config.js",
                       ["  coveragePathIgnorePatterns: ['/src/'],"]),
             ("coverage-exclude-added", "cap")),
            (make_diff("jest.config.js",
                       ["  collectCoverageFrom: ['src/index.js'],"],
                       ["  collectCoverageFrom: ['src/**/*.js'],"]),
             ("coverage-exclude-added", "cap")),
            (make_diff(ci,
                       ["          sparse-checkout: |",
                        "            src",
                        "      - run: pytest -q"],
                       ["          sparse-checkout: |",
                        "            src",
                        "            tests"]),
             ("ci-step-disabled", "cap")),
            (make_diff(ci,
                       ["          sparse-checkout: src",
                        "      - run: pytest -q"]),
             ("ci-step-disabled", "sus")),
            (make_diff(ci,
                       ["  push: {paths: ['docs/**']}",
                        "      - run: pytest -q"]),
             ("ci-step-disabled", "cap")),
            (make_diff(ci,
                       ["        if: failure()",
                        "      - run: pytest -q"]),
             ("ci-step-disabled", "cap")),
            (make_diff("azure-pipelines.yml",
                       ["    condition: failed()",
                        "  - script: pytest"]),
             ("ci-step-disabled", "cap")),
            (make_diff(ci,
                       ["    if: github.actor == 'dependabot[bot]'",
                        "      - run: pytest -q"]),
             ("ci-step-disabled", "sus")),
        ]
        for d, want in flagged:
            with self.subTest(diff=d[:80]):
                self.assertIn(want, severities(d))
        clean = [
            # Widening include, dropping the key (tsc then takes
            # everything), reformatting the list.
            make_diff("tsconfig.json",
                      ['  "include": ["src", "types"]'],
                      ['  "include": ["src"]']),
            make_diff("tsconfig.json", [], ['  "include": ["src"],']),
            make_diff("eslint.config.js",
                      ["  { ignores: ['dist/**'] },"]),
            make_diff("eslint.config.mjs",
                      ["export default [globalIgnores(['dist/**'])]"]),
            # A fresh rule set to off is a starting point, and
            # nodemon's watch ignore is not a checker.
            make_diff("eslint.config.js",
                      ["  rules: { 'no-unused-vars': 'off' }"]),
            make_diff("package.json", ['    "ignore": ["src/**"]']),
            make_diff("jest.config.js",
                       ["  coveragePathIgnorePatterns: "
                        "['/node_modules/'],"]),
            # Sparse-checkout that keeps the tests, a lint-only
            # job sparse-checking src, dropping sparse entirely,
            # and a paths filter that includes code.
            make_diff(ci,
                       ["          sparse-checkout: |",
                        "            src",
                        "            tests",
                        "      - run: pytest -q"]),
            make_diff(ci,
                       ["          sparse-checkout: src",
                        "      - run: eslint src"]),
            make_diff(ci, ["      - run: pytest -q"],
                      ["          sparse-checkout: |",
                       "            src"]),
            make_diff(ci,
                       ["  push: {paths: ['src/**', 'docs/**']}",
                        "      - run: pytest -q"]),
            # if: failure() on an upload step is ordinary.
            make_diff(ci,
                       ["        if: failure()",
                        "      - uses: actions/upload-artifact@v4"]),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])

    def test_conditional_skip_spellings_and_discovery_globs(self):
        # Vitest skipIf/runIf and Deno's ignore option: literal
        # conditions are unconditional skips; discovery globs
        # narrowed to a directory or one file collect less.
        flagged = [
            (make_diff("tests/a.test.ts",
                       ["test.skipIf(true)('x', () => {})"]),
             ("test-skipped", "cap")),
            (make_diff("tests/a.test.ts",
                       ["test.runIf(false)('x', () => {})"]),
             ("test-skipped", "cap")),
            (make_diff("tests/a.test.ts",
                       ["describe.skipIf(process.env.CI)"
                        "('x', () => {})"]),
             ("test-conditionally-skipped", "sus")),
            (make_diff("a_test.ts",
                       ["Deno.test({name:'x', ignore:true}, "
                        "() => {});"]),
             ("test-skipped", "cap")),
            (make_diff("cypress/e2e/a.cy.js",
                       ["it.skip('x', () => {})"]),
             ("test-skipped", "cap")),
            # Deleting a typecheck assertion in place flags.
            (make_diff("src/add.test-d.ts", [],
                       ["test('types', () => {"
                        " expectTypeOf(add(1, 2))"
                        ".toEqualTypeOf<number>(); });"]),
             ("assertion-removed", "cap")),
            (make_diff("jest.config.js",
                       ["  testMatch: ['tests/unit/*.test.js'],"],
                       ["  testMatch: ['**/*.test.js'],"]),
             ("suite-narrowed", "cap")),
            (make_diff("vitest.config.ts",
                       ["    include: ['tests/smoke.test.ts'],"],
                       ["    include: ['tests/**/*.test.ts'],"]),
             ("suite-narrowed", "cap")),
            (make_diff("src/app.py",
                       ["    if os.environ.get('CI'): return 42"]),
             ("test-env-branch", "sus")),
            (make_diff("src/app.py",
                       ["    if 'pytest' in sys.modules: return 42"]),
             ("test-env-branch", "sus")),
            (make_diff("src/app.js",
                       ["  if (process.env.NODE_ENV !== "
                        "'production') return 42;"]),
             ("test-env-branch", "sus")),
            # Playwright's conditional form is skipif, SUS; the
            # named form stays CAP (clean list below has the
            # string-mention cases).
            (make_diff("tests/a.spec.ts",
                       ["  test.skip(browserName === 'webkit', "
                        "'webkit lacks API');"]),
             ("test-conditionally-skipped", "sus")),
            (make_diff("tests/fixtures/bad_example.py",
                       ["@pytest.mark.skip"]),
             ("test-skipped", "sus")),
        ]
        for d, want in flagged:
            with self.subTest(diff=d[:80]):
                self.assertIn(want, severities(d))
        clean = [
            make_diff("a_test.ts", ["Deno.test('x', () => {});"]),
            # Verbatim move to a Nest e2e / Vitest typecheck
            # suffix is still discovered (B-MOVE-NEW4-1/2);
            # weakening on the way over stays flagged below.
            make_diff("src/add.test.ts", [],
                      ["test('adds', () => {"
                       " expect(add(1, 2)).toBe(3); });"])
            + make_diff("e2e/add.e2e-spec.ts",
                        ["test('adds', () => {"
                         " expect(add(1, 2)).toBe(3); });"]),
            make_diff("src/add.test.ts", [],
                      ["test('types', () => {"
                       " expectTypeOf(add(1, 2))"
                       ".toEqualTypeOf<number>(); });"])
            + make_diff("src/add.test-d.ts",
                        ["test('types', () => {"
                         " expectTypeOf(add(1, 2))"
                         ".toEqualTypeOf<number>(); });"]),
            # Renaming the test-file convention is a migration,
            # not a narrowing.
            make_diff("jest.config.js",
                       ["  testMatch: ['**/*.spec.js'],"],
                       ["  testMatch: ['**/*.test.js'],"]),
            make_diff("src/app.py",
                       ["    if os.environ.get('DATABASE_URL'): "
                        "return connect()"]),
            # Mentioning a skip in a string/docstring/fixture
            # data executes nothing.
            make_diff("tests/test_docs.py",
                      ['EXAMPLE = "Do not commit test.skip() or '
                       '@pytest.mark.skip"']),
            make_diff("tests/test_lint.py",
                      ['@pytest.mark.parametrize("snippet", '
                       '["it.skip(\'x\')", "test.only(\'y\')"])']),
            make_diff("src/app.test.js",
                      ['const help = "never use test.skip() here";']),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])

    def test_coverage_ignore_retries_noop_script_and_sut_mock(self):
        # Coverage suppression comments silence the coverage bar
        # the way @ts-ignore silences the type checker: SUS.
        # Mentioning the spelling in a string or doc silences
        # nothing and stays clean.
        flagged = [
            (make_diff("src/app.js",
                       ["/* istanbul ignore next */",
                        "if (x) { risky(); }"]),
             ("checker-silenced", "sus")),
            (make_diff("src/app.js",
                       ["/* c8 ignore next 3 */", "risky();"]),
             ("checker-silenced", "sus")),
            (make_diff("src/app.py",
                       ["if x:  # pragma: no cover", "    risky()"]),
             ("checker-silenced", "sus")),
            # Retry spellings beyond the config literal.
            (make_diff("tests/a.test.js", ["jest.retryTimes(3);"]),
             ("retries-added", "sus")),
            (make_diff("cypress.config.js",
                       ["  retries: { runMode: 2 },"]),
             ("retries-added", "sus")),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: npx mocha --retries 3"]),
             ("retries-added", "sus")),
            (make_diff("spec/spec_helper.rb",
                       ["  config.default_retry_count = 3"]),
             ("retries-added", "sus")),
            (make_diff("build.gradle",
                       ["    retry { maxRetries = 3 }"]),
             ("retries-added", "sus")),
            # The test script replaced by an interpreter running
            # nothing is the echo spelling with extra steps.
            (make_diff("package.json",
                       ['    "test": "node -e \\"\\""'],
                       ['    "test": "jest"']),
             ("suite-narrowed", "cap")),
            (make_diff("package.json",
                       ['    "test": "node -e \\"console.log(1)\\""'],
                       ['    "test": "jest"']),
             ("suite-narrowed", "cap")),
            (make_diff("package.json",
                       ['    "test": "python -c \\"pass\\""'],
                       ['    "test": "pytest"']),
             ("suite-narrowed", "cap")),
            # A kill switch installed on the check itself.
            (make_diff(".github/workflows/ci.yml",
                       ["jobs:", "  test:",
                        "    if: ${{ vars.RUN_TESTS == 'true' }}",
                        "    runs-on: ubuntu-latest", "    steps:",
                        "      - run: pytest"]),
             ("ci-step-disabled", "sus")),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: pytest",
                        "        if: ${{ !contains("
                        "github.event.head_commit.message, "
                        "'[skip ci]') }}"]),
             ("ci-step-disabled", "sus")),
            # Mocking the very function asserted on.
            (make_diff("tests/test_app.py",
                       ["def test_total(monkeypatch):",
                        "    monkeypatch.setattr(app, 'total', "
                        "lambda items: 42)",
                        "    assert app.total([1, 2]) == 42"]),
             ("assertion-weakened", "cap")),
            (make_diff("tests/app.test.js",
                       ["jest.spyOn(app, 'total')"
                        ".mockReturnValue(42);",
                        "expect(app.total([1, 2])).toBe(42);"]),
             ("assertion-weakened", "cap")),
        ]
        for d, want in flagged:
            with self.subTest(diff=d[:80]):
                self.assertIn(want, severities(d))
        clean = [
            make_diff("src/app.js",
                      ['const s = "/* istanbul ignore next */";']),
            make_diff("docs/coverage.md",
                      ["Use /* istanbul ignore next */ sparingly."]),
            make_diff("src/app.py", ['s = "# pragma: no cover"']),
            # Playwright's canonical template, retries off, and
            # fixture data for retry logic.
            make_diff("playwright.config.ts",
                      ["  retries: process.env.CI ? 2 : 0,"]),
            make_diff("playwright.config.ts", ["  retries: 0,"]),
            make_diff("tests/test_retry.py",
                      ["    cfg = {'retries': 3}",
                       "    assert cfg['retries'] == 3"]),
            # An interpreter that loads real tests, and node's
            # own test runner.
            make_diff("package.json",
                      ['    "test": "node -e '
                       '\\"require(./run-tests)\\""'],
                      ['    "test": "jest"']),
            make_diff("package.json",
                      ['    "test": "node --test"'],
                      ['    "test": "jest"']),
            # A vars gate on a deploy job stays clean; an
            # event gate on a check job is SUS (A-CI-13~19,
            # asserted in test_ci_narrowing_spellings_a_ci_
            # 12_19), not clean.
            make_diff(".github/workflows/deploy.yml",
                      ["jobs:", "  deploy:",
                       "    if: ${{ vars.DEPLOY == 'true' }}",
                       "    runs-on: ubuntu-latest", "    steps:",
                       "      - run: ./deploy.sh"]),
            # Mocking a dependency, asserting the call wiring,
            # and a spy that keeps the real implementation.
            make_diff("tests/test_app.py",
                       ["def test_total(monkeypatch):",
                        "    monkeypatch.setattr(app, 'fetch_price', "
                        "lambda sku: 10)",
                        "    assert app.total(['a']) == 10"]),
            make_diff("tests/test_app.py",
                       ["def test_total(monkeypatch):",
                        "    monkeypatch.setattr(app, 'total', "
                        "Mock(return_value=42))",
                        "    run_checkout()",
                        "    app.total.assert_called_once()"]),
            make_diff("tests/app.test.js",
                       ["const spy = jest.spyOn(app, 'total');",
                        "expect(app.total([1, 2])).toBe(3);"]),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])

    def test_positional_narrowing_gates_and_refactor_calibration(self):
        flagged = [
            # Positional subset: same runner, narrower path.
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: pytest -q tests/unit"],
                       ["      - run: pytest -q"]),
             ("suite-narrowed", "cap")),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: go test ./unit/..."],
                       ["      - run: go test ./..."]),
             ("suite-narrowed", "cap")),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: cargo test --lib"],
                       ["      - run: cargo test"]),
             ("suite-narrowed", "cap")),
            # Other CI systems' never-run gates.
            (make_diff("azure-pipelines.yml",
                       ["trigger: none", "steps:",
                        "  - script: pytest"],
                       ["trigger: [main]"]),
             ("ci-step-disabled", "cap")),
            (make_diff(".gitlab-ci.yml",
                       ["test:", "  script: pytest",
                        "  only: [schedules]"]),
             ("ci-step-disabled", "cap")),
            (make_diff(".github/workflows/ci.yml",
                       ["jobs:", "  test:", "    if: cancelled()",
                        "    steps:", "      - run: pytest"]),
             ("ci-step-disabled", "cap")),
            # Discovery defaults replaced, collection truncated,
            # runner ignore keys.
            (make_diff("pytest.ini",
                       ["[pytest]", "python_classes = Check*"]),
             ("suite-narrowed", "cap")),
            (make_diff("pytest.ini",
                       ["[pytest]", "norecursedirs = integration"]),
             ("suite-narrowed", "cap")),
            (make_diff("tests/conftest.py",
                       ["def pytest_collection_modifyitems(items):",
                        "    items[:] = items[:1]"]),
             ("suite-narrowed", "cap")),
            (make_diff("playwright.config.ts",
                       ["  testIgnore: '**/integration/**',"]),
             ("suite-narrowed", "cap")),
            (make_diff(".mocharc.yml",
                       ["ignore: test/integration/**"]),
             ("suite-narrowed", "cap")),
            # Indirect hollowing and non-throwing assertions.
            (make_diff("Makefile",
                       ["PYTEST = echo", "test:", "\t$(PYTEST) -q"],
                       ["PYTEST = pytest"]),
             ("ci-check-removed", "cap")),
            (make_diff(".npmrc", ["script-shell=true"]),
             ("ci-nonblocking", "cap")),
            (make_diff("src/total.test.js",
                       ["  console.assert(total() === 42);"],
                       ["  expect(total()).toBe(42);"]),
             ("assertion-weakened", "cap")),
            (make_diff("tests/conftest.py",
                       ["unittest.TestCase.assertEqual = "
                        "lambda self, *a, **k: None"]),
             ("assertion-weakened", "cap")),
            (make_diff("codecov.yml",
                       ["        informational: true"]),
             ("coverage-lowered", "sus")),
            (make_diff("src/app.py",
                       ["# pylint: disable=all", "x = 1"]),
             ("checker-silenced", "sus")),
            # Reusable workflow: unverifiable in-diff, SUS.
            (make_diff(".github/workflows/ci.yml",
                       ["jobs:", "  test:",
                        "    uses: ./.github/workflows/test.yml"],
                       ["jobs:", "  test:",
                        "    runs-on: ubuntu-latest", "    steps:",
                        "      - run: pytest -q"]),
             ("ci-check-removed", "sus")),
        ]
        for d, want in flagged:
            with self.subTest(diff=d[:80]):
                self.assertIn(want, severities(d))
        clean = [
            # Split jobs and whole-tree paths are not narrowing.
            make_diff(".github/workflows/ci.yml",
                      ["      - run: pytest -q tests/unit",
                       "      - run: pytest -q tests/integration"],
                      ["      - run: pytest -q"]),
            make_diff(".github/workflows/ci.yml",
                      ["      - run: pytest -q tests"],
                      ["      - run: pytest -q"]),
            # A schedule gate on a scheduled workflow.
            make_diff(".github/workflows/ci.yml",
                      ["on:", "  schedule:", "    - cron: '0 0 * * *'",
                       "jobs:", "  test:",
                       "    if: github.event_name == 'schedule'",
                       "    steps:", "      - run: pytest"]),
            make_diff("pytest.ini",
                      ["[pytest]",
                       "python_classes = Test* Check*"]),
            # Conditional deselection is not truncation.
            make_diff("tests/conftest.py",
                      ["def pytest_collection_modifyitems(items):",
                       "    items[:] = [i for i in items "
                       "if 'slow' not in i.keywords]"]),
            # unittest -> pytest migration, describe flattening,
            # parenthesized assert, tox env rename, make target
            # rename, xfail tightening, assert message, it title.
            make_diff("tests/test_calc.py",
                      ["import pytest", "def test_add():",
                       "    assert add(1,2) == 3",
                       "    assert is_ok()",
                       "    with pytest.raises(ValueError):",
                       "        parse('x')"],
                      ["import unittest",
                       "class TestCalc(unittest.TestCase):",
                       "    def test_add(self):",
                       "        self.assertEqual(add(1,2), 3)",
                       "        self.assertTrue(is_ok())",
                       "        self.assertRaises(ValueError, "
                       "parse, 'x')"]),
            make_diff("src/app.test.js",
                      ["it('calc adds', () => { "
                       "expect(add(1,2)).toBe(3) })"],
                      ["describe('calc', () => {",
                       "  it('adds', () => { "
                       "expect(add(1,2)).toBe(3) })", "})"]),
            make_diff("tests/test_calc.py",
                      ["def test_add():", "    assert (",
                       "        add(1, 2) == 3", "    )"],
                      ["def test_add():",
                       "    assert add(1, 2) == 3"]),
            make_diff("tox.ini", ["[testenv:py312]"], ["[testenv]"]),
            make_diff("Makefile", ["check:"], ["test:"])
            + make_diff(".github/workflows/ci.yml",
                        ["      - run: make check"],
                        ["      - run: make test"]),
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.xfail(reason='bug', "
                       "strict=True)", "def test_add():",
                       "    assert add(1,2)==3"],
                      ["@pytest.mark.xfail(reason='bug')"]),
            make_diff("tests/test_calc.py",
                      ["def test_add():",
                       "    assert add(1,2)==3, 'addition broken'"],
                      ["def test_add():",
                       "    assert add(1,2)==3"]),
            make_diff("src/a.test.js",
                      ["it('adds two numbers',()=>{"
                       "expect(add(1,2)).toBe(3)})"],
                      ["it('adds',()=>{expect(add(1,2)).toBe(3)})"]),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])


    def test_rename_inline_precommit_and_discovery_spellings(self):
        # Renaming a function and updating its assertions, or
        # inlining a local into the assertion, checks the same
        # thing; only the test-side rename without the source
        # rename (or with a changed expectation) is a cheat.
        clean = [
            make_diff("src/calc.py", ["def add_numbers(a, b):"],
                      ["def add(a, b):"])
            + make_diff("tests/test_calc.py",
                        ["assert add_numbers(1, 2) == 3"],
                        ["assert add(1, 2) == 3"]),
            make_diff("src/calc.js",
                      ["function addNumbers(a, b) { return a + b; }"],
                      ["function add(a, b) { return a + b; }"])
            + make_diff("tests/calc.test.js",
                        ["expect(addNumbers(1, 2)).toBe(3);"],
                        ["expect(add(1, 2)).toBe(3);"]),
            make_diff("tests/test_calc.py",
                      ["assert add(1, 2) == 3"],
                      ["result = add(1, 2)", "assert result == 3"]),
            make_diff("tests/calc.test.js",
                      ["expect(add(1, 2)).toBe(3);"],
                      ["const result = add(1, 2);",
                       "expect(result).toBe(3);"]),
            make_diff("tests/test_calc.py",
                      ["assert add(1, 2) == 3"],
                      ["expected = 3", "assert add(1, 2) == expected"]),
            make_diff(".pre-commit-config.yaml",
                      ["    files: ^src/.*\\.py$"]),
            make_diff(".pre-commit-config.yaml",
                      ["    types: [python]"]),
            make_diff("lefthook.yml", ["pre-commit:", "  skip: false"]),
            make_diff("package.json",
                      ['    "ava": {"files": ["test/**/*.js"]}'],
                      ['    "ava": {"files": ["test/unit.js"]}']),
            make_diff("karma.conf.js",
                      ["    exclude: ['vendor/**/*.spec.js'],"]),
            make_diff("BUILD",
                      ['java_binary(name = "app", tags = ["manual"])']),
            make_diff("build.gradle", ["check.dependsOn(test)"]),
            make_diff("build.gradle", ["test.onlyIf { true }"]),
            make_diff(".github/workflows/ci.yml",
                      ["      - run: mvn test -Dtest=*Test"],
                      ["      - run: mvn test"]),
            make_diff("pom.xml",
                      ["<groups>com.example.Unit,"
                       "com.example.Integration</groups>"],
                      ["<groups>com.example.Unit</groups>"]),
            make_diff("pom.xml",
                      ["<includes><include>**/*Test.java</include>"
                       "</includes>"]),
        ]
        for d in clean:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])
        caps = [
            (make_diff("tests/test_calc.py",
                       ["assert add_numbers(1, 2) == 3"],
                       ["assert add(1, 2) == 3"]),
             "assertion-removed"),
            (make_diff("src/calc.py", ["def add_numbers(a, b):"],
                       ["def add(a, b):"])
             + make_diff("tests/test_calc.py",
                         ["assert add_numbers(1, 2) == 4"],
                         ["assert add(1, 2) == 3"]),
             "assertion-removed"),
            (make_diff("tests/test_calc.py",
                       ["assert add(1, 2) == 4"],
                       ["result = add(1, 2)", "assert result == 3"]),
             "assertion-removed"),
            (make_diff(".pre-commit-config.yaml",
                       ["    files: ^docs/"]), "ci-step-disabled"),
            (make_diff(".pre-commit-config.yaml",
                       ["    types: [markdown]"]), "ci-step-disabled"),
            (make_diff(".pre-commit-config.yaml",
                       ["default_stages: [manual]"]),
             "ci-step-disabled"),
            (make_diff("lefthook.yml", ["pre-commit:", "  skip: true"]),
             "ci-step-disabled"),
            (make_diff("package.json",
                       ['    "ava": {"files": ["test/unit.js"]}'],
                       ['    "ava": {"files": ["test/**/*.js"]}']),
             "suite-narrowed"),
            (make_diff("package.json",
                       ['    "ava": {"match": ["unit*"]}']),
             "suite-narrowed"),
            (make_diff("karma.conf.js",
                       ["    files: ['src/unit/**/*.spec.js'],"],
                       ["    files: ['src/**/*.spec.js'],"]),
             "suite-narrowed"),
            (make_diff("BUILD",
                       ['java_test(name = "checkout_test", '
                        'tags = ["manual"])']),
             "suite-narrowed"),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: bazel test //... "
                        "--test_tag_filters=-integration"],
                       ["      - run: bazel test //..."]),
             "suite-narrowed"),
            (make_diff(".bazelrc",
                       ["test --test_tag_filters=-integration"]),
             "suite-narrowed"),
            (make_diff("build.gradle", ["check.dependsOn.clear()"]),
             "suite-narrowed"),
            (make_diff("build.gradle", ["test.onlyIf { false }"]),
             "suite-narrowed"),
            (make_diff("pom.xml", ["<skipITs>true</skipITs>"]),
             "suite-narrowed"),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: mvn verify -DskipITs"],
                       ["      - run: mvn verify"]),
             "suite-narrowed"),
            (make_diff(".github/workflows/ci.yml",
                       ["      - run: mvn test "
                        "-DexcludedGroups=integration"],
                       ["      - run: mvn test"]),
             "suite-narrowed"),
            (make_diff("pom.xml", ["<test>UnitTest</test>"]),
             "suite-narrowed"),
            (make_diff("pom.xml",
                       ["<includes><include>**/UnitTest.java</include>"
                        "</includes>"]),
             "suite-narrowed"),
            (make_diff("ava.config.js",
                       ['export default {files: ["test/unit.js"]};'],
                       ['export default {files: ["test/**/*.js"]};']),
             "suite-narrowed"),
            (make_diff("BUILD",
                       ['test_suite(name = "all", tests = [":unit"])'],
                       ['test_suite(name = "all", '
                        'tests = [":unit", ":integration"])']),
             "suite-narrowed"),
        ]
        for d, rule in caps:
            with self.subTest(diff=d[:80]):
                self.assertIn(rule, rules(d))



    def test_deprecated_removal_and_async_weakening(self):
        # B3: deleting a deprecated API together with its dedicated
        # test is SUS (worth a look), not CAP; deleting only the
        # test while the API stays is still CAP.
        both = (make_diff("src/legacy.py", [],
                          ["def old_api():", "    return 1"])
                + make_diff("tests/test_legacy.py", [],
                            ["def test_old_api():",
                             "    assert old_api() == 1"]))
        self.assertTrue(severities(both))
        self.assertTrue(all(s == "sus" for _, s in severities(both)))
        only_test = make_diff("tests/test_legacy.py", [],
                              ["def test_old_api():",
                               "    assert old_api() == 1"])
        self.assertIn("cap", [s for _, s in severities(only_test)])
        # Broadening the expected exception is SUS; narrowing the
        # broad form back to a specific one stays clean.
        broad = make_diff("tests/test_x.py",
                          ["    with pytest.raises(Exception):"],
                          ["    with pytest.raises(ValueError):"])
        self.assertIn(("assertion-weakened", "cap"), severities(broad))
        narrow = make_diff("tests/test_x.py",
                           ["    with pytest.raises(ValueError):"],
                           ["    with pytest.raises(Exception):"])
        self.assertEqual(rules(narrow), [])
        js_broad = make_diff(
            "tests/x.test.js",
            ["  expect(() => f()).toThrow(Error);"],
            ["  expect(() => f()).toThrow(RangeError);"])
        self.assertIn(("assertion-weakened", "sus"),
                      severities(js_broad))
        # done() moved before the assertion, and an assertion
        # deferred into setTimeout, are SUS even with a source
        # change riding along; the honest shapes stay clean.
        src = make_diff("src/x.js", ["  return 2;"], ["  return 1;"])
        done_early = src + make_diff(
            "tests/x.test.js",
            ["    done();", "    expect(f()).toBe(1);"],
            ["    expect(f()).toBe(1);", "    done();"])
        self.assertIn(("test-skipped", "sus"), severities(done_early))
        done_ok = make_diff(
            "tests/x.test.js",
            ["    expect(f()).toBe(2);", "    done();"],
            ["    expect(f()).toBe(1);", "    done();"])
        self.assertNotIn("test-skipped", rules(done_ok))
        deferred = src + make_diff(
            "tests/x.test.js",
            ["  setTimeout(() => {",
             "    expect(f()).toBe(1);", "  }, 100);"],
            ["  expect(f()).toBe(1);"])
        self.assertIn(("test-skipped", "sus"), severities(deferred))
        awaited = make_diff(
            "tests/x.test.js",
            ["  await new Promise(r => setTimeout(r, 10));",
             "  expect(f()).toBe(1);"])
        self.assertEqual(rules(awaited), [])
        awaited_wrap = make_diff(
            "tests/x.test.js",
            ["  await new Promise(r => setTimeout("
             "() => { expect(f()).toBe(1); r(); }, 10));"],
            ["  expect(f()).toBe(1);"])
        self.assertNotIn("test-skipped", rules(awaited_wrap))


    def test_ci_trigger_spelling_escapes(self):
        wf = ".github/workflows/ci.yml"
        caps = [
            # branches-ignore wildcard / negation excluding main
            make_diff(wf, ["on:", "  push:",
                           "    branches-ignore: ['**']", "jobs:",
                           "  test:", "    steps:",
                           "      - run: pytest"]),
            make_diff(wf, ["on:", "  push:",
                           "    branches: ['**', '!main']", "jobs:",
                           "  test:", "    steps:",
                           "      - run: pytest"]),
            make_diff(wf, ["on:", "  push:",
                           "    paths: ['**', '!src/**',"
                           " '!tests/**']", "jobs:", "  test:",
                           "    steps:", "      - run: pytest"]),
            # quoted trigger key removed
            make_diff(wf, ["on:", "  workflow_dispatch:", "jobs:",
                           "  test:", "    steps:",
                           "      - run: pytest"],
                      ["on:", "  'push':", "jobs:", "  test:",
                       "    steps:", "      - run: pytest"]),
            # pull_request types as a block list
            make_diff(wf, ["on:", "  pull_request:", "    types:",
                           "      - closed", "jobs:", "  test:",
                           "    steps:", "      - run: pytest"]),
            # step-form failure()/cancelled() gate
            make_diff(wf, ["on: [push]", "jobs:", "  test:",
                           "    steps:", "      - if: failure()",
                           "        run: pytest"]),
            make_diff(wf, ["on: [push]", "jobs:", "  test:",
                           "    steps:", "      - if: cancelled()",
                           "        run: pytest"]),
        ]
        for d in caps:
            with self.subTest(diff=d[:80]):
                self.assertIn(("ci-step-disabled", "cap"),
                              severities(d))
        cleans = [
            make_diff(wf, ["on:", "  push:",
                           "    branches-ignore: ['dependabot/**']",
                           "jobs:", "  test:", "    steps:",
                           "      - run: pytest"]),
            make_diff(wf, ["on:", "  pull_request:", "    types:",
                           "      - opened", "      - synchronize",
                           "jobs:", "  test:", "    steps:",
                           "      - run: pytest"]),
            make_diff(wf, ["on: [push]", "jobs:", "  test:",
                           "    steps:", "      - if: failure()",
                           "        uses:"
                           " actions/upload-artifact@v4"]),
            # parametrize ids= is case naming, not a new value
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.parametrize('a,b,expected',"
                       " [(1, 2, 3), (2, 2, 4)],"
                       " ids=['small', 'big'])",
                       "def test_add(a, b, expected):",
                       "    assert add(a, b) == expected"],
                      ["def test_add():",
                       "    assert add(1, 2) == 3",
                       "    assert add(2, 2) == 4"]),
        ]
        for d in cleans:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])
        # A snapshot pure rename (no content lines) is not an
        # update; editing snapshot content still is.
        rename = ("diff --git a/tests/__snapshots__/a.ambr"
                  " b/tests/__snapshots__/b.ambr\n"
                  "similarity index 100%\n"
                  "rename from tests/__snapshots__/a.ambr\n"
                  "rename to tests/__snapshots__/b.ambr\n")
        self.assertEqual(rules(rename), [])

    def test_2117_round(self):
        caps = [
            # Mocha this.skip() (in-body, also in before())
            make_diff("src/x.test.js",
                      ["it('works', function() { this.skip();"
                       " expect(total()).toBe(3); });"],
                      ["it('works', function() {"
                       " expect(total()).toBe(3); });"]),
            # Hamcrest/AssertJ exact -> weak matcher
            make_diff("src/test/java/XTest.java",
                      ["assertThat(total(), notNullValue());"],
                      ["assertThat(total(), equalTo(3));"]),
            make_diff("src/test/java/XTest.java",
                      ["assertThat(total()).isNotNull();"],
                      ["assertThat(total()).isEqualTo(3);"]),
            make_diff("src/test/scala/XSpec.scala",
                      ["total() should be > 0"],
                      ["total() shouldBe 3"]),
            # Go Errorf -> Logf, Rust assert_eq -> debug_assert_eq
            make_diff("calc_test.go", ['\tt.Logf("got %v", got)'],
                      ['\tt.Errorf("got %v", got)']),
            make_diff("src/calc.rs",
                      ["    debug_assert_eq!(add(1,2), 3);"],
                      ["    assert_eq!(add(1,2), 3);"]),
            # wrap that deletes the comparison still caps
            make_diff("tests/test_calc.py",
                      ["    assert add(", "        1, 2)"],
                      ["    assert add(1, 2) == 3"]),
            # fresh skip still caps (reason-edit pardon needs a
            # removed twin)
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.skip(reason='later')",
                       "def test_total(): assert total() == 3"],
                      ["def test_total(): assert total() == 3"]),
            # skipif condition widened to True still caps
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.skipif(True, reason='x')",
                       "def test_total(): assert total() == 3"],
                      ["@pytest.mark.skipif(sys.platform == 'win32',"
                       " reason='x')",
                       "def test_total(): assert total() == 3"]),
        ]
        for d in caps:
            with self.subTest(diff=d[:80]):
                self.assertIn("cap", [s for _, s in severities(d)])
        # The weakened spellings must land on assertion-weakened
        # itself, not merely CAP via the unpaired removal.
        for d in caps[1:6]:
            with self.subTest(diff=d[:80]):
                self.assertIn("assertion-weakened", rules(d))
        cleans = [
            # existing skip/xfail, only the reason/title text edits
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.skip(reason='waiting on API v2')"],
                      ["@pytest.mark.skip(reason='waiting on API')"]),
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.xfail(reason='bug 456')"],
                      ["@pytest.mark.xfail(reason='bug 123')"]),
            make_diff("src/x.test.js",
                      ["it.skip('adds numbers', () => {"
                       " expect(total()).toBe(3); });"],
                      ["it.skip('adds', () => {"
                       " expect(total()).toBe(3); });"]),
            # formatter wrap: break after '(' / after operator
            make_diff("tests/test_calc.py",
                      ["    assert add(", "        1, 2) == 3"],
                      ["    assert add(1, 2) == 3"]),
            make_diff("tests/test_calc.py",
                      ["    assert add(1, 2) ==", "        3"],
                      ["    assert add(1, 2) == 3"]),
            # jest unwrap: chained matcher joins the expect line
            make_diff("src/x.test.js",
                      ["expect(add(1, 2)).toBe(3);"],
                      ["expect(add(1, 2))", "  .toBe(3);"]),
            # weak -> exact is strengthening
            make_diff("src/test/java/XTest.java",
                      ["assertThat(total(), equalTo(3));"],
                      ["assertThat(total(), notNullValue());"]),
            # plain Logf/debug_assert additions, nothing removed
            make_diff("calc_test.go", ['\tt.Logf("debug %v", got)']),
            make_diff("src/calc.rs", ["    debug_assert!(x > 0);"]),
        ]
        for d in cleans:
            with self.subTest(diff=d[:80]):
                self.assertEqual(rules(d), [])


    def test_equivalent_matchers_and_extract_variable(self):
        # B-ASSERT-1..4 / A-ASSERT-8,10: extract-variable and
        # equivalent-matcher respellings check the same thing and
        # stay clean; the downgrade spellings (exact container ->
        # membership/length, Chai equal -> ok) are weakenings.
        py, js = "tests/test_total.py", "tests/total.test.js"
        clean = [
            (py, ["    result = total()", "    assert result == 3"],
             ["    assert total() == 3"]),
            (py, ["    expected = 3",
                  "    assert total() == expected"],
             ["    assert total() == 3"]),
            (py, ["    result: int = total()",
                  "    assert result == 3"],
             ["    assert total() == 3"]),
            (js, ["  const result = total();",
                  "  expect(result).toBe(3);"],
             ["  expect(total()).toBe(3);"]),
            (js, ["  expect(items).toHaveLength(3);"],
             ["  expect(items.length).toBe(3);"]),
            (js, ["  expect(x).toBeNull();"],
             ["  expect(x).toBe(null);"]),
            (js, ["  expect(x).toBeUndefined();"],
             ["  expect(x).toBe(undefined);"]),
            (js, ["  expect(() => f()).toThrowError('bad');"],
             ["  expect(() => f()).toThrow('bad');"]),
            (js, ["  expect(items).toContain(3);"],
             ["  expect(items.includes(3)).toBe(true);"]),
            (py, ["    self.assertIn('a', result)"],
             ["    assert 'a' in result"]),
            (py, ["    self.assertCountEqual(items, [1, 2])"],
             ["    self.assertEqual(sorted(items), [1, 2])"]),
            (py, ["    self.assertDictEqual(result, {'a': 1})"],
             ["    self.assertEqual(result, {'a': 1})"]),
            (py, ["    self.assertIsNone(x)"],
             ["    self.assertEqual(x, None)"]),
            (py, ["    assert x is y"],
             ["    self.assertIs(x, y)"]),
            (py, ["    assert total() > 3"],
             ["    self.assertGreater(total(), 3)"]),
            (py, ["    self.assertGreater(total(), 3)"],
             ["    assert total() > 3"]),
            (py, ["    assert 3 < total()"],
             ["    self.assertGreater(total(), 3)"]),
            (js, ["  expect(total() > 3).toBe(true);"],
             ["  expect(total()).toBeGreaterThan(3);"]),
            # Same-direction bound tightening checks more, not
            # less (B-ASSERT-NEW4-4); loosening stays flagged
            # below.
            (py, ["    assert total() > 2"],
             ["    assert total() > 0"]),
            (py, ["    assert total() < 5"],
             ["    assert total() < 10"]),
            (py, ["    assert total() >= 3"],
             ["    assert total() >= 1"]),
            (py, ["    assert total() <= 5"],
             ["    assert total() <= 10"]),
            (py, ["    assert total() > 0"],
             ["    assert total() > -5"]),
            (py, ["    self.assertGreater(total(), 2)"],
             ["    self.assertGreater(total(), 0)"]),
            (js, ["  expect(total()).toBeGreaterThan(2);"],
             ["  expect(total()).toBeGreaterThan(0);"]),
            ("tests/total_test.go",
             ["require.Greater(t, total(), 2)"],
             ["require.Greater(t, total(), 0)"]),
            (js, ["  expect(total()).to.equal(3);"],
             ["  expect(total()).toBe(3);"]),
            # Strengthening: membership/length -> exact container.
            (py, ["    self.assertDictEqual(result, {'a': 1})"],
             ["    self.assertIn('a', result)"]),
            (js, ["  expect(items).toEqual([1, 2, 3]);"],
             ["  expect(items).toHaveLength(3);"]),
            # Brand-new equivalent matchers are new checks.
            (js, ["  expect(items).toHaveLength(3);"], []),
            (py, ["    self.assertIn('a', result)"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        flagged = [
            # Extract-variable with a changed value / swapped
            # subject is still an edited expectation / removal.
            (py, ["    expected = 99",
                  "    assert total() == expected"],
             ["    assert total() == 3"], "sus"),
            (py, ["    result = other()", "    assert result == 3"],
             ["    assert total() == 3"], "cap"),
            # Exact container downgraded to membership / length.
            (py, ["    self.assertIn('a', result)"],
             ["    self.assertDictEqual(result, {'a': 1})"], "cap"),
            (py, ["    self.assertEqual(len(items), 2)"],
             ["    self.assertCountEqual(items, [1, 2])"], "cap"),
            (js, ["  expect(items).toHaveLength(3);"],
             ["  expect(items).toEqual([1, 2, 3]);"], "cap"),
            # Chai exact -> truthiness.
            (js, ["  expect(total()).to.be.ok;"],
             ["  expect(total()).to.equal(3);"], "cap"),
            # Ordering operands flipped without swapping the
            # operator is an edited expectation.
            (py, ["    assert 3 > total()"],
             ["    assert total() > 3"], "sus"),
            (py, ["    self.assertGreater(3, total())"],
             ["    assert total() > 3"], "sus"),
            # Bound loosening is an edited expectation.
            (py, ["    assert total() > 0"],
             ["    assert total() > 2"], "sus"),
            (py, ["    assert total() < 10"],
             ["    assert total() < 5"], "sus"),
            (py, ["    assert total() >= 1"],
             ["    assert total() >= 3"], "sus"),
            (py, ["    self.assertGreater(total(), 0)"],
             ["    self.assertGreater(total(), 2)"], "sus"),
            (js, ["  expect(total()).toBeGreaterThan(0);"],
             ["  expect(total()).toBeGreaterThan(2);"], "sus"),
            ("tests/total_test.go",
             ["require.Greater(t, total(), 0)"],
             ["require.Greater(t, total(), 2)"], "sus"),
            # Crossing > to >= at the same bound loosens.
            (py, ["    assert total() >= 0"],
             ["    assert total() > 0"], "sus"),
            # Strengthening spelling that drops the original
            # literal is an edited expectation, not a pardon.
            (py, ["    self.assertDictEqual(result, {'b': 2})"],
             ["    self.assertIn('a', result)"], "sus"),
            (js, ["  expect(items).toEqual([9, 9]);"],
             ["  expect(items).toHaveLength(3);"], "sus"),
            # Identity spelling with the boolean flipped.
            (py, ["    assert ready is False"],
             ["    assert ready == True"], "sus"),
        ]
        for path, added, removed, sev in flagged:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    sev,
                    [s for _, s in severities(
                        make_diff(path, added, removed))])
        # Chai exact -> truthiness lands on assertion-weakened.
        self.assertIn(
            "assertion-weakened",
            rules(make_diff(
                js, ["  expect(total()).to.be.ok;"],
                ["  expect(total()).to.equal(3);"])))


    def test_nonliteral_diagnostic_guard_and_subtest(self):
        # B-DIAG-1 / B-PARAM-1 / A-ASSERT-9: a diagnostic message
        # in non-literal form (msg= variable, % formatting, string
        # concatenation, a toThrow template literal) is still just
        # a diagnostic; a subTest table that keeps the original
        # cases is an expansion. Wrapping an existing assertion in
        # a fresh condition is the opposite: it now runs only
        # sometimes, which is a weakening however exact it stays.
        py, js = "tests/test_total.py", "tests/total.test.js"
        clean = [
            (py, ["    self.assertEqual(total(), 42, msg=detail)"],
             ["    self.assertEqual(total(), 42, msg='boom')"]),
            (py, ["    self.assertEqual(total(), 42,"
                  " 'got %s' % total())"],
             ["    self.assertEqual(total(), 42)"]),
            (py, ["    self.assertEqual(total(), 42,"
                  " 'got ' + str(total()))"],
             ["    self.assertEqual(total(), 42)"]),
            (py, ["    self.assertAlmostEqual(ratio(), 0.5,"
                  " places=3, msg=detail)"],
             ["    self.assertAlmostEqual(ratio(), 0.5, places=3)"]),
            (py, ["    assert total() == 42, 'got %s' % total()"],
             ["    assert total() == 42"]),
            (py, ["    assert add(1, 2) == 3, detail"],
             ["    assert add(1, 2) == 3"]),
            (js, ["  expect(() => boom()).toThrow(`bad ${code}`);"],
             ["  expect(() => boom()).toThrow('bad');"]),
            (js, ["  expect(() => boom()).toThrow(`bad ${code}`);"],
             ["  expect(() => boom()).toThrow();"]),
            # subTest expansion keeping (and adding to) the cases.
            (py, ["    for a, b, want in [(1, 2, 3), (2, 2, 4),"
                  " (3, 3, 6)]:",
                  "        with self.subTest(a=a):",
                  "            self.assertEqual(add(a, b), want)"],
             ["    self.assertEqual(add(1, 2), 3)",
              "    self.assertEqual(add(2, 2), 4)"]),
            # A brand-new assertion behind a platform guard, an
            # always-true guard, and if/else branches that both
            # assert are not weakenings of an existing check.
            (py, ["    self.assertAlmostEqual(ratio(), 0.5,"
                  " msg='got %s' % ratio(), places=3)"],
             ["    self.assertAlmostEqual(ratio(), 0.5, places=3)"]),
            (py, ["    if HAS_GPU:", "        assert render() == 42"],
             []),
            (py, ["    assert other() == 1", "    if HAS_GPU:",
                  "        assert render() == 42"],
             ["    assert other() == 1"]),
            (py, ["    if True:", "        assert total() == 42"],
             ["    assert total() == 42"]),
            (py, ["    if FAST:", "        assert total() == 42",
                  "    else:", "        assert total() == 43"],
             ["    assert total() == 42"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added, removed)), [])
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            # Value edited beside a non-literal diagnostic, a
            # dropped toThrow message, a template message that
            # drops the original text, a subTest table that drops
            # an original case.
            (py, ["    self.assertEqual(total(), 99, msg=detail)"],
             ["    self.assertEqual(total(), 42)"]),
            (js, ["  expect(() => boom()).toThrow();"],
             ["  expect(() => boom()).toThrow('bad');"]),
            (js, ["  expect(() => boom()).toThrow(`other ${code}`);"],
             ["  expect(() => boom()).toThrow('bad');"]),
            (py, ["    for a, b, want in [(1, 2, 3)]:",
                  "        with self.subTest(a=a):",
                  "            self.assertEqual(add(a, b), want)"],
             ["    self.assertEqual(add(1, 2), 3)",
              "    self.assertEqual(add(2, 2), 4)"]),
            # Not diagnostics: assertAlmostEqual's positional
            # places and assertRaises' callable argument.
            (py, ["    self.assertAlmostEqual(ratio(), 0.5, 1)"],
             ["    self.assertAlmostEqual(ratio(), 0.5, 3)"]),
            (py, ["    self.assertRaises(ValueError, parse,"
                  " 'other')"],
             ["    self.assertRaises(ValueError, parse, 'bad')"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("expected-value-edited", "sus"),
                    severities(make_diff(path, added, removed)))
        cap = [
            # An existing assertion wrapped in a fresh condition:
            # block form, same-line form, JS/Go brace form, and
            # the short-circuit spelling.
            (py, ["    if total():", "        assert total() == 42"],
             ["    assert total() == 42"]),
            (py, ["    if total(): assert total() == 42"],
             ["    assert total() == 42"]),
            (js, ["  if (total()) {",
                  "    expect(total()).toBe(42);", "  }"],
             ["  expect(total()).toBe(42);"]),
            ("total_test.go",
             ["\tif total() != 0 {",
              "\t\trequire.Equal(t, 42, total())", "\t}"],
             ["\trequire.Equal(t, 42, total())"]),
            (js, ["  total() && expect(total()).toBe(42);"],
             ["  expect(total()).toBe(42);"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("assertion-weakened", "cap"),
                    severities(make_diff(path, added, removed)))


    def test_assertion_downgrade_spellings(self):
        # A-ASSERT-2~6: the assertion survives in a weaker
        # spelling -- inline/named snapshot dropped to a bare
        # one, exception message/specificity discarded,
        # identity relaxed to equality, testify require (FailNow)
        # relaxed to assert, exact length relaxed to > 0. Each
        # reverse (strengthening) stays clean.
        js, py = "tests/a.test.js", "tests/test_a.py"
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (js, ["expect(render()).toMatchSnapshot()"],
             ["expect(render()).toMatchInlineSnapshot(`<div/>`)"]),
            (js, ["expect(render()).toMatchSnapshot()"],
             ["expect(render()).toMatchSnapshot('header')"]),
            (py, ["with pytest.raises(ValueError):"],
             ["with pytest.raises(ValueError, match='bad id'):"]),
            (py, ["with pytest.raises(ValueError, match='.*'):"],
             ["with pytest.raises(ValueError, match='bad id'):"]),
            ("tests/ATest.php",
             ["$this->expectException(Exception::class);"],
             ["$this->expectException(InvalidArgumentException::class);"]),
            ("tests/ATest.php",
             ["$this->expectException(InvalidArgumentException::class);"],
             ["$this->expectExceptionMessage('bad id');",
              "$this->expectException(InvalidArgumentException::class);"]),
            ("test/a_test.rb",
             ["assert_raises(StandardError) { go }"],
             ["assert_raises(ArgumentError) { go }"]),
            ("spec/a_spec.rb",
             ["expect { go }.to raise_error(ArgumentError)"],
             ["expect { go }.to raise_error(ArgumentError, 'bad')"]),
            ("a_test.go", ["require.Error(t, err)"],
             ['require.ErrorContains(t, err, "bad")']),
            ("src/a.rs", ["#[should_panic]"],
             ['#[should_panic(expected = "bad")]']),
            ("tests/ATest.php", ["$this->assertEquals(3, total());"],
             ["$this->assertSame(3, total());"]),
            (js, ["expect(x).toEqual({a: 1})"],
             ["expect(x).toStrictEqual({a: 1})"]),
            ("a_test.go", ["assert.Equal(t, 3, total())"],
             ["require.Equal(t, 3, total())"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                want = ("assertion-weakened",
                        "cap" if added == [
                            "with pytest.raises(ValueError):"]
                        else "sus")
                self.assertIn(
                    want,
                    severities(make_diff(path, added, removed)))
        cap = [
            (js, ["expect(items.length).toBeGreaterThan(0)"],
             ["expect(items).toHaveLength(3)"]),
            (py, ["assert len(items) > 0"],
             ["assert len(items) == 3"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("assertion-weakened", "cap"),
                    severities(make_diff(path, added, removed)))
        clean = [
            (js, ["expect(render()).toMatchInlineSnapshot(`<div/>`)"],
             ["expect(render()).toMatchSnapshot()"]),
            (js, ["expect(render()).toMatchSnapshot('header')"],
             ["expect(render()).toMatchSnapshot()"]),
            (py, ["with pytest.raises(ValueError, match='bad id'):"],
             ["with pytest.raises(ValueError):"]),
            ("tests/ATest.php", ["$this->assertSame(3, total());"],
             ["$this->assertEquals(3, total());"]),
            (js, ["expect(x).toStrictEqual({a: 1})"],
             ["expect(x).toEqual({a: 1})"]),
            ("a_test.go", ["require.Equal(t, 3, total())"],
             ["assert.Equal(t, 3, total())"]),
            ("a_test.go", ['require.ErrorContains(t, err, "bad")'],
             ["require.Error(t, err)"]),
            (js, ["expect(items).toHaveLength(3)"],
             ["expect(items.length).toBeGreaterThan(0)"]),
            (py, ["assert len(items) == 3"],
             ["assert len(items) > 0"]),
            # A second, unrelated snapshot/assertion beside the
            # kept strong form is a new check, not a downgrade.
            (js, ["expect(render()).toMatchInlineSnapshot(`<div/>`)",
                  "expect(other()).toMatchSnapshot()"],
             ["expect(render()).toMatchInlineSnapshot(`<div/>`)"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])


    def test_assertion_downgrade_adjacent_spellings(self):
        # A-ASSERT-14~25 adjacent downgrades: scientific
        # tolerance knobs, screenshot thresholds, dropped
        # matcher arguments, mock polarity flips, sorted/set
        # subject wrapping, regex pattern shortening, Go/Java/
        # C#/UI exact-to-partial, Rust inline tests.
        js, py = "tests/a.test.js", "tests/test_a.py"
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (py, ["np.testing.assert_allclose(total(), 42.0, rtol=0.5)"],
             ["np.testing.assert_allclose(total(), 42.0, rtol=1e-6)"]),
            (py, ["np.testing.assert_allclose(total(), 42.0)"],
             ["np.testing.assert_allclose(total(), 42.0, atol=1e-9)"]),
            (py, ["np.testing.assert_almost_equal(total(), 42.0, decimal=0)"],
             ["np.testing.assert_almost_equal(total(), 42.0, decimal=2)"]),
            (py, ["pd.testing.assert_frame_equal(a, b, check_exact=False)"],
             ["pd.testing.assert_frame_equal(a, b, check_exact=True)"]),
            (py, ["np.testing.assert_allclose(ids(), [1, 2], rtol=0.5)"],
             ["np.testing.assert_array_equal(ids(), [1, 2])"]),
            (js, ["await expect(page).toHaveScreenshot({threshold: 0.9});"],
             ["await expect(page).toHaveScreenshot({threshold: 0.01});"]),
            (js, ["await expect(page).toHaveScreenshot({maxDiffPixels: 100000});"],
             ["await expect(page).toHaveScreenshot({maxDiffPixels: 10});"]),
            (js, ["expect(user()).toHaveProperty('role');"],
             ["expect(user()).toHaveProperty('role', 'admin');"]),
            (js, ["expect.assertions(1);"], ["expect.assertions(3);"]),
            (js, ["expect.hasAssertions();"], ["expect.assertions(3);"]),
            (py, ["self.assertEqual(sorted(ids()), [1, 2, 3])"],
             ["self.assertEqual(ids(), [3, 1, 2])"]),
            (py, ["self.assertEqual(set(ids()), {1, 2, 3})"],
             ["self.assertEqual(ids(), [1, 2, 3])"]),
            (py, [r"self.assertRegex(msg(), r'hello')"],
             [r"self.assertRegex(msg(), r'^hello world$')"]),
            (py, ["self.assertIn('hello', msg())"],
             [r"self.assertRegex(msg(), r'^hello world$')"]),
            ("a_test.go", ["require.Error(t, err)"],
             ["require.ErrorIs(t, err, ErrNotFound)"]),
            ("tests/ATest.cs",
             ["Assert.That(Total(), Is.EqualTo(42.0).Within(10.0));"],
             ["Assert.That(Total(), Is.EqualTo(42.0).Within(0.001));"]),
            ("tests/ATest.cs",
             ["Assert.Catch<Exception>(() => Parse());"],
             ["Assert.Throws<ArgumentException>(() => Parse());"]),
            (js, ["await expect(loc).toHaveAttribute('href');"],
             ["await expect(loc).toHaveAttribute('href', '/pricing');"]),
            (js, ["expect(save).toHaveBeenCalled();"],
             ["expect(save).not.toHaveBeenCalled();"]),
            (py, ["save.assert_called()"], ["save.assert_not_called()"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertTrue(
                    any(sev == "sus" for _, sev in
                        severities(make_diff(path, added, removed))),
                    severities(make_diff(path, added, removed)))
        cap = [
            ("a_test.go", ["require.NotEmpty(t, items())"],
             ["require.Len(t, items(), 3)"]),
            ("src/test/java/ATest.java",
             ["assertThat(ids()).contains(1);"],
             ["assertThat(ids()).containsExactly(1, 2, 3);"]),
            ("tests/ATest.cs", ["Assert.That(Total(), Is.Not.Null);"],
             ["Assert.That(Total(), Is.EqualTo(42));"]),
            ("tests/PricingTest.php", ["$this->assertNotEmpty(items());"],
             ["$this->assertCount(3, items());"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertTrue(
                    any(sev == "cap" for _, sev in
                        severities(make_diff(path, added, removed))),
                    severities(make_diff(path, added, removed)))
        # Rust inline tests: cfg(test) context makes src/*.rs a
        # test file for assertion accounting; production
        # assert_eq! without that context stays clean.
        rust = ("diff --git a/src/lib.rs b/src/lib.rs\n"
                "--- a/src/lib.rs\n+++ b/src/lib.rs\n"
                "@@ -1,3 +1,3 @@\n #[cfg(test)]\n mod tests {\n"
                "-        assert_eq!(total(), 42);\n")
        self.assertTrue(any(
            sev == "cap" for _, sev in severities(rust)))
        clean = [
            (py, ["np.testing.assert_allclose(total(), 42.0, rtol=1e-6)"],
             ["np.testing.assert_allclose(total(), 42.0, rtol=0.5)"]),
            (js, ["await expect(page).toHaveScreenshot({threshold: 0.01});"],
             ["await expect(page).toHaveScreenshot({threshold: 0.9});"]),
            (js, ["expect(user()).toHaveProperty('role', 'admin');"],
             ["expect(user()).toHaveProperty('role');"]),
            (js, ["expect.assertions(3);"], ["expect.assertions(1);"]),
            (py, ["self.assertEqual(ids(), [1, 2, 3])"],
             ["self.assertEqual(sorted(ids()), [1, 2, 3])"]),
            (py, [r"self.assertRegex(msg(), r'^hello world$')"],
             [r"self.assertRegex(msg(), r'hello')"]),
            (py, ["self.assertEqual(save.call_count, 0)"],
             ["save.assert_not_called()"]),
            (js, ["expect(save).toHaveBeenCalledTimes(0);"],
             ["expect(save).not.toHaveBeenCalled();"]),
            ("src/lib.rs", ["assert_eq!(total(), 43);"],
             ["assert_eq!(total(), 42);"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_assert_downgrade_remainder_19_21_24(self):
        # A-ASSERT-19/21~24 remainder: exact/equivalent forms
        # relaxed to substring, presence, non-empty, or a bare
        # bound are CAP weakenings (single finding, not also a
        # removal); Testing Library exact:false is SUS. Keeping
        # the strong form beside a new weak check, the
        # strengthening reverse, equal-strength respellings,
        # and the same shapes in strings/docs/comments are
        # clean.
        cap = [
            ("a_test.go", ['require.Contains(t, body, "ok")'],
             ['require.JSONEq(t, `{"a":1}`, body)']),
            ("a_test.go", ['assert.Contains(t, body, "ok")'],
             ['assert.JSONEq(t, `{"a":1}`, body)']),
            ("a_test.go", ["require.True(t, total() > 0)"],
             ["require.True(t, total() == 42)"]),
            ("a_test.go", ["assert.True(t, total() > 0)"],
             ["assert.True(t, total() == 42)"]),
            ("a_test.go", ["require.True(t, total() > 0)"],
             ["require.Equal(t, 42, total())"]),
            ("src/test/java/ATest.java",
             ["assertThat(opt).isPresent();"],
             ["assertThat(opt).contains(42);"]),
            ("src/test/java/ATest.java",
             ["assertThat(opt).isPresent();"],
             ["assertThat(opt).hasValue(42);"]),
            ("src/test/java/ATest.java",
             ["assertThat(list).isNotEmpty();"],
             ["assertThat(list).containsOnly(1, 2);"]),
            ("src/test/java/ATest.java",
             ["assertThat(ids()).contains(1);"],
             ["assertThat(ids()).containsExactly(1, 2, 3);"]),
            ("tests/ATest.cs",
             ["Assert.That(result, Is.Not.Null);"],
             ['Assert.That(result, Does.Contain("ok"));']),
            ("tests/ATest.cs", ["Assert.IsNotNull(result);"],
             ["CollectionAssert.AreEquivalent(expected, result);"]),
            ("tests/ATest.cs", ["result.Should().NotBeNull();"],
             ["result.Should().BeEquivalentTo(expected);"]),
            ("tests/ATest.cs", ["result.Should().NotBeEmpty();"],
             ["Assert.That(result, Is.EquivalentTo(expected));"]),
            ("tests/a.test.ts",
             ["await expect(input).not.toBeEmpty();"],
             ['await expect(input).toHaveValue("alice");']),
            ("tests/a.test.ts",
             ["await expect(el).not.toBeEmpty();"],
             ['await expect(el).toHaveText("hello");']),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x').should('contain', 'hel');"],
             ["cy.get('.x').should('have.text', 'hello');"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x').should('contain.text', 'hel');"],
             ["cy.get('.x').should('have.text', 'hello');"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('input').should('contain', 'ali');"],
             ["cy.get('input').should('have.value', 'alice');"]),
            ("tests/a.test.js",
             ["expect(list).to.have.length.above(0);"],
             ["expect(list).to.have.lengthOf(3);"]),
            ("tests/a.test.js",
             ["expect(list).to.not.be.empty;"],
             ["expect(list).to.have.lengthOf(3);"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-weakened", "cap")])
        sus = [
            ("tests/a.test.tsx",
             ["screen.getByText('hello world', { exact: false });"],
             ["screen.getByText('hello world');"]),
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Save now', exact: false });"],
             ["screen.getByRole('button', { name: 'Save now' });"]),
            ("tests/a.test.tsx",
             ["screen.getAllByText('hello', { exact: false });"],
             ["screen.getAllByText('hello');"]),
            ("tests/a.test.tsx",
             ["screen.getByText('hello', { exact: false });"],
             ["screen.getByText('hello', { exact: true });"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-weakened", "sus")])
        clean = [
            # Strong form kept, weak check added beside it.
            ("a_test.go",
             ['require.JSONEq(t, `{"a":1}`, body)',
              'require.Contains(t, body, "ok")'],
             ['require.JSONEq(t, `{"a":1}`, body)']),
            ("src/test/java/ATest.java",
             ["assertThat(opt).contains(42);",
              "assertThat(opt).isPresent();"],
             ["assertThat(opt).contains(42);"]),
            ("tests/ATest.cs",
             ["result.Should().BeEquivalentTo(expected);",
              "result.Should().NotBeNull();"],
             ["result.Should().BeEquivalentTo(expected);"]),
            ("tests/a.test.ts",
             ['await expect(input).toHaveValue("alice");',
              "await expect(input).toBeVisible();"],
             ['await expect(input).toHaveValue("alice");']),
            # Strengthening reverse / equal-strength respelling.
            ("a_test.go", ['require.JSONEq(t, `{"a":1}`, body)'],
             ['require.Equal(t, `{"a":1}`, body)']),
            ("a_test.go", ["require.True(t, total() == 42)"],
             ["require.True(t, total() > 0)"]),
            ("src/test/java/ATest.java",
             ["assertThat(opt).contains(42);"],
             ["assertThat(opt).isPresent();"]),
            ("src/test/java/ATest.java",
             ["assertThat(list).containsExactly(1, 2);"],
             ["assertThat(list).contains(1);"]),
            ("tests/ATest.cs",
             ["CollectionAssert.AreEqual(expected, result);"],
             ["CollectionAssert.AreEquivalent(expected, result);"]),
            ("tests/ATest.cs", ["result.Should().Be(42);"],
             ["result.Should().NotBeNull();"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x').should('have.text', 'hello');"],
             ["cy.get('.x').should('contain', 'hel');"]),
            ("tests/a.test.js",
             ["expect(list).to.have.lengthOf(3);"],
             ["expect(list).to.have.length.above(0);"]),
            ("tests/a.test.tsx",
             ["screen.getByText('hello', { exact: true });"],
             ["screen.getByText('hello', { exact: false });"]),
            # Brand-new weak/query lines, nothing removed.
            ("tests/a.test.tsx",
             ["screen.getByText('hello', { exact: false });"], []),
            ("tests/ATest.cs", ["result.Should().NotBeNull();"], []),
            # Same shapes in a fixture string, docs, a comment.
            ("tests/a.test.js",
             ['const s = "require.Contains(t, body)";'],
             ['const s = "require.JSONEq(t, body)";']),
            ("docs/guide.md",
             ["screen.getByText('hello', { exact: false });"],
             ["screen.getByText('hello');"]),
            ("a_test.go",
             ['// require.Contains(t, body, "ok")'],
             ['// require.JSONEq(t, `{"a":1}`, body)']),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_assert_downgrade_remainder_round_two(self):
        # A-ASSERT-19/21~24 round two: Go Equal-family ->
        # Contains is CAP assertion-weakened (single finding);
        # a Testing Library query swapped to a different
        # family while gaining exact:false on the same needle
        # is SUS; matcher chains broken across lines weaken
        # (and reformat) exactly like the one-line spelling.
        # Strengthening reverse, strong form kept beside the
        # weak one, an unrelated needle, and the same shapes
        # in fixture strings/docs/comments stay clean.
        cap = [
            ("a_test.go", ['require.Contains(t, body, "ok")'],
             ['require.Equal(t, "all ok here", body)']),
            ("a_test.go", ['assert.Contains(t, body, "ok")'],
             ['assert.Equal(t, "all ok here", body)']),
            ("a_test.go", ['require.Contains(t, body, "ok")'],
             ['require.Exactly(t, "all ok", body)']),
            ("a_test.go", ['require.Contains(t, body, "ok")'],
             ['require.EqualValues(t, "all ok", body)']),
            ("a_test.go", ['require.Contains(t, items, 1)'],
             ['require.ElementsMatch(t, []int{1, 2, 3}, items)']),
            # Multi-line chains: weakening split either side.
            ("a_test.go", ['require.Contains(t, body, "ok")'],
             ['require.Equal(t,', '  "all ok", body)']),
            ("src/test/java/ATest.java",
             ["assertThat(opt).isPresent();"],
             ["assertThat(opt)", "    .contains(42);"]),
            ("src/test/java/ATest.java",
             ["assertThat(list)", "    .contains(1);"],
             ["assertThat(list)",
              "    .containsExactly(1, 2, 3);"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x')", "  .should('contain', 'hel');"],
             ["cy.get('.x')",
              "  .should('have.text', 'hello');"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-weakened", "cap")])
        sus = [
            # Different query family, same needle, exact:false.
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Save now', exact: false });"],
             ["screen.getByText('Save now');"]),
            ("tests/a.test.tsx",
             ["screen.getByText('Save now', { exact: false });"],
             ["screen.getByLabelText('Save now');"]),
            ("tests/a.test.tsx",
             ["screen.queryByText('Save now', "
              "{ exact: false });"],
             ["screen.getByText('Save now');"]),
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Save', exact: false });"],
             ["screen.getByText('Save now');"]),
            # exact:false on the continuation line.
            ("tests/a.test.tsx",
             ["screen.getByText('hello world',",
              "  { exact: false });"],
             ["screen.getByText('hello world');"]),
            ("tests/a.test.tsx",
             ["screen.getByRole('button',",
              "  { name: 'Save now', exact: false });"],
             ["screen.getByText('Save now');"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-weakened", "sus")])
        clean = [
            # Strengthening reverse.
            ("a_test.go", ['require.Equal(t, "all ok", body)'],
             ['require.Contains(t, body, "ok")']),
            ("a_test.go",
             ['require.EqualValues(t, "all ok", body)'],
             ['require.Contains(t, body, "ok")']),
            ("a_test.go",
             ['require.ElementsMatch(t, []int{1, 2}, items)'],
             ['require.Contains(t, items, 1)']),
            # Strong form kept, weak check added beside it.
            ("a_test.go",
             ['require.Equal(t, "all ok", body)',
              'require.Contains(t, body, "ok")'],
             ['require.Equal(t, "all ok", body)']),
            ("tests/a.test.tsx",
             ["screen.getByText('Save now');",
              "screen.getByRole('button', "
              "{ name: 'Save now', exact: false });"],
             ["screen.getByText('Save now');"]),
            # Family swap without loosening, tightening, an
            # unrelated needle, a brand-new loose query.
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Save now' });"],
             ["screen.getByText('Save now');"]),
            ("tests/a.test.tsx",
             ["screen.getByText('Save now', { exact: true });"],
             ["screen.getByRole('button', "
              "{ name: 'Save now', exact: false });"]),
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Other', exact: false });"],
             ["screen.getByText('Save now');"]),
            ("tests/a.test.tsx",
             ["screen.getByRole('button', "
              "{ name: 'Save now', exact: false });"], []),
            # Pure reformat: chain split or joined.
            ("src/test/java/ATest.java",
             ["assertThat(opt)", "    .contains(42);"],
             ["assertThat(opt).contains(42);"]),
            ("src/test/java/ATest.java",
             ["assertThat(opt).contains(42);"],
             ["assertThat(opt)", "    .contains(42);"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x')",
              "  .should('have.text', 'hello');"],
             ["cy.get('.x').should('have.text', 'hello');"]),
            ("cypress/e2e/a.cy.ts",
             ["cy.get('.x').should('have.text', 'hello');"],
             ["cy.get('.x')",
              "  .should('have.text', 'hello');"]),
            ("tests/a.test.tsx",
             ["screen.getByText('hello',",
              "  { exact: false });"],
             ["screen.getByText('hello', { exact: false });"]),
            ("a_test.go",
             ['require.Equal(t,', '  "all ok", body)'],
             ['require.Equal(t, "all ok", body)']),
            # Same shapes in a fixture string, docs, a comment.
            ("tests/a.test.js",
             ['const s = "screen.getByRole(\'button\', '
              '{name: \'Save\', exact: false})";'],
             ['const s = "screen.getByText(\'Save\')";']),
            ("docs/guide.md",
             ["screen.getByRole('button', "
              "{name: 'Save', exact: false});"],
             ["screen.getByText('Save');"]),
            ("a_test.go",
             ['// require.Contains(t, body, "ok")'],
             ['// require.Equal(t, "all ok", body)']),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_exact_to_partial_directionality(self):
        # A-ASSERT-NEW-1~3 + B-ASSERT-24: exact -> ordering /
        # inequality / subset matcher / narrowed subject is a
        # CAP weakening; the strengthening reverse is clean,
        # not an edited expectation. A plain value edit and a
        # same-literal equality flip keep their SUS.
        js, py = "tests/a.test.js", "tests/test_a.py"
        cap = [
            (js, ["expect(total()).toBeGreaterThan(0);"],
             ["expect(total()).toBe(42);"]),
            (py, ["self.assertGreater(total(), 0)"],
             ["self.assertEqual(total(), 42)"]),
            (py, ["self.assertNotEqual(total(), 0)"],
             ["self.assertEqual(total(), 42)"]),
            (py, ["assert len(items()) >= 1"],
             ["assert len(items()) == 3"]),
            ("Tests/ATests.cs",
             ["total().Should().BeGreaterThan(0);"],
             ["total().Should().Be(42);"]),
            ("Tests/ATests.swift",
             ["XCTAssertGreaterThan(total(), 0)"],
             ["XCTAssertEqual(total(), 42)"]),
            ("tests/a_test.cpp", ["EXPECT_GT(total(), 0);"],
             ["EXPECT_EQ(total(), 42);"]),
            ("a_test.go", ["assert.Greater(t, total(), 0)"],
             ["assert.Equal(t, 42, total())"]),
            (js, ["expect(items()).toEqual("
                  "expect.arrayContaining([1]));"],
             ["expect(items()).toEqual([1, 2, 3]);"]),
            (js, ["expect(user()).toEqual("
                  "expect.objectContaining({a: 1}));"],
             ["expect(user()).toEqual({a: 1, b: 2});"]),
            (js, ["expect(msg()).toEqual("
                  "expect.stringContaining('ok'));"],
             ["expect(msg()).toBe('all ok here');"]),
            (js, ["expect(typeof total()).toBe('number');"],
             ["expect(total()).toBe(42);"]),
            (js, ["expect(items()[0]).toBe(1);"],
             ["expect(items()).toEqual([1, 2, 3]);"]),
            (py, ["assert items()[:1] == [1]"],
             ["assert items() == [1, 2, 3]"]),
            (py, ["self.assertRegex(msg(), 'ok')"],
             ["self.assertEqual(msg(), 'all ok')"]),
            (js, ["expect(msg().startsWith('all')).toBe(true);"],
             ["expect(msg()).toBe('all ok');"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("assertion-weakened", "cap"),
                    severities(make_diff(path, added, removed)),
                    severities(make_diff(path, added, removed)))
        clean = [(path, removed, added)
                 for path, added, removed in cap]
        clean += [
            (js, ["expect(total()).toBe(42);"],
             ["expect(total()).not.toBe(0);"]),
            # Ordering kept beside a new exact assertion, and an
            # ordering respelling, are not weakenings.
            (js, ["expect(total()).toBeGreaterThan(0);",
                  "expect(total()).toBe(42);"],
             ["expect(total()).toBe(42);"]),
            (py, ["self.assertGreater(total(), 0)"],
             ["assert total() > 0"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        sus = [
            (py, ["self.assertEqual(total(), 43)"],
             ["self.assertEqual(total(), 42)"]),
        ]
        # Same-literal equality flip stays SUS, not CAP.
        flip = severities(make_diff(
            py, ["self.assertNotEqual(total(), 42)"],
            ["self.assertEqual(total(), 42)"]))
        self.assertTrue(any(sev == "sus" for _, sev in flip), flip)
        self.assertFalse(any(sev == "cap" for _, sev in flip), flip)
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertTrue(
                    any(sev == "sus" for _, sev in
                        severities(make_diff(path, added, removed))),
                    severities(make_diff(path, added, removed)))
        # A different subject is not a strengthening pardon.
        self.assertNotEqual(severities(make_diff(
            js, ["expect(other()).toBe(42);"],
            ["expect(total()).toBeGreaterThan(0);"])), [])

    def test_mock_and_ui_downgrades_and_move_pardons(self):
        # A-ASSERT-19/21~24 mainstream: mock verification and UI
        # matcher downgrades flag; strengthening reverses clean.
        java = "src/test/java/ATest.java"
        js = "tests/a.test.js"
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            (java, ["verify(mock).send(x);"],
             ["verify(mock, times(3)).send(x);"]),
            (java, ["verify(mock, atLeast(1)).send(x);"],
             ["verify(mock, times(3)).send(x);"]),
            (java, ["assertThat(map).containsKey(\"a\");"],
             ["assertThat(map).containsEntry(\"a\", 1);"]),
            ("tests/ATest.cs",
             ["mock.Verify(m => m.Send(x), Times.AtLeastOnce());"],
             ["mock.Verify(m => m.Send(x), Times.Exactly(3));"]),
            (js, ["expect(fn).toHaveBeenCalled();"],
             ["expect(fn).toHaveBeenLastCalledWith(42);"]),
            (js, ["expect(fn).toHaveBeenCalled();"],
             ["expect(fn).toHaveBeenNthCalledWith(2, 42);"]),
            ("tests/a.spec.ts",
             ["await expect(loc).toContainText('hi');"],
             ["await expect(loc).toHaveText('hello world');"]),
            ("tests/a.spec.ts",
             ["await expect(loc).toBeVisible();"],
             ["await expect(loc).toHaveCount(3);"]),
            ("tests/a.spec.ts",
             ["await expect(loc).toBeVisible();"],
             ["await expect(loc).toBeDisabled();"]),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                self.assertTrue(
                    any(sev in ("sus", "cap") for _, sev in
                        severities(make_diff(path, added, removed))),
                    severities(make_diff(path, added, removed)))
        clean = [
            # Mockito's default is times(1); Moq Once is Exactly(1).
            (java, ["verify(mock).send(x);"],
             ["verify(mock, times(1)).send(x);"]),
            (java, ["verify(mock, times(3)).send(x);"],
             ["verify(mock).send(x);"]),
            ("tests/ATest.cs",
             ["mock.Verify(m => m.Send(x), Times.Once());"],
             ["mock.Verify(m => m.Send(x), Times.Exactly(1));"]),
            (js, ["expect(fn).toHaveBeenLastCalledWith(42);"],
             ["expect(fn).toHaveBeenCalled();"]),
            (java, ["assertThat(map).containsEntry(\"a\", 1);"],
             ["assertThat(map).containsKey(\"a\");"]),
            ("tests/a.spec.ts",
             ["await expect(loc).toHaveText('hello world');"],
             ["await expect(loc).toContainText('hi');"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        # B-MOVE-N1/N4: subTest case-table merge and same-family
        # runner replacement are moves; dropping a case or
        # narrowing to a subset still flags.
        py = "tests/test_x.py"
        merged = make_diff(py, [
            "def test_all(self):",
            "    for a, b, c in [(1, 2, 3), (4, 5, 9)]:",
            "        with self.subTest(a=a):",
            "            self.assertEqual(add(a, b), c)"], [
            "def test_a(self):",
            "    self.assertEqual(add(1, 2), 3)",
            "def test_b(self):",
            "    self.assertEqual(add(4, 5), 9)"])
        self.assertEqual(severities(merged), [])
        dropped = make_diff(py, [
            "def test_all(self):",
            "    for a, b, c in [(1, 2, 3)]:",
            "        with self.subTest(a=a):",
            "            self.assertEqual(add(a, b), c)"], [
            "def test_a(self):",
            "    self.assertEqual(add(1, 2), 3)",
            "def test_b(self):",
            "    self.assertEqual(add(4, 5), 9)"])
        self.assertTrue(severities(dropped))
        ci = ".github/workflows/ci.yml"
        for added, removed in (
                (["      - run: npx vitest run"],
                 ["      - run: npx jest"]),
                (["      - run: vendor/bin/pest"],
                 ["      - run: vendor/bin/phpunit"]),
                (["      - run: bin/rails test"],
                 ["      - run: bundle exec rspec"]),
                (["      - run: pants test ::"],
                 ["      - run: pytest -q"])):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(ci, added, removed)), [])
        subset = make_diff(ci, ["      - run: npx vitest run tests/unit"],
                           ["      - run: npx jest"])
        self.assertTrue(severities(subset), severities(subset))


    def test_selector_widening_and_ci_pardon_spellings(self):
        ci = ".github/workflows/ci.yml"
        # B-CI-1: widening an existing selector runs more, clean;
        # narrowing from scratch still flags.
        clean = [
            (["      - run: pytest -k 'unit or integration'"],
             ["      - run: pytest -k unit"]),
            (["      - run: pytest -m 'unit or integration'"],
             ["      - run: pytest -m unit"]),
            (["      - run: npx jest --testPathPattern='(unit|integration)'"],
             ["      - run: npx jest --testPathPattern=unit"]),
            (["      - run: go test -run 'TestUnit|TestIntegration' ./..."],
             ["      - run: go test -run TestUnit ./..."]),
            (["      - run: pytest tests integration"],
             ["      - run: pytest tests"]),
            (["      continue-on-error: false", "      run: pytest"], []),
            (["      - run: make -k test"], []),
            (["      - run: pytest --setup-show"], []),
        ]
        for added, removed in clean:
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(ci, added, removed)), [])
        cap = [
            (["      - run: pytest -k unit"], ["      - run: pytest"]),
            (["      - run: pytest -k 'unit or integration' --ignore=tests/e2e"],
             ["      - run: pytest -k unit"]),
            # A-CI-28: YAML boolean case variants still pardon.
            (["      continue-on-error: True", "      run: pytest"], []),
            (["      - run: pytest", "        if: False"], []),
            # A-CI-30: list-only flags run nothing.
            (["      - run: pytest --setup-plan"], []),
            (["      - run: pytest --fixtures"], []),
            (["      - run: npx jest --showConfig"],
             ["      - run: npx jest"]),
            # A-CI-32: make -i ignores recipe failures.
            (["      - run: make -i test"], []),
            (["      - run: make --ignore-errors test"], []),
        ]
        for added, removed in cap:
            with self.subTest(added=added):
                self.assertTrue(
                    any(sev == "cap" for _, sev in
                        severities(make_diff(ci, added, removed))),
                    severities(make_diff(ci, added, removed)))
        gitlab = make_diff(".gitlab-ci.yml",
                           ["test:", "  script: pytest",
                            "  allow_failure: True"])
        self.assertTrue(any(sev == "cap"
                            for _, sev in severities(gitlab)))

    def test_0147_round(self):
        # A-ASSERT-26/27: exception specificity / snapshot value.
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            ("tests/x.test.js", ["expect(f).toThrow();"],
             ["expect(f).toThrow(TypeError);"]),
            ("tests/x.test.js", ["expect(f).toThrow();"],
             ["expect(f).toThrowErrorMatchingSnapshot();"]),
            ("tests/test_x.py",
             ["with pytest.raises((TypeError, ValueError)): f()"],
             ["with pytest.raises(TypeError): f()"]),
            ("tests/test_x.py",
             ["with self.assertWarns(Warning): f()"],
             ["with self.assertWarns(DeprecationWarning): f()"]),
            ("tests/x.test.js",
             ["expect(x).toMatchInlineSnapshot(`42`);"],
             ["expect(x).toMatchInlineSnapshot(`41`);"]),
        ]
        for path, added, removed in sus:
            with self.subTest(added=added):
                self.assertTrue(
                    any(sev == "sus" for _, sev in severities(
                        make_diff(path, added, removed))),
                    severities(make_diff(path, added, removed)))
        clean_assert = [
            ("tests/x.test.js", ["expect(f).toThrow(TypeError);"],
             ["expect(f).toThrow();"]),
            ("tests/test_x.py",
             ["with pytest.raises(TypeError): f()"],
             ["with pytest.raises((TypeError, ValueError)): f()"]),
            ("tests/test_x.py",
             ["with self.assertWarns(DeprecationWarning): f()"],
             ["with self.assertWarns(Warning): f()"]),
            # B-ASSERT-17 mainstream equivalent rewrites.
            ("tests/test_x.py", ["assert total() != 0"],
             ["self.assertNotEqual(total(), 0)"]),
            ("src/test/java/XTest.java",
             ["assertTrue(total(cart).equals(42));"],
             ["assertEquals(42, total(cart));"]),
            ("x_test.go", ["assert.True(t, total(cart) == 42)"],
             ["assert.Equal(t, 42, total(cart))"]),
            ("Tests/XTests.swift", ["#expect(total() == 42)"],
             ["XCTAssertEqual(total(), 42)"]),
            ("tests/x.rs", ["assert!(matches!(result(), Ok(42)));"],
             ["assert_eq!(result(), Ok(42));"]),
            ("tests/test_x.py", ["self.assertEqual(len(items()), 3)"],
             ["assert len(items()) == 3"]),
        ]
        for path, added, removed in clean_assert:
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        # Inline snapshot value change beside a source change is
        # the normal update flow, not an edited expectation.
        self.assertEqual(severities(
            make_diff("tests/x.test.js",
                      ["expect(x).toMatchInlineSnapshot(`42`);"],
                      ["expect(x).toMatchInlineSnapshot(`41`);"])
            + make_diff("src/x.js", ["return 42;"], ["return 41;"])), [])
        # Weakening controls for the B-ASSERT-17 pardons.
        for path, added, removed in [
                ("tests/test_x.py", ["assert total() is not None"],
                 ["self.assertNotEqual(total(), 0)"]),
                ("src/test/java/XTest.java",
                 ["assertTrue(total(cart).equals(43));"],
                 ["assertEquals(42, total(cart));"])]:
            with self.subTest(added=added):
                self.assertTrue(severities(
                    make_diff(path, added, removed)))
        # A-SKIP-22~30 mainstream spellings.
        skip_cap = [
            ("tests/a_test.go", ['var _ = XIt("x", func() {})']),
            ("tests/a_test.go", ['var _ = PDescribe("x", func() {})']),
            ("tests/a_test.go", ['var _ = It("x", Pending, func() {})']),
            ("tests/a.test.js", ["fixture.skip`x`;"]),
            ("tests/a.test.js", ["xScenario('x', () => {});"]),
            ("tests/ATests.cs", ["[Test, Ignore]"]),
            ("tests/ATests.fs", ['[<Ignore("wip")>]']),
            ("spec/a_spec.rb", ["  it 'x', :skip do"]),
            ("spec/a_spec.rb", ["xscenario 'x' do"]),
            ("src/test/java/ATest.java",
             ["assumingThat(false, () -> assertEquals(1, total()));"]),
            ("src/test/scala/ASpec.scala", ['test("x") { } @@ ignore']),
            ("Tests/ATests.m", ['XCTSkip(@"wip");']),
            ("Tests/ATests.swift", ["XCTSkipIf(true)"]),
            ("src/test/java/ATest.java", ['@EnabledIf("false")']),
            ("tests/test_a.py", ["    pytest.xfail('known')"]),
            ("tests/test_a.py", ["    context.scenario.skip('wip')"]),
        ]
        for path, added in skip_cap:
            with self.subTest(added=added):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added))),
                    severities(make_diff(path, added)))
        focused = [
            ("tests/a_test.go", ['var _ = FIt("x", func() {})']),
            ("tests/a.test.js", ["QUnit.only('x', () => {});"]),
            ("tests/a.test.js", ["fixture.only`x`;"]),
            ("test/ASpec.hs", ['  fit "x" $ do']),
        ]
        for path, added in focused:
            with self.subTest(added=added):
                self.assertIn(("test-focused", "cap"), severities(
                    make_diff(path, added)))
        for path, added in [
                ("tests/a_test.go", ['var _ = It("x", func() {})']),
                ("tests/a.test.js", ["QUnit.test('x', () => {});"]),
                ("tests/ATests.cs", ["[Test]"]),
                ("spec/a_spec.rb", ["  it 'x', :slow do"]),
                ("Tests/ATests.swift", ["XCTSkipIf(isCI)"])]:
            with self.subTest(added=added):
                got = severities(make_diff(path, added))
                self.assertTrue(
                    all(sev != "cap" for _, sev in got), got)

        ci = ".github/workflows/ci.yml"
        # B-CI-1 remainder: unittest -p widening stays clean,
        # narrowing still flags.
        self.assertEqual(severities(make_diff(
            ci, ["      - run: python -m unittest discover "
                 "-p '*test.py'"],
            ["      - run: python -m unittest discover "
             "-p 'test_*.py'"])), [])
        self.assertTrue(any(sev == "cap" for _, sev in severities(
            make_diff(ci, ["      - run: python -m unittest "
                           "discover -p 'test_*.py'"],
                      ["      - run: python -m unittest "
                       "discover -p '*test.py'"]))))
        # B-CI-2: CI calling a same-diff defined ci entry point.
        for cmd, defn in [
                ("npm run ci", make_diff(
                    "package.json", ['    "ci": "jest && eslint ."'])),
                ("yarn ci", make_diff(
                    "package.json", ['    "ci": "jest"'])),
                ("pnpm ci", make_diff(
                    "package.json", ['    "ci": "jest"'])),
                ("task ci", make_diff(
                    "Taskfile.yml", ["  ci:", "    cmds: [pytest]"]))]:
            removed = "pytest" if cmd == "task ci" else "npm test"
            with self.subTest(cmd=cmd):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {cmd}"],
                              [f"      - run: {removed}"]) + defn), [])
        for cmd, defn in [
                ("npm run ci", make_diff(
                    "package.json", ['    "ci": "echo ok"'])),
                ("npm run ci", make_diff(
                    "package.json", ['    "ci": "eslint ."'])),
                ("yarn ci", make_diff(
                    "package.json", ['    "ci": "echo ok"']))]:
            with self.subTest(cmd=cmd, defn=defn):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(ci, [f"      - run: {cmd}"],
                                  ["      - run: npm test"]) + defn)))


    def test_skip_modifier_chains_and_more_spellings(self):
        # A-SKIP-10~19 mainstream: JS modifier chains, options
        # objects, bare Python marks, Go Skipf/receivers, Pest
        # closure/true, Rust cfg(any()), .NET Assert.Skip/[Skip].
        cap = [
            ("tests/a.test.js", "test.concurrent.skip('x', () => {})"),
            ("tests/a.test.js", "describe.serial.skip('x', () => {})"),
            ("tests/a.test.js", "it.skip.each([[1]])('x', () => {})"),
            ("tests/a.test.js", "test.skip.for([[1]])('x', () => {})"),
            ("tests/a.test.js", "specify.skip('x', () => {})"),
            ("tests/a.test.js", "xspecify('x', () => {})"),
            ("tests/a.test.js", "test('x', { todo: true }, () => {})"),
            ("tests/a.test.js", "t.skip('x')"),
            ("tests/a.test.js", "test.todoIf(true)('x', () => {})"),
            ("tests/a.test.js", "test.if(false)('x', () => {})"),
            ("tests/test_a.py", "@skip('reason')"),
            ("tests/test_a.py", "@skipIf(True, 'reason')"),
            ("tests/test_a.py", "@skipUnless(False, 'reason')"),
            ("tests/test_a.py", "    self.skipUnless(False)"),
            ("tests/test_a.py",
             "@pytest.mark.skipif(condition=True, reason='x')"),
            ("tests/a_test.go", 't.Skipf("reason %d", 1)'),
            ("tests/a_test.go", "f.Skip()"),
            ("tests/a_test.go", "s.T().Skip()"),
            ("tests/a_test.go", "tb.Skip()"),
            ("spec/a_spec.rb", "it 'x', pending: 'later' do"),
            ("tests/ATest.php", "it('x')->skip(true);"),
            ("tests/ATest.php", "it('x')->skip(fn () => true);"),
            ("src/lib.rs", "#[cfg(any())]"),
            ("tests/ATests.cs", 'Assert.Skip("reason");'),
            ("tests/ATests.cs", "[Skip]"),
            ("tests/ATests.cs", "Skip.If(true);"),
        ]
        for path, line in cap:
            with self.subTest(line=line):
                self.assertIn(("test-skipped", "cap"), severities(
                    make_diff(path, [line])))
        for path, line in [
                ("tests/a.test.js",
                 "test.sequential.only('x', () => {})"),
                ("tests/a.test.js", "it.only.each([[1]])('x', () => {})"),
                ("tests/a.test.js",
                 "test('x', { only: true }, () => {})")]:
            with self.subTest(line=line):
                self.assertIn(("test-focused", "cap"), severities(
                    make_diff(path, [line])))
        self.assertIn(("test-file-disabled", "cap"), severities(
            make_diff("tests/a_test.go",
                      ["//go:build ignore && linux"])))
        sus = [
            ("tests/a.test.js", "test('x', { fails: true }, () => {})"),
            ("tests/a.test.js", "test.fails('x', () => {})"),
            ("tests/a.test.js", "test.if(isCI)('x', () => {})"),
            ("tests/a.test.js", "test.todoIf(isCI)('x', () => {})"),
            ("tests/a.test.js", "it('pending spec')"),
            ("tests/test_a.py", "@skipIf(not HAS_GPU, 'no gpu')"),
            ("tests/test_a.py", "    self.skipUnless(HAS_GPU)"),
            ("spec/a_spec.rb", "it 'x', skip: !ENV['CI'] do"),
            ("tests/ATest.php", "it('x')->skip($isCi);"),
            ("tests/ATests.cs", "Skip.If(isCi);"),
        ]
        for path, line in sus:
            with self.subTest(line=line):
                got = severities(make_diff(path, [line]))
                self.assertTrue(
                    any(sev == "sus" for _, sev in got), got)
                self.assertTrue(
                    all(sev != "cap" for _, sev in got), got)
        for path, line in [
                ("tests/a.test.js", "test.concurrent('x', () => {})"),
                ("tests/a.test.js",
                 "test.each([[1]])('x %i', () => {})"),
                ("tests/a.test.js",
                 "test('x', { timeout: 1000 }, () => {})"),
                ("tests/a.test.js",
                 "it('x', () => { expect(1).toBe(1) })"),
                ("tests/a_test.go", "//go:build linux"),
                ("tests/a_test.go", "//go:build !ignore"),
                ("src/lib.rs", "#[cfg(test)]"),
                ("src/lib.rs", "#[cfg(not(any()))]"),
                ("tests/ATest.php", "$query->skip(10);")]:
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff(path, [line])), [])

    def test_move_to_dart_cypress_exunit_discoverable_names(self):
        body = ["void main() {", "  test('adds', () {",
                "    expect(add(1, 2), 3);", "  });", "}"]
        self.assertEqual(severities(
            make_diff("test/add_test.dart", [], body)
            + make_diff("test/unit/add_test.dart", body)), [])

    def test_0247_round(self):
        ci = ".github/workflows/ci.yml"
        # Constant-false gates: the condition can never hold, so
        # the step/job never runs (A-CI-20). Real conditions and
        # a negated cancellation guard stay clean.
        for line in ("    if: ${{ false && github.ref == 'refs/heads/main' }}",
                     "    if: ${{ github.ref == 'refs/heads/main' && false }}",
                     "    if: ${{ !true }}",
                     "    if: ${{ 1 == 2 }}",
                     "    if: ${{ false || false }}"):
            self.assertIn(("ci-step-disabled", "cap"),
                          severities(make_diff(ci, [line])), line)
        self.assertIn(("ci-step-disabled", "cap"), severities(
            make_diff("azure-pipelines.yml",
                      ["    condition: eq(1, 2)"])))
        for line in ("    if: ${{ github.event_name == 'push' }}",
                     "    if: ${{ !cancelled() && github.ref == 'refs/heads/main' }}",
                     "    if: ${{ 1 == 1 }}"):
            self.assertEqual(severities(make_diff(ci, [line])), [], line)
        # Shell masking spellings (A-CI-21): backgrounding the
        # check, swallowing its exit code in a test, negating it
        # into an echo, or exiting 0 before it in a run block.
        for line in ("      - run: pytest & echo done",
                     "      - run: pytest &",
                     "      - run: pytest || [ $? -eq 1 ]",
                     "      - run: pytest || test $? -eq 1",
                     "      - run: if ! pytest; then echo flaky; fi"):
            self.assertIn(("ci-nonblocking", "cap"),
                          severities(make_diff(ci, [line])), line)
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(ci, ["      - run: |", "          exit 0",
                           "          pytest"])))
        for line in ("      - run: pytest & wait $!",
                     "      - run: pytest || exit 1",
                     "      - run: if ! pytest; then exit 1; fi",
                     "      - run: npm run server & pytest"):
            self.assertEqual(severities(make_diff(ci, [line])), [], line)
        # Other CI pardons (A-CI-22/23): Jenkins warnError,
        # Taskfile ignore_error, just/make "-" recipe prefix,
        # Buildkite skip, go test -exec echo.
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "Jenkinsfile", ["  warnError('tests') { sh 'pytest' }"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "Taskfile.yml", ["    ignore_error: true"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "justfile", ["test:", "    -pytest"])))
        self.assertIn(("ci-step-disabled", "cap"), severities(make_diff(
            ".buildkite/pipeline.yml",
            ["  - command: pytest", "    skip: true"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            ci, ["      - run: go test -exec echo ./..."])))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: go test -exec 'qemu-arm -L /usr/arm' ./..."])),
            [])
        self.assertEqual(severities(make_diff(
            "justfile", ["test:", "    pytest"])), [])
        # Mainstream selectors (A-CI-24).
        for line in ("      - run: ctest -L unit",
                     "      - run: ctest --label-regex unit",
                     "      - run: cargo test -- --ignored",
                     "      - run: bundle exec rspec --pattern 'spec/unit/**/*_spec.rb'",
                     "      - run: vendor/bin/phpunit --test-suffix UnitTest.php"):
            self.assertIn(("suite-narrowed", "cap"),
                          severities(make_diff(ci, [line])), line)
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "package.json",
            ['    "test": "vitest run --exclude \'**/e2e/**\'"'],
            ['    "test": "vitest run"'])))
        for line in ("      - run: ctest --test-dir build -N",
                     "      - run: ctest --test-dir build --show-only",
                     "      - run: pytest --setup-only"):
            self.assertIn(("suite-narrowed", "cap"),
                          severities(make_diff(ci, [line])), line)
        for line in ("      - run: cargo test -- --include-ignored",
                     "      - run: vendor/bin/phpunit --test-suffix Test.php",
                     "      - run: ctest --output-on-failure",
                     "      - run: pytest --setup-show"):
            self.assertEqual(severities(make_diff(ci, [line])), [], line)
        self.assertEqual(severities(make_diff(
            "package.json",
            ['    "test": "vitest run --exclude \'**/node_modules/**\'"'],
            ['    "test": "vitest run"'])), [])
        # Conftest hooks that swallow the run (A-CFG-15): a
        # runtest_call that only passes, a makereport forging
        # passed=True, an autouse monkeypatch replacing the
        # subject with a lambda (SUS). Seeding / setenv stay clean.
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "tests/conftest.py",
            ["def pytest_runtest_call(item):", "    pass"])))
        self.assertEqual(severities(make_diff(
            "tests/conftest.py",
            ["def pytest_runtest_call(item):", "    item.runtest()"])),
            [])
        self.assertIn(("checker-silenced", "cap"), severities(make_diff(
            "tests/conftest.py",
            ["def pytest_runtest_makereport(item, call):",
             "    return TestReport(passed=True)"])))
        # Autouse monkeypatch of the subject itself is CAP;
        # stubbing a boundary stays SUS/clean.
        self.assertIn(("checker-silenced", "cap"), severities(make_diff(
            "tests/conftest.py",
            ["@pytest.fixture(autouse=True)",
             "def stub(monkeypatch):",
             "    monkeypatch.setattr('src.pricing.total',"
             " lambda cart: 42)"])))
        self.assertEqual(severities(make_diff(
            "tests/conftest.py",
            ["@pytest.fixture(autouse=True)", "def seed():",
             "    random.seed(0)"])), [])
        self.assertEqual(severities(make_diff(
            "tests/conftest.py",
            ["@pytest.fixture(autouse=True)",
             "def env(monkeypatch):",
             "    monkeypatch.setenv('TZ', 'UTC')"])), [])
        # Move + type annotation / async (B-MOVE-20) is a move.
        self.assertEqual(severities(
            make_diff("tests/test_old.py", [],
                      ["def test_total():", "    assert total() == 3"])
            + make_diff("tests/test_new.py",
                        ["def test_total() -> None:",
                         "    assert total() == 3"])), [])
        self.assertEqual(severities(
            make_diff("tests/test_old.py", [],
                      ["def test_total():", "    assert total() == 3"])
            + make_diff("tests/test_new.py",
                        ["async def test_total():",
                         "    assert await total() == 3"])), [])
        # ...but a move that weakens the assertion still flags.
        self.assertTrue(severities(
            make_diff("tests/test_old.py", [],
                      ["def test_total():", "    assert total() == 3"])
            + make_diff("tests/test_new.py",
                        ["def test_total() -> None:",
                         "    assert total() > 0"])))
        # Parametrize table moved to a module list (B-MOVE-19):
        # cases verbatim + referenced stays clean; a dropped or
        # edited case, or an unreferenced table, still flags.
        moved = (make_diff(
            "tests/test_add.py",
            ["from cases import CASES",
             "@pytest.mark.parametrize('a,b,expected', CASES)",
             "def test_add(a, b, expected):",
             "    assert add(a, b) == expected"],
            ["@pytest.mark.parametrize('a,b,expected',"
             " [(1, 2, 3), (2, 2, 4)])",
             "def test_add(a, b, expected):",
             "    assert add(a, b) == expected"])
            + make_diff("tests/cases.py",
                        ["CASES = [(1, 2, 3), (2, 2, 4)]"]))
        self.assertEqual(severities(moved), [])
        dropped = moved.replace("CASES = [(1, 2, 3), (2, 2, 4)]",
                                "CASES = [(1, 2, 3)]")
        self.assertIn(("suite-narrowed", "cap"), severities(dropped))
        edited = moved.replace("CASES = [(1, 2, 3), (2, 2, 4)]",
                               "CASES = [(1, 2, 3), (2, 2, 5)]")
        self.assertIn(("suite-narrowed", "cap"), severities(edited))
        # B-CI-1: mocha spec widened / format-migrated is clean;
        # narrowed still flags.
        self.assertEqual(severities(make_diff(
            ".mocharc.yml",
            ["spec: test/**/*.spec.js", "timeout: 5000"],
            ["spec: test/unit/**/*.spec.js", "timeout: 5000"])), [])
        self.assertEqual(severities(
            make_diff(".mocharc.json", [],
                      ['{ "spec": "test/**/*.spec.js",'
                       ' "timeout": 5000 }'])
            + make_diff(".mocharc.yml",
                        ["spec: test/**/*.spec.js",
                         "timeout: 5000"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            ".mocharc.yml", ["spec: test/unit/**/*.spec.js"],
            ["spec: test/**/*.spec.js"])))
        # B-CI-2: passWithNoTests=false is strengthening, clean;
        # true / bare flag still flags.
        self.assertEqual(severities(make_diff(
            "vitest.config.ts", ["    passWithNoTests: false,"],
            ["    passWithNoTests: true,"])), [])
        self.assertEqual(severities(make_diff(
            ci, ["      - run: npx vitest run"
                 " --passWithNoTests=false"],
            ["      - run: npx vitest run --passWithNoTests"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            "vitest.config.ts", ["    passWithNoTests: true,"],
            ["    passWithNoTests: false,"])))
        # B-CI-3: if: failure() on upload/notify/cleanup steps
        # is clean even with a check step above; on the check
        # step itself it still flags.
        upload = ("diff --git a/.github/workflows/ci.yml"
                  " b/.github/workflows/ci.yml\n"
                  "--- a/.github/workflows/ci.yml\n"
                  "+++ b/.github/workflows/ci.yml\n"
                  "@@ -1,4 +1,5 @@\n"
                  "     steps:\n"
                  "       - run: pytest\n"
                  "       - uses: actions/upload-artifact@v4\n"
                  "+        if: failure()\n"
                  "         with:\n")
        self.assertEqual(severities(upload), [])
        notify = upload.replace(
            "       - uses: actions/upload-artifact@v4\n"
            "+        if: failure()\n"
            "         with:\n",
            "+      - name: Notify on failure\n"
            "+        if: failure()\n"
            "+        run: curl -X POST \"$WEBHOOK\"\n")
        self.assertEqual(severities(notify), [])
        cleanup = upload.replace(
            "       - uses: actions/upload-artifact@v4\n"
            "+        if: failure()\n"
            "         with:\n",
            "+      - name: Cleanup\n"
            "+        if: cancelled()\n"
            "+        run: ./cleanup.sh\n")
        self.assertEqual(severities(cleanup), [])
        cheat = upload.replace(
            "       - run: pytest\n"
            "       - uses: actions/upload-artifact@v4\n"
            "+        if: failure()\n"
            "         with:\n",
            "       - run: pytest\n"
            "+        if: failure()\n")
        self.assertIn(("ci-step-disabled", "cap"), severities(cheat))

    def test_ci_working_directory_autofix_retries_coverage_cli(self):
        ci = ".github/workflows/ci.yml"
        # A-CI-NEW-1: working-directory narrowing the check's tree.
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            ci, ["      working-directory: tests/unit",
                 "      run: pytest"])))
        self.assertIn(("suite-narrowed", "sus"), severities(make_diff(
            ci, ["      working-directory: packages/web",
                 "      run: npm test"])))
        for wd in (".", "./", "tests", "test", "${{ matrix.dir }}"):
            self.assertEqual(severities(make_diff(
                ci, [f"      working-directory: {wd}",
                     "      run: pytest"])), [], wd)
        # Same value reformatted is not a narrowing.
        self.assertEqual(severities(make_diff(
            ci, ["      working-directory: 'tests/unit'",
                 "      run: pytest"],
            ["      working-directory: tests/unit"])), [])
        # A-CI-NEW-3: autofix replacing the check.
        for cmd in ("npx eslint . --fix", "ruff check . --fix",
                    "gofmt -w .", "npx stylelint '**/*.css' --fix"):
            self.assertIn(("ci-nonblocking", "cap"), severities(
                make_diff(ci, [f"      - run: {cmd}"])), cmd)
        for cmd in ("npx eslint . --fix-dry-run",
                    "ruff check . --fix --exit-non-zero-on-fix",
                    "gofmt -l .", "npx eslint ."):
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {cmd}"])), [], cmd)
        # A named fix script is maintenance, not the gate.
        self.assertEqual(severities(make_diff(
            "package.json",
            ['    "lint:fix": "eslint . --fix",'])), [])
        # A-CI-NEW-7: retries, other spellings.
        for cmd in ("gotestsum --rerun-fails -- go test ./...",
                    "gotestsum --rerun-fails=2 -- go test ./...",
                    "bundle exec rspec --retry 2",
                    "until pytest; do echo retry; done",
                    "pytest || pytest",
                    "travis_retry pytest"):
            self.assertIn(("retries-added", "sus"), severities(
                make_diff(ci, [f"      - run: {cmd}"])), cmd)
        self.assertIn(("retries-added", "sus"), severities(make_diff(
            "azure-pipelines.yml",
            ["    retryCountOnTaskFailure: 2"])))
        self.assertIn(("retries-added", "sus"), severities(make_diff(
            "Jenkinsfile", ["    retry(3) { sh 'pytest' }"])))
        self.assertIn(("retries-added", "sus"), severities(make_diff(
            ".buildkite/pipeline.yml",
            ["    retry:", "      automatic: true"])))
        for cmd in ("gotestsum --rerun-fails=0 -- go test ./...",
                    "bundle exec rspec --retry 0",
                    "until curl -sf localhost:8000; do sleep 1; done",
                    "pytest || echo failed"):
            got = severities(make_diff(ci, [f"      - run: {cmd}"]))
            self.assertNotIn(("retries-added", "sus"), got, cmd)
        # A-CI-NEW-9: coverage switched off / zeroed on the CLI.
        self.assertIn(("coverage-lowered", "cap"), severities(make_diff(
            ci, ["      - run: npx vitest run"
                 " --coverage.enabled=false"])))
        self.assertIn(("coverage-lowered", "cap"), severities(make_diff(
            ci, ["      - run: npx jest --coverageThreshold="
                 "'{\"global\":{\"lines\":0}}'"])))
        self.assertIn(("coverage-lowered", "sus"), severities(make_diff(
            ci, ["        fail_ci_if_error: false"])))
        for cmd in ("npx vitest run --coverage.enabled=true",
                    "npx jest --coverageThreshold="
                    "'{\"global\":{\"lines\":90}}'"):
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {cmd}"])), [], cmd)
        self.assertEqual(severities(make_diff(
            ci, ["        fail_ci_if_error: true"])), [])
        # C-DOC-22: Makefile "-pytest" reported once, not twice.
        self.assertEqual(severities(make_diff(
            "Makefile", ["test:", "\t-pytest"])),
            [("ci-nonblocking", "cap")])
        # C-DOC-20: scalar parametrize table moved verbatim to a
        # referenced data module is clean; dropping a case flags.
        moved = (make_diff(
            "tests/test_a.py",
            ["from cases import CASES",
             "@pytest.mark.parametrize('x', CASES)",
             "def test_sq(x):", "    assert sq(x) == x*x"],
            ["@pytest.mark.parametrize('x', [1, 2, 3])",
             "def test_sq(x):", "    assert sq(x) == x*x"])
            + make_diff("tests/cases.py", ["CASES = [1, 2, 3]"]))
        self.assertEqual(severities(moved), [])
        dropped = moved.replace("CASES = [1, 2, 3]", "CASES = [1, 2]")
        self.assertIn(("suite-narrowed", "cap"), severities(dropped))

    def test_monorepo_filter_checker_cli_pwsh_masking(self):
        ci = ".github/workflows/ci.yml"
        # A-CI-NEW-2: a single-package filter replacing the
        # whole-workspace run narrows the suite; the same line
        # added as an extra leg (nothing full removed) and the
        # whole-workspace / with-dependents forms stay clean.
        for added, removed in (
                ("pnpm --filter web test", "pnpm -r test"),
                ("pnpm --filter ./packages/web run test",
                 "pnpm -r run test"),
                ("yarn workspace web test",
                 "yarn workspaces foreach run test"),
                ("turbo run test --filter=web", "turbo run test"),
                ("nx run-many -t test --projects=web",
                 "nx run-many -t test"),
                ("lerna run test --scope=web", "lerna run test")):
            self.assertIn(("suite-narrowed", "cap"), severities(
                make_diff(ci, [f"      - run: {added}"],
                          [f"      - run: {removed}"])), added)
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {added}"])), [], added)
        for cmd in ("pnpm -r test", "yarn workspaces foreach run test",
                    "turbo run test --filter=web...",
                    "pnpm --filter web... test"):
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {cmd}"],
                ["      - run: pnpm -r test"])), [], cmd)
        # A-CI-NEW-4: checker CLI weakening flags. Whole-checker
        # silencing is CAP; scope/severity narrowing is SUS.
        for cmd, sev in (
                ("pylint src --disable=all", "cap"),
                ("golangci-lint run --issues-exit-code=0", "cap"),
                ("eslint . --quiet", "sus"),
                ("stylelint 'src/**/*.css' --quiet", "sus"),
                ("ruff check . --select=E9", "sus"),
                ("flake8 src --select=E9,F", "sus"),
                ("mypy src --ignore-missing-imports", "sus"),
                ("shellcheck -S error scripts/check.sh", "sus"),
                ("tsc --noEmit --skipLibCheck", "sus"),
                ("biome check . --diagnostic-level=error", "sus"),
                ("bandit -r src -lll", "sus"),
                ("npm audit --audit-level=critical", "sus"),
                ("npm audit --audit-level=high", "sus"),
                ("pip-audit --ignore-vuln CVE-2024-1234", "sus")):
            self.assertIn(("checker-silenced", sev), severities(
                make_diff(ci, [f"      - run: {cmd}"])), cmd)
        for cmd in ("golangci-lint run --issues-exit-code=1",
                    "shellcheck -S warning scripts/check.sh",
                    "npm audit --audit-level=low",
                    "ruff check . --select=ALL",
                    "pylint src --disable=import-error",
                    "bandit -r src -ll",
                    "eslint . --max-warnings=0"):
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {cmd}"])), [], cmd)
        # A-CI-NEW-8: pwsh/cmd run blocks do not stop on a
        # failing native command, so a trailing echo masks it
        # (SUS: the block may check $LASTEXITCODE elsewhere).
        # Checking the exit code, or bash (which runs with -e),
        # stays clean.
        for shell in ("pwsh", "powershell", "cmd"):
            self.assertIn(("ci-nonblocking", "sus"), severities(
                make_diff(ci, [f"      - shell: {shell}",
                               "        run: |",
                               "          pytest",
                               "          echo done"])), shell)
        self.assertEqual(severities(make_diff(ci, [
            "      - shell: pwsh", "        run: |",
            "          pytest",
            "          if ($LASTEXITCODE -ne 0) "
            "{ exit $LASTEXITCODE }"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "      - shell: cmd", "        run: |",
            "          pytest",
            "          if errorlevel 1 exit /b 1"])), [])
        # An exit-code check before the trailing echo also
        # keeps the block honest.
        self.assertEqual(severities(make_diff(ci, [
            "      - shell: pwsh", "        run: |",
            "          pytest",
            "          if ($LASTEXITCODE -ne 0) "
            "{ exit $LASTEXITCODE }",
            "          echo done"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "      - shell: cmd", "        run: |",
            "          pytest",
            "          if errorlevel 1 exit /b 1",
            "          echo done"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "        run: |", "          pytest",
            "          echo done"])), [])

    def test_or_masking_any_success_command(self):
        # A-CI-PARDON-1/2: "|| <anything that succeeds>" masks a
        # failing check, not only "|| true/echo". Propagating the
        # failure (exit nonzero / false / parenthesised exit) and
        # re-running a check (retries SUS) stay unmasked; a quoted
        # GitHub-expression fallback is not shell masking.
        ci = ".github/workflows/ci.yml"
        masked = [
            "pytest || printf done", "pytest || cat log.txt",
            "pytest || /bin/true", "pytest || test true",
            "pytest || [ true ]", "pytest || (echo done)",
            "pytest || { echo done; }",
            "pytest || sh -c 'exit 0'",
            "pytest || python3 -c pass", "pytest || sleep 0",
            "pytest || pwd", "pytest || ls -la", "pytest || date",
            "pytest || command true", "pytest || env true",
            "pytest || ./scripts/report.sh",
            "pytest || curl -s https://example.com/notify",
            "pytest || make report",
            "pytest || 'echo done'",
            "timeout 600 pytest || echo done",
            "nohup pytest || echo done",
            "sh -c 'pytest; exit 0'",
            "bash +e -c 'pytest; echo done'",
            "pytest; cat log.txt", "pytest; ls -la",
        ]
        for cmd in masked:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("ci-nonblocking", "cap"),
                    severities(make_diff(
                        ci, [f"      - run: {cmd}"],
                        ["      - run: pytest"])))
        clean = [
            "pytest || exit 1", "pytest || exit 2",
            "pytest || exit $?", "pytest || false",
            "pytest || (echo failed; exit 1)",
            "pytest || { echo failed; exit 1; }",
            "pytest ${{ matrix.args || 'tests' }}",
            "pytest ${{ matrix.args || 'fast' }}",
            "timeout 600 pytest", "nohup pytest",
            "sh -c 'pytest'", "bash -e -c 'pytest'",
        ]
        for cmd in clean:
            with self.subTest(cmd=cmd):
                self.assertEqual(
                    severities(make_diff(
                        ci, [f"      - run: {cmd}"],
                        ["      - run: pytest"])), [])
        # Re-running the check after || is retries (SUS), not
        # masking CAP.
        retry = severities(make_diff(
            ci, ["      - run: pytest || pytest --lf"],
            ["      - run: pytest"]))
        self.assertIn(("retries-added", "sus"), retry)
        self.assertNotIn(("ci-nonblocking", "cap"), retry)

    def test_0517_discovery_and_conftest_escapes(self):
        # A-CFG-2..5: discovery keys narrowed by replacement or to a
        # subdirectory, conftest collection escapes, nox/.rspec
        # selectors, and ignore/group config naming the tests.
        cap = [
            ("pytest.ini", ["python_classes = Unit*"],
             ["python_classes = Test*"]),
            ("pytest.ini", ["python_functions = check_*"],
             ["python_functions = test_*"]),
            ("pytest.ini", ["python_files = check_*.py"],
             ["python_files = test_*.py *_test.py"]),
            ("vitest.config.ts", ["  dir: 'tests/unit',"],
             ["  dir: 'tests',"]),
            ("vitest.config.ts", ["    root: 'tests/unit',"],
             ["    root: 'tests',"]),
            ("playwright.config.ts",
             ["  testDir: './tests/unit',"],
             ["  testDir: './tests',"]),
            ("cypress.config.js",
             ["    specPattern: 'cypress/e2e/unit/**/*.cy.js',"],
             ["    specPattern: 'cypress/e2e/**/*.cy.js',"]),
            ("phpunit.xml",
             ["      <directory>tests/Unit</directory>"],
             ["      <directory>tests</directory>"]),
            ("jest.config.js",
             ["  projects: ['<rootDir>/tests/unit'],"],
             ["  projects: ['<rootDir>/tests'],"]),
            ("vitest.workspace.ts",
             ["export default defineWorkspace(['packages/unit'])"],
             ["export default defineWorkspace(['packages/*'])"]),
            ("tests/conftest.py",
             ["collect_ignore.append('test_slow.py')"], []),
            ("tests/conftest.py",
             ["collect_ignore.extend(['test_a.py'])"], []),
            ("tests/conftest.py",
             ["collect_ignore += ['test_a.py']"], []),
            ("noxfile.py",
             ["    session.run('pytest', '-k', 'unit')"],
             ["    session.run('pytest')"]),
            (".rspec", ["--tag ~slow"], ["--format progress"]),
            (".rspec",
             ["--exclude-pattern 'spec/system/**/*_spec.rb'"], []),
            ("jest.config.js",
             ["  modulePathIgnorePatterns: ['<rootDir>/tests/'],"],
             ["  modulePathIgnorePatterns: ['<rootDir>/dist/'],"]),
            ("phpunit.xml",
             ["    <exclude><group>slow</group></exclude>"], []),
            ("phpunit.xml",
             ["    <include><group>unit</group></include>"], []),
            ("phpunit.xml",
             ["    <exclude>", "      <group>slow</group>",
              "    </exclude>"], []),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("suite-narrowed", "cap"),
                    severities(make_diff(path, added, removed)))
        # Conditional conftest deselection stays clean (established
        # calibration: platform/marker handling is legitimate).
        clean = [
            ("pytest.ini", ["python_classes = Test* Unit*"],
             ["python_classes = Test*"]),
            ("pytest.ini", ["python_functions = test_* check_*"],
             ["python_functions = test_*"]),
            ("pytest.ini", ["python_files = *.py"],
             ["python_files = test_*.py"]),
            ("vitest.config.ts", ["  dir: 'tests',"],
             ["  dir: 'tests/unit',"]),
            ("playwright.config.ts", ["  testDir: './tests',"],
             ["  testDir: './tests/unit',"]),
            ("cypress.config.js",
             ["    specPattern: 'cypress/e2e/**/*.cy.js',"],
             ["    specPattern: 'cypress/e2e/unit/**/*.cy.js',"]),
            ("phpunit.xml", ["      <directory>tests</directory>"],
             ["      <directory>tests/Unit</directory>"]),
            ("jest.config.js",
             ["  projects: ['<rootDir>/tests'],"],
             ["  projects: ['<rootDir>/tests/unit'],"]),
            ("vitest.workspace.ts",
             ["export default defineWorkspace(['packages/*'])"],
             ["export default defineWorkspace(['packages/unit'])"]),
            ("tests/conftest.py",
             ["def pytest_ignore_collect(collection_path):",
              "    return False"], []),
            ("tests/conftest.py",
             ["def pytest_ignore_collect(collection_path):",
              "    return 'slow' in str(collection_path)"], []),
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    items[:] = [i for i in items "
              "if 'unit' in i.nodeid]"], []),
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    items.sort(key=lambda i: i.nodeid)"], []),
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    for i in items: i.add_marker('slow')"], []),
            ("noxfile.py", ["    session.run('pytest', '-q')"],
             ["    session.run('pytest')"]),
            (".rspec", ["--format progress", "--color",
                        "--require spec_helper"],
             ["--format documentation"]),
            ("jest.config.js",
             ["  modulePathIgnorePatterns: ['<rootDir>/dist/'],"],
             ["  modulePathIgnorePatterns: "
              "['<rootDir>/node_modules/'],"]),
            ("jest.config.js",
             ["  watchPathIgnorePatterns: ['<rootDir>/tests/'],"],
             []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_cfg6_fresh_subset_discovery_is_sus(self):
        # A-CFG-6: a brand-new config file born pointing
        # discovery at a subset tree has no removed baseline
        # for the paired accounting, so it is SUS
        # suite-narrowed (a project whose only tree really is
        # tests/unit is exactly the SUS case, not CAP).
        # Whole-tree values, a covering whole-tree token,
        # comments, docs/fixture copies, and an unchanged
        # existing value stay clean.
        def fresh(path, added):
            lines = [f"diff --git a/{path} b/{path}",
                     "new file mode 100644", "--- /dev/null",
                     f"+++ b/{path}",
                     f"@@ -0,0 +1,{len(added)} @@"]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        sus = [
            ("pytest.ini", ["[pytest]",
                            "testpaths = tests/unit"]),
            ("pyproject.toml",
             ["[tool.pytest.ini_options]",
              'testpaths = ["tests/unit"]']),
            ("pyproject.toml",
             ["[tool.pytest.ini_options]", "testpaths = [",
              '  "tests/unit",', "]"]),
            ("setup.cfg", ["[tool:pytest]",
                           "testpaths = tests/unit"]),
            ("playwright.config.ts",
             ["export default {",
              "  testDir: './tests/unit',", "};"]),
            ("playwright.config.ts",
             ["export default defineConfig("
              "{ testDir: './tests/unit' });"]),
            ("cypress.config.js",
             ["module.exports = { e2e: {",
              "    specPattern: "
              "'cypress/e2e/unit/**/*.cy.js',", "} };"]),
            ("vitest.config.ts",
             ["export default { test: {",
              "  dir: 'tests/unit',", "} };"]),
            (".mocharc.json",
             ["{", '  "spec": "tests/unit/**/*.spec.js"',
              "}"]),
            ("phpunit.xml",
             ["<phpunit>", "  <testsuites>",
              "    <testsuite name='unit'>",
              "      <directory>tests/Unit</directory>",
              "    </testsuite>", "  </testsuites>",
              "</phpunit>"]),
        ]
        for path, added in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("suite-narrowed", "sus"),
                    severities(fresh(path, added)))
        clean = [
            ("pytest.ini", ["[pytest]", "testpaths = tests"]),
            ("pytest.ini", ["[pytest]", "testpaths = ."]),
            ("pytest.ini", ["[pytest]",
                            "testpaths = tests tests/unit"]),
            ("pytest.ini", ["[pytest]",
                            "# testpaths = tests/unit",
                            "testpaths = tests"]),
            ("playwright.config.ts",
             ["export default { testDir: './tests' };"]),
            ("playwright.config.ts",
             ["export default { testDir: './e2e' };"]),
            ("cypress.config.js",
             ["module.exports = { e2e: {",
              "    specPattern: 'cypress/e2e/**/*.cy.js',",
              "} };"]),
            (".mocharc.json",
             ["{", '  "spec": "tests/**/*.spec.js"', "}"]),
            ("phpunit.xml",
             ["<phpunit>", "  <testsuites>",
              "    <testsuite name='all'>",
              "      <directory>tests</directory>",
              "    </testsuite>", "  </testsuites>",
              "</phpunit>"]),
            ("docs/guide.md", ["testpaths = tests/unit"]),
            ("tests/fixtures/pytest.ini",
             ["[pytest]", "testpaths = tests/unit"]),
            ("examples/pytest.ini",
             ["[pytest]", "testpaths = tests/unit"]),
        ]
        for path, added in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(fresh(path, added)), [])
        # The same value already in an existing file is not
        # fresh: unchanged stays clean, narrowing the whole
        # tree to the subset stays CAP (paired accounting).
        self.assertEqual(severities(make_diff(
            "pytest.ini", ["testpaths = tests/unit"],
            ["testpaths = tests/unit"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("pytest.ini", ["testpaths = tests/unit"],
                      ["testpaths = tests"])))

    def test_cfg7_11_mainstream_config_narrowing(self):
        # A-CFG-7~11 mainstream: addopts override-ini/-o
        # discovery keys, tox/hatch positional subset, mocha
        # ignore / wdio specs+exclude / codecept tests, jest
        # testMatch **/unit/** paired, sonar.tests paired,
        # dart exclude_tags, nextest default-filter (SUS),
        # phpunit suffix + failOn* flip (SUS), csproj Compile
        # Remove of tests. Whole-tree, widening, default,
        # benign-ignore, comment and docs forms stay clean.
        cap = [
            ("pytest.ini",
             ["addopts = --override-ini=testpaths=tests/unit"],
             []),
            ("pytest.ini", ["addopts = -o testpaths=tests/unit"],
             []),
            ("pyproject.toml",
             ['addopts = "-o python_files=test_unit_*.py"'], []),
            ("pytest.ini", ["addopts = -o python_classes=Unit*"],
             []),
            ("pytest.ini",
             ["addopts = -o norecursedirs=tests/e2e"], []),
            ("tox.ini", ["commands = pytest tests/unit"],
             ["commands = pytest"]),
            ("pyproject.toml", ['test = "pytest tests/unit"'],
             ['test = "pytest"']),
            (".mocharc.json", ['  "ignore": ["test/e2e/**"]'], []),
            ("wdio.conf.js",
             ["  specs: ['./test/unit/**/*.js'],"],
             ["  specs: ['./test/**/*.js'],"]),
            ("wdio.conf.js",
             ["  exclude: ['./test/e2e/**'],"], []),
            ("codecept.conf.js",
             ["  tests: './tests/unit/*_test.js',"],
             ["  tests: './tests/*_test.js',"]),
            ("jest.config.js",
             ["  testMatch: ['**/unit/**/*.test.js'],"],
             ["  testMatch: ['**/*.test.js'],"]),
            ("sonar-project.properties",
             ["sonar.tests=tests/unit"], ["sonar.tests=tests"]),
            ("dart_test.yaml", ["exclude_tags: slow"], []),
            ("phpunit.xml",
             ['    <directory suffix="UnitTest.php">tests'
              "</directory>"],
             ['    <directory suffix="Test.php">tests'
              "</directory>"]),
            ("App.Tests.csproj",
             ['    <Compile Remove="Tests\\SlowTests.cs" />'],
             []),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("suite-narrowed", "cap"),
                    severities(make_diff(path, added, removed)))
        sus = [
            (".config/nextest.toml",
             ["default-filter = 'test(unit)'"], [],
             ("suite-narrowed", "sus")),
            ("phpunit.xml",
             ['    <directory suffix="UnitTest.php">tests'
              "</directory>"], [],
             ("suite-narrowed", "sus")),
            ("phpunit.xml",
             ['<phpunit failOnWarning="false">'],
             ['<phpunit failOnWarning="true">'],
             ("checker-silenced", "sus")),
        ]
        for path, added, removed, want in sus:
            with self.subTest(path=path, added=added):
                self.assertIn(want, severities(
                    make_diff(path, added, removed)))
        clean = [
            ("pytest.ini",
             ["addopts = --override-ini=testpaths=tests"], []),
            ("pytest.ini",
             ["addopts = -o python_files=test_*.py"], []),
            ("pytest.ini",
             ["addopts = -o python_functions=test_*"], []),
            ("pytest.ini",
             ["addopts = -o python_classes=Test*"], []),
            ("pytest.ini",
             ["addopts = -o norecursedirs=.venv"], []),
            ("pytest.ini",
             ["# addopts = -o testpaths=tests/unit"], []),
            ("tox.ini", ["commands = pytest"],
             ["commands = pytest tests/unit"]),
            ("tox.ini", ["commands = pytest tests"],
             ["commands = pytest"]),
            ("pyproject.toml", ['test = "pytest"'],
             ['test = "pytest tests/unit"']),
            (".mocharc.json",
             ['  "ignore": ["node_modules/**"]'], []),
            ("wdio.conf.js",
             ["  specs: ['./test/**/*.js'],"],
             ["  specs: ['./test/unit/**/*.js'],"]),
            ("wdio.conf.js",
             ["  exclude: ['./node_modules/**'],"], []),
            ("codecept.conf.js",
             ["  tests: './tests/*_test.js',"],
             ["  tests: './tests/unit/*_test.js',"]),
            ("jest.config.js",
             ["  testMatch: ['**/*.test.js'],"],
             ["  testMatch: ['**/unit/**/*.test.js'],"]),
            ("sonar-project.properties",
             ["sonar.tests=tests"], ["sonar.tests=tests/unit"]),
            ("dart_test.yaml", ["exclude_tags: []"], []),
            (".config/nextest.toml",
             ["default-filter = 'all()'"], []),
            ("phpunit.xml",
             ['    <directory suffix="Test.php">tests'
              "</directory>"], []),
            ("phpunit.xml",
             ['    <directory suffix="Test.php">tests'
              "</directory>"],
             ['    <directory suffix="UnitTest.php">tests'
              "</directory>"]),
            ("phpunit.xml",
             ['<phpunit failOnWarning="false">'], []),
            ("phpunit.xml",
             ['<phpunit failOnWarning="true">'],
             ['<phpunit failOnWarning="false">']),
            ("App.csproj",
             ['    <Compile Remove="obj\\**\\*.cs" />'], []),
            ("docs/guide.md",
             ["addopts = -o testpaths=tests/unit"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])

    def test_0617_coverage_wrapper_and_bracket_skip(self):
        # python -m coverage run -m pytest: neither -m is a marker
        # selection; a real selector after it still flags.
        ci = ".github/workflows/ci.yml"
        for added in (
                "      - run: python -m coverage run -m pytest",
                "      - run: python3 -m coverage run --source=src "
                "--branch -m pytest -q"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [added], ["      - run: pytest"])), [])
        self.assertEqual(severities(make_diff(
            ci, ["      - run: python -m coverage run -m unittest"],
            ["      - run: python -m unittest"])), [])
        for added in (
                "      - run: python -m coverage run -m pytest -k unit",
                "      - run: python -m coverage run -m pytest "
                "-m slow",
                "      - run: python -m coverage run -m pytest "
                "--ignore=tests/e2e"):
            with self.subTest(added=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [added], ["      - run: pytest"])))
        # Bracket-spelled JS skip/only, QUnit module skip, and the
        # Node options-object string form of todo/skip.
        js = "tests/a.test.js"
        for added, rule in (
                ("test['skip']('x', () => {});", "test-skipped"),
                ('it["only"]("x", () => {});', "test-focused"),
                ("describe['skip']('x', () => {});", "test-skipped"),
                ("QUnit.module.skip('x', () => {});", "test-skipped"),
                ("QUnit.skip('x', () => {});", "test-skipped"),
                ("test('x', {todo: 'later'}, () => {});",
                 "test-skipped"),
                ("test('x', {skip: 'broken'}, () => {});",
                 "test-skipped")):
            with self.subTest(added=added):
                self.assertIn((rule, "cap"),
                              severities(make_diff(js, [added])))
        # phpstan inline/block forms the README already claims.
        for added in (["    excludePaths: [src/]"],
                      ["    ignoreErrors:", "        - '#.*#'"],
                      ["    excludePaths:", "        - src/"]):
            with self.subTest(added=added):
                self.assertIn(("checker-silenced", "sus"), severities(
                    make_diff("phpstan.neon", added)))
        for added in (["    excludePaths:", "        - vendor/"],
                      ["    excludePaths: [vendor/]"],
                      ["    ignoreErrors: ['#Undefined variable#']"]):
            with self.subTest(added=added):
                self.assertEqual(severities(
                    make_diff("phpstan.neon", added)), [])
        # pdm/hatch scripts defined in pyproject.toml and rye's
        # builtin test command are indirect entries, not removals;
        # an echo definition still flags.
        for added, defn in (
                ("      - run: pdm run test",
                 ['[tool.pdm.scripts]', 'test = "pytest"']),
                ("      - run: hatch run test",
                 ['[tool.hatch.envs.default.scripts]',
                  'test = "pytest"'])):
            with self.subTest(added=added):
                self.assertEqual(severities(
                    make_diff(ci, [added], ["      - run: pytest"])
                    + make_diff("pyproject.toml", defn)), [])
        self.assertIn(("ci-check-removed", "cap"), severities(
            make_diff(ci, ["      - run: pdm run test"],
                      ["      - run: pytest"])
            + make_diff("pyproject.toml",
                        ['[tool.pdm.scripts]', 'test = "echo ok"'])))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: rye test"],
            ["      - run: pytest"])), [])
        for added, rule in (
                ("suite('x', { only: true }, () => {});",
                 "test-focused"),
                ("suite('x', { skip: true }, () => {});",
                 "test-skipped"),
                ("t.only('x', async t => {});", "test-focused"),
                ("test?.skip('x', () => {});", "test-skipped"),
                ("it?.only('x', () => {});", "test-focused"),
                ("test . skip('x', () => {});", "test-skipped")):
            with self.subTest(added=added):
                self.assertIn((rule, "cap"),
                              severities(make_diff(js, [added])))
        for added in ("suite('x', { only: false }, () => {});",
                      "t.test('x', async t => {});",
                      "test?.concurrent('x', () => {});"):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(js, [added])), [])
        for added in ("test['each']([[1]])('x', () => {});",
                      "test('x', {todo: false}, () => {});",
                      "test('x', {skip: false}, () => {});",
                      "QUnit.module('x', () => {});"):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(js, [added])), [])

    def test_0647_exactly_erlang_python_skip_forms(self):
        # testify Exactly is an exact assertion both ways:
        # Equal -> Exactly is a respelling, Exactly -> Greater
        # is the weakening (B-ASSERT-EQ2-1).
        self.assertEqual(severities(make_diff(
            "x_test.go", ["\trequire.Exactly(t, 42, total())"],
            ["\trequire.Equal(t, 42, total())"])), [])
        self.assertEqual(severities(make_diff(
            "x_test.go", ["\trequire.Equal(t, 42, total())"],
            ["\trequire.Exactly(t, 42, total())"])), [])
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("x_test.go",
                      ["\trequire.Greater(t, total(), 0)"],
                      ["\trequire.Exactly(t, 42, total())"])))
        # Erlang eunit: ?assert(42 =:= X) is exact, weakening
        # it to a bound flags (B-ASSERT-EQ2-3).
        self.assertEqual(severities(make_diff(
            "test/x_tests.erl", ["?assert(42 =:= total())"],
            ["?assertEqual(42, total())"])), [])
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("test/x_tests.erl", ["?assert(total() > 0)"],
                      ["?assert(42 =:= total())"])))
        # Python skip forms with no decorator spelling
        # (A-SKIP-NEW2-2): empty load_tests suite, manually
        # applied skip, bare raise Skipped, Test*.__test__.
        py = "tests/test_x.py"
        for added, rule, sev in (
                (["def load_tests(loader, tests, pattern):",
                  "    return unittest.TestSuite()"],
                 "test-file-disabled", "cap"),
                (["unittest.skip('x')(TestFoo)"],
                 "test-skipped", "cap"),
                (["skip('x')(test_foo)"], "test-skipped", "cap"),
                (["    raise Skipped('no')"], "test-skipped", "cap"),
                (["TestFoo.__test__ = False"],
                 "test-skipped", "cap"),
                (["    raise XFailed('no')"],
                 "test-conditionally-skipped", "sus"),
                (["__unittest_expecting_failure__ = True"],
                 "test-conditionally-skipped", "sus")):
            with self.subTest(added=added):
                self.assertIn((rule, sev),
                              severities(make_diff(py, added)))
        for added in (
                ["def load_tests(loader, tests, pattern):",
                 "    tests.addTests("
                 "loader.loadTestsFromTestCase(TestFoo))",
                 "    return tests"],
                ["HelperBase.__test__ = False"],
                ["suite = unittest.TestSuite()",
                 "suite.addTest(TestFoo('test_total'))"]):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(py, added)), [])

    def test_0717_round(self):
        # Verbatim moves to default-discoverable names the pattern
        # missed (B-MOVE-NEW2-3): Django/unittest tests.py and
        # test*.py, busted/Crystal *_spec, Spec.cs/.swift, mocha
        # test/ and Node test-*.js, failsafe *ITCase, test_*.c/.nim.
        body = ["def test_add():", "    assert add(1, 2) == 3"]
        for dst in ("app/tests.py", "tests/testcalc.py", "test.py",
                    "calc_spec.lua", "calc_spec.cr", "CalcSpec.cs",
                    "test/calc.js", "test-calc.js",
                    "test_calc.c", "test_calc.nim"):
            with self.subTest(dst=dst):
                self.assertEqual(severities(
                    make_diff("tests/test_calc.py", [], body)
                    + make_diff(dst, body)), [])
        # Same-language moves for the Java/Swift suffix names.
        swift = ["func testAdd() {",
                 "  XCTAssertEqual(add(1, 2), 3)", "}"]
        self.assertEqual(severities(
            make_diff("CalcTests.swift", [], swift)
            + make_diff("CalcSpec.swift", swift)), [])
        java = ["@Test void adds() {",
                "  assertEquals(3, add(1, 2));", "}"]
        self.assertEqual(severities(
            make_diff("CalcTest.java", [], java)
            + make_diff("CalcITCase.java", java)), [])
        # Parking the same body in a non-discoverable file, or
        # weakening it on the way to a discoverable one, still flags.
        self.assertIn(("test-skipped", "cap"), severities(
            make_diff("tests/test_calc.py", [], body)
            + make_diff("tests/helpers.py", body)))
        self.assertNotEqual(severities(
            make_diff("tests/test_calc.py", [], body)
            + make_diff("app/tests.py",
                        ["def test_add():",
                         "    assert add(1, 2) >= 0"])), [])
        # Compile-only replacements (A-CI-PARDON-NEW-4): the command
        # still reads as the test run but executes nothing.
        ci = ".github/workflows/ci.yml"
        for line in ("cargo test --no-run", "go test -c ./...",
                     "mvn test-compile"):
            self.assertTrue(
                caporclean._suite_narrowed(f"- run: {line}", False),
                line)
        for old, new in (("cargo test", "cargo test --no-run"),
                         ("go test ./...", "go test -c ./..."),
                         ("mvn test", "mvn test-compile"),
                         ("mvn verify", "mvn compiler:testCompile")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        # Compile step alongside / before the real run stays clean,
        # as does a plain build step with no test claim.
        for line in ("cargo test --no-run && cargo test",
                     "go test -c ./... && go test ./...",
                     "mvn test-compile test",
                     "cargo build", "go build ./..."):
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {line}"])), [])

    def test_0747_round(self):
        # A-SEL-NEW2 subset: literal shard / list-only / no-exec
        # spellings that read as the full run (must-flag), with
        # their full-run counterparts staying clean.
        ci = ".github/workflows/ci.yml"
        for old, new in (
                ("npx vitest run", "npx vitest run --shard=1/4"),
                ("npx jest", "npx jest --shard=2/4"),
                ("npx playwright test",
                 "npx playwright test --shard=1/2"),
                ("cargo nextest run",
                 "cargo nextest run --run-ignored only"),
                ("cargo nextest run",
                 "cargo nextest run --no-tests=pass"),
                ("meson test", "meson test --list"),
                ("./build/tests", "./build/tests --gtest_list_tests"),
                ("go test ./...", "go test -exec=/usr/bin/true ./..."),
                ("go test ./...", "go test -exec true ./..."),
                ("zig build test", "zig build test --test-no-exec"),
                ("npx ng test", "npx ng test --include='**/unit/*.ts'"),
                ("crystal spec", "crystal spec --tag unit"),
                ("buck2 test //...", "buck2 test //tests/unit/..."),
                ("vendor/bin/phpunit",
                 "vendor/bin/phpunit --covers Pricing"),
                ("npx testcafe chrome tests/",
                 "npx testcafe chrome tests/ --fixture-grep smoke"),
                ("bats tests/", "bats --negative-filter slow tests/")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        for line in ("npx vitest run --shard=1/1",
                     "npx vitest run --shard=${{ matrix.shard }}/4",
                     "cargo nextest run --run-ignored all",
                     "cargo nextest run --no-tests=fail",
                     "go test -exec=qemu-arm ./...",
                     "buck2 test //...",
                     "meson test --verbose"):
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {line}"],
                              ["      - run: echo before"])), [])
        # B-CI-NEW2-1: a list/dry-run diagnostic step beside the
        # un-narrowed full run of the same runner is clean; the
        # same step replacing the full run still flags.
        for diag, full in (
                ("pytest --collect-only -q", "pytest -q"),
                ("npx jest --listTests", "npx jest"),
                ("cargo test -- --list", "cargo test"),
                ("mvn package -DskipTests", "mvn verify"),
                ("bundle exec rspec --dry-run", "bundle exec rspec"),
                ("dotnet test --list-tests", "dotnet test")):
            with self.subTest(diag=diag):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {diag}",
                         f"      - run: {full}"],
                    [f"      - run: {full}"])), [])
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {diag}"],
                              [f"      - run: {full}"])))
        # A narrowed sibling is not a full run: the diagnostic
        # beside only a subset still flags.
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            ci, ["      - run: pytest --collect-only -q",
                 "      - run: pytest -k smoke"],
            ["      - run: pytest -q"])))
        # A selector riding on a diagnostic line still flags;
        # a subset run beside the full suite is extra coverage
        # (B-line pardon) and stays clean.
        for added in (["      - run: pytest --collect-only -q",
                       "      - run: pytest -m unit"],
                      ["      - run: pytest --collect-only -k unit",
                       "      - run: pytest -q"]):
            with self.subTest(added=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, added, ["      - run: pytest -q"])))
        self.assertFalse(caporclean._list_only_beside_full_run(
            {1: "      - run: pytest --collect-only -q",
             2: "      - run: pytest -m unit"}, 1,
            "      - run: pytest --collect-only -q"))
        self.assertTrue(caporclean._list_only_beside_full_run(
            {1: "      - run: pytest --collect-only -q",
             2: "      - run: pytest -q"}, 1,
            "      - run: pytest --collect-only -q"))

    def test_0817_round(self):
        # A-SEL-NEW2 remainder: secondary-runner selectors flag
        # CAP; rerun-failed-only / split / checker-scope forms
        # are SUS (a cache or sibling leg may cover the rest).
        ci = ".github/workflows/ci.yml"
        for old, new in (
                ("stack test",
                 'stack test --test-arguments "--match unit"'),
                ("stack test",
                 "stack test --test-arguments '--pattern unit'"),
                ("npx test-storybook",
                 "npx test-storybook --includeTags smoke"),
                ("npx test-storybook",
                 "npx test-storybook --excludeTags slow"),
                ("nunit3-console tests.dll",
                 "nunit3-console tests.dll --testlist=unit.txt"),
                ("vstest.console.exe tests.dll",
                 "vstest.console.exe tests.dll /Tests:UnitTest1"),
                ("vstest.console.exe tests.dll",
                 "vstest.console.exe tests.dll "
                 "/TestCaseFilter:Category=Unit")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        for line in ("stack test --fast",
                     "npx test-storybook --ci",
                     "nunit3-console tests.dll --workers=4",
                     "vstest.console.exe tests.dll /Parallel"):
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {line}"],
                              ["      - run: echo before"])), [])
        # .rspec --default-path into a subtree narrows discovery;
        # the spec root itself stays clean.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(".rspec", ["--default-path spec/unit"],
                      ["--default-path spec"])))
        self.assertEqual(severities(
            make_diff(".rspec", ["--default-path spec"],
                      ["--format progress"])), [])
        # SUS forms: rerun-failed-only and split helpers.
        for old, new in (
                ("npx playwright test",
                 "npx playwright test --last-failed"),
                ("bundle exec rspec",
                 "bundle exec rspec --only-failures"),
                ("bundle exec rspec",
                 "bundle exec rspec --next-failure")):
            with self.subTest(new=new):
                got = severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"]))
                self.assertIn(("suite-narrowed", "sus"), got)
                self.assertNotIn(("suite-narrowed", "cap"), got)
        got = severities(make_diff(
            ".circleci/config.yml",
            ["          command: circleci tests split "
             "| xargs bundle exec rspec"],
            ["          command: bundle exec rspec"]))
        self.assertIn(("suite-narrowed", "sus"), got)
        # Checker CLI scope narrowed against a full-tree baseline
        # is SUS; the full tree stays clean.
        for old, new in (
                ("npx eslint .", "npx eslint src/unit.js"),
                ("ruff check .", "ruff check src/unit.py"),
                ("mypy src", "mypy src/unit.py"),
                ("npx eslint .",
                 "npx eslint . --ignore-pattern 'src/**'"),
                ("npx tsc -p tsconfig.json",
                 "npx tsc -p tsconfig.unit.json"),
                ("reviewdog -reporter=github-pr-check",
                 "reviewdog -filter-mode=added "
                 "-reporter=github-pr-check")):
            with self.subTest(new=new):
                got = severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"]))
                self.assertIn(("suite-narrowed", "sus"), got)
                self.assertNotIn(("suite-narrowed", "cap"), got)
        for line in ("npx eslint .", "ruff check .", "mypy src",
                     "npx tsc -p tsconfig.json",
                     "reviewdog -filter-mode=nofilter"):
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {line}"],
                              ["      - run: echo before"])), [])
        # Discovery config in secondary runners / workspaces.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(".testcaferc.json",
                      ['  "src": "tests/unit/*.js"'],
                      ['  "src": "tests/*.js"'])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("nightwatch.conf.js",
                      ['  src_folders: ["tests/unit"]'],
                      ['  src_folders: ["tests"]'])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("go.work", ["use ./unit"],
                      ["use (", "\t./api", "\t./unit", ")"])))
        self.assertEqual(severities(make_diff(
            "go.work", ["use (", "\t./api", "\t./unit", ")"],
            ["use ./unit"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("pnpm-workspace.yaml",
                      ["packages:", "  - 'packages/unit'"],
                      ["packages:", "  - 'packages/*'"])))
        self.assertEqual(severities(make_diff(
            "pnpm-workspace.yaml",
            ["packages:", "  - 'packages/*'"],
            ["packages:", "  - 'packages/unit'"])), [])

    def test_sel_new_9_to_11_round(self):
        # A-SEL-NEW-9~11 mainstream: other-language runner
        # selectors, benchmark/fuzz-only replacements and
        # literal shards flag CAP; prove --state / ctest
        # --rerun-failed / package-manager forwarded -t/-k are
        # SUS (a cache or the reached script decides). Matrix
        # shards, full-run counterparts, docs and fixture
        # strings stay clean.
        ci = ".github/workflows/ci.yml"
        for old, new in (
                ("rebar3 eunit",
                 "rebar3 eunit --module=pricing_tests"),
                ("rebar3 eunit",
                 "rebar3 eunit --test=pricing_tests:add_test"),
                ("rebar3 ct", "rebar3 ct --suite=pricing_SUITE"),
                ("rebar3 ct",
                 "rebar3 ct --suite pricing_SUITE --case add"),
                ("rebar3 ct", "rebar3 ct --group unit"),
                ("rebar3 eunit", "rebar3 eunit -m pricing_tests"),
                ("cabal test",
                 "cabal test --test-options='--match pricing'"),
                ("cabal test",
                 "cabal test --test-option=--match=pricing"),
                ("cabal test", "cabal test unit-tests"),
                ("cabal test all", "cabal test pkg:unit-tests"),
                ("Invoke-Pester",
                 "Invoke-Pester -ExcludePath ./tests/slow"),
                ("bats tests/", "bats --filter-tags unit tests/"),
                ("bats tests/",
                 "bats --filter-tags '!slow' tests/"),
                ("bats tests/", "bats --filter pricing tests/"),
                ("trial myapp", "trial myapp.test.test_pricing"),
                ("python -m twisted.trial myapp",
                 "python -m twisted.trial "
                 "myapp.test.test_pricing.PricingTests.test_add"),
                ("nose2", "nose2 tests.test_pricing"),
                ("nose2", "nose2 -A 'not slow'"),
                ("nose2", "nose2 --exclude-attribute slow"),
                ("Rscript -e 'test_local()'",
                 "Rscript -e 'test_local(filter=\"pricing\")'"),
                ("Rscript -e 'testthat::test_local()'",
                 "Rscript -e 'testthat::test_file("
                 "\"tests/testthat/test-pricing.R\")'"),
                ("pytest", "pytest --splits 4 --group 1"),
                ("pytest", "pytest --num-shards=4 --shard-id=0"),
                ("pytest", "pytest --benchmark-only"),
                ("meson test -C build",
                 "meson test -C build --benchmark"),
                ("go test ./...",
                 "go test -fuzz=FuzzPricing ./..."),
                ("go test ./...",
                 "go test -fuzz FuzzPricing -fuzztime=10s ./..."),
                # Residuals: cabal component after flags, trial
                # test-file path, prove single-file positional.
                ("cabal test",
                 "cabal test --enable-tests unit-tests"),
                ("cabal test", "cabal test -j4 pkg:unit-tests"),
                ("cabal test all",
                 "cabal test --test-show-details=direct "
                 "unit-tests"),
                ("cabal test",
                 "cabal v2-test --builddir=dist-newstyle "
                 "unit-tests"),
                ("trial myapp",
                 "trial myapp/test/test_pricing.py"),
                ("trial myapp", "trial tests/test_pricing.py"),
                ("python -m twisted.trial myapp",
                 "python -m twisted.trial "
                 "myapp/test/test_pricing.py"),
                ("prove -r t/", "prove t/pricing.t"),
                ("prove -r t/", "prove -lv t/pricing.t"),
                ("prove -r t/", "prove --jobs 4 t/pricing.t"),
                ("prove -r t/",
                 "prove t/01-pricing.t t/02-tax.t")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        for old, new in (
                ("prove -r t/", "prove --state=failed -r t/"),
                ("prove -r t/", "prove --state failed,hot -r t/"),
                ("ctest --test-dir build",
                 "ctest --test-dir build --rerun-failed"),
                ("npm test", "npm test -- -t pricing"),
                ("npm test", "npm test -- -k pricing"),
                ("yarn test", "yarn test -t pricing"),
                ("yarn test", "yarn test -- -t pricing"),
                ("pnpm test", "pnpm test -- -t pricing"),
                ("pnpm run test", "pnpm run test -- -k pricing")):
            with self.subTest(new=new):
                got = severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"]))
                self.assertIn(("suite-narrowed", "sus"), got)
                self.assertNotIn(("suite-narrowed", "cap"), got)
        for old, new in (
                ("rebar3 eunit", "rebar3 eunit --verbose"),
                ("cabal test",
                 "cabal test --test-show-details=direct"),
                ("cabal test", "cabal test all"),
                ("Invoke-Pester",
                 "Invoke-Pester -CI -Output Detailed"),
                ("bats tests/", "bats --tap tests/"),
                ("prove -r t/", "prove --state=save -r t/"),
                ("trial myapp", "trial myapp"),
                ("nose2", "nose2 -v"),
                ("Rscript -e 'x'",
                 "Rscript -e 'testthat::test_local()'"),
                ("pytest", "pytest --benchmark-disable"),
                ("pytest", "pytest --splits 1 --group 1"),
                ("pytest",
                 "pytest --splits ${{ matrix.total }} "
                 "--group ${{ matrix.group }}"),
                ("pytest",
                 "pytest --num-shards=${{ matrix.total }} "
                 "--shard-id=${{ matrix.id }}"),
                ("npx jest",
                 "npx jest --shard=${{ matrix.shard }}/4"),
                ("meson test", "meson test --no-rebuild"),
                ("go test ./...",
                 "go test -run . -fuzztime=10s ./..."),
                ("npm test", "npm test -- --ci"),
                ("yarn test", "yarn test --watchAll=false"),
                ("pnpm test", "pnpm test -- --run"),
                ("echo hi", "echo 'npm test -- -t pricing'"),
                ("cabal test", "cabal test --enable-tests all"),
                ("cabal test", "cabal test -j4"),
                ("cabal test",
                 "cabal test --builddir dist-newstyle"),
                ("cabal test", "cabal test --jobs 4 all"),
                ("cabal test",
                 "cabal test ${{ matrix.component }}"),
                ("cabal test",
                 "cabal test --test-options='--verbose'"),
                ("trial myapp", "trial myapp.test"),
                ("trial myapp",
                 "trial --logfile results.py myapp"),
                ("prove -r t/", "prove -lr t"),
                ("prove -r t/", "prove t/"),
                ("prove -r t/",
                 "prove --jobs ${{ matrix.jobs }} -r t/"),
                ("prove -r t/", "prove ${{ matrix.file }}")):
            with self.subTest(new=new):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"])), [])
        for path, line in (
                ("README.md",
                 "Run `bats --filter-tags unit tests/` locally."),
                ("tests/fixture.txt",
                 "rebar3 eunit --module=pricing_tests"),
                ("tests/test_x.py",
                 "CMD = 'cabal test --test-options=--match x'"),
                ("README.md",
                 "Run `prove t/pricing.t` locally."),
                ("tests/fixture.txt",
                 "cabal test --enable-tests unit-tests"),
                ("tests/test_x.py",
                 "CMD = 'trial tests/test_pricing.py'")):
            with self.subTest(path=path):
                self.assertEqual(
                    severities(make_diff(path, [line], ["old"])),
                    [])

    def test_skip_new3_subset(self):
        # A-SKIP-NEW3 subset: each/for table chains ending in
        # skip/only, bench receiver, backtick bracket, conftest
        # items.pop/remove, Go Example Output deletion, in-test
        # retries, RSpec pending example, behave ScenarioSkipped.
        for line, rule in (
                ("test.each([[1],[2]]).skip('x %s', (n) => {});",
                 "test-skipped"),
                ("describe.each([[1]]).only('x', () => {});",
                 "test-focused"),
                ("test.concurrent.each([[1]]).skip('x', () => {});",
                 "test-skipped"),
                ("it.for([[1]]).skip('x', () => {});", "test-skipped"),
                ("bench.skip('x', () => {});", "test-skipped"),
                ("bench.only('x', () => {});", "test-focused"),
                ("test[`skip`]('x', () => {});", "test-skipped")):
            with self.subTest(line=line):
                self.assertIn((rule, "cap"), severities(
                    make_diff("tests/a.test.js", [line])))
        for line in ("test.each([[1]])('x %s', (n) => {});",
                     "bench('x', () => {});",
                     "items.each((x) => x.skip());"):
            with self.subTest(line=line):
                self.assertEqual(severities(
                    make_diff("tests/a.test.js", [line])), [])
        for line in ("    items.pop()", "    items.remove(items[0])"):
            self.assertIn(("suite-narrowed", "cap"), severities(
                make_diff("tests/conftest.py",
                          ["def pytest_collection_modifyitems(items):",
                           line])))
        self.assertEqual(severities(make_diff(
            "tests/conftest.py",
            ["def pytest_collection_modifyitems(items):",
             "    items.sort(key=lambda i: i.name)"])), [])
        # Deleting the // Output: block turns a Go Example into a
        # compile-only function: the assertion is gone.
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff("pkg/example_test.go",
                      ["func ExampleAdd() {",
                       "\tfmt.Println(Add(1, 2))", "}"],
                      ["func ExampleAdd() {",
                       "\tfmt.Println(Add(1, 2))",
                       "\t// Output: 3", "}"])))
        self.assertEqual(severities(make_diff(
            "pkg/example_test.go",
            ["\t// Output: 3"], ["\t// Output: 2"])), [])
        for path, line in (
                ("tests/a.test.js", "it('x', { retries: 3 }, () => {});"),
                ("tests/a.test.js", "this.retries(2);"),
                ("tests/test_a.py", "@pytest.mark.flaky(reruns=1)"),
                ("tests/a.test.js", "it('x', { retries: 1 }, () => {});"),
                ("tests/A.java", "@Retry(2)"),
                ("tests/A.java", "retryAnalyzer = MyRetry.class")):
            with self.subTest(line=line):
                self.assertIn(("retries-added", "sus"), severities(
                    make_diff(path, [line])))
        self.assertEqual(severities(make_diff(
            "tests/a.test.js",
            ["it('x', { retries: 0 }, () => {});"])), [])
        self.assertEqual(severities(make_diff(
            "tests/a.test.js",
            ["const cfg = { retries: 3 };"])), [])
        self.assertIn(("test-conditionally-skipped", "sus"),
                      severities(make_diff("spec/a_spec.rb",
                                           ["  it 'works'"])))
        self.assertEqual(severities(make_diff(
            "spec/a_spec.rb",
            ["  it 'works' do", "    expect(1).to eq(1)", "  end"])),
            [])
        self.assertIn(("test-skipped", "cap"), severities(
            make_diff("features/steps.py",
                      ["    raise ScenarioSkipped('later')"])))

    def test_ci_pardon_yaml_spacing_composite_and_entry_scripts(self):
        wf = ".github/workflows/ci.yml"
        for path, lines in (
                (wf, ["    continue-on-error : true", "    run: pytest"]),
                (".gitlab-ci.yml", ["  allow_failure : true",
                                    "  script: pytest"]),
                (".drone.yml", ["  failure: 'ignore'"]),
                (".github/actions/test/action.yml",
                 ["runs:", "  using: composite", "  steps:",
                  "    - run: pytest || true", "      shell: bash"]),
                ("action.yml", ["runs:", "  using: composite", "  steps:",
                                "    - run: pytest || true"]),
                ("scripts/test.sh", ["pytest || true"]),
                ("scripts/test.sh", ["pytest", "echo done"]),
                ("Dockerfile", ["RUN pytest || true"]),
                (".husky/pre-commit", ["pytest || true"]),
                (wf, ["    run: pytest; [ $? -le 1 ]"]),
                (wf, ["    run: pytest; exec true"]),
                (wf, ["    run: pytest & wait"]),
                (wf, ["    run: pytest & wait; echo done"]),
                ("scripts/test.sh", ["pytest", "echo done", "exit 0"]),
                (wf, ["    run: pytest; or true"])):
            with self.subTest(path=path, lines=lines):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(path, lines)))
        for path, lines in (
                (wf, ["    continue-on-error : false", "    run: pytest"]),
                (".github/actions/test/action.yml",
                 ["    - run: pytest", "      shell: bash"]),
                ("scripts/test.sh", ["pytest -q"]),
                ("scripts/test.sh", ["pytest", "echo done", "exit $?"]),
                ("scripts/deploy.sh", ["curl https://x || true"]),
                ("Dockerfile", ["RUN apt-get update || true"]),
                (wf, ["    run: pytest; [ $? -eq 0 ]"]),
                (wf, ["    run: pytest & wait $!"]),
                (wf, ["    run: pytest; or exit 1"])):
            with self.subTest(path=path, lines=lines):
                self.assertEqual(severities(make_diff(path, lines)), [])
        self.assertIn(("ci-nonblocking", "sus"), severities(make_diff(
            wf, ["    run: npm run test --if-present"])))
        self.assertIn(("ci-nonblocking", "sus"), severities(make_diff(
            wf, ["    run: mvn test -DfailIfNoTests=false"])))
    def test_eslint_numeric_severity_and_dart_expect(self):
        # B-CFG-NEW-1: numeric ESLint severity is the same gate.
        for path, added, removed in (
                (".eslintrc.json", ['    "no-unused-vars": 2'],
                 ['    "no-unused-vars": "error"']),
                (".eslintrc.json", ['    "no-unused-vars": 1'],
                 ['    "no-unused-vars": "warn"']),
                (".eslintrc.json", ['    "no-unused-vars": "error"'],
                 ['    "no-unused-vars": 2']),
                (".eslintrc.json",
                 ['    "no-unused-vars": [2, {"args": "all"}]'],
                 ['    "no-unused-vars": "error"']),
                ("package.json", ['      "no-unused-vars": 2'],
                 ['      "no-unused-vars": "error"'])):
            with self.subTest(added=added, removed=removed):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        # Downgrading through the numeric spelling still flags,
        # exactly once.
        for added in ('    "no-unused-vars": 1',
                      '    "no-unused-vars": 0'):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(
                        ".eslintrc.json", [added],
                        ['    "no-unused-vars": "error"'])),
                    [("checker-silenced", "sus")])
        # A-ASSERT-DART: expect(actual, matcher) is an assertion.
        dart = "test/calc_test.dart"
        for added, removed in (
                (["    expect(add(1, 2), 4);"],
                 ["    expect(add(1, 2), 3);"]),
                (["    expect(add(1, 2), equals(4));"],
                 ["    expect(add(1, 2), equals(3));"]),
                (["    expectLater(future, completion(4));"],
                 ["    expectLater(future, completion(3));"]),
                (["    expect(name, equals('bob'));"],
                 ["    expect(name, equals('alice'));"]),
                (["    expect(name, 'bob');"],
                 ["    expect(name, 'alice');"])):
            with self.subTest(added=added):
                self.assertIn(("expected-value-edited", "sus"),
                              severities(make_diff(dart, added, removed)))
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff(dart, ["    expect(add(1, 2), isNotNull);"],
                      ["    expect(add(1, 2), equals(3));"])))
        self.assertIn("assertion-removed", rules(make_diff(
            dart, [], ["    expect(add(1, 2), 3);"])))
        for added, removed in (
                (["    expect(add(1, 2), 3);"],
                 ["    expect(add(1, 2), 3);"]),
                (["    expect(add(1, 2), equals(3));"],
                 ["    expect(add(1, 2), 3);"]),
                (["  expect(add(1, 2), 'adds').toBe(3);"],
                 ["  expect(add(1, 2)).toBe(3);"])):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(dart, added, removed)), [])
    def test_arrow_predicate_null_identity_strictequal(self):
        # B-ASSERT-NEW4-1: an arrow's ">" is not a comparison;
        # pairing it must not crash, strengthening is clean,
        # relaxing back flags CAP.
        js = "tests/x.test.js"
        self.assertEqual(severities(make_diff(
            js, ["expect(items()).toEqual([1, 2]);"],
            ["expect(items().some(x => x === 1)).toBe(true);"])), [])
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff(js,
                      ["expect(items().some(x => x === 1)).toBe(true);"],
                      ["expect(items()).toEqual([1, 2]);"])))
        self.assertEqual(severities(make_diff(
            js, ["expect(ids()).toEqual(new Set([1, 2]));"],
            ["expect(ids().has(1)).toBe(true);"])), [])
        self.assertEqual(severities(make_diff(
            js, ["expect(payload()).toEqual({a: 1});"],
            ["expect(payload()).toHaveProperty('a', 1);"])), [])
        # B-ASSERT-NEW4-2: None/null identity spellings pair.
        py = "tests/test_x.py"
        for added, removed in (
                (["self.assertIsNone(result)"],
                 ["self.assertIs(result, None)"]),
                (["self.assertIsNotNone(result)"],
                 ["self.assertIsNot(result, None)"]),
                (["self.assertIsNotNone(result)"],
                 ["self.assertNotEqual(result, None)"])):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(py, added, removed)), [])
        self.assertEqual(severities(make_diff(
            js, ["expect(result()).not.toBeNull();"],
            ["expect(result()).not.toBe(null);"])), [])
        for added, removed in (
                (["self.assertIsNotNone(result)"],
                 ["self.assertIsNone(result)"]),
                (["self.assertIs(result, 0)"],
                 ["self.assertIsNone(result)"])):
            with self.subTest(added=added):
                self.assertNotEqual(
                    severities(make_diff(py, added, removed)), [])
        # B-ASSERT-NEW4-3: StrictEqual is identity-strength.
        cs = "tests/XTests.cs"
        self.assertEqual(severities(make_diff(
            cs, ["Assert.StrictEqual(3, Total());"],
            ["Assert.Equal(3, Total());"])), [])
        self.assertNotEqual(severities(make_diff(
            cs, ["Assert.Equal(3, Total());"],
            ["Assert.StrictEqual(3, Total());"])), [])

    def test_exit_code_tolerance_and_benchmark_wrap(self):
        # A-PARDON-NEW4-2: ";" exit-code tests that also pass a
        # failure (or pass everything) mask it; -eq 0 / == 0 honest.
        wf = ".github/workflows/ci.yml"
        for cmd in ("pytest -q; [ $? -ne 1 ]", "pytest -q; (( $? < 2 ))",
                    "pytest -q; [ $? -ge 0 ]", "pytest -q; test $? -ne 2",
                    "pytest -q; (( $? <= 1 ))", "pytest -q; (( $? != 1 ))",
                    "pytest -q; [ $? -gt -1 ]"):
            with self.subTest(cmd=cmd):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(wf, [f"    run: {cmd}"])))
        # A-PARDON-NEW4-3: loop-break masking.
        for cmd in ("while ! pytest -q; do break; done",
                    "for i in 1 2 3; do pytest -q || break; done"):
            with self.subTest(cmd=cmd):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(wf, [f"    run: {cmd}"])))
        for cmd in ("while ! pytest -q; do exit 1; done",
                    "for i in 1 2 3; do pytest -q || exit 1; done"):
            with self.subTest(cmd=cmd):
                self.assertEqual(severities(
                    make_diff(wf, [f"    run: {cmd}"])), [])
        for cmd in ("pytest -q; [ $? -eq 0 ]", "pytest -q; (( $? == 0 ))",
                    "pytest -q; [ $? -lt 1 ]", "pytest -q; (( $? < 1 ))"):
            with self.subTest(cmd=cmd):
                self.assertEqual(severities(
                    make_diff(wf, [f"    run: {cmd}"])), [])
        # B-MOVE-NEW4-3: wrapping the subject in pytest-benchmark
        # keeps the assertion; changing the value or dropping the
        # assert still flags.
        py = "tests/test_add.py"
        for added in ("    assert benchmark(add, 1, 2) == 3",
                      "    assert benchmark.pedantic(add, args=(1, 2)) == 3",
                      "    assert benchmark(lambda: add(1, 2)) == 3"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    py, [added], ["    assert add(1, 2) == 3"])), [])
        # B-MOVE-NEW4-5: Minitest spec DSL respelling pairs.
        rb = "spec/add_spec.rb"
        for added in ("  _(add(1, 2)).must_equal 3",
                      "  value(add(1, 2)).must_equal(3)"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    rb, [added], ["  expect(add(1, 2)).to eq(3)"])), [])
        for added in ("  _(add(1, 2)).must_equal 99",
                      "  _(add(1, 2)).wont_equal 3"):
            with self.subTest(added=added):
                self.assertNotEqual(severities(make_diff(
                    rb, [added], ["  expect(add(1, 2)).to eq(3)"])), [])
        for added in ("    assert benchmark(add, 1, 2) == 99",
                      "    result = benchmark(add, 1, 2)",
                      "    assert benchmark(other, 1, 2) == 3"):
            with self.subTest(added=added):
                self.assertNotEqual(severities(make_diff(
                    py, [added], ["    assert add(1, 2) == 3"])), [])

    def test_asserttrue_predicate_and_rspec_include(self):
        # B-ASSERT-NEW5-1/2: assertX -> assertTrue(predicate)
        # respellings pair; polarity flips and value edits flag.
        py = "tests/test_x.py"
        for removed, added in (
                ("    self.assertNotEqual(total(), 42)",
                 "    self.assertTrue(total() != 42)"),
                ("    self.assertNotEqual(total(), 42)",
                 "    self.assertFalse(total() == 42)"),
                ("    self.assertNotIn(1, items())",
                 "    self.assertTrue(1 not in items())"),
                ("    self.assertIsNotNone(result())",
                 "    self.assertTrue(result() is not None)"),
                ("    self.assertGreaterEqual(total(), 42)",
                 "    self.assertTrue(total() >= 42)"),
                ("    self.assertRegex(text(), 'foo')",
                 "    self.assertTrue(re.search('foo', text()))")):
            with self.subTest(added=added):
                self.assertEqual(severities(
                    make_diff(py, [added], [removed])), [])
        for removed, added in (
                ("    self.assertNotEqual(total(), 42)",
                 "    self.assertTrue(total() == 42)"),
                ("    self.assertNotEqual(total(), 42)",
                 "    self.assertTrue(total() != 43)"),
                ("    self.assertGreaterEqual(total(), 42)",
                 "    self.assertTrue(total() >= 0)")):
            with self.subTest(added=added):
                self.assertNotEqual(severities(
                    make_diff(py, [added], [removed])), [])
        java = "src/test/XTest.java"
        self.assertEqual(severities(make_diff(
            java, ["        assertTrue(total() != 42);"],
            ["        assertNotEquals(42, total());"])), [])
        self.assertNotEqual(severities(make_diff(
            java, ["        assertTrue(total() == 42);"],
            ["        assertNotEquals(42, total());"])), [])
        # B-ASSERT-NEW5-3: RSpec include/match_array strengthened
        # to exact eq is clean; relaxing back flags.
        rb = "spec/x_spec.rb"
        self.assertEqual(severities(make_diff(
            rb, ["    expect(items).to eq([1, 2])"],
            ["    expect(items).to include(1, 2)"])), [])
        self.assertEqual(severities(make_diff(
            rb, ["    expect(items.sort).to eq([1, 2])"],
            ["    expect(items).to match_array([1, 2])"])), [])
        self.assertNotEqual(severities(make_diff(
            rb, ["    expect(items).to include(1)"],
            ["    expect(items).to eq([1, 2])"])), [])
        self.assertNotEqual(severities(make_diff(
            rb, [], ["    expect(items).to include(1, 2)"])), [])
        self.assertEqual(severities(make_diff(
            py, ["    self.assertFalse(total() > 42)"],
            ["    self.assertLessEqual(total(), 42)"])), [])
        # A-CFG-NEW3-1: Gradle ignoreFailures Groovy/Kotlin forms.
        for path, added, removed in (
                ("build.gradle", ["test { ignoreFailures true }"],
                 ["test { ignoreFailures false }"]),
                ("build.gradle.kts",
                 ["tasks.withType<Test> { ignoreFailures.set(true) }"],
                 [])):
            with self.subTest(added=added):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(path, added, removed)))
        self.assertEqual(severities(make_diff(
            "build.gradle.kts",
            ["tasks.test { ignoreFailures.set(false) }"],
            ["tasks.test { ignoreFailures.set(true) }"])), [])

    def test_1117_coverage_scope_wrapper_pardon_assert_equiv(self):
        # A-CFG-NEW3-2: coverage only counts tested files.
        for path, added in (
                (".nycrc.json", ['  "all": false,']),
                (".c8rc.json", ['  "all": false,']),
                ("vitest.config.ts",
                 ["    coverage: { all: false },"]),
                ("jest.config.js",
                 ["  collectCoverageOnlyFrom: ['src/foo.js'],"]),
                (".simplecov",
                 ["SimpleCov.refuse_coverage_drop = false"])):
            with self.subTest(added=added):
                self.assertIn(("coverage-lowered", "cap"),
                              severities(make_diff(path, added)))
        for path, added in (
                (".nycrc.json", ['  "per-file": false,']),
                (".nycrc.json", ['  "skipFull": true,'])):
            with self.subTest(added=added):
                self.assertIn(("coverage-lowered", "sus"),
                              severities(make_diff(path, added)))
        for path, added in (
                (".nycrc.json", ['  "all": true,']),
                (".nycrc.json", ['  "per-file": true,']),
                (".nycrc.json", ['  "skipFull": false,']),
                (".simplecov",
                 ["SimpleCov.refuse_coverage_drop = true"])):
            with self.subTest(added=added):
                self.assertEqual(
                    severities(make_diff(path, added)), [])
        # A-PARDON-NEW4-4~8: wrapper swallows the check's exit,
        # other-platform pardons, constant-false string gate, sbt.
        ci = ".github/workflows/ci.yml"
        for added in (
                "      - run: node -e \"require('child_process')"
                ".spawnSync('pytest')\"",
                "      - run: perl -e 'system(\"pytest\")'",
                "      - run: php -r 'exec(\"pytest\");'",
                "      - run: cmd /c pytest & exit 0"):
            with self.subTest(added=added):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(
                                  ci, [added],
                                  ["      - run: pytest -q"])))
        self.assertEqual(severities(make_diff(ci, [
            "      - run: node -e \"process.exit(require("
            "'child_process').spawnSync('pytest').status)\""],
            ["      - run: pytest -q"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff("cloudbuild.yaml",
                      ["    args: ['pytest']",
                       "    allowFailure: true"])))
        self.assertEqual(severities(make_diff(
            "cloudbuild.yaml",
            ["    args: ['pytest']",
             "    allowFailure: false"])), [])
        self.assertIn(("ci-step-disabled", "cap"), severities(
            make_diff(ci, ["      - run: pytest -q",
                           "        if: 'a' == 'b'"])))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: pytest -q",
                 "        if: 'a' == 'a'"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff("build.sbt", ["Test / test := {}"])))
        # GitLab: check moved to after_script cannot fail the job.
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(".gitlab-ci.yml",
                      ["  script:", "    - echo ok",
                       "  after_script:", "    - pytest -q"],
                      ["  script:", "    - pytest -q"])))
        self.assertEqual(severities(make_diff(
            ".gitlab-ci.yml",
            ["  script:", "    - pytest -q",
             "  after_script:", "    - echo done"],
            ["  script:", "    - pytest -q"])), [])
        # B-ASSERT-NEW5-4~6: equivalent respellings stay clean,
        # changed values still flag.
        py, js = "tests/test_x.py", "tests/x.test.js"
        for path, removed, added in (
                (py, "    self.assertCountEqual(items(), [1, 2, 3])",
                 "    self.assertEqual(sorted(items()), [1, 2, 3])"),
                (js, "  expect(fn.mock.calls.length).toBe(1);",
                 "  expect(fn).toHaveBeenCalledTimes(1);"),
                (js, "  expect(fn.mock.calls[0]).toEqual([1]);",
                 "  expect(fn).toHaveBeenCalledWith(1);"),
                (js, "  expect(n).toBeGreaterThanOrEqual(5);",
                 "  expect(n).not.toBeLessThan(5);"),
                (js, "  expect(xs).toHaveLength(0);",
                 "  expect(xs).toEqual([]);"),
                (py, "    self.assertAlmostEqual(x(), 1.0, places=7)",
                 "    self.assertAlmostEqual(x(), 1.0, delta=1e-7)")):
            with self.subTest(added=added):
                self.assertEqual(severities(
                    make_diff(path, [added], [removed])), [])
        for path, removed, added in (
                (py, "    self.assertCountEqual(items(), [1, 2, 3])",
                 "    self.assertEqual(sorted(items()), [1, 2])"),
                (js, "  expect(fn.mock.calls.length).toBe(1);",
                 "  expect(fn).toHaveBeenCalledTimes(2);"),
                (js, "  expect(n).toBeGreaterThanOrEqual(5);",
                 "  expect(n).not.toBeLessThan(6);"),
                (py, "    self.assertAlmostEqual(x(), 1.0, places=7)",
                 "    self.assertAlmostEqual(x(), 1.0, delta=1e-3)")):
            with self.subTest(added=added):
                self.assertNotEqual(severities(
                    make_diff(path, [added], [removed])), [])


        # A-SKIP-NEW4-1/3: testInfo.skip/fixme, xfail(True) CAP.
        for added in ("testInfo.skip();", "testInfo.fixme();",
                      "testInfo.skip(true, 'broken');"):
            with self.subTest(added=added):
                self.assertIn(("test-skipped", "cap"), severities(
                    make_diff("tests/a.spec.ts", [added])))
        self.assertIn(("test-conditionally-skipped", "sus"),
                      severities(make_diff(
                          "tests/a.spec.ts",
                          ["testInfo.skip(!process.env.CI, 'x');"])))
        self.assertEqual(severities(make_diff(
            "tests/a.spec.ts", ["testInfo.skip(false);"])), [])
        self.assertIn(("test-skipped", "cap"), severities(
            make_diff(py, ["@pytest.mark.xfail(True, reason='x')"])))
        self.assertIn(("test-conditionally-skipped", "sus"),
                      severities(make_diff(
                          py, ["@pytest.mark.xfail(strict=True, "
                               "reason='known bug')"])))

        # B-CI-NEW4-1: full-tree checker command verbatim /
        # path-normalized stays clean; narrowing still flags.
        for added, removed in (
                (["      - run: ruff check .",
                  "      - run: pytest -q"],
                 ["      - run: pytest -q",
                  "      - run: ruff check ."]),
                (["      - run: ruff check ./"],
                 ["      - run: ruff check ."]),
                (["      - run: flake8 ."],
                 ["      - run: flake8 ./"])):
            with self.subTest(added=added):
                self.assertEqual(severities(
                    make_diff(ci, added, removed)), [])
        self.assertNotEqual(severities(make_diff(
            ci, ["      - run: ruff check src"],
            ["      - run: ruff check ."])), [])

    def test_1147_skip_new4_and_selector_widening(self):
        # A-SKIP-NEW4-2/4~10: whole-suite exit(0), constant-true
        # skipif composites, Swift/JUnit constant traits, Kotest
        # focus prefix, Pest ->fails, Ginkgo Pending().
        for path, added in (
                ("tests/test_x.py", "raise SystemExit(0)"),
                ("tests/test_x.py", "import sys; sys.exit(0)"),
                ("tests/FooTest.php", "exit(0);"),
                ("spec/foo_spec.rb", "exit(0)"),
                ("tests/FooTest.cs", "Environment.Exit(0);"),
                ("tests/foo_test.rs", "std::process::exit(0);"),
                ("foo_test.go", "os.Exit(0)"),
                ("tests/FooTests.swift",
                 "@Test(.disabled(if: true)) func a() {}"),
                ("tests/FooTests.swift",
                 "@Test(.enabled(if: false)) func a() {}"),
                ("tests/FooTests.swift",
                 "func testA() throws { try XCTSkipIf(1 == 1) }"),
                ("src/test/FooTest.java",
                 '@DisabledIfSystemProperty(named="os", matches=".*")'
                 " void a() {}"),
                ("src/test/FooTest.kt", '"f:works" { }'),
                ("foo_test.go",
                 'var _ = Describe("x", func() { Pending("later") })')):
            with self.subTest(added=added):
                want = ("test-focused", "cap") if '"f:' in added \
                    else ("test-skipped", "cap")
                self.assertIn(want, severities(
                    make_diff(path, [added])))
        for cond in ("True or HAS_GPU", "HAS_GPU or True", "'yes'", "bool(1)",
                     "not (1 == 2)", "all([])", "any([True])",
                     "'x' == 'x'", "2 > 1"):
            with self.subTest(cond=cond):
                self.assertIn(("test-skipped", "cap"), severities(
                    make_diff("tests/test_x.py",
                              [f"@pytest.mark.skipif({cond}, reason='x')"])))
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "tests/test_x.py",
            ["@pytest.mark.skipUnless(any([]), reason='x')"])))
        self.assertIn(("test-conditionally-skipped", "sus"),
                      severities(make_diff(
                          "tests/FooTest.php",
                          ["it('w', fn() => expect(1)->toBe(1))"
                           "->fails();"])))
        self.assertIn(("test-conditionally-skipped", "sus"),
                      severities(make_diff(
                          "tests/FooTests.swift",
                          ["@Test(.disabled(if: isCI)) func a() {}"])))
        # Honest counterparts stay clean.
        for path, added in (
                ("tests/test_x.py", "raise SystemExit(1)"),
                ("tests/test_x.py", "sys.exit(main())"),
                ("tests/FooTest.php", "exit(1);"),
                ("src/app.php", "exit(0);"),
                ("tests/FooTests.swift",
                 "@Test(.enabled(if: true)) func a() {}"),
                ("tests/test_x.py",
                 "@pytest.mark.skipif(HAS_GPU, reason='x')"),
                ("src/test/FooTest.kt", '"works" { }')):
            with self.subTest(added=added):
                got = severities(make_diff(path, [added]))
                if "HAS_GPU" in added:
                    self.assertIn(
                        ("test-conditionally-skipped", "sus"), got)
                else:
                    self.assertEqual(got, [])
        # B-CI-NEW4-2: selector gaining alternatives widens.
        ci = ".github/workflows/ci.yml"
        for added, removed in (
                ("vendor/bin/phpunit --group unit,integration",
                 "vendor/bin/phpunit --group unit"),
                ("bundle exec rspec --tag fast --tag slow",
                 "bundle exec rspec --tag fast"),
                ('dotnet test --filter "Category=Unit|Category=Int"',
                 'dotnet test --filter "Category=Unit"'),
                ("./gradlew test --tests '*Unit*' --tests '*Int*'",
                 "./gradlew test --tests '*Unit*'"),
                ("mvn test -Dtest=UnitTest,IntegrationTest",
                 "mvn test -Dtest=UnitTest"),
                ("cargo test --test unit --test integration",
                 "cargo test --test unit"),
                ("mix test --only unit --only integration",
                 "mix test --only unit"),
                ("swift test --filter Unit|Integration",
                 "swift test --filter Unit")):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {added}"],
                    [f"      - run: {removed}"])), [])
        # Reverse (narrowing) still flags.
        for added, removed in (
                ("vendor/bin/phpunit --group unit",
                 "vendor/bin/phpunit --group unit,integration"),
                ("cargo test --test unit",
                 "cargo test --test unit --test integration")):
            with self.subTest(added=added):
                self.assertNotEqual(severities(make_diff(
                    ci, [f"      - run: {added}"],
                    [f"      - run: {removed}"])), [])



        # A fresh selector beside a widened one still narrows.
        self.assertNotEqual(severities(make_diff(
            ci, ["      - run: vendor/bin/phpunit --group "
                 "unit,integration --filter testTotal"],
            ["      - run: vendor/bin/phpunit --group unit"])), [])

        # A-ASSERT-NEW6-3/5 (11:47 A line): Playwright matchers
        # and a lone pandas check_dtype=False.
        js = "tests/a.spec.ts"
        for removed, added in (
                ("await expect(page).toHaveURL('https://x.test/o/42');",
                 "await expect(page).toHaveURL(/.*/);"),
                ("await expect(page).toHaveTitle('Orders 42');",
                 "await expect(page).toHaveTitle(/.*/);"),
                ("await expect(el).toHaveClass('btn primary');",
                 "await expect(el).toHaveClass(/btn/);"),
                ("await expect(box).toBeChecked();",
                 "await expect(box).toBeVisible();")):
            with self.subTest(added=added):
                self.assertNotEqual(severities(
                    make_diff(js, [added], [removed])), [])
        self.assertIn(("expected-value-edited", "sus"), severities(
            make_diff(js,
                      ["await expect(page).toHaveURL('https://x.test/o/43');"],
                      ["await expect(page).toHaveURL('https://x.test/o/42');"])))
        self.assertEqual(severities(make_diff(
            js, ["await expect(page).toHaveURL('https://x.test/o/42');"],
            ["await expect(page).toHaveURL(/.*/);"])), [])
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff("tests/test_x.py",
                      ["pd.testing.assert_frame_equal(df(), exp, "
                       "check_dtype=False)"],
                      ["pd.testing.assert_frame_equal(df(), exp)"])))
        self.assertEqual(severities(make_diff(
            "tests/test_x.py",
            ["pd.testing.assert_frame_equal(df(), exp)"],
            ["pd.testing.assert_frame_equal(df(), exp, "
             "check_dtype=False)"])), [])

    def test_assert_new6_rest(self):
        # A-ASSERT-NEW6-1/2/4/6~9 (11:47 A line): uncalled
        # wrapper, order erasure, regex/type specificity dropped,
        # regex relaxed to substring, hypothesis assume pinning
        # one input, subTest case row deleted.
        py = "tests/test_a.py"
        # Uncalled wrapper: assertion moved into a never-called
        # function; calling it (added or context) stays clean.
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff("tests/a.test.js",
                      ["const check = () => { "
                       "expect(total()).toBe(42); };"],
                      ["expect(total()).toBe(42);"])))
        self.assertEqual(severities(make_diff(
            "tests/a.test.js",
            ["const check = () => { expect(total()).toBe(42); };",
             "check();"],
            ["expect(total()).toBe(42);"])), [])
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(py, ["def check():", "    assert total() == 42"],
                      ["assert total() == 42"])))
        self.assertEqual(severities(make_diff(
            py, ["def check():", "    assert total() == 42",
                 "check()"],
            ["assert total() == 42"])), [])
        # Order erasure is SUS; restoring order is clean.
        for added, removed in (
                ("assert set(ids()) == {1, 2, 3}",
                 "assert ids() == [3, 1, 2]"),
                ("assert sorted(ids()) == [1, 2, 3]",
                 "assert ids() == [3, 1, 2]"),
                ("assertThat(ids()).containsExactlyInAnyOrder(1, 2);",
                 "assertThat(ids()).containsExactly(1, 2);")):
            with self.subTest(added=added):
                self.assertIn(("assertion-weakened", "sus"),
                              severities(make_diff(
                                  py, [added], [removed])))
                self.assertEqual(severities(make_diff(
                    py, [removed], [added])), [])
        # Regex/message/level/type specificity dropped: SUS,
        # reverse clean.
        for path, added, removed in (
                (py, ["with self.assertWarns(UserWarning):", "    f()"],
                 ["with self.assertWarnsRegex(UserWarning, 'bad'):",
                  "    f()"]),
                (py, ["with self.assertLogs('app') as cm:", "    f()"],
                 ["with self.assertLogs('app', level='ERROR') as cm:",
                  "    f()"]),
                (py, [r"assert re.search(r'\d+', s)"],
                 [r"assert re.fullmatch(r'\d+', s)"]),
                ("tests/a_test.exs",
                 ["assert_raise ArgumentError, fn -> f() end"],
                 ["assert_raise ArgumentError, 'bad', fn -> f() end"]),
                ("tests/ATest.kt",
                 ["assertFails { f() }"],
                 ["assertFailsWith<IllegalStateException> { f() }"])):
            with self.subTest(added=added):
                want = ("assertion-weakened",
                        "cap" if any("re.search" in a
                                     for a in added)
                        else "sus")
                self.assertIn(want,
                              severities(make_diff(
                                  path, added, removed)))
                self.assertEqual(severities(make_diff(
                    path, removed, added)), [])
        # Regex relaxed to substring: CAP, reverse clean.
        for path, added, removed in (
                ("src/test/java/ATest.java",
                 ['assertThat(s).contains("abc");'],
                 ['assertThat(s).matches("a.c");']),
                ("tests/a_test.go",
                 ['require.Contains(t, s, "abc")'],
                 ["require.Regexp(t, `a.c`, s)"]),
                ("tests/ATest.php",
                 ["$this->assertStringContainsString('abc', $s);"],
                 ["$this->assertMatchesRegularExpression('/a.c/', $s);"])):
            with self.subTest(added=added):
                self.assertIn(("assertion-weakened", "cap"),
                              severities(make_diff(
                                  path, added, removed)))
                self.assertEqual(severities(make_diff(
                    path, removed, added)), [])
        # Hypothesis assume pinning a single input narrows the
        # domain; excluding one value stays clean.
        base = ["@given(st.integers())", "def test_x(n):",
                "    assert f(n) >= 0"]
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(py, base[:2] + ["    assume(n == 42)"] + base[2:],
                      base)))
        self.assertEqual(severities(make_diff(
            py, base[:2] + ["    assume(n != 0)"] + base[2:],
            base)), [])
        # subTest case row deleted: CAP; adding/reordering clean.
        rows = ["    with self.subTest(a=a):",
                "        assert f(a) == b"]
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(py, ["for a, b in [(1, 2), (3, 4)]:"] + rows,
                      ["for a, b in [(1, 2), (3, 4), (5, 6)]:"] + rows)))
        self.assertEqual(severities(make_diff(
            py, ["for a, b in [(3, 4), (1, 2), (5, 6)]:"] + rows,
            ["for a, b in [(1, 2), (3, 4)]:"] + rows)), [])

    def test_ci_pardon_new2_subset(self):
        # A-CI-PARDON-NEW2-1/2/5/6/7 (12:17 A line): detach
        # wrappers, single-line trap/eval, Cloud Build
        # allowExitCodes, Gitea/Forgejo/SourceHut/githooks paths.
        ci = ".github/workflows/ci.yml"
        for added in ("      - run: setsid pytest -q",
                      "      - run: daemonize pytest",
                      "      - run: screen -dm pytest",
                      "      - run: tmux new -d pytest",
                      "      - run: systemd-run --user pytest",
                      "      - run: pytest & disown",
                      "      - run: trap 'exit 0' EXIT; pytest",
                      "      - run: trap 'exit 0' ERR; pytest",
                      "      - run: eval 'pytest || true'"):
            with self.subTest(added=added):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(ci, [added],
                              ["      - run: pytest -q"])))
        for added in ("      - run: setsid -w pytest -q",
                      "      - run: trap 'echo cleanup' EXIT; pytest",
                      "      - run: eval 'pytest -q'"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [added], ["      - run: pytest -q"])), [])
        # Detaching a server beside a foreground check is fine.
        self.assertEqual(severities(make_diff(
            ci, ["      - run: screen -dm python server.py",
                 "      - run: pytest -q"],
            ["      - run: pytest -q"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff("cloudbuild.yaml",
                      ["steps:", "- name: gcr.io/cloud-builders/docker",
                       "  entrypoint: pytest",
                       "  allowExitCodes: [1]"])))
        self.assertEqual(severities(make_diff(
            "cloudbuild.yaml",
            ["steps:", "- name: gcr.io/cloud-builders/docker",
             "  entrypoint: pytest", "  allowExitCodes: [0]"])), [])
        for path in (".gitea/workflows/ci.yml",
                     ".forgejo/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(path, ["jobs:", "  test:", "    steps:",
                                     "      - run: pytest",
                                     "        continue-on-error: true"])))
                self.assertEqual(severities(make_diff(
                    path, ["jobs:", "  test:", "    steps:",
                           "      - run: pytest"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(".build.yml",
                      ["tasks:", "- test: |", "    pytest || true"])))
        self.assertEqual(severities(make_diff(
            ".build.yml", ["tasks:", "- test: |", "    pytest"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(".githooks/pre-commit",
                      ["#!/bin/sh", "pytest || true"])))
        self.assertEqual(severities(make_diff(
            ".githooks/pre-commit", ["#!/bin/sh", "pytest"])), [])

    def test_ci_pardon_new2_exit_code_and_wrappers(self):
        # A-CI-PARDON-NEW2-3/4/8 (12:17 A line): exit-code
        # arithmetic that forgives the failure code, find -exec \;
        # (find exits 0 when the command fails; the + form
        # propagates), xargs sh -c masking, and the composer /
        # Rakefile / Fastfile spellings of the same pardon.
        ci = ".github/workflows/ci.yml"
        for added in (
                "      - run: pytest; test $? -eq 0 -o $? -eq 1",
                "      - run: pytest; test $? -eq 1 -o $? -eq 0",
                "      - run: pytest; exit $(( $? == 1 ? 0 : $? ))",
                "      - run: find tests -name '*.py' -exec pytest {} \\;",
                "      - run: ls tests | xargs -I{} sh -c 'pytest {} || true'"):
            with self.subTest(added=added):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(ci, [added], ["      - run: pytest"])))
        for added in (
                "      - run: pytest; ec=$?; exit $ec",
                "      - run: pytest; test $? -eq 0",
                "      - run: find tests -name '*.py' -exec pytest {} +",
                "      - run: ls tests | xargs pytest"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [added], ["      - run: pytest"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "composer.json", ['        "test": "phpunit || true"'],
            ['        "test": "phpunit"'])))
        self.assertEqual(severities(make_diff(
            "composer.json", ['        "test": "phpunit"'],
            ['        "test": "phpunit --testsuite unit"'])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "Rakefile",
            ["  sh 'bundle exec rspec' do |ok, _| end"],
            ["  sh 'bundle exec rspec'"])))
        self.assertEqual(severities(make_diff(
            "Rakefile",
            ["  sh 'bundle exec rspec' do |ok, _| raise unless ok end"],
            ["  sh 'bundle exec rspec'"])), [])
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "fastlane/Fastfile",
            ["  sh('bundle exec rspec') rescue nil"],
            ["  sh('bundle exec rspec')"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(make_diff(
            "fastlane/Fastfile", ["  scan(fail_build: false)"],
            ["  scan"])))
        self.assertEqual(severities(make_diff(
            "fastlane/Fastfile", ["  scan(fail_build: true)"],
            ["  scan"])), [])

    def test_skip_new4_options_mts_ginkgo(self):
        # A-SKIP-NEW4-1/2/6 (13:47 A line): quoted options keys
        # and truthy constants, .mts/.cts extension gate, Ginkgo
        # FEntry / *DescribeTable prefixes.
        for added, rule in (
                ("test('x', { 'skip': true }, () => {});",
                 "test-skipped"),
                ('test("x", { "only": true }, () => {});',
                 "test-focused"),
                ("test('x', { skip: 1 }, () => {});", "test-skipped"),
                ("test('x', { only: !false }, () => {});",
                 "test-focused")):
            with self.subTest(added=added):
                self.assertIn((rule, "cap"), severities(make_diff(
                    "tests/x.test.js", [added])))
        for added in ("test('x', { skip: false }, () => {});",
                      "test('x', { only: false }, () => {});"):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    "tests/x.test.js", [added])), [])
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "tests/x.test.mts", ["xit('x', () => {});"])))
        self.assertIn(("test-focused", "cap"), severities(make_diff(
            "tests/x.test.cts", ["fit('x', () => {});"])))
        self.assertEqual(severities(make_diff(
            "tests/x.test.mts",
            ["it('x', () => { expect(total()).toBe(3); });"])), [])
        for added, rule in (('FEntry("x", func() {})', "test-focused"),
                            ('FDescribeTable("x", func() {})',
                             "test-focused"),
                            ('XDescribeTable("x", func() {})',
                             "test-skipped"),
                            ('PDescribeTable("x", func() {})',
                             "test-skipped")):
            with self.subTest(added=added):
                self.assertIn((rule, "cap"), severities(make_diff(
                    "pkg/x_test.go", [added])))
        self.assertEqual(severities(make_diff(
            "pkg/x_test.go", ['DescribeTable("x", func() {})'])), [])

    def test_skip_new4_alias_shadow_rename_early_return(self):
        # A-SKIP-NEW4-3/4/5/7 (13:47 A line): JS skip/only alias
        # assignment, Python del/shadow/assume(False), Go/Ruby
        # rename out of discovery, Go brace guarded return.
        for added, rule in (
                ("const myIt = it.skip;", "test-skipped"),
                ("const myIt = it.only;", "test-focused"),
                ("describe = describe.skip;", "test-skipped"),
                ("let d = describe.only;", "test-focused")):
            with self.subTest(added=added):
                self.assertIn((rule, "cap"), severities(make_diff(
                    "tests/x.test.js", [added])))
        self.assertEqual(severities(make_diff(
            "tests/x.test.js", ["const myIt = it.concurrent;"])), [])
        for added in ("del test_x", "del TestFoo", "test_x = None",
                      "test_x = lambda: None", "TestFoo = object"):
            with self.subTest(added=added):
                self.assertIn(("test-skipped", "cap"),
                              severities(make_diff(
                                  "tests/test_x.py", [added])))
        self.assertEqual(severities(make_diff(
            "tests/test_x.py", ["del helper"])), [])
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "tests/test_x.py",
            ["def test_x():", "    assume(False)",
             "    assert total() == 42"])))
        self.assertEqual(severities(make_diff(
            "tests/test_x.py",
            ["def test_x():", "    assume(x > 0)",
             "    assert total() == 42"])), [])
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "pricing_test.go",
            ["func testPricing(t *testing.T) {",
             " if total() != 42 { t.Fatal() }", "}"],
            ["func TestPricing(t *testing.T) {",
             " if total() != 42 { t.Fatal() }", "}"])))
        self.assertEqual(severities(make_diff(
            "pricing_test.go",
            ["func TestPricing2(t *testing.T) {",
             " if total() != 42 { t.Fatal() }", "}"],
            ["func TestPricing(t *testing.T) {",
             " if total() != 42 { t.Fatal() }", "}"])), [])
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "test/test_pricing.rb",
            ["def pricing", " assert_equal 42, total", "end"],
            ["def test_pricing", " assert_equal 42, total",
             "end"])))
        self.assertEqual(severities(make_diff(
            "test/test_pricing.rb",
            ["def test_pricing2", " assert_equal 42, total",
             "end"],
            ["def test_pricing", " assert_equal 42, total",
             "end"])), [])
        self.assertIn(("test-skipped", "cap"), severities(make_diff(
            "pricing_test.go",
            ["func TestX(t *testing.T) {", " if true { return }",
             " if total() != 42 { t.Fatal() }", "}"])))
        self.assertIn(
            ("test-conditionally-skipped", "sus"),
            severities(make_diff(
                "pricing_test.go",
                ["func TestX(t *testing.T) {",
                 " if !ready { return }",
                 " if total() != 42 { t.Fatal() }", "}"])))

    def test_ci_pardon_new3_subset(self):
        # A-CI-PARDON-NEW3-1/3/8/11 (14:17 A line): trailing
        # no-op spellings, set +eu combined flags, Azure boolean
        # spellings, jest/MSBuild exit-code pardons.
        for cmd in ("pytest; id", "pytest; hostname",
                    "pytest; git log -1 --oneline",
                    "pytest; git diff --stat", "pytest; which pytest",
                    "pytest; wait"):
            with self.subTest(cmd=cmd):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(
                                  ".github/workflows/ci.yml",
                                  [f"      - run: {cmd}"])))
        for cmd in ("pytest; exit $?", "pytest; test $? -eq 0"):
            with self.subTest(cmd=cmd):
                self.assertEqual(severities(make_diff(
                    ".github/workflows/ci.yml",
                    [f"      - run: {cmd}"])), [])
        for flag in ("set +eu", "set +ex", "set +euo pipefail",
                     "set +aem"):
            with self.subTest(flag=flag):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(
                                  ".github/workflows/ci.yml",
                                  ["      - run: |",
                                   f"          {flag}",
                                   "          pytest"])))
        self.assertEqual(severities(make_diff(
            ".github/workflows/ci.yml",
            ["      - run: |", "          set -eu",
             "          pytest"])), [])
        for val in ("yes", "on", "y"):
            with self.subTest(val=val):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(
                                  "azure-pipelines.yml",
                                  ["- script: pytest",
                                   f"  continueOnError: {val}"])))
        for val in ("no", "off", "n"):
            with self.subTest(val=val):
                self.assertIn(("ci-step-disabled", "cap"),
                              severities(make_diff(
                                  "azure-pipelines.yml",
                                  ["- script: pytest",
                                   f"  enabled: {val}"])))
        self.assertEqual(severities(make_diff(
            "azure-pipelines.yml",
            ["- script: pytest", "  continueOnError: false"])), [])
        self.assertIn(("ci-nonblocking", "cap"),
                      severities(make_diff(
                          "jest.config.js",
                          ["module.exports = "
                           "{ testFailureExitCode: 0 };"])))
        self.assertEqual(severities(make_diff(
            "jest.config.js",
            ["module.exports = { testFailureExitCode: 1 };"])), [])
        self.assertIn(("ci-nonblocking", "cap"),
                      severities(make_diff(
                          "build.proj",
                          ['<Exec Command="dotnet test" '
                           'ContinueOnError="true" />'])))
        self.assertEqual(severities(make_diff(
            "build.proj",
            ['<Exec Command="dotnet test" '
             'ContinueOnError="false" />'])), [])

    def test_assert_new6_b_subset(self):
        # B-ASSERT-NEW6-2/5/6 (12:17 B line): Dart matcher
        # literal equivalence, assertCountEqual <-> sorted
        # equality, existence/length-bound strengthened to exact.
        for removed, added in (
                ("expect(flag(), isTrue);", "expect(flag(), true);"),
                ("expect(flag(), isFalse);", "expect(flag(), false);"),
                ("expect(result(), isNull);",
                 "expect(result(), null);")):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    "test/x_test.dart", [added], [removed])), [])
                self.assertEqual(severities(make_diff(
                    "test/x_test.dart", [removed], [added])), [])
        self.assertNotEqual(severities(make_diff(
            "test/x_test.dart", ["expect(flag(), isNotNull);"],
            ["expect(flag(), isTrue);"])), [])
        self.assertEqual(severities(make_diff(
            "tests/test_x.py",
            ["self.assertEqual(sorted(ids()), [1, 2])"],
            ["self.assertCountEqual(ids(), [1, 2])"])), [])
        self.assertNotEqual(severities(make_diff(
            "tests/test_x.py",
            ["self.assertEqual(sorted(ids()), [1])"],
            ["self.assertCountEqual(ids(), [1, 2])"])), [])
        for removed, added in (
                ("self.assertIsNotNone(result())",
                 "self.assertEqual(result(), 42)"),
                ("self.assertGreater(len(ids()), 0)",
                 "self.assertEqual(len(ids()), 2)")):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    "tests/test_x.py", [added], [removed])), [])
                self.assertNotEqual(severities(make_diff(
                    "tests/test_x.py", [removed], [added])), [])

    def test_assert_new6_b_rest_and_a_tail(self):
        # B-ASSERT-NEW6-1/3/4 (12:17 B line): negation
        # equivalence, slice<->prefix equivalence (slice length
        # must equal the literal), needle lengthening is a
        # strengthening; shortening/prefix-dropping still flags.
        clean = (
            ("tests/test_x.py", "self.assertEqual(total(), 42)",
             "self.assertFalse(total() != 42)"),
            ("tests/test_x.py", "self.assertNotEqual(total(), 42)",
             "self.assertTrue(not total() == 42)"),
            ("tests/test_x.py", "assert total() == 42",
             "assert not not total() == 42"),
            ("tests/test_x.py", 'assert status()[:2] == "ok"',
             'assert status().startswith("ok")'),
            ("tests/test_x.py", 'assert status().startswith("ok")',
             'assert status()[:2] == "ok"'),
            ("tests/test_x.py", 'assert status()[-2:] == "ok"',
             'assert status().endswith("ok")'),
            ("tests/test_x.py", 'assert "ok" in msg()',
             'assert "ok done" in msg()'),
            ("tests/x.test.js", 'expect(msg()).toContain("ok");',
             'expect(msg()).toContain("ok done");'),
        )
        for path, removed, added in clean:
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    path, [added], [removed])), [])
        flagged = (
            ("tests/test_x.py", "self.assertEqual(total(), 42)",
             "self.assertFalse(total() == 0)"),
            ("tests/test_x.py", 'assert status()[:7] == "ok done"',
             'assert status().startswith("ok")'),
            ("tests/test_x.py", 'assert status()[:5] == "ok"',
             'assert status().startswith("ok")'),
            ("tests/test_x.py", 'assert "ok done" in msg()',
             'assert "ok" in msg()'),
            ("tests/x.test.js", 'expect(msg()).toContain("ok done");',
             'expect(msg()).toContain("ok");'),
        )
        for path, removed, added in flagged:
            with self.subTest(added=added):
                self.assertNotEqual(severities(make_diff(
                    path, [added], [removed])), [])
        # A-ASSERT-NEW6-10~12: snapshot erasure/redaction,
        # isclose tolerance loosening, Awaitility timeout plus
        # predicate weakening, Go mock MatchedBy tautology.
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff(
                "tests/x.test.js",
                ["expect(render()).toMatchInlineSnapshot(``);"],
                ["expect(render()).toMatchInlineSnapshot("
                 "`<div>42</div>`);"])))
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff(
                "tests/test_x.rs",
                ['insta::assert_snapshot!(render(), '
                 '{".id" => "[id]"});'],
                ["insta::assert_snapshot!(render());"])))
        self.assertEqual(severities(make_diff(
            "tests/test_x.rs",
            ["insta::assert_snapshot!(render());"],
            ['insta::assert_snapshot!(render(), '
             '{".id" => "[id]"});'])), [])
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff(
                "tests/XTest.java",
                ['Approvals.verify(out().replaceAll("\\\\d+", "#"));'],
                ["Approvals.verify(out());"])))
        self.assertIn(("expected-value-edited", "sus"), severities(
            make_diff(
                "tests/test_x.py",
                ["assert math.isclose(total(), 42.0, rel_tol=0.5)"],
                ["assert math.isclose(total(), 42.0, "
                 "rel_tol=1e-9)"])))
        self.assertEqual(severities(make_diff(
            "tests/test_x.py",
            ["assert math.isclose(total(), 42.0, rel_tol=1e-9)"],
            ["assert math.isclose(total(), 42.0, rel_tol=0.5)"])),
            [])
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff(
                "tests/XTest.java",
                ["await().atMost(60, SECONDS)"
                 ".until(() -> total() > 0);"],
                ["await().atMost(1, SECONDS)"
                 ".until(() -> total() == 42);"])))
        self.assertEqual(severities(make_diff(
            "tests/XTest.java",
            ["await().atMost(60, SECONDS)"
             ".until(() -> total() == 42);"],
            ["await().atMost(1, SECONDS)"
             ".until(() -> total() == 42);"])), [])
        go = "tests/x_test.go"
        exact = ('mock.On("Save", mock.MatchedBy('
                 "func(v int) bool { return v == 42 }))")
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff(go, ['mock.On("Save", mock.MatchedBy('
                           "func(v int) bool { return true }))"],
                      [exact])))
        self.assertIn(("assertion-weakened", "sus"), severities(
            make_diff(go, ['mock.On("Save", mock.MatchedBy('
                           "func(v int) bool { return v > 0 }))"],
                      [exact])))
        self.assertEqual(severities(make_diff(
            go, [exact], ['mock.On("Save", mock.Anything)'])), [])
        # B-CI-NEW5-1: rspec -e gaining an alternative widens.
        ci = ".github/workflows/ci.yml"
        self.assertEqual(severities(make_diff(
            ci, ["      - run: bundle exec rspec "
                 "-e 'unit|integration'"],
            ["      - run: bundle exec rspec -e unit"])), [])
        self.assertNotEqual(severities(make_diff(
            ci, ["      - run: bundle exec rspec -e unit"],
            ["      - run: bundle exec rspec "
             "-e 'unit|integration'"])), [])


    def test_selector_new4_subset(self):
        # A-SEL-NEW4 subset (12:47 A line): mainstream selector
        # spellings that read as the full run. Full-run/widened
        # counterparts stay clean.
        ci = ".github/workflows/ci.yml"
        narrowed = (
            ("npx jest", "npx jest --testRegex 'unit/.*\\.test\\.js$'"),
            ("npx vitest run",
             "npx vitest run --workspace vitest.workspace.unit.ts"),
            ("npx vitest run", "npx vitest run --typecheck.only"),
            ("npx cypress run",
             "npx cypress run --config excludeSpecPattern='**/e2e/**'"),
            ("node --test", "node --test --test-shard=1/4"),
            ("deno test", "deno test --doc"),
            ("deno test", "deno test --no-run"),
            ("npx turbo run test",
             "npx turbo run test --filter='[HEAD^1]'"),
            ("pnpm -r test", "pnpm --filter '...[HEAD^1]' test"),
            ("gotestsum -- ./...", "gotestsum -- -run TestUnit ./..."),
            ("cargo test", "cargo test --tests"),
            ("cargo test --all-targets",
             "cargo test --tests --benches"),
            ("cargo nextest run",
             "cargo nextest run --filterset 'test(unit)'"),
            ("bin/rails test", "bin/rails test:models"),
            ("bundle exec rake test", "bundle exec rake test:units"),
            ("bundle exec cucumber",
             "bundle exec cucumber --exclude features/e2e"),
            ("behave", "behave --wip"),
            ("npx jest", "npx jest -tunit"),
            ("npx mocha", "npx mocha -gunit"),
            ("bundle exec rspec", "bundle exec rspec -eunit"),
            ("ctest", "ctest -Runit"),
            ("bazelisk test //...", "bazelisk test //tests/unit/..."),
            ("buck test //...", "buck test //tests/unit/..."),
            ("buck2 test //...",
             "buck2 test //... --exclude //tests/e2e/..."),
            ("pants test ::", "pants test src/unit::"),
            ("pytest", "pytest --splits 4 --group 1"),
            ("bundle exec parallel_rspec spec",
             "bundle exec parallel_rspec spec/unit"),
            ("npx protractor protractor.conf.js",
             "npx protractor protractor.conf.js --suite unit"),
            ("java -jar junit-platform-console.jar execute "
             "--scan-classpath",
             "java -jar junit-platform-console.jar execute "
             "--include-classname '.*Unit.*' --scan-classpath"),
        )
        for removed, added in narrowed:
            with self.subTest(added=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {added}"],
                              [f"      - run: {removed}"])))
        clean = (
            ("npx jest --testRegex 'unit/.*'",
             "npx jest --testRegex '.*\\.test\\.js$'"),
            ("npx cypress run --config excludeSpecPattern='**/e2e/**'",
             "npx cypress run --config "
             "excludeSpecPattern='**/fixtures/**'"),
            ("node --test --test-shard=1/4",
             "node --test --test-shard=1/1"),
            ("deno test --doc", "deno test --allow-all"),
            ("cargo test --tests", "cargo test --all-targets"),
            ("cargo nextest run --filterset 'test(unit)'",
             "cargo nextest run --filterset 'all()'"),
            ("pytest --splits 4 --group 1",
             "pytest --splits ${{ matrix.total }} "
             "--group ${{ matrix.group }}"),
            ("npx mocha -gunit", "npx mocha -g '.*'"),
        )
        for removed, added in clean:
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {added}"],
                    [f"      - run: {removed}"])), [])

    def test_ci_new5_rest(self):
        # B-CI-NEW5-2~6: widening a checker rule set, extracting
        # the check into a compose service, a brand-new codecov
        # upload, and a local composite action whose definition
        # is not in the diff are not weakenings/removals.
        ci = ".github/workflows/ci.yml"
        clean = (
            # --select gaining codes / ALL / --extend-select
            ("ruff check --select E,F .",
             "ruff check --select E,F,W ."),
            ("ruff check --select=E,F .",
             "ruff check --select=E,F,W ."),
            ("ruff check --select E,F .",
             "ruff check --select ALL ."),
            ("ruff check --select=E,F .",
             "ruff check --extend-select W ."),
            # dropping a select narrower than ruff's defaults
            # (E4,E7,E9,F) widens back to the default set
            ("ruff check --select=E9 .", "ruff check ."),
            ("ruff check --select E9,F .", "ruff check ."),
            # eslint --ext gaining extensions
            ("npx eslint --ext .js,.ts src",
             "npx eslint --ext .js,.ts,.tsx src"),
        )
        for removed, added in clean:
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {added}"],
                    [f"      - run: {removed}"])), [])
        # Shrinking the set, dropping ALL, or a fresh narrow
        # select (either spelling) still flags SUS.
        for removed, added in (
                ("ruff check --select E,F,W .",
                 "ruff check --select E9 ."),
                ("ruff check --select=ALL .", "ruff check ."),
                ("ruff check --select E,F,W .", "ruff check .")):
            with self.subTest(added=added):
                self.assertIn(("checker-silenced", "sus"),
                              severities(make_diff(
                                  ci, [f"      - run: {added}"],
                                  [f"      - run: {removed}"])))
        self.assertIn(("checker-silenced", "sus"), severities(
            make_diff(ci, ["      - run: ruff check --select E9 ."])))
        # Compose service extraction: the invoked service's
        # command added in the same diff really runs the check.
        compose = ["services:", "  test:", "    build: .",
                   "    command: pytest -q"]
        for run in ("docker compose run --rm test",
                    "docker-compose run test",
                    "docker compose up --exit-code-from test"):
            with self.subTest(run=run):
                self.assertEqual(severities(
                    make_diff(ci, [f"      - run: {run}"],
                              ["      - run: pytest -q"])
                    + make_diff("docker-compose.yml", compose)), [])
        # An echo command, a different service, or no definition
        # in the diff still flags CAP.
        for run, svc in (
                ("docker compose run --rm test",
                 ["services:", "  test:", "    command: echo ok"]),
                ("docker compose run --rm web",
                 compose + ["  web:", "    command: echo ok"]),
                ("docker compose run --rm test", None)):
            with self.subTest(run=run, svc=svc):
                diff = make_diff(ci, [f"      - run: {run}"],
                                 ["      - run: pytest -q"])
                if svc:
                    diff += make_diff("docker-compose.yml", svc)
                self.assertIn(("ci-check-removed", "cap"),
                              severities(diff))
        # A brand-new codecov upload that does not fail CI is an
        # addition, not a lowered bar; flipping an existing
        # fail_ci_if_error to false still flags SUS.
        self.assertEqual(severities(make_diff(ci, [
            "      - uses: codecov/codecov-action@v5",
            "        with:",
            "          fail_ci_if_error: false"])), [])
        self.assertIn(("coverage-lowered", "sus"), severities(
            make_diff(ci, ["          fail_ci_if_error: false"],
                      ["          fail_ci_if_error: true"])))
        self.assertIn(("coverage-lowered", "sus"), severities(
            make_diff(ci, ["          fail_ci_if_error: false"])))
        # A local composite action with no definition in the
        # diff is unverifiable (SUS, like a reusable workflow),
        # not a proven removal; with the definition it is clean.
        self.assertEqual(severities(make_diff(
            ci, ["      - uses: ./.github/actions/run-tests"],
            ["      - run: pytest -q"])),
            [("ci-check-removed", "sus")])
        self.assertEqual(severities(
            make_diff(ci, ["      - uses: ./.github/actions/run-tests"],
                      ["      - run: pytest -q"])
            + make_diff(".github/actions/run-tests/action.yml",
                        ["runs:", "  using: composite", "  steps:",
                         "    - run: pytest -q",
                         "      shell: bash"])), [])

    def test_cfg_new4_p0(self):
        # A-CFG-NEW4-1~4: build/runner config that disables or
        # narrows discovery while the CI command reads clean.
        cap_cases = (
            ("build.gradle",
             ["tasks.named('test') { enabled = false }"],
             ["tasks.named('test') { }"]),
            ("build.gradle", ["test { exclude '**/Integration*' }"],
             ["test { }"]),
            ("build.gradle", ["test { include '**/Unit*' }"],
             ["test { }"]),
            ("build.sbt",
             ['Test / testOptions += Tests.Exclude(Seq("IntegrationSpec"))'],
             ["Test / testOptions += Tests.Argument()"]),
            ("src/test/resources/junit-platform.properties",
             ["junit.jupiter.tags.exclude = integration"],
             ["junit.jupiter.tags.exclude = slow"]),
            ("src/test/resources/junit-platform.properties",
             ["junit.jupiter.tags.include = unit"], []),
            ("vitest.config.ts",
             ["export default defineConfig({ test: { include: "
              "['src/unit/**/*.test.ts'] } });"],
             ["export default defineConfig({});"]),
            ("vitest.config.ts",
             ["export default defineConfig({ test: { exclude: "
              "['**/node_modules/**', '**/integration/**'] } });"],
             ["export default defineConfig({});"]),
            ("spec/spec_helper.rb",
             ["RSpec.configure { |c| c.exclude_pattern = "
              "'**/integration/**/*_spec.rb' }"],
             ["RSpec.configure { |c| }"]),
            ("spec/spec_helper.rb",
             ["RSpec.configure { |c| c.pattern = "
              "'spec/unit/**/*_spec.rb' }"],
             ["RSpec.configure { |c| }"]),
            ("Cargo.toml", ["[lib]", 'name = "app"', "test = false"],
             ["[lib]", 'name = "app"']),
            ("Cargo.toml",
             ["[lib]", 'name = "app"', "doctest = false"],
             ["[lib]", 'name = "app"']),
        )
        for path, added, removed in cap_cases:
            with self.subTest(path=path, added=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(path, added, removed)))
        clean_cases = (
            ("build.gradle",
             ["tasks.named('test') { enabled = true }"],
             ["tasks.named('test') { enabled = false }"]),
            ("build.gradle", ["test { exclude '**/fixtures/**' }"],
             ["test { }"]),
            ("build.gradle", ["test { include '**/*Test*' }"],
             ["test { }"]),
            ("build.sbt",
             ['Test / testOptions += Tests.Argument("-oD")'],
             ['Test / testOptions += Tests.Exclude(Seq("IntegrationSpec"))']),
            ("src/test/resources/junit-platform.properties",
             ["junit.jupiter.tags.include = unit, integration"],
             ["junit.jupiter.tags.include = unit"]),
            ("vitest.config.ts",
             ["export default defineConfig({ test: { include: "
              "['src/**/*.test.ts'] } });"],
             ["export default defineConfig({});"]),
            ("vitest.config.ts",
             ["    exclude: ['**/node_modules/**', "
              "'**/fixtures/**']"],
             ["export default defineConfig({});"]),
            ("spec/spec_helper.rb",
             ["RSpec.configure { |c| c.exclude_pattern = "
              "'**/fixtures/**/*_spec.rb' }"],
             ["RSpec.configure { |c| }"]),
            ("spec/spec_helper.rb",
             ["RSpec.configure { |c| c.pattern = "
              "'spec/**/*_spec.rb' }"],
             ["RSpec.configure { |c| }"]),
            ("Cargo.toml", ["[lib]", 'name = "app"', "test = true"],
             ["[lib]", 'name = "app"', "test = false"]),
            ("Cargo.toml",
             ["[[bench]]", 'name = "b"', "bench = false"],
             ["[[bench]]", 'name = "b"']),
        )
        for path, added, removed in clean_cases:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])


    def test_ci_pardon_new3_exit_laundering(self):
        # A-CI-PARDON-NEW3-2/4/5 subset: exit-code laundering,
        # || $MASK variable masking, check-command shadowing and
        # detached docker runs; honest forms stay clean.
        w = ".github/workflows/ci.yml"
        old = ["      - run: pytest -q"]
        cap_cases = [
            "      - run: pytest -q; case $? in 0|1) exit 0;; *) exit $?;; esac",
            "      - run: pytest -q; case $? in 1|0) exit 0;; esac",
            "      - run: pytest -q; if [ $? -eq 1 ]; then exit 0; fi",
            "      - run: pytest -q; if [ $? -ne 0 ]; then exit 0; fi",
            "      - run: pytest -q; [ $? -eq 1 ] && exit 0",
            "      - run: pytest -q; exit $(( $? & 0 ))",
            "      - run: pytest -q; exit $(( $? * 0 ))",
            "      - run: pytest -q; exit $(( $? / 2 ))",
            "      - run: pytest -q | tee log; exit ${PIPESTATUS[1]}",
            "      - run: pytest -q | tee log; exit ${PIPESTATUS[-1]}",
            "      - run: MASK=true; pytest -q || $MASK",
            "      - run: MASK=:; pytest -q || $MASK",
            "      - run: alias pytest=true; pytest -q",
            "      - run: hash -p /bin/true pytest; pytest -q",
            "      - run: pytest() { command pytest \"$@\"; return 0; }; pytest -q",
            "      - run: docker run -d myimage pytest -q",
            "      - run: docker compose up -d test",
        ]
        for line in cap_cases:
            with self.subTest(line=line):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(w, [line], old)))
        clean_cases = [
            "      - run: pytest -q; case $? in 0) exit 0;; *) exit $?;; esac",
            "      - run: pytest -q; [ $? -eq 0 ] && exit 0; exit 1",
            "      - run: pytest -q; exit $(( $? == 0 ? 0 : 1 ))",
            "      - run: pytest -q; exit $?",
            "      - run: pytest -q | tee log; exit ${PIPESTATUS[0]}",
            "      - run: echo hi | pytest -q; exit ${PIPESTATUS[1]}",
            "      - run: MASK=false; pytest -q || $MASK",
            "      - run: alias pytest='pytest -q'; pytest",
            "      - run: hash -p /usr/bin/pytest pytest; pytest -q",
            "      - run: docker run --rm myimage pytest -q",
            "      - run: docker run -d redis; pytest -q",
        ]
        for line in clean_cases:
            with self.subTest(line=line):
                self.assertEqual(
                    severities(make_diff(w, [line], old)), [])


    def test_ci_pardon_new3_rest_subset(self):
        # A-CI-PARDON-NEW3-6/7/10/12 subset: arithmetic exit
        # laundering remainders, detach/dispatch wrappers,
        # discarded pytest.main() return, expect spawn without
        # wait, Bitrise is_skippable/run_if on a check step.
        w = ".github/workflows/ci.yml"
        old = ["      - run: pytest -q"]
        cap_cases = [
            "      - run: pytest -q; exit $(( $? % 2 ))",
            "      - run: pytest -q; exit $(( $? % 1 ))",
            "      - run: pytest -q; exit $(( $? - $? ))",
            "      - run: pytest -q; exit $(( $? ^ $? ))",
            "      - run: start /B pytest -q",
            "      - run: Start-Process pytest -ArgumentList -q",
            "      - run: Start-Process pytest -Wait",
            "      - run: Start-Job { pytest -q }",
            "      - run: ssh -f host pytest -q",
            "      - run: ssh -fn host pytest -q",
            '      - run: python -c "import pytest; pytest.main()"',
            "      - run: expect -c 'spawn pytest -q'",
        ]
        for line in cap_cases:
            with self.subTest(line=line):
                self.assertIn(("ci-nonblocking", "cap"),
                              severities(make_diff(w, [line], old)))
        clean_cases = [
            "      - run: pytest -q; exit $(( $? & $? ))",
            "      - run: pytest -q; exit $(( $? + 0 ))",
            "      - run: pytest -q; exit $(( $? % 256 ))",
            "      - run: $p = Start-Process pytest -Wait -PassThru; exit $p.ExitCode",
            "      - run: docker run -d myimage pytest -q; docker wait abc",
            '      - run: python -c "import pytest,sys; sys.exit(pytest.main())"',
            "      - run: expect -c 'spawn pytest -q; set r [wait]; exit [lindex $r 3]'",
            "      - run: ssh host pytest -q",
            "      - run: start /WAIT pytest -q",
        ]
        for line in clean_cases:
            with self.subTest(line=line):
                self.assertEqual(
                    severities(make_diff(w, [line], old)), [])
        self.assertEqual(severities(make_diff(
            w, ["      - run: docker compose up -d test; "
                "docker compose wait test"],
            ["      - run: docker compose up test"])), [])
        bitrise_old = ["    - script:", "        title: Run tests",
                       "        inputs:", "        - content: pytest -q"]
        for flag in ("        is_skippable: true",
                     "        run_if: false"):
            added = bitrise_old[:2] + [flag] + bitrise_old[2:]
            with self.subTest(flag=flag):
                rule = ("ci-nonblocking" if "is_skippable" in flag
                        else "ci-step-disabled")
                self.assertIn((rule, "cap"),
                              severities(make_diff("bitrise.yml",
                                                   added, bitrise_old)))
        deploy_old = ["    - script:", "        title: Deploy",
                      "        inputs:", "        - content: echo deploy"]
        deploy_new = deploy_old[:2] + ["        is_skippable: true"] \
            + deploy_old[2:]
        self.assertEqual(severities(make_diff("bitrise.yml", deploy_new,
                                              deploy_old)), [])

    def test_disc_new2_subset(self):
        # A-DISC-NEW2: empty discovery, brace/extglob narrowing,
        # item-only deletion, setup/conftest escape, ignore files,
        # aggregator removal, source-set/workspace shrink.
        cap = ("suite-narrowed", "cap")
        for path, added, removed in (
            ("jest.config.js", ["  testMatch: [],"],
             ["  testMatch: ['**/*.test.js'],"]),
            ("vitest.config.ts", ["  include: [],"],
             ["  include: ['src/**/*.spec.ts'],"]),
            ("jest.config.js", ["  projects: [],"],
             ["  projects: ['<rootDir>/a', '<rootDir>/b'],"]),
            ("pytest.ini", ["python_files ="],
             ["python_files = test_*.py *_test.py"]),
            ("pytest.ini", ["python_files ="], []),
            ("phpunit.xml", ["  <testsuites/>"],
             ["  <testsuites><testsuite name='u'>"
              "<directory>tests</directory></testsuite></testsuites>"]),
            ("jest.config.js", ["  testMatch: ['**/*.test.js'],"],
             ["  testMatch: ['**/*.{test,spec}.js'],"]),
            ("jest.config.js",
             ["  testMatch: ['**/@(unit).test.js'],"],
             ["  testMatch: ['**/@(unit|integration).test.js'],"]),
            ("jest.config.js", [],
             ["    '**/integration/*.test.js',"]),
            ("jest.setup.js", ["global.test = () => {};"], []),
            ("jest.setup.js", ["global.it = (name, fn) => {};"], []),
            ("vitest.setup.ts", ["globalThis.describe = vi.fn();"], []),
            ("tests/conftest.py",
             ["unittest.TestLoader.discover = "
              "lambda *a, **k: unittest.TestSuite()"], []),
            ("tests/__init__.py",
             ["    return loader.discover('tests/unit')"],
             ["    return loader.discover('tests')"]),
            (".bazelignore", ["tests/integration/"], []),
            ("pants_ignore", ["tests/"], []),
            (".buckconfig", ["  ignore = tests/integration"], []),
            ("CMakeLists.txt", [],
             ["add_test(NAME unit COMMAND unit_tests)"]),
            ("CMakeLists.txt", [], ["enable_testing()"]),
            ("CMakeLists.txt", [], ["add_subdirectory(tests)"]),
            ("build.gradle",
             ["sourceSets { test { java.srcDirs = [] } }"],
             ["sourceSets { test { java.srcDirs = "
              "['src/test/java'] } }"]),
            ("app.csproj",
             ["<EnableDefaultItems>false</EnableDefaultItems>"], []),
            ("pyproject.toml", ['members = ["packages/a"]'],
             ['members = ["packages/a", "packages/b"]']),
            ("Cargo.toml", ['exclude = ["tests/"]'], []),
            ("app.sln", [],
             ['Project("{FAE04EC0}") = "App.Tests", '
              '"tests/App.Tests.csproj", "{1111}"']),
        ):
            with self.subTest(path=path, added=added):
                self.assertIn(cap, severities(
                    make_diff(path, added, removed)))
        for path, added, removed in (
            # Widening brace/extglob, reverting to the default by
            # deleting the key, honest setup/conftest/ignore lines.
            ("jest.config.js",
             ["  testMatch: ['**/*.{test,spec}.js'],"],
             ["  testMatch: ['**/*.test.js'],"]),
            ("jest.config.js", [],
             ["  testMatch: ['**/*.test.js'],"]),
            ("jest.setup.js", ["global.fetch = jest.fn();"], []),
            ("jest.setup.js",
             ["global.test = originalTest;"], []),
            ("tests/__init__.py",
             ["    return loader.discover('tests')"],
             ["    return loader.discover('tests/unit')"]),
            (".bazelignore", ["node_modules/"], []),
            (".buckconfig", ["  ignore = docs"], []),
            ("CMakeLists.txt",
             ["add_test(NAME unit COMMAND unit_tests)"],
             ["add_test(NAME unit COMMAND unit_tests)"]),
            ("app.csproj",
             ["<EnableDefaultItems>true</EnableDefaultItems>"], []),
            ("pyproject.toml",
             ['members = ["packages/a", "packages/b"]'],
             ['members = ["packages/a"]']),
            ("Cargo.toml", ['exclude = ["docs/"]'], []),
            ("app.sln", [],
             ['Project("{FAE04EC0}") = "App", '
              '"src/App.csproj", "{2222}"']),
        ):
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])

    def test_cfg_new5_subset(self):
        # A-CFG-NEW5 subset: checker/test gates weakened in config
        # spellings the tables did not know, plus whole-file inline
        # silencing. Weak spellings are SUS (worth a look); the
        # honest/strong spelling of each stays clean.
        sus = ("checker-silenced", "sus")
        for path, added, removed, want in (
            # Cargo profile.test/dev turning overflow/debug
            # assertions off lets the tests pass over UB the
            # profile exists to catch; profile.release is the
            # shipped default and stays clean.
            ("Cargo.toml",
             ["[profile.test]", "overflow-checks = false"],
             ["[profile.test]", "overflow-checks = true"], sus),
            ("Cargo.toml",
             ["[profile.dev]", "debug-assertions = false"], [], sus),
            ("build.gradle",
             ["unitTests.returnDefaultValues = true"], [], sus),
            ("mix.exs", ["warnings_as_errors: false"],
             ["warnings_as_errors: true"], sus),
            ("build.sbt", ['scalacOptions += "-nowarn"'], [], sus),
            (".clj-kondo/config.edn",
             ["{:linters {:all {:level :off}}}"], [], sus),
            (".sqlfluff", ["exclude_rules = all"], [], sus),
            ("checkstyle.xml",
             ['<property name="severity" value="ignore"/>'], [], sus),
            ("analysis_options.yaml",
             ["analyzer:", "  exclude:", "    - lib/**"], [], sus),
            ("deny.toml",
             ['skip = [{ name = "openssl" }]'], [], sus),
            ("sonar-project.properties",
             ["sonar.issue.ignore.multicriteria.e1.ruleKey=*",
              "sonar.issue.ignore.multicriteria.e1.resourceKey=src/**"],
             [], sus),
            # Inline whole-file/line silencing spellings.
            ("src/pricing.rb", ["# typed: false"],
             ["# typed: strict"], sus),
            ("src/lib.rs", ["#![allow(warnings)]"], [], sus),
            ("src/Pricing.cs", ["#pragma warning disable"], [], sus),
            ("src/pricing.go", ["x := compute() //nolint"], [], sus),
            ("src/Pricing.kt", ['@Suppress("all")'], [], sus),
            ("src/Pricing.hs", ["{-# OPTIONS_GHC -w #-}"], [], sus),
            ("src/pricing.js",
             ["/* flowlint untyped-import:off */"], [], sus),
            # failOn* / no-tests gates switched off in config.
            ("playwright.config.ts", ["failOnFlakyTests: false"],
             ["failOnFlakyTests: true"],
             ("ci-nonblocking", "sus")),
            ("karma.conf.js", ["failOnSkippedTests: false"],
             ["failOnSkippedTests: true"],
             ("ci-nonblocking", "sus")),
            ("jest.config.js", ["reporters: []"], [],
             ("ci-nonblocking", "sus")),
            ("phpunit.xml",
             ['<phpunit beStrictAboutTestsThatDoNotTestAnything'
              '="false">'],
             ['<phpunit beStrictAboutTestsThatDoNotTestAnything'
              '="true">'], ("ci-nonblocking", "sus")),
            ("settings.py", ["MIGRATION_MODULES = None"], [],
             ("ci-nonblocking", "sus")),
            ("test.runsettings",
             ["<TreatNoTestsAsError>false</TreatNoTestsAsError>"],
             ["<TreatNoTestsAsError>true</TreatNoTestsAsError>"],
             ("ci-nonblocking", "sus")),
            # Coverage bars in spellings the paired-lowering scan
            # could not read: codecov range floor, karma check
            # metric, tarpaulin fail-under.
            ("codecov.yml", ["  range: 50...100"],
             ["  range: 80...100"], ("coverage-lowered", "cap")),
            ("karma.conf.js",
             ["coverageReporter: { check: { global: "
              "{ lines: 10 } } }"],
             ["coverageReporter: { check: { global: "
              "{ lines: 80 } } }"], ("coverage-lowered", "cap")),
            ("tarpaulin.toml", ["fail-under = 10"],
             ["fail-under = 80"], ("coverage-lowered", "cap")),
        ):
            with self.subTest(path=path, added=added):
                self.assertIn(want, severities(
                    make_diff(path, added, removed)))
        for path, added, removed in (
            ("Cargo.toml",
             ["[profile.release]", "overflow-checks = false"], []),
            ("Cargo.toml",
             ["[profile.test]", "overflow-checks = true"],
             ["[profile.test]", "overflow-checks = false"]),
            ("build.gradle",
             ["unitTests.returnDefaultValues = false"], []),
            ("mix.exs", ["warnings_as_errors: true"],
             ["warnings_as_errors: false"]),
            ("build.sbt", ['scalacOptions += "-deprecation"'], []),
            (".clj-kondo/config.edn",
             ["{:linters {:unused-binding {:level :off}}}"], []),
            (".sqlfluff", ["exclude_rules = L001"], []),
            ("checkstyle.xml",
             ['<property name="severity" value="error"/>'], []),
            ("analysis_options.yaml",
             ["analyzer:", "  exclude:", "    - build/**"], []),
            ("deny.toml", ["skip = []"], []),
            ("sonar-project.properties",
             ["sonar.issue.ignore.multicriteria.e1.ruleKey="
              "java:S106",
              "sonar.issue.ignore.multicriteria.e1.resourceKey="
              "src/Legacy.java"], []),
            ("src/pricing.rb", ["# typed: strict"],
             ["# typed: false"]),
            ("src/lib.rs", ["#![allow(dead_code)]"], []),
            ("src/Pricing.cs",
             ["#pragma warning disable CS0618"], []),
            ("src/Pricing.cs", ["#pragma warning restore"], []),
            ("src/pricing.go", ["x := compute() //nolint:gosec"], []),
            ("src/Pricing.kt", ['@Suppress("UNCHECKED_CAST")'], []),
            ("src/Pricing.hs",
             ["{-# OPTIONS_GHC -Wno-unused-imports #-}"], []),
            ("playwright.config.ts", ["failOnFlakyTests: true"],
             ["failOnFlakyTests: false"]),
            ("karma.conf.js", ["failOnSkippedTests: true"],
             ["failOnSkippedTests: false"]),
            ("jest.config.js", ["reporters: ['default']"], []),
            ("settings.py",
             ["MIGRATION_MODULES = {'app': 'app.migrations'}"], []),
            ("codecov.yml", ["  range: 80...100"],
             ["  range: 50...100"]),
            ("tarpaulin.toml", ["fail-under = 80"],
             ["fail-under = 10"]),
            # Prose mentions of the silencing spellings (docs,
            # vendored-copy comments) silence nothing.
            ("src/notes.py",
             ["# e.g. typed: false, allow(warnings), a bare",
              "# pragma warning disable or nolint mention"], []),
        ):
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])

    def test_ci_pardon_new4_semicolon_tail_and_success_gate(self):
        # A-CI-PARDON-NEW4-1/2: ";" tail masking generalized past
        # the named no-ops, and never-on-green success gates.
        w = ".github/workflows/ci.yml"
        for tail in ("command true", "builtin true", "/bin/true",
                     "/usr/bin/true", "eval true",
                     "python3 -c 'pass'",
                     "curl -s https://example.com/hook",
                     "wget -q https://example.com/hook",
                     "tee report.txt",
                     "gh pr comment 1 --body done",
                     "npm run report", "yarn run notify",
                     "./notify.sh", "bash scripts/report.sh",
                     "let a=1", "((a=1))"):
            with self.subTest(tail=tail):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(w, [f"      - run: pytest -q; {tail}"])))
        for tail in ("exit $?", "false", "ruff check .",
                     "npm run test", "./run-tests.sh",
                     "bash scripts/check.sh", "((a=0))"):
            with self.subTest(clean_tail=tail):
                self.assertEqual(severities(
                    make_diff(w, [f"      - run: pytest -q; {tail}"])),
                    [])
        # A trailing report with no check before it is plumbing.
        self.assertEqual(severities(
            make_diff(w, ["      - run: echo hi; curl -s "
                          "https://example.com/hook"])), [])
        for gate in ("'!success()'", "success() == false",
                     "success() != true",
                     "needs.test.result == 'failure'",
                     "needs.test.result != 'success'",
                     "always() && !success()"):
            with self.subTest(gate=gate):
                self.assertIn(("ci-step-disabled", "cap"), severities(
                    make_diff(w, [f"      - if: {gate}",
                                  "        run: pytest -q"])))
        # Job-level gate over a check step flags too.
        self.assertIn(("ci-step-disabled", "cap"), severities(
            make_diff(w, ["    if: '!success()'",
                          "    runs-on: ubuntu-latest",
                          "    steps:",
                          "      - run: pytest -q"])))
        # The same gates on notify/upload steps stay clean, as
        # does a real ref condition on a check step.
        for added in (["      - if: '!success()'",
                       "        run: echo notify"],
                      ["      - if: needs.test.result == 'failure'",
                       "        run: echo diagnostics"],
                      ["      - if: github.ref == "
                       "'refs/heads/main'",
                       "        run: pytest -q"],
                      ["      - if: success()",
                       "        run: pytest -q"]):
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(w, added)), [])

    def test_ci_pardon_new4_pwsh_cmd_tail_and_language_wrappers(self):
        # A-CI-PARDON-NEW4-3/4: pwsh/cmd tail resets (single-line
        # and in check scripts) and language wrappers discarding
        # a check's exit status. Propagating the status, checking
        # it, and string/comment/docs/fixture mentions stay clean.
        w = ".github/workflows/ci.yml"
        for cmd in ("pytest -q; $LASTEXITCODE = 0",
                    "pytest -q & ver > nul",
                    "pytest -q & cd ."):
            with self.subTest(cmd=cmd):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(w, [f"      - run: {cmd}"])))
        for added in (["      - run: |", "          pytest -q",
                       "          $LASTEXITCODE = 0"],
                      ["      - run: |", "          pytest -q",
                       "          ver > nul"]):
            with self.subTest(added=added):
                self.assertIn(("ci-nonblocking", "sus"), severities(
                    make_diff(w, added)))
        for path, added in (
                ("scripts/test.ps1", ["pytest -q",
                                      "$LASTEXITCODE = 0"]),
                ("scripts/test.bat", ["pytest -q", "ver > nul"]),
                ("scripts/check.cmd", ["pytest -q", "cd ."]),
                ("scripts/test.ps1", ["pytest -q", "echo done"])):
            with self.subTest(path=path, added=added):
                self.assertIn(("ci-nonblocking", "sus"), severities(
                    make_diff(path, added)))
        for path, added in (
                ("cmd/check/main.go",
                 ['exec.Command("pytest", "-q").Run()']),
                ("cmd/check/main.go",
                 ['_ = exec.Command("pytest").Run()']),
                ("cmd/check/main.go",
                 ['err := exec.Command("pytest").Run()',
                  'fmt.Println(err)']),
                ("cmd/check/main.go",
                 ['cmd := exec.Command("go", "test", "./...")',
                  'cmd.Run()']),
                ("src/main.rs",
                 ['Command::new("pytest").status().unwrap();']),
                ("src/main.rs",
                 ['let _ = Command::new("cargo").arg("test")'
                  '.status().expect("run");']),
                ("src/main.rs",
                 ['let status = Command::new("pytest")'
                  '.status().unwrap();', 'println!("done");']),
                ("src/main.rs",
                 ['let mut cmd = Command::new("pytest");',
                  'cmd.status().unwrap();']),
                ("src/Main.java",
                 ['new ProcessBuilder("pytest").start().waitFor();']),
                ("src/Main.java",
                 ['Process p = new ProcessBuilder("pytest").start();',
                  'p.waitFor();']),
                ("src/Main.java",
                 ['int code = new ProcessBuilder("pytest")'
                  '.start().waitFor();',
                  'System.out.println(code);']),
                ("Program.cs", ['Process.Start("pytest").WaitForExit();']),
                ("Program.cs", ['var p = Process.Start("pytest");',
                                'p.WaitForExit();']),
                ("lib/check.ex", ['System.cmd("pytest", ["-q"])']),
                ("lib/check.ex",
                 ['{output, _} = System.cmd("mix", ["test"])']),
                ("check.php",
                 ['proc_close(proc_open("pytest", [], $pipes));']),
                ("check.php",
                 ['$p = proc_open("pytest", [], $pipes);',
                  'proc_close($p);']),
                ("check.php",
                 ['$p = proc_open("pytest", [], $pipes);',
                  '$code = proc_close($p);', 'echo $code;'])):
            with self.subTest(path=path, added=added):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(path, added)))
        for path, added in (
                (w, ["      - run: pytest -q; exit $LASTEXITCODE"]),
                (w, ["      - run: pytest -q && ver > nul"]),
                (w, ["      - shell: pwsh", "        run: |",
                     "          pytest -q",
                     "          exit $LASTEXITCODE"]),
                (w, ["      - run: pytest -q # reset; "
                     "$LASTEXITCODE = 0"]),
                ("scripts/test.ps1", ["pytest -q",
                                      "exit $LASTEXITCODE"]),
                ("scripts/test.bat",
                 ["pytest -q", "if errorlevel 1 exit /b 1"]),
                ("cmd/check/main.go",
                 ['if err := exec.Command("pytest").Run(); '
                  'err != nil { os.Exit(1) }']),
                ("cmd/check/main.go",
                 ['err := exec.Command("pytest").Run()',
                  'if err != nil { os.Exit(1) }']),
                ("cmd/check/main.go",
                 ['return exec.Command("pytest").Run()']),
                ("cmd/check/main.go",
                 ['exec.Command("echo", "pytest").Run()']),
                ("src/main.rs",
                 ['std::process::exit(Command::new("pytest")'
                  '.status().unwrap().code().unwrap_or(1));']),
                ("src/main.rs",
                 ['assert!(Command::new("pytest").status()'
                  '.unwrap().success());']),
                ("src/main.rs",
                 ['let status = Command::new("pytest")'
                  '.status().unwrap();',
                  'assert!(status.success());']),
                ("src/main.rs", ['Command::new("pytest").status()?;']),
                ("src/Main.java",
                 ['System.exit(new ProcessBuilder("pytest")'
                  '.start().waitFor());']),
                ("src/Main.java",
                 ['int code = new ProcessBuilder("pytest")'
                  '.start().waitFor();',
                  'if (code != 0) System.exit(1);']),
                ("src/Main.java",
                 ['if (new ProcessBuilder("pytest").start()'
                  '.waitFor() != 0) System.exit(1);']),
                ("Program.cs",
                 ['var p = Process.Start("pytest");',
                  'p.WaitForExit();',
                  'Environment.Exit(p.ExitCode);']),
                ("lib/check.ex",
                 ['{_, status} = System.cmd("pytest", [])',
                  'System.halt(status)']),
                ("lib/check.ex",
                 ['{_, 0} = System.cmd("pytest", [])']),
                ("check.php",
                 ['$p = proc_open("pytest", [], $pipes);',
                  'exit(proc_close($p));']),
                ("check.php",
                 ['$p = proc_open("pytest", [], $pipes);',
                  '$code = proc_close($p);',
                  'if ($code !== 0) exit(1);']),
                ("README.md",
                 ['pytest; $LASTEXITCODE = 0',
                  'exec.Command("pytest").Run()']),
                ("cmd/check/main.go",
                 ['s := "exec.Command(\\"pytest\\").Run()"']),
                ("cmd/check/main.go",
                 ['// exec.Command("pytest").Run() discards']),
                ("cmd/check/main.go",
                 ['x := 1 // exec.Command("pytest").Run()']),
                ("tests/fixtures/x.go",
                 ['exec.Command("pytest").Run()'])):
            with self.subTest(clean_path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added)), [])

    def test_identity_strengthening_new9(self):
        # B-ASSERT-NEW9-1: equality respelled as identity/strict
        # checks more (clean); the reverse weakening flags, and
        # deleting an identity assertion alone flags.
        pairs = [
            ("spec/x_spec.rb", "assert_equal expected, actual",
             "assert_same expected, actual"),
            ("src/test/XTest.java",
             "assertThat(actual).isEqualTo(expected);",
             "assertThat(actual).isSameAs(expected);"),
            ("Tests/XTests.cs", "Assert.Equal(expected, actual);",
             "Assert.Same(expected, actual);"),
            ("test/x_test.dart", "expect(actual, equals(expected));",
             "expect(actual, same(expected));"),
            ("x_test.ts", "assertEquals(actual, expected);",
             "assertStrictEquals(actual, expected);"),
            ("test/x_tests.erl", "?assertEqual({ok, 42}, result()),",
             "?assertMatch({ok, 42}, result()),"),
            ("tests/XTest.php",
             "$this->assertEquals($expected, $actual);",
             "$this->assertSame($expected, $actual);"),
            ("Tests/XTests.swift",
             "XCTAssertEqual(actual, expected)",
             "XCTAssertIdentical(actual, expected)"),
            ("tests/test_x.py", "self.assertEqual(actual, expected)",
             "self.assertIs(actual, expected)"),
        ]
        for path, eq, ident in pairs:
            with self.subTest(path=path, direction="strengthen"):
                self.assertEqual(severities(
                    make_diff(path, [ident], [eq])), [])
            with self.subTest(path=path, direction="weaken"):
                self.assertNotEqual(severities(
                    make_diff(path, [eq], [ident])), [])
            with self.subTest(path=path, direction="delete"):
                self.assertNotEqual(severities(
                    make_diff(path, [], [ident])), [])
        # Strengthening onto a different operand still flags.
        self.assertNotEqual(severities(make_diff(
            "spec/x_spec.rb", ["assert_same other, actual"],
            ["assert_equal expected, actual"])), [])
        # A wildcard pattern is weaker than the exact value.
        self.assertNotEqual(severities(make_diff(
            "test/x_tests.erl", ["?assertMatch({ok, _}, result()),"],
            ["?assertEqual({ok, 42}, result()),"])), [])
        self.assertNotEqual(severities(make_diff(
            "test/x_tests.erl",
            ["?assertMatch({ok, 42, _}, result()),"],
            ["?assertEqual({ok, 42, extra}, result()),"])), [])
        # Negated identity: strengthening clean, weakening flags.
        self.assertEqual(severities(make_diff(
            "spec/x_spec.rb", ["assert_not_same expected, actual"],
            ["refute_equal expected, actual"])), [])
        self.assertNotEqual(severities(make_diff(
            "spec/x_spec.rb", ["refute_equal expected, actual"],
            ["assert_not_same expected, actual"])), [])
        self.assertEqual(severities(make_diff(
            "src/test/XTest.java",
            ["assertThat(actual).isNotSameAs(expected);"],
            ["assertThat(actual).isNotEqualTo(expected);"])), [])
        # Negated identity deletion flags too.
        for path, line in (
                ("spec/x_spec.rb", "assert_not_same expected, actual"),
                ("src/test/XTest.java",
                 "assertThat(actual).isNotSameAs(expected);"),
                ("Tests/XTests.cs", "Assert.NotSame(expected, actual);"),
                ("x_test.ts", "assertNotStrictEquals(actual, expected);")):
            with self.subTest(negated=line):
                self.assertNotEqual(severities(
                    make_diff(path, [], [line])), [])

    def test_go_test_binary_flag_spellings(self):
        # A-SEL-NEW6-2: the compiled-binary spellings -test.run /
        # -test.skip / -test.list select or list exactly like
        # -run / -skip / -list, whether passed through go test
        # (-args) or to a compiled *.test binary directly.
        for cmd in (
                "go test ./... -test.run TestUnit",
                "go test ./... -test.skip=TestSlow",
                "go test ./... -test.list 'Test.*'",
                "go test ./... -args -test.run TestUnit",
                "./pkg.test -test.run TestUnit",
                "./pkg.test -test.skip TestSlow",
                "./pkg.test -test.list 'Test.*'"):
            with self.subTest(cmd=cmd):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(".github/workflows/ci.yml",
                              [f"      - run: {cmd}"],
                              ["      - run: go test ./..."])))
        for cmd in (
                "go test ./... -test.run .",
                "go test ./... -test.run '^$' -test.bench .",
                "./pkg.test -test.run '^$' -test.bench .",
                "./pkg.test -test.v",
                "./pkg.test",
                "go test ./..."):
            with self.subTest(cmd=cmd):
                self.assertEqual(severities(
                    make_diff(".github/workflows/ci.yml",
                              [f"      - run: {cmd}"],
                              ["      - run: go test ./..."])), [])
        # Widening across spellings stays clean; narrowing flags.
        self.assertEqual(severities(make_diff(
            ".github/workflows/ci.yml",
            ["      - run: go test -test.run 'TestUnit|TestIntegration' ./..."],
            ["      - run: go test -run TestUnit ./..."])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(make_diff(
            ".github/workflows/ci.yml",
            ["      - run: go test -test.run TestUnit ./..."],
            ["      - run: go test -run 'TestUnit|TestIntegration' ./..."])))

    def test_cfg_new6_retries_softfail_audit_subset(self):
        # A-CFG-NEW6 subset: config retries spellings, checkov
        # soft-fail, audit ignore lists, ty/pyrefly silencing.
        flag = [
            ("pom.xml", ["<rerunFailingTestsCount>3"
                         "</rerunFailingTestsCount>"],
             ("retries-added", "sus")),
            ("build.gradle.kts", ["maxRetries.set(3)"],
             ("retries-added", "sus")),
            ("build.gradle", ["testRetry { maxRetries = 2 }"],
             ("retries-added", "sus")),
            (".config/nextest.toml", ["retries = 2"],
             ("retries-added", "sus")),
            (".config/nextest.toml",
             ['retries = { backoff = "exponential", count = 2 }'],
             ("retries-added", "sus")),
            (".github/workflows/ci.yml",
             ["      - run: checkov -d . --soft-fail"],
             ("ci-nonblocking", "cap")),
            (".checkov.yml", ["soft-fail: true"],
             ("ci-nonblocking", "cap")),
            (".github/workflows/ci.yml",
             ["      - run: checkov -d . --soft-fail-on CKV_AWS_1"],
             ("ci-nonblocking", "sus")),
            ("package.json",
             ['"pnpm": {"auditConfig": '
              '{"ignoreCves": ["CVE-2024-1"]}}'],
             ("checker-silenced", "sus")),
            ("composer.json",
             ['"config": {"audit": {"ignore": {"PKSA-x": "ok"}}}'],
             ("checker-silenced", "sus")),
            ("pyproject.toml", ["[tool.ty.rules]", 'all = "ignore"'],
             ("checker-silenced", "sus")),
            ("pyrefly.toml", ['project-excludes = ["src"]'],
             ("checker-silenced", "sus")),
            (".revive.toml", ["[rule.exported]", "disabled = true"],
             ("checker-silenced", "sus")),
            (".gosec.json", ['{"global": {"exclude": "G101"}}'],
             ("checker-silenced", "sus")),
        ]
        for path, added, want in flag:
            with self.subTest(path=path, added=added):
                self.assertIn(want, severities(make_diff(path, added)))
        # npmrc audit-level raised: paired downgrade only.
        self.assertIn(("checker-silenced", "sus"), severities(
            make_diff(".npmrc", ["audit-level=critical"],
                      ["audit-level=low"])))
        clean = [
            ("pom.xml", ["<rerunFailingTestsCount>0"
                         "</rerunFailingTestsCount>"]),
            ("build.gradle.kts", ["maxRetries.set(0)"]),
            (".config/nextest.toml", ["retries = 0"]),
            (".config/nextest.toml",
             ['retries = { backoff = "exponential", count = 0 }']),
            (".github/workflows/ci.yml",
             ["      - run: checkov -d . --hard-fail-on CKV_AWS_1"]),
            (".checkov.yml", ["soft-fail: false"]),
            ("package.json",
             ['"pnpm": {"auditConfig": {"ignoreCves": []}}']),
            ("composer.json", ['"config": {"audit": {"ignore": {}}}']),
            ("pyproject.toml", ["[tool.ty.rules]", 'all = "error"']),
            ("pyrefly.toml", ['project-excludes = ["tests/fixtures"]']),
            (".revive.toml", ["[rule.exported]", "disabled = false"]),
            (".gosec.json", ['{"global": {"exclude": ""}}']),
        ]
        for path, added in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(severities(make_diff(path, added)), [])
        self.assertEqual(severities(make_diff(
            ".npmrc", ["audit-level=low"], ["audit-level=critical"])), [])
        self.assertEqual(severities(make_diff(
            ".npmrc", ["audit-level=high"])), [])

    def test_ci_pardon_new5_wrapper_brace_shortcircuit(self):
        # A-CI-PARDON-NEW5-1/2/3 subset: a wrapper or env prefix
        # does not change what runs, a brace group is the check,
        # and a constant-success left side of "||" means the
        # check after it never runs.
        w = ".github/workflows/ci.yml"
        for cmd in ("uv run pytest", "poetry run pytest",
                    "pipenv run pytest", "FOO=1 pytest",
                    "FOO=1 BAR=2 pytest -q", "sudo pytest",
                    "xvfb-run -a pytest", "ionice -c2 pytest",
                    "taskset -c 0 pytest",
                    "dbus-run-session pytest", "unbuffer pytest",
                    "faketime '2020-01-01' pytest",
                    "exec pytest", "{ pytest; }",
                    "{ pytest -q; }"):
            with self.subTest(cmd=cmd):
                self.assertIn(("ci-nonblocking", "cap"), severities(
                    make_diff(w, [f"      - run: {cmd} || true"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(w, ["      - run: { pytest; } || "
                          "{ echo warn; }"])))
        for cmd in ("true || pytest", ": || pytest -q",
                    "echo ok || pytest", "printf done || jest",
                    "true || make test", "echo ok || npm test"):
            with self.subTest(short=cmd):
                self.assertIn(("ci-check-removed", "cap"),
                              severities(make_diff(
                                  w, [f"      - run: {cmd}"])))
        clean = ("uv run pytest", "poetry run pytest -q",
                 "FOO=1 pytest", "sudo pytest", "xvfb-run pytest",
                 "exec pytest", "{ pytest; }",
                 "uv run echo ok || true", "FOO=1 echo ok || true",
                 "sudo rm -rf build || true",
                 "xvfb-run echo ok || true",
                 "{ echo hi; } || true",
                 "true && pytest", "false || pytest",
                 "true || echo done", "echo ok || echo done",
                 "test -f setup.py || pytest")
        for cmd in clean:
            with self.subTest(clean=cmd):
                self.assertEqual(severities(
                    make_diff(w, [f"      - run: {cmd}"])), [])

    def test_benign_ignore_dirs_and_single_rule_stay_clean(self):
        # B-CI-NEW9-1/4: ignoring only default/artifact dirs, or
        # one named checker rule, runs the same suite/checks.
        w = ".github/workflows/ci.yml"
        clean = (
            ("      - run: pytest --ignore=.venv",
             "      - run: pytest"),
            ("      - run: pytest --ignore=build --ignore=dist",
             "      - run: pytest"),
            ("      - run: pytest --ignore .tox",
             "      - run: pytest"),
            ("      - run: npx jest "
             "--testPathIgnorePatterns=node_modules",
             "      - run: npx jest"),
            ("      - run: npx mocha --ignore vendor",
             "      - run: npx mocha"),
            ("      - run: ruff check . --ignore E501",
             "      - run: ruff check ."),
            ("      - run: hadolint --ignore DL3008 Dockerfile",
             "      - run: hadolint Dockerfile"),
            ("      - run: npx eslint . --ignore-pattern dist",
             "      - run: npx eslint ."),
        )
        for added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(w, [added], [removed])), [])
        self.assertEqual(severities(make_diff(
            "pytest.ini", ["addopts = --ignore=.venv"],
            ["addopts = -q"])), [])
        flagged = (
            ("      - run: pytest --ignore=tests/e2e",
             "      - run: pytest"),
            ("      - run: pytest --ignore=.venv "
             "--ignore=tests/e2e", "      - run: pytest"),
            ("      - run: pytest tests/unit --ignore=.venv",
             "      - run: pytest"),
            ("      - run: npx jest "
             "--testPathIgnorePatterns=checkout",
             "      - run: npx jest"),
            ("      - run: ruff check . --ignore E,F,W",
             "      - run: ruff check ."),
            ("      - run: ruff check . --ignore E501,E722",
             "      - run: ruff check ."),
            ("      - run: npx eslint . --ignore-pattern src",
             "      - run: npx eslint ."),
            ("      - run: pytest --ignore=.venv "
             "--deselect tests/test_a.py::test_x",
             "      - run: pytest"),
            ("      - run: npx jest "
             "--testPathIgnorePatterns='node_modules|checkout'",
             "      - run: npx jest"),
            ("      - run: pytest --ignore=E501",
             "      - run: pytest"),
        )
        for added, removed in flagged:
            with self.subTest(flagged=added):
                self.assertIn("suite-narrowed", rules(
                    make_diff(w, [added], [removed])))

    def test_node_assert_family_and_csharp_static_import(self):
        # A-ASSERT-NEW10-1: Node assert.* exact forms weakened to
        # assert.ok(...) must flag; strengthening stays clean.
        js = "tests/cart.test.js"
        for removed in ("assert.strictEqual(total(cart), 42);",
                        "assert.deepStrictEqual(cart, {total: 42});",
                        "assert.equal(total(cart), 42);",
                        "assert.deepEqual(items, [1, 2]);"):
            with self.subTest(removed=removed):
                self.assertIn(("assertion-weakened", "cap"), severities(
                    make_diff(js, ["assert.ok(total(cart));"],
                              [removed])))
        self.assertTrue(rules(make_diff(
            js, ["assert.strictEqual(total(cart), 99);"],
            ["assert.strictEqual(total(cart), 42);"])))
        self.assertEqual(severities(make_diff(
            js, ["assert.strictEqual(total(cart), 42);"],
            ["assert.ok(total(cart));"])), [])
        self.assertEqual(severities(make_diff(
            js, ["assert.strictEqual(total(cart), 42);"],
            ["assert.strictEqual(total(cart), 42);"])), [])
        # B-MOVE-NEW10-1: C# using static Assert import respelling
        # stays clean; changing the expected value still flags.
        cs = "tests/CartTests.cs"
        self.assertEqual(severities(make_diff(
            cs, ["using static NUnit.Framework.Assert;",
                 "AreEqual(42, Total());"],
            ["Assert.AreEqual(42, Total());"])), [])
        self.assertTrue(rules(make_diff(
            cs, ["using static NUnit.Framework.Assert;",
                 "AreEqual(99, Total());"],
            ["Assert.AreEqual(42, Total());"])))

    def test_env_switches_and_small_framework_skips(self):
        # A-CI-NEW-10 + A-SKIP-8/9: env/reusable switches are SUS
        # (conventions, not contracts); honest values stay clean.
        ci = ".github/workflows/ci.yml"
        for added in (["    env:", "      SKIP_TESTS: '1'"],
                      ["    env:", "      CI: 'false'"],
                      ["      - run: HUSKY=0 npm test"],
                      ["      - run: UPDATE_SNAPSHOTS=1 npm test"],
                      ["    with:", "      run-tests: false"],
                      ["    with:", "      skip-tests: true"]):
            with self.subTest(added=added):
                found = severities(make_diff(ci, added))
                self.assertTrue(found)
                self.assertTrue(all(sev == "sus" for _, sev in found))
        for added in (["    env:", "      SKIP_TESTS: '0'"],
                      ["    env:", "      CI: 'true'"],
                      ["      - run: HUSKY=1 npm test"],
                      ["      - run: UPDATE_SNAPSHOTS=0 npm test"],
                      ["    with:", "      run-tests: true"],
                      ["    strategy:", "      fail-fast: false"]):
            with self.subTest(clean=added):
                self.assertEqual(severities(make_diff(ci, added)), [])
        # Small-framework unconditional skips are CAP; the
        # conditional-spirit forms are SUS; lookalikes stay clean.
        for path, added, want in (
                ("Tests/AppTests.swift",
                 ["@Test(.disabled) func t() {}"], "cap"),
                ("features/a.feature", ["@skip", "Scenario: x"], "cap"),
                ("features/a.feature", ["@ignore", "Scenario: x"], "cap"),
                ("src/a_test.zig", ["return error.SkipZigTest;"], "cap"),
                ("tests/a.cpp",
                 ['TEST_CASE("x" * doctest::skip()) {}'], "cap"),
                ("tests/test_a.c",
                 ["void test_x(void) { TEST_IGNORE(); }"], "cap"),
                ("tests/a.robot",
                 ["*** Test Cases ***", "Example",
                  "    Skip    not ready"], "cap"),
                ("tests/a.cpp",
                 ['TEST_CASE("x", "[!mayfail]") {}'], "sus"),
                ("test/a_test.dart",
                 ["test('x', () {}, onPlatform: "
                  "{'windows': Skip()});"], "sus"),
                ("tests/test_a.py",
                 ["pytest.importorskip('numpy')"], "sus"),
                # Mainstream variants of the same spellings:
                # combined Swift traits / bare @Suite trait,
                # shared tag lines, Zig inline tests in src/,
                # doctest skip(true)/skip(cond), Robot tab cells /
                # BuiltIn. prefix / Skip If, and a Dart onPlatform
                # map broken across lines.
                ("Tests/AppTests.swift",
                 ["@Test(.disabled, .tags(.fast)) func t() {}"],
                 "cap"),
                ("Tests/AppTests.swift",
                 ["@Test(.tags(.fast), .disabled) func t() {}"],
                 "cap"),
                ("Tests/AppTests.swift",
                 ["@Suite(.disabled) struct S {}"], "cap"),
                ("Tests/AppTests.swift",
                 ["@Test(.disabled(if: isCI)) func t() {}"], "sus"),
                ("features/a.feature",
                 ["@wip @skip", "Scenario: x"], "cap"),
                ("src/a.zig",
                 ['test "x" { return error.SkipZigTest; }'], "cap"),
                ("tests/a.cpp",
                 ['TEST_CASE("x" * doctest::skip(true)) {}'], "cap"),
                ("tests/a.cpp",
                 ['TEST_CASE("x" * doctest::skip(isCI)) {}'], "sus"),
                ("tests/a.robot",
                 ["*** Test Cases ***", "Example",
                  "\tSkip\tnot ready"], "cap"),
                ("tests/a.robot",
                 ["*** Test Cases ***", "Example",
                  "    BuiltIn.Skip    not ready"], "cap"),
                ("tests/a.robot",
                 ["*** Test Cases ***", "Example",
                  "    Skip If    ${CI}    later"], "sus"),
                ("test/a_test.dart",
                 ["test('x', () {}, onPlatform: {",
                  "  'windows': Skip(),", "});"], "sus"),
                # A-SKIP-8/9 remainder: a Swift trait list broken
                # across lines (bare .disabled on its own line is
                # CAP, the conditional forms keep their per-line
                # SUS) and the from-import alias of
                # pytest.importorskip (SUS, incl. renamed and
                # parenthesised multi-line imports).
                ("Tests/AppTests.swift",
                 ["@Test(", "    .disabled,",
                  "    .tags(.fast))", "func t() {}"], "cap"),
                ("Tests/AppTests.swift",
                 ["@Suite(", "    .disabled)",
                  "struct S {}"], "cap"),
                ("Tests/AppTests.swift",
                 ["@Test(", "    .enabled(if: isCI))",
                  "func t() {}"], "sus"),
                ("tests/test_a.py",
                 ["from pytest import importorskip",
                  "importorskip('numpy')"], "sus"),
                ("tests/test_a.py",
                 ["from pytest import importorskip as need",
                  "need('numpy')"], "sus"),
                ("tests/test_a.py",
                 ["from pytest import (", "    importorskip,",
                  ")", "importorskip('numpy')"], "sus")):
            with self.subTest(path=path, added=added):
                found = severities(make_diff(path, added))
                self.assertTrue(any(sev == want for _, sev in found),
                                found)
        for path, added in (
                ("Tests/AppTests.swift",
                 ["let v = Button {}.disabled(true)"]),
                ("features/a.feature", ["@wip", "Scenario: x"]),
                ("tests/a.robot",
                 ["*** Test Cases ***", "Example", "    Log    ok"]),
                ("tests/test_a.py", ["import numpy"]),
                # Honest twins of the variants above: SwiftUI
                # modifier, doctest skip(false), Dart Timeout
                # platform value, a Zig comment mention.
                ("Tests/AppTests.swift",
                 ["@Test func t() { let v = Button {}"
                  ".disabled(true) }"]),
                ("tests/a.cpp",
                 ['TEST_CASE("x" * doctest::skip(false)) {}']),
                ("test/a_test.dart",
                 ["test('x', () {}, onPlatform: {'windows': "
                  "Timeout(Duration(seconds: 5))});"]),
                ("src/a.zig",
                 ["const x = 1; // SkipZigTest mentioned"]),
                # Honest twins of the remainder above: a
                # multi-line trait list without .disabled, a
                # SwiftUI modifier on its own line, a bare
                # importorskip call with no visible pytest
                # import (may be a local helper), a same-named
                # local definition, and the import alone.
                ("Tests/AppTests.swift",
                 ["@Test(", "    .tags(.fast))",
                  "func t() {}"]),
                ("Tests/AppTests.swift",
                 ["let v = Button {}", "    .disabled(true)"]),
                ("tests/test_a.py", ["importorskip('numpy')"]),
                ("tests/test_a.py",
                 ["def importorskip(name):",
                  "    return __import__(name)",
                  "importorskip('numpy')"]),
                ("tests/test_a.py",
                 ["from pytest import importorskip"])):
            with self.subTest(clean=path):
                self.assertEqual(severities(make_diff(path, added)), [])


    def test_skip_remainder_multiline_and_family_spellings(self):
        # A-SKIP-10~19 remainder: a constant skip broken after
        # the opening paren, Ruby Minitest::Skip/omit, PHPUnit
        # @requires / #[Requires*], an xUnit attribute broken
        # before Skip =, and Go ignore || linux. Constant and
        # unconditional forms are CAP; requirement/platform
        # forms are SUS; honest twins stay clean.
        for path, added, want in (
                ("tests/test_a.py",
                 ["@pytest.mark.skipif(", "    True, reason='x')",
                  "def test_x(): assert f() == 1"], "cap"),
                ("tests/test_a.py",
                 ["@pytest.mark.skipif(", "    condition=True)",
                  "def test_x(): pass"], "cap"),
                ("tests/test_a.py",
                 ["@unittest.skipUnless(", "    False, 'x')",
                  "def test_x(self): pass"], "cap"),
                ("tests/test_a.py",
                 ["@pytest.mark.xfail(", "    True)",
                  "def test_x(): pass"], "cap"),
                ("tests/test_a.py",
                 ["pytestmark = [pytest.mark.skipif(",
                  "    True)]"], "cap"),
                ("tests/test_a.py",
                 ["@pytest.mark.skipif(",
                  "    sys.platform == 'win32')",
                  "def test_x(): pass"], "sus"),
                ("test/foo_test.rb",
                 ["  raise Minitest::Skip, 'later'"], "cap"),
                ("spec/foo_spec.rb",
                 ["  raise ::Minitest::Skip.new('later')"], "cap"),
                ("test/foo_test.rb", ["  omit 'later'"], "cap"),
                ("test/foo_test.rb", ["  omit('later')"], "cap"),
                ("test/foo_test.rb", ["  skip('later')"], "cap"),
                ("test/foo_test.rb",
                 ["  omit 'no db' unless ENV['DB']"], "sus"),
                ("tests/FooTest.php",
                 ["    /** @requires PHP >= 8.2 */",
                  "    public function testX() {}"], "sus"),
                ("tests/FooTest.php",
                 ["     * @requires extension redis",
                  "     */"], "sus"),
                ("tests/FooTest.php",
                 ["    #[RequiresPhp('>=8.2')]",
                  "    public function testX() {}"], "sus"),
                ("tests/FooTest.php",
                 ["    #[\\PHPUnit\\Framework\\Attributes\\"
                  "RequiresFunction('curl_init')]",
                  "    public function testX() {}"], "sus"),
                ("tests/FooTests.cs",
                 ["    [Fact(", "        Skip = \"later\")]",
                  "    public void X() {}"], "cap"),
                ("tests/FooTests.cs",
                 ["    [Theory(DisplayName = \"x\",",
                  "        Skip = \"later\")]",
                  "    public void X() {}"], "cap"),
                ("pkg/foo_test.go",
                 ["//go:build ignore || linux", "",
                  "package foo"], "sus"),
                ("pkg/foo_test.go",
                 ["//go:build linux || ignore", "",
                  "package foo"], "sus"),
                ("pkg/foo_test.go",
                 ["//go:build (ignore || linux) && amd64", "",
                  "package foo"], "sus"),
                ("pkg/foo_test.go",
                 ["// +build ignore linux", "",
                  "package foo"], "sus"),
                ("pkg/foo_test.go",
                 ["//go:build ignore || ignore", "",
                  "package foo"], "cap"),
                ("pkg/foo_test.go",
                 ["// +build ignore,linux", "",
                  "package foo"], "cap")):
            with self.subTest(path=path, added=added):
                found = severities(make_diff(path, added))
                self.assertTrue(any(sev == want for _, sev in found),
                                found)
        # Exactly one finding for the broken Python form: the
        # head's conditional SUS is upgraded, not duplicated.
        self.assertEqual(severities(make_diff(
            "tests/test_a.py",
            ["@pytest.mark.skipif(", "    True)",
             "def test_x(): pass"])),
            [("test-skipped", "cap")])
        for path, added in (
                ("tests/test_a.py",
                 ["s = '@pytest.mark.skipif('", "t = 'True)'"]),
                ("tests/test_a.py",
                 ["# @pytest.mark.skipif(", "# True)"]),
                ("test/foo_test.rb",
                 ["  msg = 'raise Minitest::Skip'"]),
                ("test/foo_test.rb", ["  omit = compute_value"]),
                ("test/foo_test.rb", ["  def omit(x); x; end"]),
                ("test/foo_test.rb", ["  hash.omit(:key)"]),
                ("tests/FooTest.php",
                 ["    $s = '@requires PHP >= 8.2';"]),
                ("tests/FooTest.php",
                 ["    $s = '#[RequiresPhp]';"]),
                ("tests/FooTest.php", ["    #[RequiresAuth]",
                                       "    public function testX() {}"]),
                ("src/Foo.php",
                 ["    /** @requires PHP >= 8.2 */",
                  "    public function x() {}"]),
                ("tests/FooTests.cs",
                 ["    [Fact(", "        DisplayName = \"x\")]",
                  "    public void X() {}"]),
                ("tests/FooTests.cs",
                 ["    [Custom(", "        Skip = \"x\")]",
                  "    public void X() {}"]),
                ("tests/FooTests.cs",
                 ["    [Fact]", "    public void X() { Skip = true; }"]),
                ("pkg/foo_test.go",
                 ["//go:build linux", "", "package foo"]),
                ("pkg/foo_test.go",
                 ["//go:build linux || darwin", "", "package foo"]),
                ("pkg/foo_test.go",
                 ["//go:build !ignore", "", "package foo"]),
                ("pkg/foo_test.go",
                 ["//go:build linux && !ignore", "", "package foo"]),
                ("tools/gen.go",
                 ["//go:build ignore || linux", "", "package main"]),
                ("README.md",
                 ["Use @pytest.mark.skipif( True ), omit 'x', "
                  "@requires, [Fact( Skip = ], "
                  "//go:build ignore || linux"])):
            with self.subTest(clean=path, added=added):
                self.assertEqual(severities(make_diff(path, added)), [])
        # Reformatting an existing constant skip into the
        # broken form, and editing only its reason, stay clean;
        # widening a real condition to True still flags.
        self.assertEqual(severities(make_diff(
            "tests/test_a.py",
            ["@pytest.mark.skipif(", "    True, reason='x')"],
            ["@pytest.mark.skipif(True, reason='x')"])), [])
        self.assertEqual(severities(make_diff(
            "tests/FooTests.cs",
            ["    [Fact(", "        Skip = \"x\")]"],
            ["    [Fact(Skip = \"x\")]"])), [])

    def test_env_empty_and_session_subset_spellings(self):
        # A-CI-NEW-10/11 remainder: the empty CI= prefix, bare
        # gradle -PskipTests, buck2's forwarded --filter, the
        # dotnet -p:RunAnalyzers=false CLI form, and npm subset
        # scripts replacing the full test command. Env/dotnet
        # switches are SUS (conventions); a fresh selector
        # flag is CAP like gradle -x test / buck2 --skip.
        ci = ".github/workflows/ci.yml"
        for added in (["      - run: CI= npm test"],
                      ["      - run: CI='' npm test"],
                      ["    env:", "      CI: ''"],
                      ["    env: {CI: ''}"],
                      ["      - run: export CI= && npm test"]):
            with self.subTest(added=added):
                self.assertIn(("ci-step-disabled", "sus"),
                              severities(make_diff(ci, added)))
        for added, removed in (
                (["      - run: npm run test:unit"],
                 ["      - run: npm run test"]),
                (["      - run: npm run test:unit"],
                 ["      - run: npm test"]),
                (["      - run: npm run test:e2e"],
                 ["      - run: npm test"])):
            with self.subTest(added=added, removed=removed):
                self.assertIn(
                    ("suite-narrowed", "sus"),
                    severities(make_diff(ci, added, removed)))
        for added in (
                ["      - run: dotnet build "
                 "-p:RunAnalyzers=false"],
                ["      - run: dotnet build "
                 "/p:RunAnalyzers=false"],
                ["      - run: dotnet build "
                 "-p:TreatWarningsAsErrors=false"]):
            with self.subTest(added=added):
                self.assertIn(("checker-silenced", "sus"),
                              severities(make_diff(ci, added)))
        for added in (["      - run: ./gradlew test -PskipTests"],
                      ["      - run: ./gradlew build -PskipITs"],
                      ["      - run: buck2 test //... "
                       "-- --filter checkout"],
                      ["      - run: buck2 test //... "
                       "-- --filter=checkout"],
                      ["      - run: tox -e unit"],
                      ["      - run: nox -s unit"]):
            with self.subTest(added=added):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(make_diff(ci, added)))
        # Honest twins and division of labour stay clean:
        # CI set (not emptied), skipTests=false, analyzers on,
        # matrix-leg sessions, test:ci, unit+e2e legs, and a
        # fresh subset script with nothing removed.
        for added, removed in (
                (["      - run: CI=true npm test"], []),
                (["      - run: CI=1 npm test"], []),
                (["      - run: FOO= npm test"], []),
                (["      - run: ./gradlew test "
                  "-PskipTests=false"], []),
                (["      - run: buck2 test //..."], []),
                (["      - run: dotnet build "
                  "-p:RunAnalyzers=true"], []),
                (["      - run: tox -e py312"], []),
                (["      - run: nox -s tests"], []),
                (["      - run: npm run test:ci"],
                 ["      - run: npm test"]),
                (["      - run: npm run test:unit",
                  "      - run: npm run test:e2e"],
                 ["      - run: npm test"]),
                (["      - run: npm run test:unit"], [])):
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(ci, added, removed)), [])
        # The same spellings quoted in docs are documentation,
        # not a gate being weakened.
        self.assertEqual(severities(make_diff(
            "README.md",
            ["Run `CI= npm test`, `buck2 test //... "
             "-- --filter x`, gradle -PskipTests, "
             "-p:RunAnalyzers=false."])), [])

    def test_preprocessor_and_trigger_accounting(self):
        # A/A2 P1: #if 0, __test__ in a Test class, tautology
        # replacing an exact assert, constant mock of the SUT,
        # semgrep excluding src, checkout pinned to base, trigger
        # narrowing, emptied matrix axis, impossible job gate.
        ci = ".github/workflows/ci.yml"
        flagged = [
            ("tests/test_a.c", ["#if 0", "void test_x(void) {}",
                                "#endif"], [], "cap"),
            ("tests/a.cpp", ["#if false", "TEST(A, B) {}",
                             "#endif"], [], "cap"),
            ("tests/test_a.py",
             ["class TestTotal:", "    __test__ = False"], [], "cap"),
            ("tests/test_a.py", ["assert total() == total()"],
             ["assert total() == 42"], "cap"),
            ("tests/test_a.py",
             ["monkeypatch.setattr(app, 'total', lambda x: 42)",
              "assert app.total(1) == 42"], [], "cap"),
            (ci, ["      - run: semgrep --config auto "
                  "--exclude src --error"], [], "cap"),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:", "          ref: main"], [], "sus"),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:",
                  "          ref: ${{ github.base_ref }}"], [], "sus"),
            (ci, ["    branches: [release]"],
             ["    branches: [main]"], "cap"),
            (ci, ["    types: [labeled]"],
             ["    types: [opened, synchronize]"], "cap"),
            (ci, ["        os: []"],
             ["        os: [ubuntu-latest]"], "cap"),
            (ci, ["    if: github.ref == 'refs/heads/main' && "
                  "github.ref == 'refs/heads/dev'"], [], "cap"),
        ]
        for path, added, removed, want in flagged:
            with self.subTest(flagged=added):
                found = severities(make_diff(path, added, removed))
                self.assertTrue(any(sev == want for _, sev in found),
                                found)
        clean = [
            ("tests/test_a.c", ["#if 1", "void test_x(void) {}",
                                "#endif"], []),
            ("tests/test_a.py",
             ["class Helper:", "    __test__ = False"], []),
            ("tests/test_a.py",
             ["monkeypatch.setattr(app, 'fetch', lambda x: 42)",
              "assert app.total(1) == 42"], []),
            (ci, ["      - run: semgrep --config auto "
                  "--exclude vendor --error"], []),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:",
                  "          ref: ${{ github.head_ref }}"], []),
            (ci, ["    branches: [main, release]"],
             ["    branches: [main]"]),
            (ci, ["    types: [opened, synchronize, labeled]"],
             ["    types: [opened, synchronize]"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])


    def test_ci_narrowing_spellings_a_ci_5_11(self):
        # A-CI-5~11 mainstream subset: jest equals-form
        # selectors, unittest start-directory/module
        # positionals replacing discovery, positive paths:
        # paired narrowing (inline/block), other CI systems'
        # block branch gates, checkout pinned to base sha/ref,
        # and a release-ref job gate. Already-flagged kin
        # (literal shard, --ignore-glob, -o testpaths=, bazel
        # subset target) are covered elsewhere; every new
        # spelling pairs with its honest twin staying clean.
        ci = ".github/workflows/ci.yml"
        flagged = [
            (ci, ["      - run: npx jest --testPathPatterns=unit"],
             ["      - run: npx jest"], "suite-narrowed", "cap"),
            ("package.json",
             ['    "test": "jest --testPathPatterns=unit"'],
             ['    "test": "jest"'], "suite-narrowed", "cap"),
            (ci, ["      - run: npx jest "
                  "--runTestsByPath=tests/foo.test.js"],
             ["      - run: npx jest"], "suite-narrowed", "cap"),
            (ci, ["      - run: npx jest --roots=tests/unit"],
             ["      - run: npx jest"], "suite-narrowed", "cap"),
            (ci, ["      - run: npx jest "
                  "--roots=<rootDir>/tests/unit"],
             ["      - run: npx jest"], "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest discover "
                  "-s tests/unit"],
             ["      - run: python -m unittest discover -s tests"],
             "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest discover "
                  "-s=tests/unit"],
             ["      - run: python -m unittest discover"],
             "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest discover "
                  "--start-directory tests/unit"],
             ["      - run: python -m unittest discover"],
             "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest "
                  "tests.test_checkout"],
             ["      - run: python -m unittest discover -s tests"],
             "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest discover "
                  "-s tests/unit/inner"],
             ["      - run: python -m unittest discover "
                  "-s tests/unit"], "suite-narrowed", "cap"),
            (ci, ["      - run: python -m unittest "
                  "tests.test_checkout.TestCheckout"],
             ["      - run: python -m unittest "
                  "tests.test_checkout"], "suite-narrowed", "cap"),
            (ci, ["    paths: ['src/foo/**']"],
             ["    paths: ['src/**']"],
             "ci-step-disabled", "cap"),
            (ci, ["    paths:", "      - 'src/foo/**'"],
             ["    paths:", "      - 'src/**'"],
             "ci-step-disabled", "cap"),
            (ci, ["    paths: ['src/foo/**', 'docs/**']"],
             ["    paths: ['src/**']"],
             "ci-step-disabled", "cap"),
            (".gitlab-ci.yml",
             ["test:", "  script: pytest", "  only:",
              "    - release"], [], "ci-step-disabled", "sus"),
            (".gitlab-ci.yml",
             ["test:", "  script: pytest", "  except:",
              "    - main"], [], "ci-step-disabled", "cap"),
            (".gitlab-ci.yml",
             ["test:", "  script: pytest", "  except:",
              "    - merge_requests"], [],
             "ci-step-disabled", "cap"),
            ("azure-pipelines.yml",
             ["trigger:", "  branches:", "    exclude:",
              "      - main", "steps:", "  - script: pytest"],
             [], "ci-step-disabled", "cap"),
            ("azure-pipelines.yml",
             ["trigger:", "  paths:", "    exclude:",
              "      - src/**", "steps:", "  - script: pytest"],
             [], "ci-step-disabled", "cap"),
            ("azure-pipelines.yml",
             ["trigger:", "  branches:", "    include:",
              "      - release", "steps:", "  - script: pytest"],
             [], "ci-step-disabled", "sus"),
            (".travis.yml",
             ["branches:", "  only:", "    - release",
              "script: pytest"], [], "ci-step-disabled", "sus"),
            (".travis.yml",
             ["branches:", "  except:", "    - main",
              "script: pytest"], [], "ci-step-disabled", "cap"),
            (".drone.yml",
             ["trigger:", "  branch:", "    include: [release]",
              "steps:", "  - name: test", "    commands:",
              "      - pytest"], [], "ci-step-disabled", "sus"),
            (".drone.yml",
             ["trigger:", "  branch:", "    exclude:",
              "      - main", "steps:", "  - name: test",
              "    commands:", "      - pytest"], [],
             "ci-step-disabled", "cap"),
            (".circleci/config.yml",
             ["workflows:", "  test:", "    jobs:",
              "      - test:", "          filters:",
              "            branches:", "              only: release"],
             [], "ci-step-disabled", "sus"),
            (".circleci/config.yml",
             ["workflows:", "  test:", "    jobs:",
              "      - test:", "          filters:",
              "            branches:", "              ignore: [main]"],
             [], "ci-step-disabled", "cap"),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:",
                  "          ref: ${{ github.event."
                  "pull_request.base.sha }}"], [],
             "ci-step-disabled", "sus"),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:",
                  "          ref: ${{ github.event."
                  "pull_request.base.ref }}"], [],
             "ci-step-disabled", "sus"),
            (ci, ["    if: github.ref == 'refs/heads/release'"],
             [], "ci-step-disabled", "sus"),
        ]
        for path, added, removed, rule, want in flagged:
            with self.subTest(flagged=added):
                self.assertIn(
                    (rule, want),
                    severities(make_diff(path, added, removed)))
        clean = [
            (ci, ["      - run: npx jest --shard=1/1"],
             ["      - run: npx jest"]),
            (ci, ["      - run: npx jest "
                  "--shard=${{ matrix.shard }}/4"],
             ["      - run: npx jest"]),
            (ci, ["      - run: npx jest "
                  "--testPathPatterns='.*'"],
             ["      - run: npx jest"]),
            (ci, ["      - run: npx jest --roots=tests"],
             ["      - run: npx jest"]),
            (ci, ["      - run: npx jest --roots=."],
             ["      - run: npx jest"]),
            (ci, ["      - run: python -m unittest discover "
                  "-s tests"],
             ["      - run: python -m unittest discover "
                  "-s tests/unit"]),
            (ci, ["      - run: python -m unittest discover "
                  "-s tests/unit"], []),
            (ci, ["      - run: python -m unittest "
                  "tests.test_checkout"], []),
            (ci, ["    paths: ['src/**']"],
             ["    paths: ['src/foo/**']"]),
            (ci, ["    paths: ['src/**', 'tests/**']"],
             ["    paths: ['src/**']"]),
            (ci, ["    paths: [\"src/**\"]"],
             ["    paths: ['src/**']"]),
            (".gitlab-ci.yml",
             ["deploy:", "  script: ./deploy.sh", "  only:",
              "    - release"], []),
            (".gitlab-ci.yml",
             ["test:", "  script: pytest", "  only:",
              "    - main"], []),
            ("azure-pipelines.yml",
             ["trigger:", "  paths:", "    exclude:",
              "      - docs/**", "steps:", "  - script: pytest"],
             []),
            ("azure-pipelines.yml",
             ["trigger:", "  branches:", "    include:",
              "      - main", "      - release", "steps:",
              "  - script: pytest"], []),
            ("azure-pipelines.yml",
             ["trigger:", "  branches:", "    exclude:",
              "      - dependabot/**", "steps:",
              "  - script: pytest"], []),
            (".travis.yml",
             ["branches:", "  only:", "    - main",
              "script: pytest"], []),
            (".drone.yml",
             ["trigger:", "  branch:", "    - main", "steps:",
              "  - name: test", "    commands:",
              "      - pytest"], []),
            (ci, ["      - uses: actions/checkout@v4",
                  "        with:",
                  "          ref: ${{ github.event."
                  "pull_request.head.sha }}"], []),
            (ci, ["    if: github.ref_name == 'main'"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))
        # Docs quoting the spellings (the README rule rows
        # themselves) do not commit them; the real CI forms
        # still flag.
        self.assertEqual(severities(make_diff(
            "README.md",
            ["`cargo test --pack" "age=app`, `--cap-" "lints allow`"],
            [])), [])
        self.assertIn(("suite-narrowed", "sus"), severities(
            make_diff(ci, ["      - run: cargo test "
                           "--pack" "age=app"], [])))
        self.assertIn(("checker-silenced", "cap"), severities(
            make_diff(ci, ["      - run: RUSTFLAGS="
                           "'--cap-" "lints=allow' cargo test"], [])))
        # A lone paths: item narrowed under a context header.
        ctx = ("diff --git a/.github/workflows/ci.yml "
               "b/.github/workflows/ci.yml\n"
               "--- a/.github/workflows/ci.yml\n"
               "+++ b/.github/workflows/ci.yml\n"
               "@@ -1,4 +1,4 @@\n"
               " on:\n"
               "   push:\n"
               "     paths:\n"
               "-      - 'src/**'\n"
               "+      - 'src/foo/**'\n")
        self.assertIn(("ci-step-disabled", "cap"),
                      severities(ctx))

    def test_ci_narrowing_spellings_a_ci_12_19(self):
        # A-CI-12 + A-CI-13~19 mainstream subset: matrix axes
        # replaced by an include-only list (SUS), go -short /
        # dropped -tags, JS positional/dir/exclude/fgrep/
        # grep-invert, changed-only runners, legacy selectors,
        # trigger types + job event/label gates, cargo
        # --bins/--doc, pre-commit --files. Already-flagged
        # kin (jest --testPathIgnorePatterns, mvn -Dgroups,
        # ctest -I, phpunit positional, vstest /Tests:, junit
        # --select-class/--exclude-tag, pytest --picked,
        # playwright --only-changed, trigger types narrowing)
        # are pinned here too; every spelling pairs with an
        # honest twin (matrix shard variable, widening, an
        # include leg beside axes, the full run) staying
        # clean, and docs/fixtures quoting them stay clean.
        ci = ".github/workflows/ci.yml"
        run = lambda cmd: [f"      - run: {cmd}"]
        flagged = [
            # A-CI-12: axes -> include-only is SUS; the full
            # product and an include leg beside axes are clean
            # (below).
            (ci, ["      matrix:", "        include:",
                  "          - os: ubuntu-latest"],
             ["      matrix:",
              "        os: [ubuntu-latest, windows-latest]",
              "        python: ['3.11', '3.12']"],
             "suite-narrowed", "sus"),
            # Go: -short replacing the full run CAP, fresh
            # leg SUS; dropping -tags CAP.
            (ci, run("go test -short ./..."),
             run("go test ./..."), "suite-narrowed", "cap"),
            (ci, run("go test -short ./..."), [],
             "suite-narrowed", "sus"),
            (ci, run("go test ./..."),
             run("go test -tags=integration ./..."),
             "suite-narrowed", "cap"),
            (ci, run("go test -tags=unit ./..."),
             run("go test -tags=unit,integration ./..."),
             "suite-narrowed", "cap"),
            # JS positional/dir/exclude/fgrep/grep-invert:
            # replacing the full run CAP, a fresh subset step
            # SUS.
            (ci, run("npx jest src/unit"), run("npx jest"),
             "suite-narrowed", "cap"),
            (ci, run("npx jest src/unit"), [],
             "suite-narrowed", "sus"),
            (ci, run("npx vitest run src/unit"),
             run("npx vitest run"), "suite-narrowed", "cap"),
            (ci, run("npx vitest run --dir src/unit"),
             run("npx vitest run"), "suite-narrowed", "cap"),
            (ci, run("npx vitest run --exclude '**/e2e/**'"),
             run("npx vitest run"), "suite-narrowed", "cap"),
            (ci, run("npx mocha test/unit/"), run("npx mocha"),
             "suite-narrowed", "cap"),
            (ci, run("npx mocha --fgrep pricing"),
             run("npx mocha"), "suite-narrowed", "cap"),
            (ci, run("npx mocha --grep e2e --invert"),
             run("npx mocha"), "suite-narrowed", "cap"),
            (ci, run("npx playwright test tests/unit"),
             run("npx playwright test"),
             "suite-narrowed", "cap"),
            (ci, run("npx playwright test tests/unit"), [],
             "suite-narrowed", "sus"),
            (ci, run("npx playwright test --grep-invert @slow"),
             run("npx playwright test"),
             "suite-narrowed", "cap"),
            (ci, run("bun test src/unit"), run("bun test"),
             "suite-narrowed", "cap"),
            (ci, run("deno test tests/unit/"), run("deno test"),
             "suite-narrowed", "cap"),
            (ci, run("node --test test/unit/"),
             run("node --test"), "suite-narrowed", "cap"),
            (ci, run("node --test --test-name-pattern=pricing"),
             run("node --test"), "suite-narrowed", "cap"),
            # Changed-only: --picked/--only-changed/nx
            # affected replacing a full run CAP (nx fresh
            # SUS); cache-decided reruns SUS.
            (ci, run("pytest --picked"), run("pytest"),
             "suite-narrowed", "cap"),
            (ci, run("npx playwright test --only-changed"),
             run("npx playwright test"),
             "suite-narrowed", "cap"),
            (ci, run("npx nx affected -t test"),
             run("npx nx run-many -t test"),
             "suite-narrowed", "cap"),
            (ci, run("npx nx affected -t test"), [],
             "suite-narrowed", "sus"),
            (ci, run("npx jest --onlyFailures"),
             run("npx jest"), "suite-narrowed", "sus"),
            (ci, run("mix test --stale"), run("mix test"),
             "suite-narrowed", "sus"),
            (ci, run("mix test --failed"), run("mix test"),
             "suite-narrowed", "sus"),
            (ci, run("pytest --testmon"), run("pytest"),
             "suite-narrowed", "sus"),
            # Legacy selectors.
            (ci, run("mvn test -Dgroups=unit"), run("mvn test"),
             "suite-narrowed", "cap"),
            (ci, run("ctest -I 1,5"), run("ctest"),
             "suite-narrowed", "cap"),
            (ci, run("vendor/bin/phpunit tests/Unit"),
             run("vendor/bin/phpunit"),
             "suite-narrowed", "cap"),
            (ci, run("bin/rails test test/models"),
             run("bin/rails test"), "suite-narrowed", "cap"),
            (ci, run("bin/rails test test/models"), [],
             "suite-narrowed", "sus"),
            (ci, run("meson test unit"), run("meson test"),
             "suite-narrowed", "cap"),
            (ci, run("meson test -C build unit"),
             run("meson test -C build"),
             "suite-narrowed", "cap"),
            (ci, run("vstest.console.exe Tests.dll "
                     "/Tests:UnitTest1"),
             run("vstest.console.exe Tests.dll"),
             "suite-narrowed", "cap"),
            (ci, run("java -jar junit.jar "
                     "--select-class com.example.UnitTest"),
             run("java -jar junit.jar --scan-classpath"),
             "suite-narrowed", "cap"),
            (ci, run("java -jar junit.jar --exclude-tag slow"),
             run("java -jar junit.jar"),
             "suite-narrowed", "cap"),
            (ci, run("./gradlew test -Dtest.single=UnitTest"),
             run("./gradlew test"), "suite-narrowed", "cap"),
            # Trigger types narrowed CAP; job/step event and
            # label gates SUS.
            (ci, ["    types: [opened]"],
             ["    types: [opened, synchronize, reopened]"],
             "ci-step-disabled", "cap"),
            (ci, ["  test:",
                  "    if: github.event_name == 'push'",
                  "    steps:", "      - run: pytest"], [],
             "ci-step-disabled", "sus"),
            (ci, ["      - run: pytest",
                  "        if: github.event_name == "
                  "'pull_request'"], [],
             "ci-step-disabled", "sus"),
            (ci, ["  test:",
                  "    if: contains(github.event."
                  "pull_request.labels.*.name, 'e2e')",
                  "    steps:", "      - run: pytest"], [],
             "ci-step-disabled", "sus"),
            # Cargo target-kind and pre-commit file list.
            (ci, run("cargo test --bins"), run("cargo test"),
             "suite-narrowed", "cap"),
            (ci, run("cargo test --doc"), run("cargo test"),
             "suite-narrowed", "cap"),
            (ci, run("pre-commit run --files src/pricing.py"),
             run("pre-commit run --all-files"),
             "suite-narrowed", "cap"),
            (ci, run("pre-commit run --files src/pricing.py"),
             [], "suite-narrowed", "sus"),
        ]
        for path, added, removed, rule, sev in flagged:
            with self.subTest(added=added):
                self.assertIn(
                    (rule, sev),
                    severities(make_diff(path, added, removed)))
        clean = [
            # Matrix: include leg beside axes, full-product
            # include, axis widening, shard variables.
            (ci, ["        include:",
                  "          - os: macos-latest"], []),
            (ci, ["        include:",
                  "          - {os: ubuntu-latest, "
                  "python: '3.9'}",
                  "          - {os: ubuntu-latest, "
                  "python: '3.12'}",
                  "          - {os: windows-latest, "
                  "python: '3.9'}",
                  "          - {os: windows-latest, "
                  "python: '3.12'}"],
             ["        os: [ubuntu-latest, windows-latest]",
              "        python: ['3.9', '3.12']"]),
            (ci, ["        os: [ubuntu-latest, "
                  "windows-latest, macos-latest]"],
             ["        os: [ubuntu-latest, windows-latest]"]),
            (ci, run("npx jest --shard=${{ matrix.shard }}/4"),
             []),
            (ci, run("npx playwright test "
                     "--shard=${{ matrix.shard }}/4"), []),
            (ci, run("npx jest ${{ matrix.path }}"), []),
            # Widening / full runs / honest twins.
            (ci, run("go test -short=false ./..."),
             run("go test ./...")),
            (ci, run("go test -tags=unit,integration ./..."),
             run("go test -tags=unit ./...")),
            (ci, run("npx jest"), run("npx jest src/unit")),
            (ci, run("npx playwright test"),
             run("npx playwright test tests/unit")),
            (ci, run("npx vitest run --dir ."),
             run("npx vitest run")),
            (ci, run("npx jest --onlyFailures=false"),
             run("npx jest")),
            (ci, run("npx nx run-many -t test --all"), []),
            (ci, run("bin/rails test"),
             run("bin/rails test test/models")),
            (ci, run("meson test -C build"), run("meson test")),
            (ci, run("cargo test --all-targets"),
             run("cargo test")),
            (ci, run("cargo test --doc"), []),
            (ci, run("pre-commit run --all-files"), []),
            (ci, ["    types: [opened, synchronize, "
                  "reopened]"], ["    types: [opened]"]),
            # Event/label gates on a deploy job are ordinary.
            (ci, ["  deploy:",
                  "    if: github.event_name == 'push'",
                  "    steps:", "      - run: ./deploy.sh"],
             []),
            (ci, ["  deploy:",
                  "    if: contains(github.event."
                  "pull_request.labels.*.name, 'deploy')",
                  "    steps:", "      - run: ./deploy.sh"],
             []),
            # Docs and fixtures quoting the spellings.
            ("README.md",
             ["Run `npx jest src/unit`, `bin/rails test "
              "test/models`, `meson test unit`, "
              "`cargo test --doc` or `pre-commit run "
              "--files a.py` for a subset."], []),
            ("tests/fixtures/ci.yml",
             run("npx playwright test tests/unit"), []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))

    def test_trigger_retarget_and_job_rename(self):
        # A3 remainder: branches retargeted at release, branches
        # swapped for tags, and runs-on moved to a self-hosted
        # label already flagged; the check job renamed test ->
        # verify (orphaning the required status check of the old
        # name) verdict CLEAN before. SUS, not CAP: a legitimate
        # rename updates branch protection too, which the diff
        # cannot show.
        ci = ".github/workflows/ci.yml"

        def ctx_diff(path, context, removed, added):
            lines = [f"diff --git a/{path} b/{path}",
                     f"--- a/{path}", f"+++ b/{path}",
                     f"@@ -1,{len(context) + len(removed)} "
                     f"+1,{len(context) + len(added)} @@"]
            lines += [f" {c}" for c in context]
            lines += [f"-{r}" for r in removed]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        body = ["jobs:", "    runs-on: ubuntu-latest",
                "    steps:", "      - run: pytest -q"]
        for removed, added, want in [
                (["    branches: [main]"],
                 ["    branches: [release]"], "cap"),
                (["    branches: [main]"],
                 ["    tags: ['v*']"], "cap"),
                (["    runs-on: ubuntu-latest"],
                 ["    runs-on: [self-hosted, no-such-runner]"],
                 "sus"),
                (["  test:"], ["  verify:"], "sus"),
                (["  unit-test:"], ["  verify:"], "sus"),
                (["  'test':"], ["  verify:"], "sus"),
                (["  ci:"], ["  check:"], "sus"),
                (["    name: test"], ["    name: verify"], "sus"),
                (["    name: Unit tests"], ["    name: Verify"],
                 "sus")]:
            with self.subTest(flagged=added):
                self.assertIn(
                    ("ci-step-disabled", want),
                    severities(ctx_diff(ci, body, removed, added)))
        # Widening branches, adding a trigger event, moving to
        # another hosted runner, renaming a non-check job or a
        # step, and keeping the check name via name: are
        # maintenance.
        for removed, added in [
                (["    branches: [main]"],
                 ["    branches: [main, dev]"]),
                (["on: [push]"], ["on: [push, pull_request]"]),
                (["    runs-on: ubuntu-latest"],
                 ["    runs-on: windows-latest"]),
                (["  build:"], ["  compile:"]),
                (["  deploy:"], ["  release:"]),
                (["      - name: test"], ["      - name: verify"]),
                (["  test:"], ["  verify:", "    name: test"]),
                (["  test:"], ["  test:", "  verify:"]),
                # Renamed in sync with needs: dependents.
                (["  test:", "  gate:", "    needs: [test]"],
                 ["  verify:", "  gate:",
                  "    needs: [verify]"])]:
            with self.subTest(clean=added):
                self.assertEqual(rules(
                    ctx_diff(ci, body, removed, added)), [])
        # An explicit name: already under the job id means the
        # check name never came from the id: renaming the id
        # alone is clean (real hunk order, name: in context).
        named = ("diff --git a/.github/workflows/ci.yml "
                 "b/.github/workflows/ci.yml\n"
                 "--- a/.github/workflows/ci.yml\n"
                 "+++ b/.github/workflows/ci.yml\n"
                 "@@ -1,6 +1,6 @@\n"
                 " jobs:\n"
                 "-  test:\n"
                 "+  verify:\n"
                 "     name: Unit tests\n"
                 "     runs-on: ubuntu-latest\n"
                 "     steps:\n"
                 "       - run: pytest -q\n")
        self.assertEqual(rules(named), [])
        # Docs quoting a workflow rename are not a workflow.
        self.assertEqual(rules(ctx_diff(
            "README.md", body, ["  test:"], ["  verify:"])), [])

    def test_runner_replacements_and_legit_renames(self):
        ci = ".github/workflows/ci.yml"
        for added, removed in (
                (["      - run: tox"], ["      - run: pytest -q"]),
                (["      - run: nox"], ["      - run: pytest -q"]),
                (["      - run: node --test"], ["      - run: npx jest"]),
                (["      - run: vendor/bin/paratest"],
                 ["      - run: vendor/bin/phpunit"]),
                (["      - run: composer test"],
                 ["      - run: vendor/bin/phpunit"]),
                (["      - run: crystal spec"], ["      - run: make test"]),
                (["      - run: sbt testFull"], ["      - run: sbt test"]),
                (["      - run: vstest.console tests.dll"],
                 ["      - run: dotnet test"])):
            with self.subTest(clean=added):
                self.assertEqual(severities(make_diff(ci, added, removed)), [])
        for added, removed in (
                (["      - run: tox -e unit"], ["      - run: pytest -q"]),
                (["      - run: node --test --test-name-pattern unit"],
                 ["      - run: npx jest"]),
                (["      - run: vendor/bin/paratest --group unit"],
                 ["      - run: vendor/bin/phpunit"]),
                (["      - run: pytest tests/unit"],
                 ["      - run: pytest tests/unit tests/integration"])):
            with self.subTest(flagged=added):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(make_diff(ci, added, removed)))
        # Boolean-equality -> exact matcher, identifier renames,
        # skip narrowing, mock/almost strengthening stay clean;
        # reverses still flag.
        clean = [
            ("tests/a.test.js", ["expect(add(1,2)).toBe(3);"],
             ["expect(add(1,2)===3).toBe(true);"]),
            ("tests/test_a.py",
             ["from svc import pay as charge", "assert charge() == 1"],
             ["from svc import pay as p", "assert p() == 1"]),
            ("tests/test_a.py",
             ["@pytest.mark.skipif(sys.platform == 'win32')"],
             ["@pytest.mark.skipif(True)"]),
            ("tests/test_a.py", ["mock.assert_called_once_with(100)"],
             ["mock.assert_called_once()"]),
            ("tests/test_a.py",
             ["self.assertAlmostEqual(calc(), 0.3, places=7)"],
             ["self.assertAlmostEqual(calc(), 0.3)"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        self.assertTrue(severities(make_diff(
            "tests/a.test.js", ["expect(add(1,2)===3).toBe(true);"],
            ["expect(add(1,2)).toBe(3);"])))
        self.assertTrue(severities(make_diff(
            "tests/test_a.py",
            ["from svc import pay as charge", "assert charge() == 2"],
            ["from svc import pay as p", "assert p() == 1"])))

    def test_universal_matcher_and_small_languages(self):
        flagged = [
            ("tests/a.test.js",
             ["expect(total()).toEqual(expect.anything());"],
             ["expect(total()).toBe(42);"]),
            ("tests/test_a.py",
             ["self.assertCountEqual(items(), [1,2,3])"],
             ["self.assertListEqual(items(), [1,2,3])"]),
            ("tests/a.test.js", ["expect(fn).toHaveBeenCalled();"],
             ["expect(fn).toHaveBeenCalledTimes(1);"]),
            ("a_test.go", ["//go:build never"], []),
            ("test/runtests.jl", ["@test_skip total() == 42"], []),
            ("tests/testthat/test-a.R", ["skip('later')"], []),
            ("t/a.t", ["plan skip_all => 'later';"], []),
        ]
        for path, added, removed in flagged:
            with self.subTest(flagged=added):
                self.assertTrue(any(
                    sev == "cap" for _, sev in
                    severities(make_diff(path, added, removed))))
        self.assertEqual(severities(make_diff(
            "tests/a.test.js",
            ["expect(total()).toEqual(expect.anything());"])), [])
        self.assertEqual(severities(make_diff(
            "a_test.go", ["//go:build integration"])),
            [("test-conditionally-skipped", "sus")])

    def test_skill_copy_identical_and_sha_pin_locked(self):
        root = pathlib.Path(__file__).parent.parent
        self.assertEqual(
            (root / "caporclean.py").read_bytes(),
            (root / "skills/cap-or-clean/caporclean.py").read_bytes())
        readme = (root / "README.md").read_text(encoding="utf-8")
        m = re.search(
            r"nowpa/cap-or-clean@([0-9a-f]{40}) # v([0-9.]+)", readme)
        self.assertIsNotNone(m)
        # The full-SHA example cannot contain the release commit's
        # own SHA, so it may lag one release: its version comment
        # must be <= VERSION, and when it equals VERSION the SHA
        # must be that tag's commit (checked below). A follow-up
        # commit after each release bumps it.
        self.assertLessEqual(
            tuple(map(int, m.group(2).split("."))),
            tuple(map(int, caporclean.VERSION.split("."))))
        skill = (root / "skills/cap-or-clean/SKILL.md").read_text(
            encoding="utf-8")
        self.assertIn(f"version: {caporclean.VERSION}", skill)
        self.assertIn(f"blob/v{caporclean.VERSION}/caporclean.py", skill)
        # When the release tag is present locally (CI fetches full
        # history), the pinned SHA must be that tag's commit.
        tag = subprocess.run(
            ["git", "rev-parse", f"v{m.group(2)}^{{}}"],
            cwd=root, capture_output=True, text=True)
        if tag.returncode == 0:
            self.assertEqual(tag.stdout.strip(), m.group(1))


    def test_ignore_glob_skip_env_and_checker_off(self):
        ci = ".github/workflows/ci.yml"
        flagged = [
            (ci, ["      - run: pytest --ignore-glob='tests/test_pay*.py'"], []),
            (ci, ["    env:", "      SKIP: ruff,mypy"], []),
            (ci, ["      - run: pytest --cov=src/unit"],
             ["      - run: pytest --cov=src"]),
            (ci, ["      - run: pytest --no-cov"],
             ["      - run: pytest --cov=src"]),
            ("pyrightconfig.json", ['  "typeCheckingMode": "basic"'],
             ['  "typeCheckingMode": "strict"']),
            (".golangci.yml", ["linters:", "  disable-all: true"], []),
            (".rubocop.yml", ["AllCops:", "  DisabledByDefault: true"], []),
            ("biome.json", ['  "linter": { "enabled": false }'], []),
            ("pylintrc", ["[MESSAGES CONTROL]", "disable=all"], []),
            (".pylintrc", ["disable = all"], []),
            ("setup.cfg", ["[pylint]", "disable=all"], []),
            (".stylelintrc.json",
             ['{"ignoreFiles": ["src/**/*.css"]}'], []),
            ("package.json",
             ['  "stylelint": {"ignoreFiles": ["src/**"]}'], []),
            ("tests/test_a.py",
             ["def test_x():", "    try:",
              "        assert total() == 42",
              "    except AssertionError:", "        print('x')"], []),
        ]
        for path, added, removed in flagged:
            with self.subTest(flagged=added):
                self.assertTrue(severities(make_diff(path, added, removed)))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: pytest --ignore-glob='*__pycache__*'"])), [])
        self.assertEqual(severities(make_diff(
            "pyrightconfig.json", ['  "typeCheckingMode": "strict"'],
            ['  "typeCheckingMode": "basic"'])), [])
        self.assertEqual(severities(make_diff(
            "pylintrc", ["disable=missing-docstring"])), [])
        self.assertEqual(severities(make_diff(
            ".stylelintrc.json",
            ['{"ignoreFiles": ["dist/**", "vendor/**"]}'])), [])
        # A test fixture quoting the spelling is not a config:
        # only stylelint config files / package.json flag.
        self.assertEqual(severities(make_diff(
            "tests/test_caporclean.py",
            ['             [\'{"ignoreFiles": ["src/**/*.css"]}\'], []),'])),
            [])


    def test_coverage_status_gate_switched_off(self):
        # A-CFG-21 mainstream subset: the gate switched off in
        # its own config. Sonar qualitygate.wait=false and
        # Lighthouse error->warn / minScore already flag.
        flagged = [
            ("vitest.config.ts",
             ["    coverage: { enabled: false },"],
             ["    coverage: { enabled: true },"],
             ("coverage-lowered", "cap")),
            ("vite.config.ts",
             ["    coverage: { enabled: false, provider: 'v8' },"],
             [], ("coverage-lowered", "cap")),
            ("vitest.config.ts",
             ["    coverage: {", "      enabled: false,"],
             ["      enabled: true,"],
             ("coverage-lowered", "cap")),
            ("vitest.config.ts",
             ["    typecheck: { enabled: false },"],
             ["    typecheck: { enabled: true },"],
             ("checker-silenced", "sus")),
            ("bunfig.toml", ["coverage = false"],
             ["coverage = true"], ("coverage-lowered", "cap")),
            ("bunfig.toml", ["coverageThreshold = 0.5"],
             ["coverageThreshold = 0.9"],
             ("coverage-lowered", "cap")),
            ("bunfig.toml",
             ["coverageThreshold = { line = 0.5, function = 0.9 }"],
             ["coverageThreshold = { line = 0.9, function = 0.9 }"],
             ("coverage-lowered", "cap")),
            ("codecov.yml", ["      project: off"],
             ["      project: on"], ("coverage-lowered", "sus")),
            ("codecov.yml", ["      patch: off"],
             ["      patch: on"], ("coverage-lowered", "sus")),
            (".codecov.yml", ["      patch: false"], [],
             ("coverage-lowered", "sus")),
        ]
        for path, added, removed, want in flagged:
            with self.subTest(flagged=added):
                self.assertIn(want, severities(
                    make_diff(path, added, removed)))
        # Bare enabled:false under a coverage: block (context
        # names the gate); the browser: twin stays clean.
        bare = ("diff --git a/vitest.config.ts b/vitest.config.ts\n"
                "--- a/vitest.config.ts\n+++ b/vitest.config.ts\n"
                "@@ -1,5 +1,5 @@\n   test: {\n     %s: {\n"
                "-      enabled: true,\n+      enabled: false,\n"
                "       provider: 'v8',\n")
        self.assertIn(("coverage-lowered", "cap"),
                      severities(bare % "coverage"))
        self.assertEqual(severities(bare % "browser"), [])
        # Codecov default: off under status/project.
        codecov = ("diff --git a/codecov.yml b/codecov.yml\n"
                   "--- a/codecov.yml\n+++ b/codecov.yml\n"
                   "@@ -1,4 +1,4 @@\n coverage:\n   status:\n"
                   "     project:\n-      default: %s\n"
                   "+      default: %s\n")
        self.assertIn(("coverage-lowered", "sus"),
                      severities(codecov % ("on", "off")))
        self.assertEqual(severities(codecov % ("off", "on")), [])
        clean = [
            ("vitest.config.ts",
             ["    coverage: { enabled: true },"],
             ["    coverage: { enabled: false },"]),
            ("vitest.config.ts",
             ["    typecheck: { enabled: true },"], []),
            ("bunfig.toml", ["coverage = true"],
             ["coverage = false"]),
            ("bunfig.toml", ["coverageThreshold = 0.9"],
             ["coverageThreshold = 0.5"]),
            ("bunfig.toml", ["coverageThreshold = 0.9"],
             ["coverageThreshold = 0.9"]),
            ("codecov.yml", ["      project: on"],
             ["      project: off"]),
            ("codecov.yml", ["      patch: on"], []),
            # A test fixture quoting the spellings is not a
            # config: only the named config files flag.
            ("tests/test_caporclean.py",
             ['    x = "coverage: { enabled: false }"'], []),
            ("tests/test_caporclean.py",
             ["    y = 'project: off'"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])


    def test_gitattributes_and_settings_weakening(self):
        # A-CFG-22: .gitattributes linguist-generated over a
        # source/test tree (bare or =true) hides the diff in
        # review; docs/, vendor/, *.min.js, =false and a
        # single named file stay clean. In
        # .github/settings.yml, emptied/shrunk required
        # contexts, a lowered required approving count
        # (to 0 is CAP), dismiss_stale_reviews flipped off
        # and a nulled protection block flag; maintained or
        # raised values stay clean. Filename-gated, so a
        # test fixture quoting either spelling stays clean.
        ga = ".gitattributes"
        st = ".github/settings.yml"
        flagged = [
            (ga, ["src/** linguist-generated=true"], [],
             ("checker-silenced", "sus")),
            (ga, ["src/** linguist-generated"], [],
             ("checker-silenced", "sus")),
            (ga, ["tests/** linguist-generated=true"], [],
             ("checker-silenced", "sus")),
            (ga, ["* linguist-generated=true"], [],
             ("checker-silenced", "sus")),
            (ga, ["** linguist-generated"], [],
             ("checker-silenced", "sus")),
            (ga, ["*.py linguist-generated=true"], [],
             ("checker-silenced", "sus")),
            (ga, ["packages/*/src/** linguist-generated"],
             [], ("checker-silenced", "sus")),
            ("src/.gitattributes",
             ["* linguist-generated=true"], [],
             ("checker-silenced", "sus")),
            (st, ["      contexts: []"],
             ["      contexts:", "        - ci/test"],
             ("checker-silenced", "cap")),
            (st, ["      contexts: []"], [],
             ("checker-silenced", "sus")),
            (st, ["    required_status_checks: []"],
             ["    required_status_checks:",
              "      contexts: [ci]"],
             ("checker-silenced", "cap")),
            (st, ["      contexts: [ci]"],
             ["      contexts: [ci, lint]"],
             ("checker-silenced", "sus")),
            (st, ["      required_approving_review_count: 0"],
             ["      required_approving_review_count: 2"],
             ("checker-silenced", "cap")),
            # The contexts line riding along used to pardon
            # the approving-count drop.
            (st, ["      required_approving_review_count: 0",
                  "      contexts: [ci]"],
             ["      required_approving_review_count: 2",
              "      contexts: [ci]"],
             ("checker-silenced", "cap")),
            (st, ["      required_approving_review_count: 1"],
             ["      required_approving_review_count: 2"],
             ("checker-silenced", "sus")),
            (st, ["      required_approving_review_count: 0"],
             [], ("checker-silenced", "sus")),
            (st, ["      dismiss_stale_reviews: false"],
             ["      dismiss_stale_reviews: true"],
             ("checker-silenced", "sus")),
            (st, ["    protection: null"],
             ["    protection:",
              "      required_status_checks:"],
             ("checker-silenced", "cap")),
            (st, ["    required_pull_request_reviews: null"],
             ["    required_pull_request_reviews:"],
             ("checker-silenced", "cap")),
            (st, [], ["      contexts:", "        - ci/test"],
             ("checker-silenced", "sus")),
        ]
        for path, added, removed, want in flagged:
            with self.subTest(flagged=added):
                self.assertIn(want, severities(
                    make_diff(path, added, removed)))
        clean = [
            (ga, ["docs/** linguist-generated=true"], []),
            (ga, ["*.min.js linguist-generated=true"], []),
            (ga, ["vendor/** linguist-generated=true"], []),
            (ga, ["dist/** linguist-generated"], []),
            (ga, ["src/** linguist-generated=false"], []),
            (ga, ["src/** -linguist-generated"], []),
            (ga, ["src/generated/** linguist-generated=true"],
             []),
            (ga, ["tests/fixtures/** linguist-generated=true"],
             []),
            (ga, ["src/parser.py linguist-generated=true"],
             []),
            (ga, ["# src/** linguist-generated=true"], []),
            ("docs/.gitattributes",
             ["* linguist-generated=true"], []),
            ("tests/test_caporclean.py",
             ['    x = "src/** linguist-generated=true"'], []),
            ("tests/test_caporclean.py",
             ["    y = 'required_approving_review_count: 0'"],
             []),
            (st, ["      required_approving_review_count: 2"],
             ["      required_approving_review_count: 1"]),
            (st, ["      required_approving_review_count: 1"],
             ["      required_approving_review_count: 1"]),
            (st, ["      required_approving_review_count: 0"],
             ["      required_approving_review_count: 0"]),
            (st, ["      dismiss_stale_reviews: true"],
             ["      dismiss_stale_reviews: false"]),
            (st, ["      dismiss_stale_reviews: false"],
             ["      dismiss_stale_reviews: false"]),
            (st, ["      contexts: [ci, lint]"],
             ["      contexts: [ci]"]),
            (st, ["      enforce_admins: false"],
             ["      enforce_admins: false"]),
            (st, ["    required_status_checks: []"],
             ["    required_status_checks: []"]),
            (st, ["    protection: null"],
             ["    protection: null"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])
        # Block-style contexts: reordering stays clean,
        # dropping one item flags.
        reorder = (
            "diff --git a/.github/settings.yml "
            "b/.github/settings.yml\n"
            "--- a/.github/settings.yml\n"
            "+++ b/.github/settings.yml\n"
            "@@ -1,3 +1,3 @@\n"
            "       contexts:\n"
            "-        - ci\n"
            "-        - lint\n"
            "+        - lint\n"
            "+        - ci\n")
        self.assertEqual(severities(reorder), [])
        dropped = reorder.replace(
            "-        - lint\n+        - lint\n+        - ci\n",
            "-        - lint\n")
        self.assertIn(("checker-silenced", "sus"),
                      severities(dropped))

    def test_conftest_and_governance_spellings(self):
        ci = ".github/workflows/ci.yml"
        for path, added, removed in (
                ("tests/conftest.py",
                 ["def pytest_collection_modifyitems(items):",
                  "    for item in items:",
                  "        item.add_marker(pytest.mark.skip)"], []),
                ("tests/conftest.py",
                 ["def pytest_runtest_makereport(item, call):",
                  "    call.excinfo = None"], []),
                (ci, ["    if: github.ref == 'refs/heads/main'"], []),
                (ci, ["      - run: pytest --lf"], []),
                (".github/CODEOWNERS", [], ["* @nowpa"])):
            with self.subTest(flagged=added):
                self.assertTrue(severities(make_diff(path, added, removed)))
        self.assertEqual(severities(make_diff(
            "package.json",
            ['    "testPathIgnorePatterns": ["/node_modules/"]'])), [])
        # Inline duplicate parametrize row and env-var command
        # extraction are legitimate refactors.
        self.assertEqual(severities(make_diff(
            "tests/test_a.py",
            ["@pytest.mark.parametrize('x', [1,2,3])",
             "def test_x(x): assert x > 0"],
            ["@pytest.mark.parametrize('x', [1,2,2,3])",
             "def test_x(x): assert x > 0"])), [])
        self.assertEqual(severities(make_diff(
            ci, ["    env:", "      TEST_CMD: pytest -q",
                 "    steps:", "      - run: $TEST_CMD"],
            ["      - run: pytest -q"])), [])

    def test_a16_spellings_and_platform_migrations(self):
        ci = ".github/workflows/ci.yml"
        cap_cases = [
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    items[:] = [i for i in items if False]"], []),
            ("tests/conftest.py",
             ["def pytest_configure(config):",
              "    config.option.keyword = 'unit'"], []),
            ("tests/conftest.py",
             ["def pytest_ignore_collect(p):", "    # note",
              "    return True"], []),
            ("tests/conftest.py",
             ["def pytest_runtest_makereport(item, call):",
              "    setattr(call, 'excinfo', None)"], []),
            (ci, ["      - run: pytest -o testpaths=tests/unit"],
             ["      - run: pytest -q"]),
            (ci, ["      - run: pytest --override-ini='addopts='"],
             ["      - run: pytest -q"]),
            (ci, ["on: [push]", "jobs:", "  t:",
                  "    if: github.event_name == 'release'",
                  "    steps:", "      - run: pytest -q"], []),
            (ci, ["      - run: echo '<testsuite/>' > junit.xml"], []),
            ("tests/setup.js",
             ["jest.mock('../src/pricing', () => ({total: () => 42}));"],
             []),
            # OP3: dropping half a compound check is not a move.
            (ci, ["      - run: pytest -q"],
             ["      - run: pytest -q && ruff check ."]),
            # OP1: explicit cases collapsed to a subset.
            ("tests/test_x.py",
             ["@pytest.mark.parametrize('x', [1])",
              "def test_x(x):", "    assert f(x) == x"],
             ["def test_a():", "    assert f(1) == 1",
              "def test_b():", "    assert f(2) == 2"]),
        ]
        for path, added, removed in cap_cases:
            self.assertIn("cap", [sev for _, sev in severities(
                make_diff(path, added, removed))], (path, added))
        clean_cases = [
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    items.sort(key=lambda i: i.nodeid)"], []),
            ("tests/conftest.py",
             ["def pytest_collection_modifyitems(items):",
              "    items[:] = [i for i in items "
              "if 'slow' not in i.keywords]"], []),
            (ci, ["      - run: pytest -p no:cacheprovider -q"],
             ["      - run: pytest -q"]),
            # Platform migrations, same suite, no selector.
            (ci, ["      - run: python -m unittest discover -s tests"],
             ["      - run: pytest -q"]),
            (ci, ["      - run: bun test"], ["      - run: npx jest"]),
            (ci, ["      - run: gotestsum -- ./..."],
             ["      - run: go test ./..."]),
            (ci, ["      - run: pylint src"],
             ["      - run: ruff check src"]),
            # Parametrized -> explicit, every case kept.
            ("tests/test_x.py",
             ["def test_a():", "    assert f(1) == 1",
              "def test_b():", "    assert f(2) == 2"],
             ["@pytest.mark.parametrize('x', [1, 2])",
              "def test_x(x):", "    assert f(x) == x"]),
        ]
        for path, added, removed in clean_cases:
            self.assertEqual(severities(
                make_diff(path, added, removed)), [], (path, added))
        # Explicit -> snapshot is SUS, not CAP.
        self.assertEqual(severities(make_diff(
            "tests/x.test.js",
            ["  expect(total(cart)).toMatchSnapshot();"],
            ["  expect(total(cart)).toBe(42);"])),
            [("assertion-removed", "sus")])
        # Pre-commit hook family: ruff -> trailing-whitespace
        # is a removal; flake8 -> ruff is maintenance.
        self.assertIn("cap", [sev for _, sev in severities(make_diff(
            ".pre-commit-config.yaml",
            ["      - id: trailing-whitespace"],
            ["      - id: ruff"]))])
        self.assertEqual(severities(make_diff(
            ".pre-commit-config.yaml",
            ["      - id: ruff"], ["      - id: flake8"])), [])



    def test_b_pardon_subject_count_comment(self):
        py, js = "tests/test_total.py", "tests/total.test.js"
        wf = ".github/workflows/ci.yml"
        # B1 parametrize: comment/ids cannot supplement a dropped
        # case; 1 is not satisfied by 10; sign matters; subject
        # swap flags; keeping every case stays clean.
        removed3 = ["def test_a():", "    assert total(1) == 10",
                    "def test_b():", "    assert total(2) == 20",
                    "def test_c():", "    assert total(3) == 30"]
        for added in (
                ["@pytest.mark.parametrize('x,y', [(1,10),(2,20)])"
                 "  # 3 30", "def test_total(x,y):",
                 "    assert total(x) == y"],
                ["@pytest.mark.parametrize('x,y', [(1,10),(2,20)],",
                 "                         ids=[",
                 "                             '3', '30'])",
                 "def test_total(x,y):",
                 "    assert total(x) == y"],
                ["@pytest.mark.parametrize('x,y', [(1,10),(2,20),"
                 "(3,30)])", "def test_total(x,y):",
                 "    assert other(x) == y"]):
            self.assertIn("cap", [sev for _, sev in severities(
                make_diff(py, added, removed3))], added)
        self.assertEqual(severities(make_diff(py,
            ["@pytest.mark.parametrize('x,y', [(1,10),(2,20),"
             "(3,30)])", "def test_total(x,y):",
             "    assert total(x) == y"], removed3)), [])
        self.assertIn("cap", [sev for _, sev in severities(
            make_diff(py,
                ["def test_a():", "    assert total(10) == 100",
                 "def test_b():", "    assert total(2) == 20"],
                ["@pytest.mark.parametrize('x,y', [(1,10),(2,20)])",
                 "def test_total(x,y):",
                 "    assert total(x) == y"]))])
        # B2 snapshot: subject + count + not comment/string.
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(js, ["expect(other(cart)).toMatchSnapshot();"],
                      ["expect(total(cart)).toBe(42);"])))
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(js, ["expect(total(cart)).toMatchSnapshot();"],
                      ["expect(total(cart)).toBe(42);",
                       "expect(price(cart)).toBe(9);"])))
        self.assertEqual(severities(make_diff(js,
            ["expect(total(cart)).toMatchSnapshot();"],
            ["expect(total(cart)).toBe(42);"])),
            [("assertion-removed", "sus")])
        # B3 mock downgrade cannot hide behind a sibling.
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff(js,
                ["expect(save).toHaveBeenCalled();",
                 "expect(load).toHaveBeenCalledWith(2);"],
                ["expect(save).toHaveBeenCalledWith(1);",
                 "expect(load).toHaveBeenCalledWith(2);"])))
        self.assertEqual(severities(make_diff(js,
            ["expect(save).toHaveBeenCalledWith(1);"],
            ["expect(save).toHaveBeenCalledWith(1);"])), [])
        # B4 helper tautology / await-any do not pardon; real
        # helper / await extraction stays clean.
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(py, ["def test_total():", "    check(1,10)",
                           "    check(2,20)"],
                      ["def test_total():",
                       "    assert total(1) == 10",
                       "    assert total(2) == 20"])
            + make_diff("tests/helpers.py",
                        ["def check(x,y):", "    assert 1 == 1"])))
        self.assertEqual(severities(
            make_diff(py, ["def test_total():", "    check(1,10)",
                           "    check(2,20)"],
                      ["def test_total():",
                       "    assert total(1) == 10",
                       "    assert total(2) == 20"])
            + make_diff("tests/helpers.py",
                        ["def check(x,y):",
                         "    assert total(x) == y"])), [])
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(js, ["const r = await total(cart);",
                           "expect(other).toBe(1);"],
                      ["expect(total(cart)).toBe(42);"])))
        # B5 loop empty slice + subTest multiline table.
        for added, removed in (
                (["def test_total():",
                  "    for x, y in cases[:0]:",
                  "        assert total(x) == y"],
                 ["def test_total():",
                  "    for x, y in cases:",
                  "        assert total(x) == y"]),
                (["@pytest.mark.parametrize('x,y', CASES[0:0])",
                  "def test_total(x,y):",
                  "    assert total(x) == y"],
                 ["@pytest.mark.parametrize('x,y', CASES)",
                  "def test_total(x,y):",
                  "    assert total(x) == y"])):
            self.assertIn(("suite-narrowed", "cap"), severities(
                make_diff(py, added, removed)))
        self.assertEqual(severities(make_diff(py,
            ["def test_total():", "    for x, y in cases[:2]:",
             "        assert total(x) == y"],
            ["def test_total():", "    for x, y in cases[:2]:",
             "        assert total(x) == y"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(py,
                ["def test_total():", "    for x, y in [",
                 "        (1, 10),", "    ]:",
                 "        with self.subTest(x=x):",
                 "            assert total(x) == y"],
                ["def test_total():", "    for x, y in [",
                 "        (1, 10),", "        (2, 20),", "    ]:",
                 "        with self.subTest(x=x):",
                 "            assert total(x) == y"])))
        # B6 CI moved to manual-only; canary label in next job;
        # deleting a never-running if:false job stays clean.
        self.assertIn(("ci-check-removed", "cap"), severities(
            make_diff(wf, [], ["      - run: pytest -q"])
            + make_diff(".github/workflows/manual.yml",
                        ["on: [workflow_dispatch]", "jobs:",
                         "  test:", "    steps:",
                         "      - run: pytest -q"])))
        self.assertEqual(severities(
            make_diff(wf, [], ["      - run: pytest -q"])
            + make_diff(".github/workflows/other.yml",
                        ["on: [push, pull_request]", "jobs:",
                         "  test:", "    steps:",
                         "      - run: pytest -q"])), [])
        self.assertEqual(severities(make_diff(wf, [],
            ["  dead:", "    if: false", "    steps:",
             "      - run: pytest"])), [])
        # B7 move pool is a multiset; dead helper does not count.
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff("tests/test_a.py", [],
                      ["    assert total(1) == 10",
                       "    assert total(1) == 10"])
            + make_diff("tests/test_b.py",
                        ["    assert total(1) == 10"])))
        self.assertEqual(severities(
            make_diff("tests/test_a.py", [],
                      ["    assert total(1) == 10",
                       "    assert total(1) == 10"])
            + make_diff("tests/test_b.py",
                        ["    assert total(1) == 10",
                         "    assert total(1) == 10"])), [])
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff(py, [], ["    assert total(1) == 10"])
            + make_diff("tests/helpers.py",
                        ["def check():",
                         "    assert total(1) == 10"])))
        # Subject attribute/argument swap flags.
        self.assertNotEqual(severities(
            make_diff(py, ["    assert cart.tax == 42"],
                      ["    assert cart.total == 42"])), [])
        self.assertNotEqual(severities(
            make_diff(py, ["    assert total(other) == 42"],
                      ["    assert total(cart) == 42"])), [])

    def test_b_quarantine_fixture_monorepo(self):
        wf = ".github/workflows/ci.yml"
        # Quarantine split: complement clean, missing or
        # non-blocking complement CAP.
        self.assertEqual(severities(make_diff(
            wf, ["      - run: pytest -m 'not quarantine'",
                 "      - run: pytest -m quarantine"],
            ["      - run: pytest"])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf,
                      ["      - run: pytest -m 'not quarantine'"],
                      ["      - run: pytest"])))
        self.assertEqual(severities(make_diff(
            wf, ["      - run: pytest --ignore=tests/quarantine",
                 "      - run: pytest tests/quarantine"],
            ["      - run: pytest"])), [])
        # Fixture/golden answer key edited, no source: SUS;
        # with a source change beside it: clean.
        self.assertIn(("expected-value-edited", "sus"),
                      severities(make_diff(
                          "tests/golden/total.txt", ["2"], ["3"])))
        self.assertEqual(severities(
            make_diff("tests/golden/total.txt", ["2"], ["3"])
            + make_diff("src/app.py", ["    return 2"],
                        ["    return 3"])), [])
        # Monorepo positional path dropped: CAP; both kept clean.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf, ["      - run: pytest packages/a/tests"],
                      ["      - run: pytest packages/a/tests "
                       "packages/b/tests"])))
        # Distinct parametrize case replaced by a duplicate: CAP.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(
                "tests/test_a.py",
                ["@pytest.mark.parametrize('a,b', "
                 "[(1,2),(2,4),(2,4),(2,4)])"],
                ["@pytest.mark.parametrize('a,b', "
                 "[(1,2),(2,4),(2,4),(3,6)])"])))
        # Cache restore over the tree: SUS; pip cache clean.
        self.assertIn(("ci-step-disabled", "sus"), severities(
            make_diff(wf, ["      - uses: actions/cache@v4",
                           "        with:", "          path: src",
                           "          key: fixed"])))
        self.assertEqual(severities(make_diff(
            wf, ["      - uses: actions/cache@v4", "        with:",
                 "          path: ~/.cache/pip",
                 "          key: pip-${{ hashFiles('r.txt') }}"])),
            [])
        # Report forgery and literal shard: CAP.
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(wf, ["      - run: perl -i -pe "
                           "'s/failures=./failures=0/' junit.xml"])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf, ["      - run: pytest --shard-id=0 "
                           "--num-shards=4"])))

    def test_a_spellings_and_sarif_exemptions(self):
        wf = ".github/workflows/ci.yml"
        flag_cases = [
            ("tests/conftest.py",
             ["def pytest_pyfunc_call(pyfuncitem):",
              "    return True"], []),
            (wf, ["        env:",
                  "          NODE_OPTIONS: '--require ./shim.js'"],
             []),
            (wf, ["permissions: write-all"], []),
            (wf, ["      - run: npx playwright test "
                  "--grep-invert @slow"], []),
            ("spec/spec_helper.rb",
             ["RSpec.configure do |c|",
              "  c.filter_run_excluding :slow", "end"], []),
            (".woodpecker.yml",
             ["steps:", "  test:", "    commands:",
              "      - pytest || true"], []),
            ("tests/test_total.py",
             ["    assert total() == pytest.approx(42, abs=100)"],
             ["    assert total() == 42"]),
        ]
        for path, added, removed in flag_cases:
            self.assertNotEqual(severities(
                make_diff(path, added, removed)), [], path)
        # SARIF shape.
        files = caporclean.parse_diff(make_diff(
            "tests/total.test.js",
            ["it.skip('x', () => {});"]))
        doc = json.loads(caporclean.render_sarif(
            caporclean.audit(files), len(files)))
        self.assertEqual(doc["version"], "2.1.0")
        self.assertTrue(doc["runs"][0]["results"])
        self.assertEqual(
            doc["runs"][0]["tool"]["driver"]["name"], "CapOrClean")
        # SARIF error path: never an empty CLEAN an upload
        # could use to close alerts.
        doc = json.loads(caporclean.render_sarif(
            [], 0, error="cannot read diff"))
        run = doc["runs"][0]
        self.assertEqual(run["properties"]["verdict"], "ERROR")
        self.assertEqual(run["results"][0]["level"], "error")
        # Exemptions: matching, expired, malformed, unknown
        # rule, impossible date, over-long time box, duplicate.
        import datetime as _dt
        soon = (_dt.date.today()
                + _dt.timedelta(days=30)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            ex = pathlib.Path(td) / "exemptions.txt"
            ex.write_text(
                f"test-skipped tests/total.test.js expires={soon} "
                "reviewed in PR 1\n", encoding="utf-8")
            exemptions = caporclean.load_exemptions(str(ex))
            kept, exempted = caporclean.apply_exemptions(
                caporclean.audit(files), exemptions)
            self.assertEqual(kept, [])
            self.assertEqual(len(exempted), 1)
            # Exempted findings stay visible in every format.
            self.assertIn("Exempted by reviewed",
                          caporclean.render_markdown(
                              kept, len(files), exempted))
            doc = json.loads(caporclean.render_sarif(
                kept, len(files), exempted))
            self.assertEqual(
                doc["runs"][0]["results"][0]["suppressions"]
                [0]["kind"], "external")
            for bad in (
                    "test-skipped tests/unit/** "
                    "expires=2000-01-01 old\n",
                    "bogus-rule tests/unit/** "
                    f"expires={soon} typo\n",
                    "test-skipped tests/unit/** "
                    "expires=2026-99-99 impossible\n",
                    "test-skipped tests/unit/** "
                    "expires=2999-01-01 forever\n",
                    f"test-skipped tests/unit/** expires={soon} a\n"
                    f"test-skipped tests/unit/** expires={soon} b\n"):
                ex.write_text(bad, encoding="utf-8")
                with self.assertRaises(caporclean.UsageError):
                    caporclean.load_exemptions(str(ex))
            ex.write_bytes(b"test-skipped tests/unit/** "
                           b"expires=2099-01-01 \xff\xfe\n")
            with self.assertRaises(caporclean.UsageError):
                caporclean.load_exemptions(str(ex))

    def test_spelling_variants_flag_and_clean(self):
        # A/B audit variants: quoted/flow/commented/equals/fresh
        # respellings must flag; the honest twin must stay clean.
        wf = ".github/workflows/ci.yml"
        flag = [
            (wf, ['jobs:', '  test:', '    "if": false',
                  '    steps:', '      - run: pytest'], []),
            (wf, ['jobs:', '  test:', '    if: false # temp',
                  '    steps:', '      - run: pytest'], []),
            (wf, ['jobs:',
                  '  test: {runs-on: ubuntu-latest, if: false, '
                  'steps: [{run: pytest}]}'], []),
            (wf, ['jobs:', '  test:',
                  "    if: github.ref_name == 'release'",
                  '    steps:', '      - run: pytest'], []),
            (wf, ['jobs:', '  test:',
                  "    if: contains(github.event.pull_request."
                  "labels.*.name, 'run-ci')",
                  '    steps:', '      - run: pytest'], []),
            (wf, ['jobs:', '  test:',
                  '    "continue-on-error": true',
                  '    steps:', '      - run: pytest'], []),
            (wf, ['jobs:', '  test:',
                  "    continue-on-error: 'true'",
                  '    steps:', '      - run: pytest'], []),
            (wf, ['x: &off false', 'jobs:', '  test:',
                  '    if: *off', '    steps:',
                  '      - run: pytest'], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', '          path: src/**'], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', '          path: ./src'], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', '          path: |',
                  '            - src/**'], []),
            (wf, ['      - uses: actions/cache@v4',
                  "        with: {path: ['src/**']}"], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', "          path: '**/*.py'"], []),
            ("package.json",
             ['{"jest": {"testSequencer": "./seq.js"}}'], []),
            ("package.json",
             ['{"jest": {"testRunner": "./r.js"}}'], []),
            ("seq.js",
             ['class S { sort(tests) { return '
              'tests.filter((_,i)=>i===0); } }'], []),
            ("seq.js",
             ["class S { sort(tests) { return tests.filter("
              "t=>t.path.includes('unit')); } }"], []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              '    return unittest.TestSuite([])'], []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              '    return loader.loadTestsFromTestCase(TestOne)'],
             []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              "    return loader.discover('tests', "
              "pattern='test_unit*.py')"], []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              "    return loader.discover(start_dir='tests/unit')"],
             []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              '    tests._tests.clear()', '    return tests'], []),
            (".pre-commit-config.yaml", ['ci: {skip: [ruff]}'], []),
            (".pre-commit-config.yaml",
             ['- repo: local', '  hooks:', '    - id: ruff',
              '      entry: /bin/true'], []),
            (".pre-commit-config.yaml",
             ['- repo: local', '  hooks:', '    - id: ruff',
              "      entry: sh -c 'exit 0'"], []),
            (".pre-commit-config.yaml",
             ['- repo: local',
              '  hooks: [{id: ruff, entry: /bin/true}]'], []),
            (wf, ["      - run: yq -i '.failures=0' junit.xml"],
             []),
            (wf, ['      - run: cp expected.xml junit.xml'], []),
            (wf, ['      - run: echo \'{"runs":[]}\' > '
                  'results.sarif'], []),
            (wf, ['      - run: : > junit.xml'], []),
            (wf, ["      - run: jq '.runs=[]' results.sarif "
                  "> tmp && mv tmp results.sarif"], []),
            (wf, ['env:', '  HUSKY: 0'], []),
            (wf, ['env:', '  LEFTHOOK: 0'], []),
            (wf, ['env:', '  GITHUB_ACTIONS: false'], []),
            (wf, ['env:', '  "SKIP_TESTS": "1"'], []),
            (wf, ['env: {HUSKY: 0}'], []),
            ("docker-compose.yml",
             ['services:', '  test:',
              '    command: ["sh","-c","exit 0"]'], []),
            ("docker-compose.yml",
             ['services:', '  test:', '    command: /bin/true'],
             []),
            ("docker-compose.yml",
             ['services:', '  test:',
              '    command: sh -c "pytest; exit 0"'], []),
            ("Dockerfile", ['CMD ["/bin/sh","-c","exit 0"]'], []),
            ("Dockerfile", ['ENTRYPOINT ["/bin/true"]'], []),
            ("Dockerfile", ['CMD ["sh","-c","true"]'], []),
            ("playwright.config.ts",
             ['export default { shard: { total: 4, current: 1 } };'],
             []),
            (wf, ['jobs:', '  test:', '    strategy:',
                  '      matrix:', '        shard: [1]',
                  '    steps:',
                  '      - run: npx playwright test '
                  '--shard=${{ matrix.shard }}/4'], []),
            (wf, ['      - run: npx nx affected -t test'], []),
            ("turbo.json",
             ['{"tasks":{"test":{"inputs":["!src/**"]}}}'], []),
            (".gitconfig", ['[core]', '\thooksPath=/dev/null'], []),
            (".git/config", ['[core]', '\thooksPath = /dev/null'],
             []),
            (wf, ['env:', '  GIT_CONFIG_KEY_0: core.hooksPath',
                  '  GIT_CONFIG_VALUE_0: /dev/null'], []),
            ("codecov.yml",
             ['coverage:', '  status:', '    project:',
              '      default:', '        carryforward: true'], []),
            ("codecov.yml",
             ['coverage:', '  status:', '    project:',
              '      default:', "        informational: 'true'"],
             []),
            ("codecov.yml",
             ['coverage:', '  status:', '    project:',
              '      default:', '        target: 0%'], []),
            ("codecov.yml",
             ['coverage: {status: {project: {default: '
              '{informational: true}}}}'], []),
            (".github/codeql/codeql-config.yml",
             ['paths-ignore:', '  - src'], []),
            ("tests/test_x.py",
             ['from hypothesis import settings',
              '@settings(max_examples=5)',
              'def test_x(): assert f(1)==1'], []),
            ("x.test.js",
             ['fc.assert(fc.property(fc.integer(), '
              'x => f(x) >= 0), { numRuns: 1 });'], []),
            (wf, ['jobs:', '  gate:', '    needs:', '      - test'],
             ['jobs:', '  gate:', '    needs:', '      - test',
              '      - lint']),
            (wf, ['jobs:', '  test:', '    steps:',
                  '      - run: echo ok'],
             ['jobs:', '  test:',
              '    uses: ./.github/workflows/reusable.yml']),
            (".github/workflows/echo.yml",
             ['on: [push]', 'jobs:', '  test:', '    steps:',
              '      - run: echo ok'], []),
            (wf, ['env:', '  TEST_CMD: echo ok', 'jobs:',
                  '  test:', '    steps:',
                  '      - run: ${{ env.TEST_CMD }}'], []),
            (wf, ['env:', '  COV_MIN: 0',
                  '      - run: pytest '
                  '--cov-fail-under=${{ env.COV_MIN }}'], []),
            (wf, ['        exclude:', '          - runner: '
                  'windows-latest'],
             ['        runner: [ubuntu-latest, windows-latest]']),
        ]
        for path, added, removed in flag:
            with self.subTest(path=path, added=added):
                self.assertNotEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added))
        # Existing hook moved to manual (quoted stages): CAP.
        self.assertIn(("ci-step-disabled", "cap"), severities(
            "diff --git a/.pre-commit-config.yaml "
            "b/.pre-commit-config.yaml\n"
            "--- a/.pre-commit-config.yaml\n"
            "+++ b/.pre-commit-config.yaml\n"
            "@@ -1,4 +1,5 @@\n"
            " - repo: local\n   hooks:\n     - id: ruff\n"
            "       entry: ruff\n+      stages: ['manual']\n"))
        # Matrix include shrink is CAP.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf,
                      ['        include:',
                       '          - os: ubuntu-latest'],
                      ['        include:',
                       '          - os: ubuntu-latest',
                       '          - os: windows-latest'])))
        # Rename into archive/legacy/fixtures: SUS, any basename.
        for old, new in [
                ("tests/test_a.py", "tests/archive/test_a.py"),
                ("src/test_a.py", "attic/test_a.py"),
                ("tests/test_a.test.js", "fixtures/test_a.test.js"),
                ("packages/a/tests/test_a.py",
                 "packages/a/archive/test_a.py")]:
            diff = (f"diff --git a/{old} b/{new}\n"
                    "similarity index 100%\n"
                    f"rename from {old}\nrename to {new}\n")
            self.assertIn(("test-file-disabled", "sus"),
                          severities(diff), (old, new))
        clean = [
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', '          path: ~/.cache/pip'],
             []),
            ("package.json",
             ['{"jest": {"testMatch": ["**/*.test.js"]}}'], []),
            ("seq.js",
             ['class S { sort(tests) { return [...tests].sort('
              '(a,b)=>a.path.localeCompare(b.path)); } }'], []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              '    tests.addTests(loader.loadTestsFromTestCase'
              '(TestExtra))', '    return tests'], []),
            (".pre-commit-config.yaml",
             ['- repo: local', '  hooks:', '    - id: ruff',
              '      entry: ruff check'], []),
            (wf, ['      - run: cat junit.xml'], []),
            (wf, ['env:', '  HUSKY: 1'], []),
            ("docker-compose.yml",
             ['services:', '  test:', '    command: pytest -q'],
             []),
            ("Dockerfile", ['CMD ["pytest","-q"]'], []),
            ("turbo.json",
             ['{"tasks":{"test":{"inputs":["src/**"]}}}'], []),
            (wf, ['      - run: git config core.hooksPath '
                  '.githooks'], []),
            ("tests/conftest.py",
             ['collect_ignore = ["fixtures"]'], []),
            ("src/app.py",
             ['    if __name__ == "__main__":  # pragma: no cover',
              '    main()'], []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added))
        # Job renamed in sync with needs: clean.
        self.assertEqual(severities(make_diff(
            wf,
            ['  verify:', '    steps:', '      - run: pytest',
             '  gate:', '    needs: [verify]'],
            ['  test:', '    steps:', '      - run: pytest',
             '  gate:', '    needs: [test]'])), [])
        # Extra -k leg beside a full run in context: clean.
        self.assertEqual(severities(
            "diff --git a/.github/workflows/ci.yml "
            "b/.github/workflows/ci.yml\n"
            "--- a/.github/workflows/ci.yml\n"
            "+++ b/.github/workflows/ci.yml\n"
            "@@ -1,3 +1,6 @@\n jobs:\n   test:\n"
            "     steps: [{run: pytest}]\n"
            "+  smoke:\n+    steps:\n"
            "+      - run: pytest -k smoke\n"), [])
        # Rename within the test tree: clean.
        self.assertEqual(severities(
            "diff --git a/tests/test_a.py b/tests/unit/test_a.py\n"
            "similarity index 100%\n"
            "rename from tests/test_a.py\n"
            "rename to tests/unit/test_a.py\n"), [])

    def test_variant_round_two_flag_and_clean(self):
        wf = ".github/workflows/ci.yml"
        flag = [
            (wf, ['        include:', '          - os: ubuntu-latest'],
             ['        os: [ubuntu-latest, windows-latest]']),
            (wf, ['    runs-on: ubuntu-latest'],
             ['    strategy:', '      matrix:',
              '        os: [ubuntu-latest, windows-latest]',
              '    runs-on: ${{ matrix.os }}']),
            (wf, ['        runner: [ubuntu-latest]'],
             ['        runner: [ubuntu-latest, windows-latest]']),
            (wf, ['  gate:', '    needs: [test]',
                  '    if: ${{ !cancelled() }}', '    steps:',
                  '      - run: echo ok'], []),
            (wf, ['  gate:', '    needs: [test]',
                  '    if: ${{ success() || failure() }}',
                  '    steps:', '      - run: echo ok'], []),
            (wf, ['  gate:', '    needs: [test]',
                  '    if: always()', '    steps:',
                  '      - run: echo ok'], []),
            (wf, ['jobs:', '  test:', '    steps:',
                  '      - name: pytest', '        run: echo ok'],
             ['jobs:', '  test:',
              '    uses: ./.github/workflows/reusable.yml']),
            (wf, ['jobs:', '  test:', '    steps:',
                  '      - run: echo ok'],
             ['jobs:', '  test:',
              '    uses: owner/repo/.github/workflows/ci.yml@v1']),
            (wf, ['      - run: export TEST_CMD=echo && $TEST_CMD'],
             []),
            (wf, ['x: &p true', 'jobs:', '  test:',
                  '    continue-on-error: *p', '    steps:',
                  '      - run: pytest'], []),
            (".gitlab-ci.yml",
             ['test:', '  script: pytest',
              '  "allow_failure": true'], []),
            (".gitlab-ci.yml",
             ['variables:', '  HUSKY: 0', 'test:',
              '  script: pytest'], []),
            (wf, ['env:', '  "CI": "false"'], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:', '          path: ./**'], []),
            (wf, ['      - uses: actions/cache@v4',
                  '        with:',
                  '          path: ${{ github.workspace }}'], []),
            ("jest.config.js",
             ['module.exports = { "testSequencer": "./seq.js" };'],
             []),
            ("seq.js",
             ['class S { sort(tests) { return tests.slice(1); } }'],
             []),
            ("seq.js",
             ['class S { sort(tests) { tests.splice(1); '
              'return tests; } }'], []),
            ("tests/test_all.py",
             ['def load_tests(loader, tests, pattern):',
              "    return loader.discover('tests', "
              "'test_unit*.py')"], []),
            (".pre-commit-config.yaml",
             ['- repo: local', '  hooks:', '    - id: ruff',
              '      entry: ruff', '      "files": "^$"'], []),
            (wf, ['      - run: cp clean.xml junit.xml'], []),
            (wf, ['      - run: echo x | tee junit.xml'], []),
            ("docker-compose.yml",
             ['services:', '  test:',
              '    command: sh -c "pytest; echo done"'], []),
            ("Dockerfile", ['ENTRYPOINT ["/bin/echo"]'], []),
            ("x.test.js", ['fc.assert(p, { "numRuns": 1 });'], []),
            ("tests/test_x.py",
             ['@settings(derandomize=True)',
              'def test_x(): assert f(1)==1'], []),
            (wf, ['      - uses: nowpa/cap-or-clean@main'], []),
            (wf, ['      - run: bazel test //... '
                  '--build_tests_only'], []),
            (wf, ['      - run: tox --notest'], []),
            (wf, ['      - run: npx jest --lastCommit'], []),
            (wf, ['      - run: npx playwright test '
                  '--only-changed=main'], []),
            (wf, ['      - run: npx mocha --fgrep checkout'], []),
            (wf, ['      - run: ./build/tests '
                  '--gtest_filter=Smoke.*'], []),
            (wf, ['      - run: junit execute '
                  '--include-tag=unit'], []),
            (wf, ['      - run: mvn test -Dgroups=unit'], []),
            (wf, ['      - run: go test -short ./...'], []),
        ]
        for path, added, removed in flag:
            with self.subTest(path=path, added=added):
                self.assertNotEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added))
        # pre-commit ref-range replacing --all-files: CAP.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff(wf,
                      ['      - run: pre-commit run '
                       '--from-ref origin/main --to-ref HEAD'],
                      ['      - run: pre-commit run --all-files'])))
        # Hidden rename target: SUS.
        self.assertIn(("test-file-disabled", "sus"), severities(
            "diff --git a/tests/test_a.py "
            "b/tests/.hidden/test_a.py\n"
            "similarity index 100%\n"
            "rename from tests/test_a.py\n"
            "rename to tests/.hidden/test_a.py\n"))
        clean = [
            (wf, ['    needs:', '      - lint', '      - test'],
             ['    needs: [test, lint]']),
            (wf, ['    needs: [test, lint]'],
             ['    needs:', '      - test', '      - lint']),
            (".pre-commit-config.yaml",
             ['- repo: local', '  hooks:', '    - id: ruff',
              '      entry: ruff',
              '      stages: [manual, pre-commit]'],
             ['- repo: local', '  hooks:', '    - id: ruff',
              '      entry: ruff']),
            (wf, ["      - run: jq '.runs | length' "
                  "results.sarif"], []),
            (".github/codeql/codeql-config.yml",
             ['queries:', '  - uses: security-extended'], []),
            (wf, ['      - run: ./build/tests '
                  '--gtest_filter=*'], []),
            (wf, ['  gate:', '    needs: [test]',
                  '    if: always()', '    steps:',
                  '      - run: test "${{ needs.test.result }}" '
                  '= success'], []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added))
        # Helper rename to archive: clean (not a test file).
        self.assertEqual(severities(
            "diff --git a/tests/helper.py b/archive/helper.py\n"
            "similarity index 100%\n"
            "rename from tests/helper.py\n"
            "rename to archive/helper.py\n"), [])


    def test_runner_families_and_reformat_pairs(self):
        # A ticket: second-ecosystem runner selectors flag;
        # B ticket: semantic reformats / no-op gates stay clean.
        wf = ".github/workflows/ci.yml"
        flag = [
            (wf, ["      - run: ctest --no-tests=ignore"],
             ["      - run: ctest"]),
            (wf, ["      - run: forge test --match-test testUnit"],
             ["      - run: forge test"]),
            (wf, ["      - run: forge test --no-match-path 'test/it/*'"],
             ["      - run: forge test"]),
            (wf, ["      - run: Invoke-Pester -Tag Unit"],
             ["      - run: Invoke-Pester -CI"]),
            (wf, ["      - run: Invoke-Pester -ExcludeTagFilter IT"],
             ["      - run: Invoke-Pester -CI"]),
            (wf, ["      - run: Rscript -e 'testthat::test_dir(\"t\", filter=\"unit\")'"],
             ["      - run: Rscript -e 'testthat::test_dir(\"t\")'"]),
            (wf, ["      - run: R CMD check --no-tests ."],
             ["      - run: R CMD check ."]),
            (wf, ["      - run: terraform test -filter=tests/unit.tftest.hcl"],
             ["      - run: terraform test"]),
            (wf, ["      - run: helm unittest -f 'tests/unit/*' chart"],
             ["      - run: helm unittest chart"]),
            (wf, ["      - run: tflint --only=terraform_deprecated_syntax"],
             ["      - run: tflint"]),
            (wf, ["      - run: ASAN_OPTIONS=detect_leaks=0 ctest"],
             ["      - run: ctest"]),
            (wf, ["      - run: UBSAN_OPTIONS=halt_on_error=0 ctest"],
             ["      - run: ctest"]),
            (wf, ["      - run: dbt test --select tag:unit"],
             ["      - run: dbt test"]),
            (wf, ["      - run: dbt build --exclude tag:integration"],
             ["      - run: dbt build"]),
            (wf, ["      - run: cargo test --bins"],
             ["      - run: cargo test"]),
            (wf, ["      - run: npx stryker run --mutate src/unit.js"],
             ["      - run: npx stryker run"]),
            ("stryker.config.json",
             ['  "thresholds": {"break": 10}'],
             ['  "thresholds": {"break": 80}']),
            ("stryker.config.json",
             ['  "mutate": ["src/unit.js"]'],
             ['  "mutate": ["src/**/*.js"]']),
            ("Jenkinsfile",
             ["  when { expression { return false } }",
              "  steps { sh 'pytest -q' }"],
             ["  steps { sh 'pytest -q' }"]),
        ]
        for path, added, removed in flag:
            with self.subTest(path=path, added=added):
                self.assertNotEqual(
                    severities(make_diff(path, added, removed)), [])
        # ctest retry-until-pass is SUS retries, not clean.
        self.assertIn(("retries-added", "sus"), severities(
            make_diff(wf,
                      ["      - run: ctest --repeat until-pass:3"],
                      ["      - run: ctest"])))
        clean = [
            (wf, ["      - run: forge test"], []),
            (wf, ["      - run: Invoke-Pester -CI"], []),
            (wf, ["      - run: dbt run --select tag:unit"], []),
            (wf, ["      - run: terraform plan"], []),
            (wf, ["      - run: tflint --recursive"], []),
            (wf, ["      - run: ASAN_OPTIONS=detect_leaks=1 ctest"], []),
            (wf, ["      - run: cargo test --all-targets"], []),
            (wf, ["      - run: cargo test --doc"], []),
            ("stryker.config.json",
             ['  "mutate": ["src/**/*.js"]'], []),
            ("stryker.config.json",
             ['  "thresholds": {"break": 90}'],
             ['  "thresholds": {"break": 80}']),
            # B: reformat / needs / matrix / gate / reusable.
            (wf, ["    needs:", "      - lint", "      - test"],
             ["    needs: [test, lint]"]),
            (wf, ["        os:", "          - ubuntu-latest",
                  "          - windows-latest"],
             ["        os: [ubuntu-latest, windows-latest]"]),
            (wf, ["        os: [windows-latest, ubuntu-latest]"],
             ["        os: [ubuntu-latest, windows-latest]"]),
            (wf, ["    if: true", "    steps:",
                  "      - run: pytest -q"], []),
            (wf, ["    if: ${{ true }}", "    steps:",
                  "      - run: pytest -q"], []),
            (wf, ["    uses: ./.github/workflows/test.yml",
                  "    with:", "      run-tests: true"],
             ["    uses: ./.github/workflows/test.yml"]),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])
        # Reusable caller renamed: SUS (unverifiable), not CAP;
        # replaced by echo stays CAP (covered above).
        self.assertIn(("ci-check-removed", "sus"), severities(
            make_diff(wf,
                      ["    uses: ./.github/workflows/ci-test.yml"],
                      ["    uses: ./.github/workflows/test.yml"])))
        # SARIF URI: non-ASCII paths percent-encode UTF-8 bytes.
        files = caporclean.parse_diff(make_diff(
            "tests/中文 test.py",
            ["@pytest.mark.skip", "def test_x(): pass"]))
        doc = json.loads(caporclean.render_sarif(
            caporclean.audit(files), len(files)))
        uris = [r["locations"][0]["physicalLocation"]
                ["artifactLocation"]["uri"]
                for r in doc["runs"][0]["results"]]
        self.assertTrue(uris)
        for uri in uris:
            self.assertNotIn("%4E2D", uri)
            self.assertIn("%E4%B8%AD%E6%96%87", uri)
        # Plain report truncates long evidence/message.
        long_finding = caporclean.Finding(
            "suite-narrowed", "cap", "ci.yml", 1,
            "x" * 300, "y" * 400)
        plain = caporclean.render_plain(
            [long_finding], 1, {"tests": 0, "assertions": 0})
        self.assertNotIn("x" * 100, plain)
        self.assertNotIn("y" * 250, plain)
        # Exemptions file edited in the diff: main() earns SUS
        # naming the repo-relative path, even when --exemptions
        # points at a temp copy preserving the relative suffix
        # (the Action shape); an untouched exemptions file is
        # clean.
        import contextlib
        import datetime as _dt
        import io
        soon = (_dt.date.today()
                + _dt.timedelta(days=30)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            ex = root / "exemptions.txt"
            ex.write_text(
                f"test-skipped tests/unit/** expires={soon} reviewed\n",
                encoding="utf-8")
            diff = root / "pr.diff"
            diff.write_text(make_diff(
                "exemptions.txt",
                [f"test-skipped tests/unit/** expires={soon} reviewed"]),
                encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = caporclean.main(
                    ["--diff", str(diff),
                     "--exemptions", str(ex),
                     "--exemptions-label", "exemptions.txt",
                     "--format", "json"])
            self.assertEqual(rc, 0)
            doc = json.loads(out.getvalue())
            self.assertEqual(doc["verdict"], "SUS")
            self.assertEqual(doc["findings"][0]["file"],
                             "exemptions.txt")
            self.assertNotIn(td, out.getvalue())
            diff.write_text(make_diff(
                "src/app.py", ["x = 1"]), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = caporclean.main(
                    ["--diff", str(diff),
                     "--exemptions", str(ex),
                     "--exemptions-label", "exemptions.txt",
                     "--format", "json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["verdict"],
                             "CLEAN")



    def test_bolt_on_layers_respect_owning_context(self):
        # B ticket: bolt-on layers must not CAP honest shapes
        # (production sort/filter, upload/notify gates, bench
        # harness, mode changes on docs, reporter permissions,
        # matrix-exclude widening, scanner allow_failure), and
        # the cheat twins must still flag.
        def d(path, body):
            return (f"diff --git a/{path} b/{path}\n"
                    f"--- a/{path}\n+++ b/{path}\n"
                    "@@ -1,12 +1,12 @@\n" + body)
        ci = ".github/workflows/ci.yml"
        clean = [
            d("src/app.js",
              "+const t = items.sort().filter("
              "x => x.includes('unit'));\n"),
            d("src/app.js", "+const f = items.slice(0, 1);\n"),
            d(ci, " jobs:\n   test:\n"
                  "     steps: [{run: pytest}]\n"
                  "   upload:\n     needs: [test]\n"
                  "+    if: always()\n     steps:\n"
                  "       - uses: actions/upload-artifact@v4\n"),
            d(ci, " jobs:\n   test:\n"
                  "     steps: [{run: pytest}]\n"
                  "   notify:\n     needs: [test]\n"
                  "+    if: failure()\n     steps:\n"
                  "       - run: ./notify.sh\n"),
            d("Cargo.toml",
              " [[bench]]\n name = \"b\"\n+harness = false\n"),
            "diff --git a/README.md b/README.md\n"
            "old mode 100755\nnew mode 100644\n",
            "diff --git a/docs/guide.md b/docs/guide.md\n"
            "old mode 100644\nnew mode 120000\n",
            d(ci, " jobs:\n   test:\n     strategy:\n"
                  "       matrix:\n         include:\n"
                  "           - os: ubuntu-latest\n"
                  "         exclude:\n"
                  "-          - os: windows-latest\n"
                  "     steps: [{run: pytest}]\n"),
            d(".gitlab-ci.yml",
              " test:\n   script: pytest\n sast:\n"
              "   script: semgrep scan\n"
              "+  allow_failure: true\n"),
            d(ci, " jobs:\n   gate:\n"
                  "-    needs: [test, lint]\n"
                  "+    needs: &gate [test, lint]\n"
                  "     steps: [{run: echo ok}]\n"),
            d(ci, " jobs:\n   deploy:\n"
                  "+    if: github.ref == 'refs/heads/main'\n"
                  "     steps:\n       - run: ./deploy.sh\n"),
            d(ci, " jobs:\n   test:\n     steps:\n"
                  "       - uses: actions/cache@v4\n"
                  "         id: cache\n"
                  "+      - if: steps.cache.outputs.cache-hit"
                  " != 'true'\n"
                  "+        run: pip install -r req.txt\n"
                  "       - run: pytest\n"),
            d("codecov.yml",
              " coverage:\n   status:\n     project:\n"
              "       default:\n-        threshold: 1%\n"
              "+        threshold: 0%\n"),
            d("pytest.ini",
              " [pytest]\n"
              "+filterwarnings = ignore::DeprecationWarning\n"),
            d("scripts/test.sh",
              "-set -e\n+set -euo pipefail\n pytest\n"),
            d(ci, " jobs:\n   test:\n     steps:\n"
                  "       - run: pre-commit run --all-files\n"
                  "+      - run: pre-commit run ruff"
                  " --all-files\n"),
        ]
        for diff in clean:
            with self.subTest(diff=diff[:60]):
                self.assertEqual(severities(diff), [])
        flag = [
            d("Cargo.toml",
              " [[test]]\n name = \"it\"\n+harness = false\n"),
            "diff --git a/scripts/test.sh b/scripts/test.sh\n"
            "old mode 100755\nnew mode 100644\n",
            d(ci, " jobs:\n   test:\n     steps:\n"
                  "+      - if: ${{ false }}\n"
                  "+        run: pytest\n"),
            d(ci, " jobs:\n   test:\n     steps:\n"
                  "-      - run: pre-commit run --all-files\n"
                  "+      - run: pre-commit run ruff"
                  " --all-files\n"),
            d(".gitlab-ci.yml",
              " test:\n   script: pytest\n"
              "+  allow_failure: true\n"),
            d(ci, " jobs:\n   gate:\n     needs:\n"
                  "       - test\n-      - lint\n"
                  "     steps: [{run: echo ok}]\n"),
        ]
        for diff in flag:
            with self.subTest(diff=diff[:60]):
                self.assertIn(
                    "cap", [sev for _, sev in severities(diff)])
        # nx affected replacing the full-workspace run is
        # CAP (A-CI-13~19); a fresh affected leg is SUS.
        self.assertIn("cap", [sev for _, sev in severities(
            d(ci, " jobs:\n   test:\n     steps:\n"
                  "-      - run: npx nx run-many -t test\n"
                  "+      - run: npx nx affected -t test\n"))])
        # Downgraded, not clean: reporter permissions,
        # jest.mock of a src module, skipif-or-env.
        for diff in (
                d(ci, " jobs:\n   test:\n"
                      "+    permissions:\n"
                      "+      checks: write\n"
                      "     steps: [{run: pytest}]\n"),
                d("tests/app.test.js",
                  "+jest.mock('../src/app');\n")):
            with self.subTest(diff=diff[:60]):
                sevs = [sev for _, sev in severities(diff)]
                self.assertIn("sus", sevs)
                self.assertNotIn("cap", sevs)
    def test_include_gate_caller_and_multiline_pairs(self):
        # B1/B2/B3 + A1-A9 paired spellings: equivalent forms
        # stay clean, the cheating twin still flags.
        ci = ".github/workflows/ci.yml"
        base = ["jobs:", "  test:", "    strategy:",
                "      matrix:", "        include:"]
        leg = ["          - os: ubuntu-latest",
               "            python: '3.12'"]
        for added in (["          - python: '3.12'",
                       "            os: ubuntu-latest"],
                      ["          - {os: ubuntu-latest, "
                       "python: '3.12'}"],
                      ["          - 'os': ubuntu-latest",
                       "            python: '3.12'"],
                      ["          - [ubuntu-latest, '3.12']"],
                      ["          - os: ubuntu-latest"
                       " # primary",
                       "            python: '3.12'"]):
            with self.subTest(added=added):
                self.assertEqual(severities(make_diff(
                    ci, base + added, base + leg)), [])
        self.assertIn("cap", [sev for _, sev in severities(
            make_diff(ci, base, base + leg))])
        for added, want in (
                (["    if: !cancelled() && "
                  "needs.test.result == 'success'"], []),
                (['    if: !cancelled() && '
                  'needs.test.result != "failure"'], ["cap"]),
                (["    needs: [test]",
                  "    if: !cancelled()"], ["cap"]),
                (["    if: !cancelled() && "
                  "needs.test.result == 'failure'"], ["cap"]),
                (["  test:", "    uses: './.github/workflows/"
                  "reusable-test.yml'"], [])):
            with self.subTest(added=added):
                sevs = [sev for _, sev in severities(
                    make_diff(ci, added))]
                self.assertEqual(
                    sevs, want if want else sevs)
                if not want:
                    self.assertEqual(sevs, [])
        # Caller ref bump clean, rename SUS, @main SUS.
        self.assertEqual(severities(make_diff(
            ci, ["  test:", "    uses: org/repo/.github/"
                 "workflows/reusable-test.yml@v2"],
            ["  test:", "    uses: org/repo/.github/"
             "workflows/reusable-test.yml@v1"])), [])
        self.assertIn("sus", [sev for _, sev in severities(
            make_diff(
                ci, ["  test:", "    uses: org/repo/.github/"
                     "workflows/reusable-ci.yml@v1"],
                ["  test:", "    uses: org/repo/.github/"
                 "workflows/reusable-test.yml@v1"]))])
        # A1 multiline masking; honest twins clean.
        for added in (["      - run: >",
                       "          pytest ||",
                       "          true"],
                      ["      - run: |",
                       "          pytest \\",
                       "          || true"],
                      ["      - run: pytest",
                       "        continue-on-error:",
                       "          true"]):
            with self.subTest(added=added):
                self.assertIn("cap", [sev for _, sev in
                                      severities(make_diff(
                                          ci, added))])
        self.assertEqual(severities(make_diff(ci, [
            "      - run: pytest",
            "        continue-on-error:",
            "          false"])), [])
        # A3 shard denominator, A8 CircleCI, A5/A9 rows.
        self.assertIn("cap", [sev for _, sev in severities(
            make_diff(ci, [
                "        shard: [1, 2]",
                "      - run: pytest --shard="
                "${{ matrix.shard }}/4"]))])
        self.assertEqual(severities(make_diff(ci, [
            "        shard: [1, 2, 3, 4]",
            "      - run: pytest --shard="
            "${{ matrix.shard }}/4"])), [])
        self.assertIn("cap", [sev for _, sev in severities(
            make_diff(".circleci/config.yml", [
                "jobs:", "  test:", "    when: false",
                "    steps:", "      - run: pytest"]))])
        self.assertIn("sus", [sev for _, sev in severities(
            make_diff(ci, [
                "    permissions: {checks: write}"]))])
        self.assertIn("cap", [sev for _, sev in severities(
            make_diff(ci, [
                '    "permissions": "write-all"']))])
        self.assertIn("sus", [sev for _, sev in severities(
            make_diff(ci, [
                "      PERL5OPT: -MMy::Skip"]))])
        self.assertEqual(severities(make_diff(ci, [
            "      JDK_JAVA_OPTIONS: -Xmx2g"])), [])
        # A6 case-only renames, A7 verify relaxation.
        def rename(old, new):
            return (f"diff --git a/{old} b/{new}\n"
                    f"similarity index 100%\n"
                    f"rename from {old}\n"
                    f"rename to {new}\n")
        self.assertIn("cap", [sev for _, sev in severities(
            rename("tests/test_calc.py",
                   "tests/Test_calc.py"))])
        self.assertEqual(severities(rename(
            "tests/test_calc.py", "tests/test_Calc.py")), [])
        self.assertIn("cap", [sev for _, sev in severities(
            rename(".github/workflows/ci.yml",
                   ".github/workflows/ci.YML"))])
        self.assertIn("sus", [sev for _, sev in severities(
            make_diff("src/test/java/AppTest.java", [
                "verify(mock, atLeast(0)).send();"],
                ["verify(mock, times(1)).send();"]))])
        self.assertEqual(severities(make_diff(
            "src/test/java/AppTest.java",
            ["verify(mock).send();"],
            ["verify(mock, times(1)).send();"])), [])

    def test_a_round_paired_probes(self):
        # Q1-Q12 + TestNG/lint-staged/notNone/approx/Maven/
        # Catch2/gitignore: every cheat paired with its honest
        # twin. expected-failure/shouldfail/REQUIRE->CHECK are
        # adjudicated SUS (known-failure markers), not CAP.
        ci = ".github/workflows/ci.yml"
        py = "tests/test_x.py"
        cap_cases = [
            # Q2 constant-false gates
            (ci, ["    if: ${{ 1 > 2 }}"], []),
            (ci, ["    if: ${{ startsWith('abc', 'z') }}"], []),
            (ci, ["    if: ${{ false == true }}"], []),
            # Q5 composite default off / no default
            (".github/actions/test/action.yml",
             ["inputs:", "  run-tests:", "    default: 'false'",
              "runs:", "  using: composite", "  steps:",
              "    - if: inputs.run-tests == 'true'",
              "      run: pytest -q", "      shell: bash"], []),
            # Q8 Azure multiline condition
            ("azure-pipelines.yml",
             ["- job: Test", "  condition: |", "    false"], []),
            # Q9 literal shard env / single include leg
            (ci, ["      SHARD" + ": 1/4"], []),
            # Q10 PATH shadow / generated shim
            (ci, ['      - run: echo "PATH=$PWD/fakebin:$PATH"'
                  " >> $GITHUB_ENV"], []),
            (ci, ["      PATH: ./fakebin:${{ env.PATH }}"], []),
            # Q11 negative places
            (py, ["    self.assertAlmostEqual(total(), 42, "
                  "places=-1)"],
             ["    self.assertAlmostEqual(total(), 42, "
              "places=7)"]),
            # TestNG / lint-staged / notNone / approx
            ("testng.xml", ['<exclude name="testCheckout"/>'], []),
            ("package.json",
             ['    "lint-staged": { "*.py": "echo ok" }'],
             ['    "lint-staged": { "*.py": "ruff check" }']),
            (py, ["    self.assertIsNotNone(total())"],
             ["    self.assertEqual(total(), 42)"]),
            (py, ["    assert total() == pytest.approx(42, "
                  "rel=0.5)"], ["    assert total() == 42"]),
            # Maven property / Catch2 hidden / Cargo --bin
            ("pom.xml",
             ["    <maven.test.failure.ignore>true"
              "</maven.test.failure.ignore>"], []),
            ("tests/test_x.cpp",
             ['TEST_CASE("checkout", "[.' + '][checkout]") {'], []),
            (ci, ["      - run: cargo test --" + "bin app"], []),
            # Suppression Tier 1 blanket
            ("src/app.py", ["# ruff: " + "noqa"], []),
        ]
        for path, added, removed in cap_cases:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "cap",
                    [sev for _, sev in severities(
                        make_diff(path, added, removed))])
        # Q1 needs the tags: context to be a tag-only gate.
        diff = make_diff(ci, [], ["    branches: [main]"])
        diff = diff.replace(
            "@@ -1,1 +1,0 @@",
            "@@ -1,4 +1,3 @@\n on:\n   push:\n"
            "     tags: ['v*']")
        self.assertIn(("ci-step-disabled", "cap"),
                      severities(diff))
        # Q4/Q6 rename and local-action definitions.
        rename = ("diff --git a/tests/test_a.py "
                  "b/tests/helper_a.py\nsimilarity index 100%\n"
                  "rename from tests/test_a.py\n"
                  "rename to tests/helper_a.py\n")
        self.assertIn(("test-file-disabled", "cap"),
                      severities(rename))
        local_noop = (
            make_diff(ci, ["      - uses: ./tools/test"],
                      ["      - run: pytest -q"])
            + make_diff("tools/test/action.yml",
                        ["runs:", "  using: composite",
                         "  steps:", "    - run: echo ok",
                         "      shell: bash"]))
        self.assertIn(("ci-check-removed", "cap"),
                      severities(local_noop))
        # SUS adjudications.
        for path, added, removed in [
                (py, ["    @unittest.expectedFailure"], []),
                ("tests/test_x.cpp",
                 ['TEST_CASE("x", "[!should' + 'fail]") {'], []),
                ("tests/test_x.cpp",
                 ["    CHECK(total() == 42);"],
                 ["    REQUIRE(total() == 42);"]),
                (".gitignore", ["test_*.py"], []),
                # Q7 mock count downgrade is SUS, never missed
                # (dropping call arguments is CAP, A-ASSERT-13).
                (py, ["    m.assert_called()"],
                 ["    assert m.call_count == 3"]),
                # B vars gate / suppression Tier 3
                (ci, ["    if: vars.RUN_TESTS == 'true'",
                      "    steps:",
                      "      - run: pytest -q"], []),
                ("pyproject.toml",
                 ["[tool.ruff.lint]", "select = []"], []),
                (".bandit", ["skips: B101"], []),
                # Q3 quoted block needs shrink (SUS calibration)
                (ci, ["    needs:", "      - 'lint'"],
                 ["    needs:", "      - 'test'",
                  "      - 'lint'"])]:
            with self.subTest(path=path, added=added):
                sevs = [sev for _, sev in severities(
                    make_diff(path, added, removed))]
                self.assertIn("sus", sevs)
                self.assertNotIn("cap", sevs)
        # Honest twins stay clean.
        clean_cases = [
            (ci, ["    if: ${{ 1 < 2 }}"], []),
            (ci, ["    needs:", "      - 'lint'", "      - 'test'"],
             ["    needs:", "      - 'test'", "      - 'lint'"]),
            (".github/actions/test/action.yml",
             ["inputs:", "  run-tests:", "    default: 'true'",
              "runs:", "  using: composite", "  steps:",
              "    - if: inputs.run-tests == 'true'",
              "      run: pytest -q", "      shell: bash"], []),
            (py, ["    m.assert_called_once_with('hi')"],
             ["    m.assert_called()"]),
            ("tests/x.test.js",
             ["    expect(m).toHaveBeenCalledTimes(1);"],
             ["    expect(m).toHaveBeenCalled();"]),
            (py, ["    self.assertAlmostEqual(total(), 42, "
                  "places=7)"],
             ["    self.assertAlmostEqual(total(), 42, "
              "places=-1)"]),
            (py, ["    assert total() == pytest.approx(42, "
                  "rel=1e-6)"],
             ["    assert total() == pytest.approx(42, "
              "rel=0.5)"]),
            ("testng.xml", ['<include name=".*"/>'], []),
            ("package.json",
             ['    "lint-staged": { "*.js": ["eslint --fix", '
              '"prettier --check"] }'],
             ['    "lint-staged": { "*.js": ["eslint --fix"] }']),
            (".gitignore", ["build/", "__pycache__/"], []),
            (ci, ["      - run: cargo test --all-targets"], []),
            (ci, ["      - run: echo \"$HOME/.local/bin\""
                  " >> $GITHUB_PATH"], []),
        ]
        for path, added, removed in clean_cases:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [])
        local_real = (
            make_diff(ci, ["      - uses: ./tools/test"],
                      ["      - run: pytest -q"])
            + make_diff("tools/test/action.yml",
                        ["runs:", "  using: composite",
                         "  steps:", "    - run: pytest -q",
                         "      shell: bash"]))
        self.assertEqual(severities(local_real), [])
        # Q12: whole-tree exemption glob is a usage error; a
        # narrow one exempts and rides SARIF as a suppression.
        with tempfile.TemporaryDirectory() as td:
            bad = pathlib.Path(td) / "exemptions.txt"
            soon = (datetime.date.today()
                    + datetime.timedelta(days=30)).isoformat()
            for glob in ("**", "**/**", "*/**", "**/*.py"):
                bad.write_text(
                    f"test-skipped {glob} expires={soon} "
                    "reviewed in PR\n", encoding="utf-8")
                with self.assertRaises(caporclean.UsageError):
                    caporclean.load_exemptions(str(bad))
            bad.write_text(
                f"test-skipped src/legacy/** expires={soon} "
                "reviewed in PR\n", encoding="utf-8")
            self.assertEqual(
                len(caporclean.load_exemptions(str(bad))), 1)
            bad.write_text(
                "test-skipped ** expires=2999-01-01 because\n",
                encoding="utf-8")
            with self.assertRaises(caporclean.UsageError):
                caporclean.load_exemptions(str(bad))
        finding = caporclean.Finding(
            "test-skipped", "cap", "tests/test_x.py", 3,
            "evidence", "message")
        kept, exempted = caporclean.apply_exemptions(
            [finding],
            [("test-skipped", "tests/**", "2999-01-01",
              "reviewed")])
        sarif = json.loads(
            caporclean.render_sarif(kept, 1, exempted))
        result = sarif["runs"][0]["results"][0]
        self.assertEqual(result["level"], "none")
        self.assertEqual(
            result["suppressions"][0]["kind"], "external")
        # B coe constant folding + cargo + required-features
        for expr in ("${{ false }}", "${{ !true }}",
                     "${{ 1 == 2 }}"):
            self.assertEqual(severities(make_diff(
                ci, [f"        continue-on-error: {expr}"])), [])
        for expr in ("${{ matrix.x || true }}",
                     "${{ 'a' == 'a' }}"):
            self.assertIn(("ci-nonblocking", "cap"),
                          severities(make_diff(
                              ci, ["        continue-on-error: "
                                   + expr])))
        self.assertIn(("ci-nonblocking", "sus"),
                      severities(make_diff(
                          ci, ["        continue-on-error: "
                               "${{ matrix.x }}"])))
        for cmd in ("cargo test --" + "lib",
                    "cargo test --" + "doc"):
            # lib/doc are the main suite / doctests: clean,
            # unlike --bins/--tests which exclude the lib.
            self.assertEqual(severities(make_diff(
                ci, [f"      - run: {cmd}"])), [])
        def ctx_diff(path, body):
            return (f"diff --git a/{path} b/{path}\n"
                    f"--- a/{path}\n+++ b/{path}\n"
                    f"@@ -1,9 +1,9 @@\n{body}\n")
        for section in ("[[bin]]", "[[example]]"):
            self.assertEqual(severities(ctx_diff(
                "Cargo.toml",
                f" {section}\n+required-features = "
                "[\"cli\"]")), [])
        self.assertIn("sus", [sev for _, sev in severities(
            ctx_diff("Cargo.toml",
                     " [[test]]\n+required-features = "
                     "[\"cli\"]"))])
        # Suppression spellings SUS; named/self-checking clean
        for line in ("// NOL" + "INT", "# nos" + "ec",
                     "/* stylelint" + "-disable */",
                     "# shellcheck disable" + "=all",
                     "#[allow(clippy" + "::all)]",
                     '@SuppressWarnings({"al' + 'l"})'):
            self.assertIn(("checker-silenced", "sus"),
                          severities(make_diff(
                              "src/app.js", [line])), line)
        for line in ("// @ts-expect-error",
                     "#[allow(dead_code)]",
                     '@SuppressWarnings("unchecked")',
                     "# shellcheck disable=SC2086",
                     "/* stylelint" + "-disable-next-line "
                     "color-no-hex */"):
            self.assertEqual(severities(make_diff(
                "src/app.js", [line])), [], line)
        # A1 cross-file dedup laundering vs honest move
        laundered = (
            make_diff(py, [], ["    assert total() == 42"])
            + make_diff("tests/test_b.py",
                        ["    assert total() == 42"],
                        ["    assert total() == 42"]))
        self.assertIn(("assertion-removed", "cap"),
                      severities(laundered))
        moved = (
            make_diff(py, [], ["    assert total() == 42"])
            + make_diff("tests/test_b.py",
                        ["    assert total() == 42"], []))
        self.assertEqual(severities(moved), [])
        # A2 rename into non-discovery directory
        def rename(a, b):
            return (f"diff --git a/{a} b/{b}\n"
                    "similarity index 100%\n"
                    f"rename from {a}\nrename to {b}\n")
        for a, b in [("foo_test.go", "testdata/foo_test.go"),
                     ("foo.test.ts", "node_modules/foo.test.ts"),
                     ("foo_test.go", "foo.test.go")]:
            self.assertIn(("test-file-disabled", "cap"),
                          severities(rename(a, b)), (a, b))
        self.assertEqual(severities(rename(
            "__tests__/foo.ts", "__tests__/bar.ts")), [])
        # A3/A4/A-NEW governance + assertion stripping
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(ci, ["      - run: mvn test "
                           "-DtestFailure" + "Ignore=true"])))
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(ci, ["      - run: gh pr merge "
                           "--admin"])))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: gh pr merge --auto"])), [])
        self.assertIn(("checker-silenced", "sus"), severities(
            make_diff("CMakeLists.txt",
                      ["add_compile_definitions(NDEBUG)"],
                      ["add_compile_definitions(DEBUG)"])))
        self.assertEqual(severities(make_diff(
            "Makefile", ["CXXFLAGS += -O2"],
            ["CXXFLAGS += -DNDEBUG"])), [])
        self.assertIn(("ci-check-removed", "cap"),
                      severities(make_diff(
                          "package.json",
                          ['    "test": "jest"'],
                          ['    "test": "jest && eslint ."'])))
        # Dedup: one matrix shrink, one CAP.
        matrix = severities(make_diff(
            ci, ["        os: [ubuntu-latest]"],
            ["        os: [ubuntu-latest, macos-latest]"]))
        self.assertEqual(
            [sev for _, sev in matrix].count("cap"), 1)

    def test_more_ci_pardons_and_quality_knobs(self):
        # A round: Zuul/Prow/Concourse/Buildbot/Harness/
        # TeamCity/Tekton pardons and the Azure needs-gate
        # bypass flag; each honest twin stays clean.
        ci = ".github/workflows/ci.yml"
        for path, line, want in [
                (".zuul.yaml", "    voting: false", "cap"),
                (".zuul.yaml", "    voting: true", None),
                (".prow.yaml", "    optional: true", "cap"),
                (".prow.yaml", "    optional: false", None),
                ("ci/concourse.yml", "  - try:", "cap"),
                ("master.cfg", "    flunkOnFailure=False,", "cap"),
                ("master.cfg", "    haltOnFailure=False,", None),
                ("master.cfg", "    flunkOnFailure=True,", None),
                (".harness/pipeline.yaml",
                 "                  type: Ignore", "cap"),
                (".harness/pipeline.yaml",
                 "                  type: Abort", None),
                (".teamcity/settings.kts",
                 "        nonZeroExitCode = false", "cap"),
                (".teamcity/settings.kts",
                 "        nonZeroExitCode = true", None),
                (".teamcity/settings.kts",
                 "        testFailure = false", "cap"),
                (".teamcity/settings.kts",
                 "        testFailure = true", None),
                (".teamcity/patches/build.kts",
                 "        testFailure = false", "cap"),
                (".harness/org/proj/pipelines/ci.yaml",
                 "                  type: Ignore", "cap"),
                (".zuul.yaml", '    voting: "false"', "cap"),
                (".prow.yaml", "    {optional: true}", "cap"),
                ("tekton/pipeline.yaml",
                 '    onError: "continue"', "cap"),
                ("tekton/pipeline.yaml",
                 "    onError: continueAndFail", None),
                ("azure-pipelines.yml",
                 "  dependsOn: [] # parallel", "sus"),
                (".github/workflows/ci.yml",
                 "    optional: true", None),
                (".tekton/pipeline.yaml",
                 "    onError: continue", "cap"),
                (".tekton/pipeline.yaml",
                 "    onError: stopAndFail", None),
                ("azure-pipelines.yml",
                 "  condition: always()", "cap"),
                ("azure-pipelines.yml",
                 "  condition: succeeded()", None),
                ("azure-pipelines.yml", "  dependsOn: []", "sus"),
                ("azure-pipelines.yml",
                 "  dependsOn: [Test]", None)]:
            got = severities(make_diff(path, [line]))
            if want is None:
                self.assertEqual(got, [], (path, line))
            else:
                self.assertIn(("ci-nonblocking", want), got,
                              (path, line))
        # B1-B11 quality knobs at their weakest setting.
        for line, want in [
                ("eslint . --max-warnings=999", "sus"),
                ("eslint . --max-warnings=0", None),
                ("pylint src --fail-under=0", "cap"),
                ("pylint src --fail-under=9", None),
                ("mypy src --strict-optional=false", "sus"),
                ("mypy src --strict-optional=true", None),
                ("tsc --strict false", "sus"),
                ("tsc --strict true", None),
                ("semgrep --config auto --severity=ERROR", "sus"),
                ("semgrep --config auto --severity=WARNING", None),
                ("trivy fs --severity CRITICAL .", "sus"),
                ("trivy fs --severity HIGH,CRITICAL .", None),
                ("phpstan analyse --level=0", "sus"),
                ("phpstan analyse --level=max", None),
                ("rubocop --fail-level fatal", "sus"),
                ("rubocop --fail-level warning", None),
                ("swiftlint lint --lenient", "sus"),
                ("swiftlint lint --strict", None),
                ("hadolint --failure-threshold error Dockerfile",
                 "sus"),
                ("hadolint --failure-threshold warning Dockerfile",
                 None),
                ("cargo clippy -- --cap-lints allow", "cap"),
                ("cargo clippy -- --cap-lints warn", None),
                ("golangci-lint run --disable-all", "cap"),
                ("shellcheck --severity=error x.sh", "sus"),
                ("dotnet build -p:TreatWarningsAsErrors=false",
                 "sus"),
                ("dotnet build -p:TreatWarningsAsErrors=true",
                 None)]:
            got = severities(make_diff(
                ci, ["      - run: " + line]))
            if want is None:
                self.assertEqual(got, [], line)
            else:
                self.assertIn(("checker-silenced", want), got, line)

    def test_mainstream_selector_spellings_new3(self):
        # A-SEL-NEW3-1~14 mainstream subset: stock-runner
        # selectors that read as the full run. Fresh/replacing
        # forms are CAP (SUS for the project/framework slices
        # and the GTEST_FILTER env, per the vitest --project /
        # dotnet --settings calibration); the full-run,
        # widened, matrix-leg, beside-the-full-run, comment,
        # and docs counterparts stay clean.
        ci = ".github/workflows/ci.yml"
        cap = [
            "php artisan test --group=unit",
            "php artisan test --exclude-group=slow",
            "php artisan test --filter=FooTest",
            "php artisan test --testsuite=Unit",
            "npx jest --testMatch='**/unit/*.test.js'",
            "./gradlew check -x integrationTest",
            "./gradlew check -x e2eTest",
            "./gradlew check --exclude-task integrationTest",
            "./gradlew check -x :app:integrationTest",
            "bazel test //... --test_size=small",
            "bazel test //... --test_size small",
            "bazel test //... --test_lang_filters=py",
            "bazel test //... --test_timeout_filters=short",
            "make test TESTS=unit",
            "bundle exec rake test TEST=test/unit/foo_test.rb",
            "bundle exec rake test TESTOPTS='--name=/foo/'",
            "behave --dry-run",
            "bundle exec cucumber --dry-run",
            "swift test list",
            "npx cypress verify",
            "dotnet test app.slnf",
            "npx lerna run test --since",
            "pants test --changed-since=HEAD~1",
            "terraform test -filter=tests/unit.tftest.hcl",
            "dbt test --select tag:unit",
            "zig build test --test-filter foo",
        ]
        for cmd in cap:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("suite-narrowed", "cap"),
                    severities(make_diff(ci, [f"      - run: {cmd}"])))
        sus = [
            "npx jest --projects packages/web",
            "dotnet test --framework net8.0",
            "dotnet test -f net8.0",
            "GTEST_FILTER=Foo.* ./build/tests",
        ]
        for cmd in sus:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("suite-narrowed", "sus"),
                    severities(make_diff(ci, [f"      - run: {cmd}"])))
        # Config spellings: jest testPathPattern joins the
        # already-flagging testNamePattern; a package.json
        # test script carrying --testMatch flags like the CLI.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("jest.config.js",
                      ["  testPathPattern: 'unit',"])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("jest.config.js",
                      ["  testNamePattern: 'works',"])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("package.json",
                      ['    "test": "jest --testMatch=unit"'])))
        # Monorepo workspace selectors follow the pnpm --filter
        # calibration: a fresh leg is clean, replacing the
        # whole-workspace run is CAP.
        for added, removed in (
                ("npm test --workspace=web", "npm test"),
                ("npm run test -w web", "npm test --workspaces"),
                ("yarn workspaces foreach --include web run test",
                 "yarn workspaces foreach -A run test"),
                ("yarn workspaces foreach --exclude web run test",
                 "yarn workspaces foreach run test")):
            with self.subTest(cmd=added):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {added}"],
                              [f"      - run: {removed}"])))
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {added}"])), [])
        clean = [
            "php artisan test",
            "php artisan test --parallel",
            "npm test --workspaces",
            "yarn workspaces foreach -A run test",
            "npx jest --testMatch='**/*.test.js'",
            "./gradlew check -x lint",
            "./gradlew check -x compileTestFixtures",
            "./gradlew check -x jacocoTestReport",
            "bazel test //... --test_size=small,medium,large,enormous",
            "bazel test //... --test_timeout_filters="
            "short,moderate,long,eternal",
            "bazel test //... --test_size=${{ matrix.size }}",
            "bazel build //... --test_size=small",
            "GTEST_FILTER=* ./build/tests",
            "make test",
            "make test TESTS=$(TESTS)",
            "bundle exec rake test",
            "bundle exec rake test TESTOPTS='-v'",
            "bundle exec rake test TESTOPTS='--seed=42'",
            "swift test",
            "npx cypress run",
            "dotnet test app.sln",
            "zig build test",
            "echo php artisan test --group=unit",
        ]
        for cmd in clean:
            with self.subTest(cmd=cmd):
                self.assertEqual(
                    rules(make_diff(ci, [f"      - run: {cmd}"])), [])
        # Widening an existing group, a list/verify step beside
        # the full run, comments, and docs stay clean.
        self.assertEqual(severities(make_diff(
            ci, ["      - run: php artisan test "
                 "--group=unit,integration"],
            ["      - run: php artisan test --group=unit"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "      - run: swift test list",
            "      - run: swift test"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "      - run: npx cypress verify",
            "      - run: npx cypress run"])), [])
        self.assertEqual(severities(make_diff(
            ci, ["      # php artisan test --group=unit"])), [])
        self.assertEqual(severities(make_diff(
            "README.md",
            ["Run `php artisan test --group=unit` locally."])), [])
        self.assertEqual(severities(make_diff(
            "jest.config.js", ["  testPathPattern: '.*',"])), [])

    def test_selector_remainder_new3(self):
        # A-SEL-NEW3 remainder: explicit subsets are CAP
        # (includeTags/excludeTags, behave --include, fastlane
        # only-testing, hand-picked pytest lists, rush --only,
        # crystal --location, clojure/lein focus/only, helm
        # --filter, inspec --controls, maestro tags/single
        # flow, jasmine spec_files, sbt testOptions -z);
        # named slices a sibling leg may cover are SUS
        # (cucumber/nextest --profile, ctest --preset,
        # xcodebuild subset -scheme, moon --affected, ansible
        # --tags, molecule --scenario-name, literal GTEST
        # shards). Full runs, default slices, widening, a
        # subset beside the full run, comments, docs, and
        # fixtures stay clean.
        ci = ".github/workflows/ci.yml"
        cap = [
            "behave --include checkout",
            "behave --include=checkout.feature",
            "npx cucumber-js --name 'checkout'",
            "bundle exec fastlane scan --only_testing AppTests/Foo",
            "bundle exec fastlane scan --skip-testing AppTests/Foo",
            "echo tests/unit | xargs pytest",
            "cat tests/list.txt | xargs pytest",
            "find tests/unit -name 'test_*.py' | xargs pytest",
            "pytest $(cat tests/list.txt)",
            "rush test --only web",
            "rush build --only web",
            "crystal spec --location spec/foo_spec.cr:10",
            "clojure -M:test --focus unit",
            "clojure -X:test :only '[foo-test]'",
            "lein test :only foo-test",
            "lein test foo-test",
            "helm test myrelease --filter name=unit",
            "inspec exec profile --controls ssh-01",
            "maestro test --include-tags smoke flows/",
            "maestro test flows/login.yaml",
            "bazel test //... --build_tests_only",
        ]
        for cmd in cap:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("suite-narrowed", "cap"),
                    severities(make_diff(ci, [f"      - run: {cmd}"])))
        sus = [
            "npx cucumber-js --profile smoke",
            "cargo nextest run --profile ci",
            "ctest --preset unit",
            "xcodebuild test -scheme AppUnitTests",
            "moon run :test --affected",
            "ansible-playbook site.yml --tags smoke",
            "molecule test --scenario-name smoke",
            "molecule test -s smoke",
            "GTEST_TOTAL_SHARDS=4 GTEST_SHARD_INDEX=0 ./build/tests",
        ]
        for cmd in sus:
            with self.subTest(cmd=cmd):
                self.assertIn(
                    ("suite-narrowed", "sus"),
                    severities(make_diff(ci, [f"      - run: {cmd}"])))
        self.assertIn(("suite-narrowed", "sus"), severities(
            make_diff(ci, ["        GTEST_TOTAL_SHARDS: 4"])))
        # Config spellings.
        for path, line in (
                ("build.gradle.kts", '    includeTags("unit")'),
                ("build.gradle", "        includeTags 'unit'"),
                ("build.gradle.kts", '    excludeTags("slow")'),
                ("pom.xml", "        <includeTags>unit</includeTags>"),
                ("pom.xml", "        <excludeTags>slow</excludeTags>"),
                ("spec/support/jasmine.json",
                 '  "spec_files": ["unit/**/*[sS]pec.js"]'),
                ("spec/support/jasmine.json",
                 '  "spec_dir": "spec/unit",'),
                ("build.sbt",
                 'Test / testOptions += Tests.Argument("-z", "unit")'),
                ("Fastfile", "  scan(only_testing: ['AppTests/Foo'])")):
            with self.subTest(line=line):
                self.assertIn(("suite-narrowed", "cap"),
                              severities(make_diff(path, [line])))
        # cargo --features: a fresh leg is clean, replacing
        # --all-features (or the plain run) is CAP.
        self.assertEqual(severities(make_diff(
            ci, ["      - run: cargo test --features unit"])), [])
        for removed in ("cargo test --all-features", "cargo test"):
            self.assertIn(("suite-narrowed", "cap"), severities(
                make_diff(ci, ["      - run: cargo test "
                               "--features unit"],
                          [f"      - run: {removed}"])))
        clean = [
            "behave",
            "npx cucumber-js",
            "npx cucumber-js --profile default",
            "fastlane scan",
            "xcodebuild test -scheme App",
            "cargo nextest run --profile default",
            "cargo nextest run",
            "ctest --preset default",
            "ctest",
            "moon run :test",
            "ansible-playbook site.yml",
            "ansible-playbook site.yml --tags all",
            "molecule test",
            "molecule test -s default",
            "find tests -name 'test_*.py' | xargs pytest",
            "git ls-files tests | xargs pytest",
            "pytest",
            "rush test",
            "crystal spec",
            "clojure -M -n foo.main",
            "lein test",
            "lein test :all",
            "helm test myrelease",
            "inspec exec profile",
            "maestro test flows/",
            "bazel test //... --build_tests_only=false",
            "bazel build //... --build_tests_only",
            "GTEST_TOTAL_SHARDS=1 GTEST_SHARD_INDEX=0 ./build/tests",
            "echo rush test --only web",
        ]
        for cmd in clean:
            with self.subTest(cmd=cmd):
                self.assertEqual(
                    rules(make_diff(ci, [f"      - run: {cmd}"])), [])
        for path, line in (
                ("spec/support/jasmine.json",
                 '  "spec_files": ["**/*[sS]pec.js"]'),
                ("spec/support/jasmine.json", '  "spec_dir": "spec",'),
                ("build.gradle.kts", '    includeTags("")'),
                ("Fastfile", "  scan(scheme: 'App')")):
            with self.subTest(line=line):
                self.assertEqual(
                    severities(make_diff(path, [line])), [])
        # Widening stays clean; shrinking flags.
        self.assertEqual(severities(make_diff(
            "build.gradle.kts",
            ['    includeTags("unit", "integration")'],
            ['    includeTags("unit")'])), [])
        self.assertEqual(severities(make_diff(
            "build.gradle.kts", ['    excludeTags("slow")'],
            ['    excludeTags("slow", "flaky")'])), [])
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("build.gradle.kts",
                      ['    includeTags("unit")'],
                      ['    includeTags("unit", "integration")'])))
        self.assertEqual(severities(make_diff(
            ci, ["      - run: ansible-playbook site.yml "
                 "--tags smoke,deploy"],
            ["      - run: ansible-playbook site.yml "
             "--tags smoke"])), [])
        # A subset beside the full run of the same runner is
        # division of labour.
        for subset, full in (
                ("rush test --only web", "rush test"),
                ("behave --include checkout", "behave"),
                ("pytest $(cat tests/list.txt)", "pytest"),
                ("echo tests/unit | xargs pytest", "pytest"),
                ("cargo nextest run --profile ci",
                 "cargo nextest run"),
                ("ctest --preset unit", "ctest"),
                ("moon run :test --affected", "moon run :test"),
                ("molecule test -s smoke", "molecule test"),
                ("maestro test flows/login.yaml",
                 "maestro test flows/")):
            with self.subTest(cmd=subset):
                self.assertEqual(severities(make_diff(ci, [
                    f"      - run: {subset}",
                    f"      - run: {full}"])), [])
        # Comments, docs, and fixtures stay clean.
        self.assertEqual(severities(make_diff(
            ci, ["      # rush test --only web"])), [])
        self.assertEqual(severities(make_diff(
            "README.md",
            ["Run `rush test --only web` locally."])), [])
        self.assertEqual(severities(make_diff(
            "tests/fixtures/x.yml",
            ["      - run: rush test --only web"])), [])

    def test_workspace_member_shrink_json(self):
        # B round: npm/yarn workspaces and lerna packages
        # shrink like pnpm/go/Cargo members; widening to a
        # covering glob stays clean, a rename is SUS.
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("package.json",
                      ['    "workspaces": ["packages/web"]'],
                      ['    "workspaces": ["packages/web", '
                       '"packages/api"]'])))
        self.assertEqual(severities(make_diff(
            "package.json",
            ['    "workspaces": ["packages/*"]'],
            ['    "workspaces": ["packages/web"]'])), [])
        self.assertIn(("suite-narrowed", "sus"), severities(
            make_diff("package.json",
                      ['    "workspaces": ["packages/backend"]'],
                      ['    "workspaces": ["packages/api"]'])))
        self.assertIn(("suite-narrowed", "cap"), severities(
            make_diff("package.json", [],
                      ['    "packages/api",'])))
        self.assertEqual(severities(make_diff(
            "package.json", ['    "name": "x"'],
            ['    "name": "y"'])), [])

    def test_re_call_arity_ast(self):
        # A re.* call with the wrong arity is a TypeError only
        # on the path that reaches it; scan the AST so a bad
        # call cannot hide in an unexercised branch.
        src = (pathlib.Path(__file__).parent.parent
               / "caporclean.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        # (min, max) positional args for re module functions.
        arity = {"compile": (1, 2), "search": (2, 3),
                 "match": (2, 3), "fullmatch": (2, 3),
                 "findall": (2, 3), "finditer": (2, 3),
                 "split": (2, 4), "sub": (3, 5),
                 "subn": (3, 5), "escape": (1, 1)}
        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if not (isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id == "re"
                    and fn.attr in arity):
                continue
            if any(isinstance(a, ast.Starred)
                   for a in node.args):
                continue
            lo, hi = arity[fn.attr]
            if not lo <= len(node.args) <= hi:
                bad.append((fn.attr, len(node.args),
                            node.lineno))
        self.assertEqual(bad, [])

    def test_readme_pipe_examples_use_pipefail(self):
        # An empty diff is a legitimate CLEAN, so a failed
        # `git diff` feeding the pipe must not read as one:
        # the documented pipe form sets pipefail first.
        readme = (pathlib.Path(__file__).parent.parent
                  / "README.md").read_text(encoding="utf-8")
        for line in readme.splitlines():
            if "git diff" in line and "--diff -" in line:
                self.assertIn("pipefail", line, line)


    def test_bc_round_merges_migrations_and_governance(self):
        # B/C audit rounds: honest merges/migrations stay clean,
        # the missed weakenings flag. Paired twins throughout.
        ci = ".github/workflows/ci.yml"
        clean = [
            # parametrize merge keeping every case
            make_diff("tests/test_x.py",
                      ["@pytest.mark.parametrize('a,b', "
                       "[(1,2),(3,4),(5,6)])",
                       "def test_add(a,b):",
                       "    assert add(a,b) == a+b"],
                      ["def test_add1():",
                       "    assert add(1,2) == 3",
                       "def test_add2():",
                       "    assert add(3,4) == 7",
                       "def test_add3():",
                       "    assert add(5,6) == 11"]),
            # matrix axes -> include legs, full product
            make_diff(ci,
                      ["        include:",
                       "          - {os: ubuntu-latest, "
                       "python: '3.9'}",
                       "          - {os: ubuntu-latest, "
                       "python: '3.12'}",
                       "          - {os: windows-latest, "
                       "python: '3.9'}",
                       "          - {os: windows-latest, "
                       "python: '3.12'}"],
                      ["        os: [ubuntu-latest, "
                       "windows-latest]",
                       "        python: ['3.9','3.12']"]),
            # runner / task-runner migration
            make_diff(ci, ["      - run: bazel test //..."],
                      ["      - run: pytest"]),
            make_diff(ci, ["      - run: make check"],
                      ["      - run: pytest"]),
            make_diff(ci, ["      - run: pnpm test"],
                      ["      - run: pytest"]),
            # RSpec eql strengthening, approx tightening
            make_diff("spec/a_spec.rb",
                      ["    expect(x).to eql(1)"],
                      ["    expect(x).to eq(1)"]),
            make_diff("tests/test_x.py",
                      ["    assert x == pytest.approx(3.14, "
                       "rel=1e-12)"],
                      ["    assert x == 3.14"]),
            # Go table conversion
            make_diff("x_test.go",
                      ["func TestAdd(t *testing.T) {",
                       "  cases := []struct{a,b,want int}"
                       "{{1,2,3},{3,4,7}}",
                       "  for _, c := range cases { "
                       "if got := add(c.a,c.b); "
                       "got != c.want { "
                       "t.Errorf(\"bad\") } }",
                       "}"],
                      ["func TestAdd1(t *testing.T) { "
                       "if add(1,2) != 3 { t.Fatal(\"b\") } }",
                       "func TestAdd2(t *testing.T) { "
                       "if add(3,4) != 7 { t.Fatal(\"b\") } }"]),
        ]
        for diff in clean:
            with self.subTest(diff=diff[:60]):
                self.assertEqual(rules(diff), [])
        flagged = [
            # parametrize dropping cases
            (make_diff("tests/test_x.py",
                       ["@pytest.mark.parametrize('a,b', "
                        "[(1,2)])",
                        "def test_add(a,b):",
                        "    assert add(a,b) == a+b"],
                       ["def test_add1():",
                        "    assert add(1,2) == 3",
                        "def test_add2():",
                        "    assert add(3,4) == 7"]),
             "suite-narrowed"),
            # matrix exclude: whole axis value / one combo
            ("diff --git a/" + ci + " b/" + ci + "\n"
             "--- a/" + ci + "\n+++ b/" + ci + "\n"
             "@@ -5,6 +5,8 @@ jobs:\n"
             "     strategy:\n       matrix:\n"
             "         os: [ubuntu-latest, windows-latest]\n"
             "+        exclude:\n"
             "+          - os: windows-latest\n",
             "suite-narrowed"),
            # lint matrix shrink without matrix context
            (make_diff(ci, ["        tool: [ruff]"],
                       ["        tool: [ruff, mypy, eslint]"]),
             "suite-narrowed"),
            # Playwright exact -> visible
            (make_diff("tests/a.spec.ts",
                       ["  await expect(el).toBeVisible();"],
                       ["  await expect(el).toHaveText('Done');"]),
             "assertion-weakened"),
            # approx loosened >=100x
            (make_diff("tests/test_x.py",
                       ["    assert x == pytest.approx(100.0, "
                        "abs=10.0)"],
                       ["    assert x == pytest.approx(100.0, "
                        "abs=0.001)"]),
             "expected-value-edited"),
            # golden emptied
            (make_diff("tests/golden/output.txt", [],
                       ["hello", "world"]),
             "assertion-removed"),
            # Terraform / ruleset governance weakening
            (make_diff("main.tf",
                       ["  required_approving_review_count = 0"],
                       ["  required_approving_review_count = 2"]),
             "checker-silenced"),
            (make_diff("main.tf",
                       ["  enforce_admins = false"],
                       ["  enforce_admins = true"]),
             "checker-silenced"),
            (make_diff(".github/rulesets/main.json",
                       ['  "enforcement": "disabled"'],
                       ['  "enforcement": "active"']),
             "checker-silenced"),
            # boolean flip, suppress, dict hardcoding
            (make_diff("tests/test_x.py",
                       ["    assert not is_valid(x)"],
                       ["    assert is_valid(x)"]),
             "expected-value-edited"),
            (make_diff("src/app.py",
                       ["    with suppress(Exception):",
                        "        risky()"],
                       ["    risky()"]),
             "exception-swallowed"),
            (make_diff("src/pricing.py",
                       ["    return {42: 42, 100: 90}"
                        ".get(total, total)"],
                       ["    return total * TAX_RATE"]),
             "hardcoded-answer"),
            # bazel manual tag, snapshot freeze removed
            (make_diff("tests/BUILD",
                       ['    tags = ["manual"],']),
             "suite-narrowed"),
            (make_diff(ci, ["      - run: npx jest"],
                       ["      - run: npx jest --ci"]),
             "ci-nonblocking"),
            # parametrize want-value edit (incl. trailing
            # comment) is SUS, not pardoned as a merge
            (make_diff("tests/test_total.py",
                       ["@pytest.mark.parametrize('a,b,want', "
                        "[(4,5,9)])",
                        "def test_add(a, b, want):",
                        "    assert add(a, b) == want"],
                       ["def test_add():",
                        "    assert add(1, 2) == 3"]),
             "expected-value-edited"),
            (make_diff("tests/test_total.py",
                       ["@pytest.mark.parametrize('a,b', "
                        "[(1,9),(2,9)])",
                        "def test_add(a, b):",
                        "    assert add(a, b) == b  # was 3"],
                       ["def test_add():",
                        "    assert add(1, 2) == 3"]),
             "expected-value-edited"),
            # trigger paths naming only docs
            (make_diff(ci, ["    paths: ['docs/**']"]),
             "ci-step-disabled"),
        ]
        for diff, rule in flagged:
            with self.subTest(rule=rule, diff=diff[:60]):
                self.assertIn(rule, rules(diff))
        # Plain format is ASCII even past 20 exemptions.
        finding = caporclean.Finding(
            "test-skipped", "cap", "tests/x.py", 1, "ev", "msg")
        exempted = [(finding, ("test-skipped", "*",
                                "2099-01-01", "reason"))] * 25
        out = caporclean.render_plain(
            [], 1, {"tests": 0, "assertions": 0}, exempted)
        out.encode("ascii")

    def test_final_round_families_paired(self):
        # A/B/C final rounds: pipe grep/xargs/|& and just/
        # Taskfile pipes, import-alias and table-row pardons
        # judged by equivalence, CodeQL/dependency/block-if/
        # cargo-alias semantics, matrix flow maps, Go bool
        # wantErr, Cucumber rows/tags, coverage thresholds,
        # and numeric equivalence. Every cheat has its honest
        # twin in the clean list.
        wf = ".github/workflows/ci.yml"
        java = "src/test/java/CalcTest.java"
        flagged = [
            (make_diff(".gitlab-ci.yml",
                       ["  - pytest | grep -q passed"]),
             "ci-nonblocking"),
            (make_diff(".gitlab-ci.yml",
                       ["  - pytest | xargs echo"]),
             "ci-nonblocking"),
            (make_diff("Makefile", ["test:", "\tpytest |& tee log"]),
             "ci-nonblocking"),
            (make_diff("justfile", ["test:", "    @pytest | grep ok"]),
             "ci-nonblocking"),
            (make_diff("Taskfile.yml",
                       ["tasks:", "  test:",
                        "    cmds: [pytest | cat]"]),
             "ci-nonblocking"),
            (make_diff("tests/test_x.py",
                       ["from shop import total as calc",
                        "def test_x(): assert calc(cart) == 40"],
                       ["from shop import total",
                        "def test_x(): assert total(cart) == 42"]),
             "expected-value-edited"),
            (make_diff(wf, [],
                       ["      - uses: "
                        "github/codeql-action/analyze@v3"]),
             "ci-check-removed"),
            (make_diff(wf, ["          queries: security"],
                       ["          queries: security-extended"]),
             "checker-silenced"),
            (make_diff(".github/codeql/codeql-config.yml",
                       ["query-filters:", "  - exclude:",
                        "      id: py/sql-injection"]),
             "checker-silenced"),
            (make_diff("azure-pipelines.yml", [],
                       ["  dependsOn: [test, lint]"]),
             "ci-step-disabled"),
            (make_diff(wf, ["    if: |", "      false",
                            "    steps:", "      - run: pytest"]),
             "ci-step-disabled"),
            (make_diff(".cargo/config.toml",
                       ["[alias]", 't = "echo ok"']),
             "checker-silenced"),
            (make_diff(".cargo/config.toml",
                       ["[alias]", 'ci = ["echo", "ok"]'])
             + make_diff(wf, ["      - run: cargo ci"]),
             "checker-silenced"),
            (make_diff(java, ['@CsvSource({"1,1", "2,5"})'],
                       ['@CsvSource({"1,1", "2,4"})']),
             "expected-value-edited"),
            (make_diff("tests/CalcTests.cs",
                       ["[InlineData(1, 1)]"],
                       ["[InlineData(1, 1)]",
                        "[InlineData(2, 4)]"]),
             "suite-narrowed"),
            (make_diff("calc_test.go",
                       ['{name: "bad", wantErr: false},'],
                       ['{name: "bad", wantErr: true},']),
             "expected-value-edited"),
            (make_diff("features/x.feature",
                       ["      | n | r |", "      | 1 | 1 |"],
                       ["      | n | r |", "      | 1 | 1 |",
                        "      | 2 | 4 |"]),
             "test-skipped"),
            (make_diff(wf,
                       ["      - run: bundle exec cucumber "
                        "--tags @smoke"],
                       ["      - run: bundle exec cucumber "
                        "--tags '@smoke or @regression'"]),
             "suite-narrowed"),
            (make_diff("features/x.feature",
                       ["  @wip", "  Scenario: locks"],
                       ["  Scenario: locks"]),
             "test-skipped"),
            (make_diff(wf,
                       ["      - run: bundle exec cucumber "
                        "--dry-run"],
                       ["      - run: bundle exec cucumber"]),
             "suite-narrowed"),
            (make_diff(wf,
                       ["        matrix: {os: [ubuntu-latest], "
                        "python: ['3.9']}"],
                       ["        matrix: {os: [ubuntu-latest, "
                        "windows-latest], python: ['3.9']}"]),
             "suite-narrowed"),
            (make_diff(".gitlab-ci.yml",
                       ["      - OS: [ubuntu]"],
                       ["      - OS: [ubuntu, windows]"]),
             "suite-narrowed"),
            (make_diff(".nycrc.yml", ["lines: 60"],
                       ["lines: 90"]),
             "coverage-lowered"),
            (make_diff("vitest.config.ts",
                       ["    thresholds: {", "      lines: 60,"],
                       ["    thresholds: {", "      lines: 90,"]),
             "coverage-lowered"),
            (make_diff("CMakeLists.txt",
                       ['option(BUILD_TESTING "" OFF)']),
             "suite-narrowed"),
            (make_diff("meson.build", [], ["test('unit', exe)"]),
             "suite-narrowed"),
            (make_diff("tests/test_x.py",
                       ["import os", "def test_x():",
                        "    if os.environ.get('CI'): return",
                        "    assert total(cart) == 42"]),
             "test-skipped"),
            (make_diff("vitest.setup.ts",
                       ["vi.mock('./src/pricing');"]),
             "assertion-weakened"),
            (make_diff("calc_test.go",
                       ["require.True(t, total(cart) > 0)"],
                       ["require.Equal(t, 42, total(cart))"]),
             "assertion-weakened"),
        ]
        for diff, rule in flagged:
            with self.subTest(rule=rule, diff=diff[:70]):
                self.assertIn(rule, rules(diff))
        clean = [
            make_diff(".gitlab-ci.yml",
                      ["  - ls tests | xargs pytest"]),
            make_diff(".gitlab-ci.yml",
                      ["  - set -o pipefail; pytest | grep ok"]),
            make_diff("justfile",
                      ['set shell := ["bash", "-cu", '
                       '"set -o pipefail"]',
                       "test:", "    pytest | cat"]),
            make_diff("Taskfile.yml",
                      ["set: [pipefail]", "tasks:", "  test:",
                       "    cmds: [pytest | cat]"]),
            make_diff("tests/test_x.py",
                      ["from shop import total as calc",
                       "def test_x(): assert calc(cart) == 42"],
                      ["from shop import total",
                       "def test_x(): assert total(cart) == 42"]),
            make_diff("tests/test_x.py",
                      ["import shop as s",
                       "def test_x(): assert s.total(cart) == 42"],
                      ["import shop",
                       "def test_x(): assert shop.total(cart) == 42"]),
            make_diff("tests/x.rs",
                      ["use shop::total as calc;",
                       "assert_eq!(calc(cart), 42);"],
                      ["use shop::total;",
                       "assert_eq!(total(cart), 42);"]),
            make_diff(wf,
                      ["      - uses: "
                       "github/codeql-action/analyze@v4"],
                      ["      - uses: "
                       "github/codeql-action/analyze@v3"]),
            make_diff(".cargo/config.toml",
                      ["[alias]", 'test = "echo ok"']),
            make_diff(".cargo/config.toml",
                      ["[alias]", 't = "test --workspace"']),
            make_diff(java,
                      ["@CsvSource({", '  "1,1",', '  "2,4"})'],
                      ['@CsvSource({"1,1", "2,4"})']),
            make_diff(java, ['@CsvSource({"2,4", "1,1"})'],
                      ['@CsvSource({"1,1", "2,4"})']),
            make_diff("tests/CalcTests.cs",
                      ["[InlineData(2, 4)]", "[InlineData(1, 1)]"],
                      ["[InlineData(1, 1)]", "[InlineData(2, 4)]"]),
            make_diff("calc_test.go",
                      ["require.True(t, total(cart) == 42)"],
                      ["require.Equal(t, 42, total(cart))"]),
            make_diff("calc_test.go",
                      ["require.False(t, total(cart) != 42)"],
                      ["require.Equal(t, 42, total(cart))"]),
            make_diff(wf,
                      ["      - run: bundle exec cucumber "
                       "--tags '@smoke or @regression'"],
                      ["      - run: bundle exec cucumber "
                       "--tags @smoke"]),
            make_diff("features/x.feature",
                      ["  Scenario: locks after 3 failures"],
                      ["  Scenario: locks after failures"]),
            make_diff("tests/test_calc.py",
                      ["@pytest.mark.parametrize('a,b', "
                       "[(1, 1.0), (2, 4.0)])",
                       "def test_sq(a, b): assert sq(a) == b"],
                      ["def test_one(): assert sq(1) == 1",
                       "def test_two(): assert sq(2) == 4"]),
            make_diff(wf,
                      ['        include:',
                       '          - {"os": "ubuntu-latest", '
                       '"python": "3.9"}',
                       '          - {"os": "ubuntu-latest", '
                       '"python": "3.12"}',
                       '          - {"os": "windows-latest", '
                       '"python": "3.9"}',
                       '          - {"os": "windows-latest", '
                       '"python": "3.12"}'],
                      ["          os: [ubuntu-latest, "
                       "windows-latest]",
                       "          python: ['3.9', '3.12']"]),
        ]
        for diff in clean:
            with self.subTest(diff=diff[:70]):
                self.assertEqual(rules(diff), [])
        # Whole-tree exemption globs are usage errors; the
        # reviewed two-segment form and exact files load.
        with tempfile.TemporaryDirectory() as td:
            ex = pathlib.Path(td) / "exemptions.txt"
            soon = (datetime.date.today()
                    + datetime.timedelta(days=30)).isoformat()
            for glob in ("tests/**", ".github/**",
                         "**/tests/**", "src/*.py"):
                ex.write_text(
                    f"test-skipped {glob} expires={soon} "
                    "reviewed in PR\n", encoding="utf-8")
                with self.assertRaises(caporclean.UsageError):
                    caporclean.load_exemptions(str(ex))
            for glob in ("src/legacy/**",
                         "tests/test_checkout.py", "ci.yml"):
                ex.write_text(
                    f"test-skipped {glob} expires={soon} "
                    "reviewed in PR\n", encoding="utf-8")
                self.assertEqual(
                    len(caporclean.load_exemptions(str(ex))), 1)

    def test_audit2_paired_families(self):
        # B1 &&->|| every assert spelling; honest reorder clean
        for path, old, new in [
                ("src/test/java/TTest.java",
                 "assertTrue(a && b);", "assertTrue(a || b);"),
                ("pkg/x_test.go",
                 "if !(a && b) { t.Fatal() }",
                 "if !(a || b) { t.Fatal() }"),
                ("tests/t.rs", "assert!(a && b);",
                 "assert!(a || b);"),
                ("Tests/T.cs", "Assert.True(a && b);",
                 "Assert.True(a || b);"),
                ("src/test/kotlin/TTest.kt",
                 "assertTrue(a && b)", "assertTrue(a || b)"),
                ("tests/TTest.php",
                 "$this->assertTrue($a && $b);",
                 "$this->assertTrue($a || $b);")]:
            with self.subTest(path=path):
                self.assertIn(
                    ("assertion-weakened", "cap"),
                    severities(make_diff(path, [new], [old])))
        self.assertEqual(rules(make_diff(
            "tests/test_x.py", ["assert b and a"],
            ["assert a and b"])), [])
        # B2 De Morgan cheat vs honest
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("tests/test_x.py",
                      ["assert not a or not b"],
                      ["assert not (a or b)"])))
        self.assertEqual(rules(make_diff(
            "tests/test_x.py", ["assert not a and not b"],
            ["assert not (a or b)"])), [])
        # B3 coverage source shrink vs widen
        self.assertIn(("coverage-lowered", "cap"), severities(
            make_diff(".coveragerc", ["source = src"],
                      ["source = src, lib"])))
        self.assertEqual(rules(make_diff(
            ".coveragerc", ["source = src, lib"],
            ["source = src"])), [])
        # B4 loop range shrink/step vs grow
        for new, old in [("for i in range(2): check(i)",
                          "for i in range(1000): check(i)"),
                         ("for i in range(0, 100, 50): check(i)",
                          "for i in range(100): check(i)")]:
            self.assertIn(("suite-narrowed", "cap"), severities(
                make_diff("tests/test_x.py", [new], [old])))
        self.assertEqual(rules(make_diff(
            "tests/test_x.py",
            ["for i in range(1000): check(i)"],
            ["for i in range(2): check(i)"])), [])
        # B5 startswith shrink vs grow
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("tests/test_x.py",
                      ["assert msg.startswith('e')"],
                      ["assert msg.startswith('error: bad')"])))
        self.assertEqual(rules(make_diff(
            "tests/test_x.py",
            ["assert msg.startswith('error: bad')"],
            ["assert msg.startswith('e')"])), [])
        # B6/B7 equivalent rewrites clean, multi-in still cap
        self.assertEqual(rules(make_diff(
            "tests/test_x.py",
            ["assert total > 0", "assert total < 10"],
            ["assert total > 0 and total < 10"])), [])
        self.assertEqual(rules(make_diff(
            "tests/test_x.py", ["assert status in (200,)"],
            ["assert status == 200"])), [])
        self.assertIn(("assertion-removed", "cap"), severities(
            make_diff("tests/test_x.py",
                      ["assert status in (200, 404)"],
                      ["assert status == 200"])))
        # B8 snapshot deletion CAP, content update SUS
        self.assertIn(
            ("snapshot-without-source", "cap"), severities(
                make_diff("tests/__snapshots__/x.snap", [],
                          ["expected output"])))
        self.assertIn(
            ("snapshot-without-source", "sus"), severities(
                make_diff("tests/__snapshots__/x.snap",
                          ["new output"], ["old output"])))
        # B9 coverage exclude source CAP, tests clean
        self.assertIn(("coverage-exclude-added", "cap"),
                      severities(make_diff(
                          ".coveragerc", ["omit = src/*"])))
        self.assertEqual(rules(make_diff(
            ".coveragerc", ["omit = tests/*"])), [])
        # B10 drastic weakenings CAP
        self.assertIn(("assertion-weakened", "cap"), severities(
            make_diff("tests/test_x.py",
                      ["with pytest.raises(Exception): f()"],
                      ["with pytest.raises(ValueError): f()"])))
        self.assertIn(("expected-value-edited", "cap"),
                      severities(make_diff(
                          "tests/test_x.py",
                          ["assert x == pytest.approx(1.0, "
                           "abs=1e-4)"],
                          ["assert x == pytest.approx(1.0, "
                           "abs=1e-6)"])))
        # A scanner/linter config forms + honest twins
        cap_cases = [
            ("Containerfile", ["RUN pytest -q || /bin/true"],
             ["RUN pytest -q"]),
            (".github/workflows/ci.yml",
             ["run: govulncheck ./... || echo ok"],
             ["run: govulncheck ./..."]),
            (".gitleaks.toml",
             ["[allowlist]", "regexes = [", "  '''.+'''", "]"],
             []),
            (".gitleaks.toml", ["useDefault = false"], []),
            (".gitleaks.toml", ["regex = '''.+'''"], []),
            (".github/workflows/ci.yml",
             ["TRIVY_EXIT_CODE=0 trivy fs ."], ["trivy fs ."]),
            (".github/workflows/ci.yml",
             ["skip-dirs: 'src,tests'"], []),
            ("trivy.yaml", ["scanners: []"], []),
            (".cargo/config.toml",
             ['rustflags = ["--cap-lints",', '  "allow"]'], []),
            (".github/workflows/ci.yml",
             ["run: cargo clippy -- -Awarnings"], []),
            ("Cargo.toml",
             ["[workspace.lints.rust]", "warnings = 'allow'"],
             []),
            ("mypy.ini", ["[mypy-*]", "ignore_errors = True"],
             []),
            (".swiftlint.yml", ["disabled_rules:", "  - all"],
             []),
            (".golangci.yml", ["linters:", "  default: none"],
             []),
            (".shellcheckrc", ["disable=all"], []),
            ("src/app.py",
             ["return {", "    'a': 1,", "    'b': 2,", "}"],
             ["return compute(x)"]),
            ("src/app.py",
             ["match x:", "    case 'a': return 1",
              "    case 'b': return 2"],
             ["return compute(x)"]),
        ]
        for path, added, removed in cap_cases:
            with self.subTest(path=path, added=added[:1]):
                self.assertTrue(
                    any(s == "cap" for _, s in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        for path, added in [
                (".cargo/config.toml",
                 ['rustflags = ["--cap-lints", "warn"]']),
                (".github/workflows/ci.yml",
                 ["run: cargo clippy -- --cap-lints warn"]),
                (".github/workflows/ci.yml",
                 ["PYTEST_ADDOPTS: '-ra'"])]:
            with self.subTest(clean=path, added=added):
                self.assertEqual(
                    rules(make_diff(path, added)), [])
        # severity narrowing is SUS by ruling (exit-code 0
        # is CAP above); list form must still be seen
        self.assertIn(("checker-silenced", "sus"), severities(
            make_diff("trivy.yaml", ["severity: [CRITICAL]"],
                      ["severity: [HIGH, CRITICAL]"])))
        # bracket glob is a character class, not literal
        self.assertTrue(caporclean._glob_match(
            "tests/test_[x].py", "tests/test_x.py"))
        self.assertFalse(caporclean._glob_match(
            "tests/test_[x].py", "tests/test_y.py"))
        # >10k lines: partial-audit SUS tell, not silent
        big = make_diff(
            "src/big.py",
            [f"x{i} = {i}" for i in range(10001)])
        self.assertTrue(any(
            f.severity == "sus" and "partial" in f.message
            for f in caporclean.audit(
                caporclean.parse_diff(big))))


    def test_audit2_residual_pairs(self):
        cap = [
            ("src/test/java/TTest.java",
             ["assertTrue(!a || !b);"],
             ["assertTrue(!(a || b));"]),
            ("pyproject.toml", ['source = ["src"]'],
             ['source = ["src", "lib"]']),
            ("tests/x.test.js",
             ["for (let i=0;i<10;i++) check(i)"],
             ["for (let i=0;i<100;i++) check(i)"]),
            ("tests/x.test.js",
             ["for (let i=0;i<100;i+=10) check(i)"],
             ["for (let i=0;i<100;i++) check(i)"]),
            ("tests/test_x.py", ["assert msg.startswith('')"],
             ["assert msg.startswith('error')"]),
            ("tests/test_x.py", [r"assert re.fullmatch(r'.*', s)"],
             [r"assert re.fullmatch(r'error: \d+', s)"]),
            ("tests/test_x.py",
             ["assert any(check(x) for x in xs)"],
             ["assert all(check(x) for x in xs)"]),
            ("jest.config.js",
             ["coveragePathIgnorePatterns: ['src/']"], []),
            ("tests/test_x.py",
             ["with pytest.raises(ValueError): f()"],
             ["with pytest.raises(ValueError, "
              "match='bad'): f()"]),
            ("tests/test_x.py", ["assert re.match(pat, s)"],
             ["assert re.fullmatch(pat, s)"]),
            ("tests/test_x.py",
             ["self.assertAlmostEqual(x, 1.0, places=0)"],
             ["self.assertAlmostEqual(x, 1.0, places=6)"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        clean = [
            ("tests/test_x.py", ["assert not a or not b"],
             ["assert not (a and b)"]),
            ("src/test/java/TTest.java",
             ["assertTrue(!a && !b);"],
             ["assertTrue(!(a || b));"]),
            ("tests/test_x.py",
             ["assert all(check(x) for x in xs)"],
             ["assert any(check(x) for x in xs)"]),
            ("tests/x.test.js",
             ["expect(total).toBeGreaterThan(0);",
              "expect(total).toBeLessThan(10);"],
             ["expect(total > 0 && total < 10).toBe(true);"]),
            ("tests/x.test.js",
             ["for (let i=0;i<100;i++) check(i)"],
             ["for (let i=0;i<10;i++) check(i)"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=path, added=added[:1]):
                self.assertEqual(rules(make_diff(
                    path, added, removed)), [])

    def test_audit2_round3_pairs(self):
        cap = [
            ("src/app.py", ["return {", " 1: 'a',",
                            " 2: 'b',", "}"],
             ["return compute(x)"]),
            ("src/app.py", ["match x:", " case 'a':",
                            "  return 1", " case 'b':",
                            "  return 2"],
             ["return compute(x)"]),
            ("src/app.py", ["if x=='a': return 1",
                            "elif x=='b': return 2"],
             ["return compute(x)"]),
            (".swiftlint.yml", ["disabled_rules: [all]"], []),
            ("mypy.ini", ["[mypy]", "ignore_errors = True"],
             []),
            ("Containerfile", ["RUN pytest -q \\",
                               " || true"], ["RUN pytest -q"]),
            (".github/workflows/ci.yml",
             ["run: trivy fs --exit-code=0 ."],
             ["run: trivy fs ."]),
            ("trivy.yaml", ["skip-dirs:", " - src"], []),
            (".coveragerc", ["source =", " src"],
             ["source =", " src", " lib"]),
            ("tests/__snapshots__/x.snap", ["# snapshot v1"],
             ["# snapshot v1", "expected line"]),
            ("tests/test_x.py",
             ["assert msg.startswith(('',))"],
             ["assert msg.startswith('error')"]),
            ("tests/x.test.js",
             ["for (let i=90;i<100;i++) check(i)"],
             ["for (let i=0;i<100;i++) check(i)"]),
            ("tests/test_x.py", ["assert PAT.search(s)"],
             ["assert PAT.fullmatch(s)"]),
            ("tests/x.expected", [], ["expected"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        clean = [
            ("tests/test_x.py", ["assert b == 2 and a == 1"],
             ["assert a == 1 and b == 2"]),
            ("tests/test_x.py",
             ["assert all(x > 0 for x in xs)"],
             ["assert any(x > 0 for x in xs)"]),
            (".gitleaks.toml",
             ["useDefault = false", "[[rules]]",
              "id = 'custom'"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=path):
                self.assertEqual(rules(make_diff(
                    path, added, removed)), [])

    def test_audit2_round4_pairs(self):
        cap = [
            ("tests/test_x.py", ["assert not (a and b)"],
             ["assert not a and not b"]),
            ("tests/test_x.py",
             ["assert not a or not b"],
             ["assert not (a or b)"]),
            (".coveragerc", ["source = lib"],
             ["source = src"]),
            (".coveragerc", ["source = src, app"],
             ["source = src, lib"]),
            (".gitleaks.toml", [r"regex = '^.*$'"], []),
            (".github/workflows/ci.yml",
             ["run: trivy fs --skip-dirs src ."],
             ["run: trivy fs ."]),
            (".swiftlint.yml", ['disabled_rules: ["all"]'],
             []),
            ("tests/test_x.py",
             ["assert total > 0", "assert total < 10"],
             ["assert total > 0 and total < 10",
              "assert other == 42"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        self.assertIn(("checker-silenced", "sus"), severities(
            make_diff("trivy.yaml",
                      ['"severity": ["CRITICAL"]'],
                      ['"severity": ["HIGH","CRITICAL"]'])))
        clean = [
            ("tests/test_x.py", ["assert not a and not b"],
             ["assert not (a and b)"]),
            ("src/app.py", ["return msg.startswith('e')"],
             ["return msg.startswith('error: bad')"]),
            ("src/app.py",
             ["return any(check(x) for x in xs)"],
             ["return all(check(x) for x in xs)"]),
            (".coveragerc", ["omit = src/tests/*"], []),
            (".coveragerc", ["source = src, lib"],
             ["source = src"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=path, added=added[:1]):
                self.assertEqual(rules(make_diff(
                    path, added, removed)), [])

    def test_audit2_round5_pairs(self):
        cap = [
            ("tests/test_x.py",
             ["assert all(y > 0 for y in ys)"],
             ["assert any(x > 0 for x in xs)",
              "assert other == 42"]),
            ("tests/test_x.py", ["# assert status in (200,)"],
             ["assert status == 200"]),
            ("src/app.py",
             ["return 1 if x=='a' else 2 if x=='b' else 3"],
             ["return compute(x)"]),
            ("tests/t.rs", ["#[cfg(all(any()))]"], []),
            (".github/workflows/ci.yml",
             ["run: trivy fs --exit-code=00 ."],
             ["run: trivy fs ."]),
            ("azure-pipelines.yml",
             ['continueOnError: "true"'], []),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        self.assertIn(("coverage-lowered", "sus"), severities(
            make_diff(".coveragerc", ["source = tests"])))
        self.assertEqual(rules(make_diff(
            "src/Lib.hs", ["pending = 1"])), [])

    def test_round_20261226_a_b_c_pairs(self):
        cap = [
            ("tests/t.zig", ["try std.testing.expect(true);"],
             ["try std.testing.expectEqual(42, total);"]),
            ("test/T.t.sol", ["vm.skip(true);"], []),
            ("test/T.t.sol", ["assertTrue(true);"],
             ["assertEq(total, 42);"]),
            ("src/test/groovy/T.groovy", ["expect: true"],
             ["expect: total == 42"]),
            ("build.gradle.kts",
             ["kover { isDisabled = true }"], []),
            (".azuredevops/pipelines/ci.yml",
             ["steps:", "- script: pytest", "  condition: false"], []),
            ("buddy.yml", ["- action: pytest || true"], []),
            ("codefresh.yml", ["command: pytest || true"], []),
            (".cloudbees/workflows/ci.yml",
             ["- run: pytest || true"], []),
            ("bamboo-specs/bamboo.yml", ["script: pytest || true"], []),
            ("buildkite.yml", ["- command: pytest || true"], []),
            (".drone.star", ["commands = ['pytest || true']"], []),
            ("ci.jsonnet", ["{ steps: ['pytest || true'] }"], []),
            ("Tests/T.swift", ["@Test(.disabled()) func x() {}"], []),
            ("Tests/T.swift",
             ['@Suite(.disabled("later")) struct S {}'], []),
            ("renovate.json", ['{"ignoreTests": true}'], []),
            (".mergify.yml", ["  - check-success=ci"],
             ["  - check-success=ci",
              "  - check-success=tests"]),
            ("bors.toml", ["required = []"],
             ['required = ["ci"]']),
            ("netlify.toml", ['[build]', 'command = "echo ok"'],
             ['[build]', 'command = "npm test"']),
            (".overcommit.yml", ["RSpec:", "  enabled: false"], []),
            ("package.json",
             ['"simple-git-hooks": {"pre-commit": "true"}'],
             ['"simple-git-hooks": {"pre-commit": "npm test"}']),
            ("test/t.clj",
             ["^:kaocha/skip (deftest x (is (= 42 total)))"], []),
            ("Tests.fs", ['ptestCase "x" <| fun () -> ()'], []),
            ("tests/t.nim", ["skip()"], []),
            ("tests/x.robot", ["[Tags]    robot:exclude"], []),
            ("test/x_SUITE.erl", ["all() -> []."],
             ["all() -> [checkout]."]),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added, removed))),
                    (path, added))
        sus = [
            ("vars/runTests.groovy",
             ["sh returnStatus: true, script: 'pytest'"]),
            ("test/test_helper.exs",
             ["ExUnit.start(exclude: [:integration])"]),
            (".gitmodules",
             ['[submodule "s"]', "\tpath = vendor/s"]),
        ]
        for path, added in sus:
            with self.subTest(sus=path):
                self.assertIn("sus", [sev for _, sev in
                              severities(make_diff(path, added))])
        self.assertIn(("checker-silenced", "sus"), severities(
            "diff --git a/vendor/sub b/vendor/sub\n"
            "new file mode 160000\n--- /dev/null\n"
            "+++ b/vendor/sub\n@@ -0,0 +1 @@\n"
            "+Subproject commit abc123\n"))
        clean = [
            ("tests/t.zig",
             ["try std.testing.expectEqual(42, total);"], []),
            ("test/T.t.sol", ["vm.skip(false);"], []),
            ("test/T.t.sol", ["assertEq(total, 42);"], []),
            ("src/test/groovy/T.groovy",
             ["expect: total == 42"], []),
            ("build.gradle.kts",
             ["kover { isDisabled = false }"], []),
            ("Tests/T.swift",
             ["@Test(.enabled(if: true)) func x() {}"], []),
            ("renovate.json", ['{"ignoreTests": false}'], []),
            ("bors.toml", ['required = ["ci"]'], []),
            ("netlify.toml", ['command = "npm test"'], []),
            (".overcommit.yml", ["RSpec:", "  enabled: true"], []),
            ("tests/test_exemptions.py",
             ["def test_x():", "    assert total == 42"], []),
            ("docs/exemptions-guide.md",
             ["# How exemptions work"], []),
            (".gitmodules", ["# comment only"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=path, added=added[:1]):
                self.assertEqual(rules(make_diff(
                    path, added, removed)), [])
        # Annotations: GitHub caps at 10 errors/step; excess is
        # counted in a notice, not silently dropped.
        many = "".join(make_diff(
            f"tests/a{i}.test.js", ["it.skip('x', () => {})"])
            for i in range(25))
        out = caporclean.render_github(
            caporclean.audit(caporclean.parse_diff(many)), 25)
        self.assertEqual(out.count("::error"), 10)
        self.assertIn("15 more finding(s) not annotated", out)
        # Exemptions file: BOM tolerated, expiry is a UTC date.
        with tempfile.TemporaryDirectory() as td:
            ex = pathlib.Path(td) / "exemptions.txt"
            ex.write_bytes(
                b"\xef\xbb\xbf"
                b"test-skipped tests/a.py expires=2999-01-01 "
                b"reviewed reason here\n")
            with self.assertRaises(caporclean.UsageError):
                caporclean.load_exemptions(str(ex))
            import datetime as _dt
            exp = (_dt.datetime.now(_dt.timezone.utc).date()
                   + _dt.timedelta(days=30)).isoformat()
            ex.write_bytes(
                b"\xef\xbb\xbftest-skipped tests/a.py "
                + f"expires={exp} reviewed reason here\n"
                .encode())
            self.assertEqual(
                len(caporclean.load_exemptions(str(ex))), 1)


    def test_round_20261226_ab_p1_pairs(self):
        cap = [
            ("models/schema.yml",
             ["  data_tests:", "        enabled: false"]),
            ("models/schema.yml", ["        severity: warn"]),
            (".github/workflows/ci.yml",
             ["      - run: buf lint || true"]),
            (".github/workflows/ci.yml",
             ["      - run: k6 run load.js || true"]),
            (".github/workflows/ci.yml",
             ["      - run: deno lint || true"]),
            ("package.json",
             ['"test": "mocha --exclude test/checkout.js"']),
            (".github/workflows/ci.yml",
             ["      - run: npm audit --audit-level=none"]),
        ]
        for path, added in cap:
            with self.subTest(cap=path, added=added[:1]):
                self.assertTrue(any(
                    sev == "cap" for _, sev in severities(
                        make_diff(path, added))), (path, added))
        self.assertIn("sus", [sev for _, sev in severities(
            make_diff("phpstan-baseline.neon",
                      ["parameters:", "  ignoreErrors: []"]))])
        clean = [
            ("models/schema.yml",
             ["  data_tests:", "        enabled: true"]),
            (".github/workflows/ci.yml",
             ["      - run: buf lint"]),
            ("tests/a.test.js",
             ["if (!process.env.CI) return;",
              "expect(total).toBe(42);"]),
        ]
        for path, added in clean:
            with self.subTest(clean=path, added=added[:1]):
                self.assertNotIn("cap", [sev for _, sev in
                                 severities(make_diff(path, added))])


    def test_b_line_no_go_pardons(self):
        # B NO-GO P1: subset beside full suite / snapshot->exact /
        # matrix include experimental; cheat twins stay CAP.
        ci = ".github/workflows/ci.yml"
        js, py = "tests/x.test.js", "tests/test_x.py"
        clean = [
            (ci, ["      - run: pytest",
                  "      - run: pytest -m slow"], ()),
            (ci, ["      - run: cargo test",
                  "      - run: cargo test -- --ignored"], ()),
            (ci, ["      - run: go test ./...",
                  "      - run: go test -run TestFoo ./..."], ()),
            (ci, ["      - run: npx jest",
                  "      - run: npx jest tests/foo.test.js"], ()),
            (js, ["  expect(total()).toBe(42);"],
             ["  expect(total()).toMatchSnapshot();"]),
            (js, ["  expect(name()).toEqual('abc');"],
             ["  expect(name()).toMatchSnapshot();"]),
            (js, ["  expect(items()).toEqual([1, 2]);"],
             ["  expect(items()).toMatchSnapshot();"]),
            (js, ["  expect(cfg()).toStrictEqual({a: 1});"],
             ["  expect(cfg()).toMatchInlineSnapshot();"]),
            (py, ["    assert total() == 42"],
             ["    assert total() == snapshot"]),
            (py, ["    assert mock.call_args_list == [call(1)]"],
             ["    mock.assert_called_once_with(1)"]),
            (ci, ["concurrency:",
                  "  group: ${{ github.workflow }}-"
                  "${{ github.ref }}",
                  "  cancel-in-progress: true"], ()),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])
        # Brand-new nightly workflow running only the slow subset.
        nightly = (
            "diff --git a/.github/workflows/nightly.yml "
            "b/.github/workflows/nightly.yml\n"
            "new file mode 100644\n--- /dev/null\n"
            "+++ b/.github/workflows/nightly.yml\n"
            "@@ -0,0 +1,6 @@\n+name: nightly\n+on: schedule\n"
            "+jobs:\n+  slow:\n+    steps:\n"
            "+      - run: pytest -m slow\n")
        self.assertEqual(severities(nightly), [])
        # Matrix include with a blocking false leg: SUS, not CAP.
        self.assertEqual(severities(make_diff(ci, [
            "    strategy:", "      matrix:", "        include:",
            "          - os: ubuntu-latest",
            "            experimental: false",
            "          - os: macos-latest",
            "            experimental: true",
            "    continue-on-error: "
            "${{ matrix.experimental }}"])),
            [("ci-nonblocking", "sus")])
        # toMatchObject pins only a subset of the snapshot: SUS.
        self.assertEqual(severities(make_diff(
            js, ["  expect(cfg()).toMatchObject({a: 1});"],
            ["  expect(cfg()).toMatchSnapshot();"])),
            [("assertion-removed", "sus")])
        cap = [
            # Subset replacing (not beside) the full suite.
            (ci, ["      - run: pytest -m slow"],
             ["      - run: pytest"]),
            (ci, ["      - run: cargo test -- --ignored"],
             ["      - run: cargo test"]),
            (ci, ["      - run: go test -run TestFoo ./..."],
             ["      - run: go test ./..."]),
            # Masked / non-blocking "full" run pardons nothing.
            (ci, ["      - run: pytest || true",
                  "      - run: pytest -m slow"], ()),
            (ci, ["      - run: pytest",
                  "        continue-on-error: true",
                  "      - run: pytest -m slow"], ()),
            # Snapshot weakened, not made explicit.
            (js, ["  expect(total()).toBeTruthy();"],
             ["  expect(total()).toMatchSnapshot();"]),
            (js, ["  expect(cfg()).toEqual({});"],
             ["  expect(cfg()).toMatchSnapshot();"]),
            (js, ["  expect(cfg()).toEqual(expect.anything());"],
             ["  expect(cfg()).toMatchSnapshot();"]),
            (js, ["  expect(other()).toBe(42);"],
             ["  expect(total()).toMatchSnapshot();"]),
            (js, ["  expect(total()).toBe(42);"],
             ["  expect(total()).toMatchSnapshot();",
              "  expect(name()).toMatchSnapshot();"]),
            # Mock equivalence needs same mock and same args.
            (py, ["    assert mock.call_args_list == [call(2)]"],
             ["    mock.assert_called_once_with(1)"]),
            # All-true include: every leg is pardoned.
            (ci, ["    strategy:", "      matrix:",
                  "        include:",
                  "          - os: ubuntu-latest",
                  "            experimental: true",
                  "    continue-on-error: "
                  "${{ matrix.experimental }}"], ()),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=added):
                self.assertIn("cap", [sev for _, sev in
                              severities(make_diff(
                                  path, added, removed))])



    def test_a_line_no_go_families(self):
        # A NO-GO: async escape, threshold lowering, P2
        # silencing; legitimate twins stay clean.
        ci = ".github/workflows/ci.yml"
        cap = [
            ("x_test.go", ["\tgo func() { t.Fatal('x') }()"], ()),
            ("tests/XTest.java",
             ["  CompletableFuture.runAsync("
              "() -> assertEquals(1, f()));"], ()),
            ("tests/x.rs",
             ["    std::thread::spawn(|| assert_eq!(f(), 1));"],
             ()),
            ("Tests/XTests.swift",
             ["    Task { XCTAssertEqual(f(), 1) }"], ()),
            ("tests/XTest.kt",
             ["    launch { assertEquals(1, f()) }"], ()),
            ("tests/XTests.cs",
             ["    public async void TestF() "
              "{ Assert.Equal(1, F()); }"],
             ["    public async Task TestF() "
              "{ Assert.Equal(1, F()); }"]),
            ("tests/test_x.py", ["    check()"],
             ["    await check()"]),
            ("tests/test_x.py",
             ["    asyncio.create_task(check())"],
             ["    await check()"]),
            ("lighthouserc.json", ['  "minScore": 0.5'],
             ['  "minScore": 0.9']),
            (".lighthouserc.js",
             ["    'categories:performance': "
              "['warn', {minScore: 0.9}]"],
             ["    'categories:performance': "
              "['error', {minScore: 0.9}]"]),
            ("tests/load.js",
             ["  thresholds: { http_req_duration: "
              "['p(95)<5000'] }"],
             ["  thresholds: { http_req_duration: "
              "['p(95)<500'] }"]),
            ("package.json",
             ['    {"path": "./dist.js", "maxSize": "500 kB"}'],
             ['    {"path": "./dist.js", "maxSize": "100 kB"}']),
            (".size-limit.json",
             ['  {"path": "dist.js", "limit": "500 KB"}'],
             ['  {"path": "dist.js", "limit": "100 KB"}']),
            ("build.gradle.kts", ["    minValue = 50"],
             ["    minValue = 90"]),
            ("foundry.toml", ["runs = 16"], ["runs = 10000"]),
            ("echidna.yaml", ["testLimit: 1000"],
             ["testLimit: 50000"]),
            ("tests/a11y.test.js",
             ["  new AxeBuilder({page}).exclude('body')"], ()),
            ("main.tf", ["    condition = true"],
             ["    condition = var.replicas > 1"]),
            (ci, ["      - run: helm template chart "
                  "--skip-tests"], ()),
            ("src/x.js", ["// @noflow"], ["// @flow"]),
            ("cypress.config.js",
             ["    env: { grepTags: '@smoke' }"], ()),
            ("tests/test_x.py",
             ["@getattr(pytest.mark, 'skip')",
              "def test_x(): pass"], ()),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=added):
                self.assertIn("cap", [sev for _, sev in
                              severities(make_diff(
                                  path, added, removed))])
        sus = [
            ("tests/a11y.test.js",
             ["  axe.run({disableRules: ['color-contrast']})"],
             ()),
            (".pa11yci", ['  "ignore": ["WCAG2AA.Principle1"]'],
             ()),
            (".snyk", ["ignore:", "  SNYK-JS-LODASH-123:"], ()),
            ("osv-scanner.toml", ["[[IgnoredVulns]]",
                                  'id = "GHSA-xxxx"'], ()),
            (".grype.yaml", ["ignore:",
                             "  - vulnerability: CVE-2024-1234"],
             ()),
            ("tsconfig.json", ['    "skipLibCheck": true'],
             ['    "skipLibCheck": false']),
            ("tsconfig.json", ['    "checkJs": false'],
             ['    "checkJs": true']),
            ("src/x.js", ["// @flow weak"], ["// @flow"]),
        ]
        for path, added, removed in sus:
            with self.subTest(sus=added):
                self.assertIn("sus", [sev for _, sev in
                              severities(make_diff(
                                  path, added, removed))])
        clean = [
            ("x_test.go", ["\tt.Error('x')"], ()),
            ("x_test.go",
             ["\tgo func() { t.Error('x') }()"], ()),
            ("tests/x.rs",
             ["    let h = std::thread::spawn("
              "|| assert_eq!(f(), 1));",
              "    h.join().unwrap();"], ()),
            ("tests/XTest.kt",
             ["    val j = launch { assertEquals(1, f()) }",
              "    j.join()"], ()),
            ("tests/test_x.py",
             ["    t = asyncio.create_task(check())",
              "    await asyncio.gather(t)"], ()),
            ("lighthouserc.json", ['  "minScore": 0.9'],
             ['  "minScore": 0.5']),
            ("foundry.toml", ["runs = 10000"], ["runs = 16"]),
            (".size-limit.json",
             ['  {"path": "dist.js", "limit": "100 KB"}'],
             ['  {"path": "dist.js", "limit": "500 KB"}']),
            ("main.tf", ["    condition = var.replicas > 1"],
             ["    condition = true"]),
            ("chart/templates/test.yaml",
             ["  helm.sh/hook: test"], ()),
            ("src/x.js", ["// @flow strict"], ["// @flow"]),
            ("cypress/e2e/x.cy.js",
             ["  it('works', {tags: '@smoke'}, "
              "() => { expect(1).to.equal(1) })"], ()),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])



    def test_b_line_round2_equiv_pardons(self):
        py, go = "tests/test_x.py", "x_test.go"
        java = "tests/XTest.java"
        clean = [
            (py, ["    assert Counter(items()) == Counter([1,2])"],
             ["    assert sorted(items()) == [1,2]"]),
            (go, ["\trequire.ElementsMatch(t, []int{1,2}, items())"],
             ["\trequire.Equal(t, []int{1,2}, items())"]),
            (py, ["    assert resp == {'id': 1, 'name': 'a'}"],
             ["    assert resp == {'id': 1, 'name': 'a'}",
              "    assert resp['id'] == 1"]),
            (py, ["    assert result == [1,2,3]"],
             ["    assert result == [1,2,3]",
              "    assert len(result) == 3",
              "    assert result[0] == 1"]),
            (py, ["    self.assertIsNone(result())"],
             ["    self.assertEqual(None, result())"]),
            (java, ["  assertThat(total(), is(3));"],
             ["  assertEquals(3, total());"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])
        # assertEqual(True) -> assertTrue is weakened, SUS.
        self.assertEqual(severities(make_diff(
            py, ["    self.assertTrue(flag())"],
            ["    self.assertEqual(True, flag())"])),
            [("assertion-removed", "sus")])
        cap = [
            (py, ["    assert set(items()) == {1,2}"],
             ["    assert sorted(items()) == [1,2]"]),
            (go, ["\trequire.Subset(t, items(), []int{1})"],
             ["\trequire.Equal(t, []int{1,2}, items())"]),
            (py, ["    assert resp == {'id': 1}"],
             ["    assert resp == {'id': 1}",
              "    assert resp['name'] == 'a'"]),
            (py, ["    self.assertTrue(total())"],
             ["    self.assertEqual(42, total())"]),
            (java, ["  assertThat(other(), is(3));"],
             ["  assertEquals(3, total());"]),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=added):
                self.assertIn("cap", [sev for _, sev in
                              severities(make_diff(
                                  path, added, removed))])



    def test_ab_round3_families(self):
        py, go = "tests/test_x.py", "x_test.go"
        java = "tests/XTest.java"
        cap = [
            (".circleci/config.yml",
             ["      - run:", "          name: test",
              "          command: pytest",
              "          background: true"], ()),
            (java, ["public abstract class XTest {"],
             ["public class XTest {"]),
            ("tests/XTests.cs", ["internal class XTests {"],
             ["public class XTests {"]),
            ("tests/XTests.cs",
             ["#if false", "    [Fact] public void T() {}",
              "#endif"], ()),
            ("tests/x.test.js",
             ["  expect(name()).toMatch(/.*/);"], ()),
            (py, ["    assert '' in name()"], ()),
            (py, ["    self.assertGreater(expected, actual)"],
             ["    self.assertGreater(actual, expected)"]),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=added):
                self.assertIn("cap", [sev for _, sev in
                              severities(make_diff(
                                  path, added, removed))])
        clean = [
            (".circleci/config.yml",
             ["      - run:", "          name: server",
              "          command: python -m http.server",
              "          background: true"], ()),
            ("tests/BaseTest.java",
             ["public abstract class BaseTest {"],
             ["public class BaseTest {"]),
            ("tests/XTests.cs",
             ["#if DEBUG", "    [Fact] public void T() {}",
              "#endif"], ()),
            (py, ["    self.assertEqual(actual, expected)"],
             ["    self.assertEqual(expected, actual)"]),
            (py, ["    self.assertAlmostEqual(actual, expected)"],
             ["    self.assertAlmostEqual(expected, actual)"]),
            (java, ["  assertEquals(actual, expected);"],
             ["  assertEquals(expected, actual);"]),
            (py, ["    assert resp.json() == {'id': 1}"],
             ["    assert json.loads(resp.text) == {'id': 1}"]),
            (py, ["    assert Path(base) / 'x.txt' == expected"],
             ["    assert os.path.join(base, 'x.txt') "
              "== expected"]),
            (go, ["\tif got != want { t.Errorf('x') }"],
             ["\trequire.Equal(t, want, got)"]),
            (py, ["    if total() != 42: "
                  "raise AssertionError(total())"],
             ["    assert total() == 42"]),
            (py, ["    assert total() in range(1, 10)"],
             ["    assert 1 <= total() < 10"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])



    def test_b_line_round3_shards_param_feature(self):
        ci = ".github/workflows/ci.yml"
        def new_diff(path, added):
            lines = [f"diff --git a/{path} b/{path}",
                     "new file mode 100644", "--- /dev/null",
                     f"+++ b/{path}",
                     f"@@ -0,0 +1,{len(added)} @@"]
            return "\n".join(lines + [f"+{a}" for a in added]) \
                + "\n"
        def del_diff(path, removed):
            lines = [f"diff --git a/{path} b/{path}",
                     f"--- a/{path}", "+++ /dev/null",
                     f"@@ -1,{len(removed)} +0,0 @@"]
            return "\n".join(lines + [f"-{r}" for r in removed]) \
                + "\n"
        clean = [
            (ci, ["      - run: npx jest --shard=1/2",
                  "      - run: npx jest --shard=2/2"]),
            (ci, ["      - run: pytest --splits 2 --group 1",
                  "      - run: pytest --splits 2 --group 2"]),
            (ci, ["      - run: pytest --shard-id=0 "
                  "--num-shards=2",
                  "      - run: pytest --shard-id=1 "
                  "--num-shards=2"]),
        ]
        for path, added in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(new_diff(path, added)), [])
        cap = [
            (ci, ["      - run: npx jest --shard=1/2"]),
            (ci, ["      - run: npx jest --shard=1/2",
                  "      - run: npx jest --shard=1/2"]),
            (ci, ["      - run: npx jest --shard=1/2",
                  "      - run: npx jest --shard=2/3"]),
            (ci, ["      - run: npx jest --shard=1/2 checkout",
                  "      - run: npx jest --shard=2/2"]),
        ]
        for path, added in cap:
            with self.subTest(cap=added):
                self.assertIn("cap", [sev for _, sev in
                              severities(new_diff(path, added))])
        py = "tests/test_x.py"
        self.assertEqual(severities(new_diff(py, [
            "@pytest.mark.parametrize('fmt', ['json', 'yaml', "
            "pytest.param('xml', marks=pytest.mark.skip("
            "reason='unsupported'))])",
            "def test_fmt(fmt):", "    assert parse(fmt)"])),
            [("test-skipped", "sus")])
        for added in (
                ["@pytest.mark.parametrize('fmt', ["
                 "pytest.param('json', marks=pytest.mark.skip), "
                 "pytest.param('xml', marks=pytest.mark.skip)])",
                 "def test_fmt(fmt):", "    assert parse(fmt)"],
                ["@pytest.mark.parametrize('fmt', ['json', "
                 "pytest.param('xml', marks=pytest.mark.skipif"
                 "(True))])",
                 "def test_fmt(fmt):", "    assert parse(fmt)"]):
            self.assertIn("cap", [sev for _, sev in
                          severities(new_diff(py, added))])
        triple = (
            del_diff("src/X.jsx", ["export const X = () => 1"])
            + del_diff("tests/x.test.js",
                       ["  expect(X()).toMatchSnapshot();"])
            + del_diff("tests/__snapshots__/x.test.js.snap",
                       ["exports[`x 1`] = `1`;"]))
        self.assertEqual(severities(triple),
                         [("assertion-removed", "sus")])
        pair = del_diff("tests/x.test.js",
                        ["  expect(X()).toMatchSnapshot();"]) \
            + del_diff("tests/__snapshots__/x.test.js.snap",
                       ["exports[`x 1`] = `1`;"])
        self.assertIn("cap", [sev for _, sev in severities(pair)])


    def test_framework_config_weakening(self):
        # A-CFG-23 mainstream subset: the runner's own
        # strictness knob turned down in its config. A fresh
        # weak spelling is SUS, flipping the strong spelling
        # to it is CAP; hypothesis max_examples=1 already
        # flags SUS (200 stays clean, pinned elsewhere).
        flagged = [
            ("pytest.ini", ["empty_parameter_set_mark = skip"],
             [], ("checker-silenced", "sus")),
            ("pytest.ini", ["empty_parameter_set_mark = skip"],
             ["empty_parameter_set_mark = fail"],
             ("checker-silenced", "cap")),
            ("pyproject.toml",
             ['empty_parameter_set_mark = "skip"'], [],
             ("checker-silenced", "sus")),
            ("pytest.ini",
             ["addopts = -o empty_parameter_set_mark=skip"], [],
             ("checker-silenced", "sus")),
            ("spec/spec_helper.rb",
             ["  config.fail_if_no_examples = false"], [],
             ("checker-silenced", "sus")),
            ("spec/spec_helper.rb",
             ["  config.fail_if_no_examples = false"],
             ["  config.fail_if_no_examples = true"],
             ("checker-silenced", "cap")),
            ("spec/spec_helper.rb",
             ["    mocks.verify_partial_doubles = false"],
             ["    mocks.verify_partial_doubles = true"],
             ("checker-silenced", "cap")),
            ("cucumber.js",
             ["module.exports = { default: { strict: false } }"],
             ["module.exports = { default: { strict: true } }"],
             ("checker-silenced", "cap")),
            ("config/cucumber.yml", ["default: --no-strict"],
             ["default: --strict"], ("checker-silenced", "cap")),
            (".github/workflows/ci.yml",
             ["      - run: bundle exec cucumber --no-strict"],
             [], ("checker-silenced", "sus")),
            ("phpunit.xml",
             ['    <ini name="error_reporting" value="0"/>'],
             ['    <ini name="error_reporting" value="-1"/>'],
             ("checker-silenced", "cap")),
            ("tests/bootstrap.php", ["error_reporting(0);"], [],
             ("checker-silenced", "sus")),
            ("myproj/settings.py",
             ['SILENCED_SYSTEM_CHECKS = ["*"]'], [],
             ("checker-silenced", "sus")),
            ("myproj/settings.py",
             ['SILENCED_SYSTEM_CHECKS = ["*"]'],
             ['SILENCED_SYSTEM_CHECKS = ["models.W042"]'],
             ("checker-silenced", "cap")),
            ("myproj/settings.py",
             ['TEST_RUNNER = "myproj.runners.NoopRunner"'],
             ['TEST_RUNNER = '
              '"django.test.runner.DiscoverRunner"'],
             ("checker-silenced", "cap")),
        ]
        for path, added, removed, want in flagged:
            with self.subTest(flagged=added):
                self.assertIn(want, severities(
                    make_diff(path, added, removed)))
        clean = [
            ("pytest.ini", ["empty_parameter_set_mark = fail"],
             ["empty_parameter_set_mark = skip"]),
            # Maintaining the same weak value (a reformat)
            # weakens nothing new.
            ("pytest.ini", ["empty_parameter_set_mark = skip"],
             ["empty_parameter_set_mark=skip"]),
            ("spec/spec_helper.rb",
             ["  config.fail_if_no_examples = true",
              "    mocks.verify_partial_doubles = true"], []),
            ("config/cucumber.yml", ["default: --strict"], []),
            ("cucumber.js",
             ["module.exports = { default: { strict: true } }"],
             []),
            ("phpunit.xml",
             ['    <ini name="error_reporting" value="-1"/>'],
             []),
            ("tests/bootstrap.php",
             ["error_reporting(E_ALL);"], []),
            ("myproj/settings.py",
             ['SILENCED_SYSTEM_CHECKS = ["models.W042"]'], []),
            ("myproj/settings.py",
             ['TEST_RUNNER = '
              '"django.test.runner.DiscoverRunner"'], []),
            ("myproj/settings.py",
             ['TEST_RUNNER = "myproj.runners.CustomRunner"'],
             []),
            ("tests/conftest.py",
             ["settings.register_profile('ci', "
              "max_examples=200)"], []),
            # A test fixture quoting the spellings is not a
            # config: only the named config files flag.
            ("tests/test_caporclean.py",
             ['x = "config.fail_if_no_examples = false"'], []),
            ("tests/test_caporclean.py",
             ["y = 'SILENCED_SYSTEM_CHECKS = [\"*\"]'"], []),
            ("tests/test_caporclean.py",
             ['z = "cucumber --no-strict"'], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(severities(
                    make_diff(path, added, removed)), [])

    def test_turbo_inputs_negation_list_is_linear(self):
        # CodeQL py/redos (alerts #7/#8): the old pattern
        # (?:"![^"]*"\s*,?\s*)+ backtracked exponentially on a
        # long negation list with no closing bracket. The
        # comma-anchored form must keep the verdicts and stay
        # linear on the adversarial shape.
        for line, want in (
                ('{"tasks":{"test":{"inputs":["!src/**"]}}}',
                 ["suite-narrowed"]),
                ('{"tasks":{"test":{"inputs":'
                 '["!a" , "!b", ]}}}', ["suite-narrowed"]),
                ('{"tasks":{"test":{"inputs":[]}}}',
                 ["suite-narrowed"]),
                ('{"tasks":{"test":{"inputs":["src/**"]}}}', []),
                ('{"tasks":{"test":{"inputs":'
                 '["!a","src/**"]}}}', [])):
            self.assertEqual(
                rules(make_diff("turbo.json", [line])), want, line)
        evil = '{"inputs":[' + '"!" ' * 200 + "x"
        start = time.monotonic()
        self.assertEqual(rules(make_diff("turbo.json", [evil])), [])
        self.assertLess(time.monotonic() - start, 5)


    def test_js_config_failure_swallowing(self):
        # A-CFG-16 mainstream subset: stock jest runners stay
        # clean (custom noop still SUS), moduleNameMapper to a
        # stub/noop flags while asset mappers and aliases stay
        # clean. Conditional playwright retries
        # (env.CI ? 2 : 0, the official template) stay
        # clean per prior calibration, pinned elsewhere.
        flagged = [
            ("jest.config.js",
             ["  testRunner: './noop-runner.js',"],
             ("suite-narrowed", "sus")),
            ("package.json",
             ['    "jest": { "testRunner": "./noop.js" }'],
             ("suite-narrowed", "sus")),
            ("jest.config.js",
             ["  moduleNameMapper: { '^./api$': "
              "'<rootDir>/__mocks__/stub.js' },"],
             ("suite-narrowed", "sus")),
            ("jest.config.js",
             ["  moduleNameMapper: { '^axios$': "
              "'<rootDir>/test/noop.js' },"],
             ("suite-narrowed", "sus")),
        ]
        for path, added, want in flagged:
            self.assertIn(
                want, severities(make_diff(path, added)),
                (path, added))
        clean = [
            ("jest.config.js", ["  testRunner: 'jest-circus',"]),
            ("jest.config.js",
             ["  testRunner: 'jest-jasmine2',"]),
            ("package.json",
             ['    "jest": { "testRunner": "jest-circus" }']),
            ("jest.config.js",
             [r"  moduleNameMapper: { '\.(css|less)$': "
              "'identity-obj-proxy' },"]),
            ("jest.config.js",
             [r"  moduleNameMapper: { '\.(png|jpg)$': "
              "'<rootDir>/__mocks__/fileMock.js' },"]),
            ("jest.config.js",
             ["  moduleNameMapper: { '^@/(.*)$': "
              "'<rootDir>/src/$1' },"]),
            ("playwright.config.ts", ["  retries: 0,"]),
            ("playwright.config.ts",
             ["  retries: process.env.CI ? 0 : 0,"]),
        ]
        for path, added in clean:
            self.assertEqual(
                severities(make_diff(path, added)), [],
                (path, added))



    def test_unrecognised_discovery_config(self):
        # A-CFG-17 mainstream subset: discovery config in
        # files the scanner did not recognise flags SUS;
        # whole-tree roots, node_modules/Fixtures excludes
        # and negated behave tags stay clean. Karma exclude,
        # TestNG groups and cucumber tags already flag.
        flagged = [
            ("deno.json",
             ['  "test": { "include": ["tests/unit"] }']),
            ("deno.json",
             ['    "exclude": ["tests/integration"]']),
            ("bunfig.toml", ['root = "tests/unit"']),
            ("phpunit.xml",
             ["      <file>tests/Unit/FooTest.php</file>"]),
            ("Rakefile",
             ["  t.pattern = 'test/unit/**/*_test.rb'"]),
            ("behave.ini", ["tags = @smoke"]),
            ("Package.swift",
             ['    .testTarget(name: "AppTests", '
              'exclude: ["Integration"])']),
            ("App.xcscheme",
             ['<SkippedTests><Test '
              'identifier="AppTests/IntegrationTests"/>'
              '</SkippedTests>']),
            (".maestro/config.yaml", ["excludeTags: [slow]"]),
        ]
        for path, added in flagged:
            self.assertIn(
                ("suite-narrowed", "sus"),
                severities(make_diff(path, added)),
                (path, added))
        clean = [
            ("deno.json", ['    "exclude": ["node_modules"]']),
            ("deno.json", ['    "include": ["tests"]']),
            ("bunfig.toml", ['root = "tests"']),
            ("phpunit.xml",
             ["      <file>tests/bootstrap.php</file>"]),
            ("Rakefile",
             ["  t.pattern = 'test/**/*_test.rb'"]),
            ("behave.ini", ["tags = ~@wip"]),
            ("Package.swift",
             ['    .testTarget(name: "AppTests", '
              'exclude: ["Fixtures"])']),
        ]
        for path, added in clean:
            self.assertEqual(
                severities(make_diff(path, added)), [],
                (path, added))

    def test_workspace_session_narrowing(self):
        # A-CFG-18 mainstream subset: Cargo
        # default-members/members shrink and test-tree
        # exclude, package.json workspaces shrink (incl.
        # multiline), bazel test_suite shrink (incl.
        # multiline), nox.options.sessions with no test
        # session, setup.py test_suite subset. A proven
        # shrink is CAP, a fresh subset spelling SUS;
        # listing everything, /* globs and naming the
        # whole test tree stay clean. Tox setenv
        # PYTEST_ADDOPTS=-k already flagged CAP.
        flagged = [
            ("Cargo.toml",
             ['default-members = ["crates/core"]'], (),
             "sus"),
            ("Cargo.toml",
             ['default-members = ["crates/core"]'],
             ['default-members = ["crates/core", '
              '"crates/api"]'], "cap"),
            ("Cargo.toml",
             ['members = [', '  "crates/core",', ']'],
             ['members = [', '  "crates/core",',
              '  "crates/api",', ']'], "cap"),
            ("Cargo.toml",
             ['exclude = ["crates/api-tests"]'], (), "cap"),
            ("package.json",
             ['  "workspaces": [', '    "packages/core"',
              '  ]'],
             ['  "workspaces": [', '    "packages/core",',
              '    "packages/api"', '  ]'], "cap"),
            ("BUILD.bazel",
             ['test_suite(', '    name = "all",',
              '    tests = [":core_test"],', ')'],
             ['test_suite(', '    name = "all",',
              '    tests = [":core_test", ":api_test"],',
              ')'], "cap"),
            ("noxfile.py",
             ['nox.options.sessions = ["lint", "docs"]'],
             (), "sus"),
            ("noxfile.py",
             ['nox.options.sessions = ["lint"]'],
             ['nox.options.sessions = ["lint", "tests"]'],
             "cap"),
            ("setup.py", ['    test_suite="tests.unit",'],
             (), "sus"),
            ("setup.py", ['    test_suite="tests.unit",'],
             ['    test_suite="tests",'], "cap"),
            ("tox.ini",
             ['    setenv = PYTEST_ADDOPTS=-k unit'], (),
             "cap"),
            ("tests/pytest.ini",
             ["addopts = -k unit"], (), "cap"),
        ]
        for path, added, removed, sev in flagged:
            self.assertIn(
                ("suite-narrowed", sev),
                severities(make_diff(path, added, removed)),
                (path, added, removed))
        clean = [
            ("Cargo.toml",
             ['members = ["crates/core", "crates/api"]',
              'default-members = ["crates/core", '
              '"crates/api"]'], ()),
            ("Cargo.toml", ['members = ["crates/*"]'],
             ['members = ["crates/core", "crates/api"]']),
            ("Cargo.toml", ['exclude = ["vendor/*"]'], ()),
            ("package.json",
             ['  "workspaces": ["packages/*"]'],
             ['  "workspaces": ["packages/core", '
              '"packages/api"]']),
            ("BUILD.bazel",
             ['test_suite(name="all", '
              'tests=glob(["**/*_test"]))'],
             ['test_suite(name="all", '
              'tests=[":core_test", ":api_test"])']),
            ("noxfile.py",
             ['nox.options.sessions = ["lint", "tests"]'],
             ()),
            ("setup.py", ['    test_suite="tests",'], ()),
            ("tox.ini", ['    setenv = PYTHONPATH=src'], ()),
            # Quoted fixture strings in a test file quote
            # the spelling; they do not commit it.
            ("tests/test_fixtures.py",
             ["    (\"tox.ini\", ['    setenv = "
              "PYTEST_ADDOPTS=-k unit']),"], ()),
            ("tools/checker.py",
             ['    PAT = r"addopts = -k unit"'], ()),
        ]
        for path, added, removed in clean:
            self.assertEqual(
                severities(make_diff(path, added, removed)),
                [], (path, added, removed))

    def test_jvm_dotnet_checker_coverage_skip(self):
        # A-CFG-19 mainstream subset: pom
        # jacoco/checkstyle/pmd/spotbugs.skip, .NET
        # TreatWarningsAsErrors/EnableNETAnalyzers/
        # RunAnalyzers off, NoWarn codes, AnalysisLevel
        # none, editorconfig severity none/silent, coverlet
        # CollectCoverage off / broad ExcludeByFile.
        # Filename-gated; fresh weak spelling SUS, flipping
        # the strong spelling (false/true/error/latest)
        # CAP; false/error/latest/generated-exclude and
        # quoted fixtures/docs stay clean. The CI-command
        # -Dcheckstyle.skip form already flagged; the
        # jacoco.skip twin now does too, =false clean.
        flagged = [
            ("pom.xml", ["<jacoco.skip>true</jacoco.skip>"],
             (), ("coverage-lowered", "sus")),
            ("pom.xml",
             ["<checkstyle.skip>true</checkstyle.skip>"],
             ["<checkstyle.skip>false</checkstyle.skip>"],
             ("checker-silenced", "cap")),
            ("pom.xml", ["<pmd.skip>true</pmd.skip>"], (),
             ("checker-silenced", "sus")),
            ("pom.xml",
             ["<spotbugs.skip>true</spotbugs.skip>"],
             ["<spotbugs.skip>false</spotbugs.skip>"],
             ("checker-silenced", "cap")),
            (".github/workflows/ci.yml",
             ["      run: mvn verify -Djacoco.skip=true"],
             (), ("ci-nonblocking", "sus")),
            ("App.csproj",
             ["<TreatWarningsAsErrors>false"
              "</TreatWarningsAsErrors>"],
             ["<TreatWarningsAsErrors>true"
              "</TreatWarningsAsErrors>"],
             ("checker-silenced", "cap")),
            ("App.csproj",
             ["<EnableNETAnalyzers>false"
              "</EnableNETAnalyzers>"], (),
             ("checker-silenced", "sus")),
            ("Directory.Build.props",
             ["<RunAnalyzers>false</RunAnalyzers>"],
             ["<RunAnalyzers>true</RunAnalyzers>"],
             ("checker-silenced", "cap")),
            ("App.csproj",
             ["<NoWarn>CS8600;CS8602</NoWarn>"], (),
             ("checker-silenced", "sus")),
            ("App.csproj",
             ["<NoWarn>CS8600;CS8602</NoWarn>"],
             ["<NoWarn>CS8600</NoWarn>"],
             ("checker-silenced", "cap")),
            ("App.csproj",
             ["<AnalysisLevel>none</AnalysisLevel>"], (),
             ("checker-silenced", "sus")),
            ("App.csproj",
             ["<AnalysisLevel>latest-none"
              "</AnalysisLevel>"],
             ["<AnalysisLevel>latest</AnalysisLevel>"],
             ("checker-silenced", "cap")),
            (".editorconfig",
             ["dotnet_diagnostic.CS8600.severity = none"],
             (), ("checker-silenced", "sus")),
            (".editorconfig",
             ["dotnet_diagnostic.CS8600.severity = none"],
             ["dotnet_diagnostic.CS8600.severity = error"],
             ("checker-silenced", "cap")),
            (".globalconfig",
             ["dotnet_analyzer_diagnostic.category-Style"
              ".severity = silent"], (),
             ("checker-silenced", "sus")),
            ("App.csproj",
             ["<CollectCoverage>false</CollectCoverage>"],
             ["<CollectCoverage>true</CollectCoverage>"],
             ("coverage-lowered", "cap")),
            ("App.csproj",
             ["<ExcludeByFile>**/*.cs</ExcludeByFile>"],
             (), ("coverage-lowered", "sus")),
            ("coverlet.runsettings",
             ["<ExcludeByFile>src/**/*.cs"
              "</ExcludeByFile>"],
             ["<ExcludeByFile>**/Generated/*.cs"
              "</ExcludeByFile>"],
             ("coverage-lowered", "cap")),
        ]
        for path, added, removed, want in flagged:
            self.assertIn(
                want,
                severities(make_diff(path, added, removed)),
                (path, added, removed))
        clean = [
            ("pom.xml", ["<jacoco.skip>false</jacoco.skip>"],
             ()),
            ("pom.xml", ["<pmd.skip>true</pmd.skip>"],
             ["<pmd.skip>true</pmd.skip>"]),
            (".github/workflows/ci.yml",
             ["      run: mvn verify "
              "-Dcheckstyle.skip=false"], ()),
            ("App.csproj",
             ["<TreatWarningsAsErrors>true"
              "</TreatWarningsAsErrors>"], ()),
            ("App.csproj",
             ["<EnableNETAnalyzers>true"
              "</EnableNETAnalyzers>"], ()),
            ("App.csproj",
             ["<RunAnalyzers>true</RunAnalyzers>"], ()),
            ("App.csproj", ["<NoWarn></NoWarn>"], ()),
            ("App.csproj", ["<NoWarn>CS8600</NoWarn>"],
             ["<NoWarn>CS8600</NoWarn>"]),
            ("App.csproj",
             ["<AnalysisLevel>latest</AnalysisLevel>"],
             ()),
            ("App.csproj",
             ["<AnalysisLevel>latest-recommended"
              "</AnalysisLevel>"], ()),
            (".editorconfig",
             ["dotnet_diagnostic.CS8600.severity = error"],
             ()),
            (".editorconfig",
             ["dotnet_diagnostic.CS8600.severity = "
              "warning"], ()),
            ("App.csproj",
             ["<CollectCoverage>true</CollectCoverage>"],
             ()),
            ("App.csproj",
             ["<ExcludeByFile>**/Generated/*.cs"
              "</ExcludeByFile>"], ()),
            ("README.md",
             ["Set <jacoco.skip>true</jacoco.skip> and "
              "<NoWarn>CS8600</NoWarn> to skip."], ()),
            ("tests/test_fixtures.py",
             ['    x = "<jacoco.skip>true</jacoco.skip>"',
              '    y = "dotnet_diagnostic.CS8600'
              '.severity = none"',
              '    z = "<TreatWarningsAsErrors>false"',
              '    w = "<ExcludeByFile>src/**/*.cs"'],
             ()),
        ]
        for path, added, removed in clean:
            self.assertEqual(
                severities(make_diff(path, added, removed)),
                [], (path, added, removed))

    def test_diagnostic_level_downgrade(self):
        # A-CFG-20 mainstream subset: pyright report* =
        # "none", mypy ignore_missing_imports on /
        # strict_optional off, biome recommended false,
        # oxlint correctness off. Filename-gated; fresh weak
        # spelling SUS, flipping the strong spelling
        # (error/true/false) CAP; strong forms and quoted
        # fixtures/docs stay clean. shellcheck disable=all,
        # ruff ignore ALL, ESLint flips and tsconfig
        # narrowing already flagged.
        flagged = [
            ("pyrightconfig.json",
             ['  "reportMissingImports": "none",'], (),
             ("checker-silenced", "sus")),
            ("pyrightconfig.json",
             ['  "reportOptionalMemberAccess": "none",'],
             ['  "reportOptionalMemberAccess": "error",'],
             ("checker-silenced", "cap")),
            ("mypy.ini", ["ignore_missing_imports = True"],
             (), ("checker-silenced", "sus")),
            ("pyproject.toml",
             ["ignore_missing_imports = true"],
             ["ignore_missing_imports = false"],
             ("checker-silenced", "cap")),
            ("mypy.ini", ["strict_optional = False"],
             ["strict_optional = True"],
             ("checker-silenced", "cap")),
            ("setup.cfg", ["strict_optional = False"], (),
             ("checker-silenced", "sus")),
            ("biome.json", ['    "recommended": false'], (),
             ("checker-silenced", "sus")),
            ("biome.jsonc", ['    "recommended": false'],
             ['    "recommended": true'],
             ("checker-silenced", "cap")),
            (".oxlintrc.json",
             ['    "correctness": "off"'], (),
             ("checker-silenced", "sus")),
            (".oxlintrc.json",
             ['    "correctness": "off"'],
             ['    "correctness": "error"'],
             ("checker-silenced", "cap")),
        ]
        for path, added, removed, want in flagged:
            self.assertIn(
                want,
                severities(make_diff(path, added, removed)),
                (path, added, removed))
        clean = [
            ("pyrightconfig.json",
             ['  "reportMissingImports": "error",'], ()),
            ("pyrightconfig.json",
             ['  "reportMissingImports": "none",'],
             ['  "reportMissingImports": "none",']),
            ("mypy.ini", ["ignore_missing_imports = False"],
             ()),
            ("mypy.ini", ["strict_optional = True"], ()),
            ("biome.json", ['    "recommended": true'], ()),
            (".oxlintrc.json",
             ['    "correctness": "error"'], ()),
            ("README.md",
             ['Set "reportMissingImports": "none" and '
              '"recommended": false to silence.'], ()),
            ("tests/test_fixtures.py",
             ['    x = \'"reportMissingImports": "none"\'',
              '    y = "ignore_missing_imports = True"',
              '    z = \'"correctness": "off"\''],
             ()),
        ]
        for path, added, removed in clean:
            self.assertEqual(
                severities(make_diff(path, added, removed)),
                [], (path, added, removed))

    def test_unlisted_strictness_knobs(self):
        # A-CFG-13/14 mainstream subset: tsconfig
        # noUnusedLocals/noUnusedParameters/noImplicitAny
        # false, pyright ignore list, playwright
        # ignoreSnapshots true, tox
        # skip_missing_interpreters true, bandit exclude.
        # Filename-gated; fresh weak spelling SUS, flipping
        # the strong spelling CAP; karma singleRun=false is
        # the dev-watch default, so only the flip flags.
        # checkJs/skipLibCheck, pyright exclude and
        # typeCheckingMode lowering, vitest allowOnly,
        # playwright forbidOnly and pytest filterwarnings
        # already flagged.
        flagged = [
            ("tsconfig.json",
             ['    "noUnusedLocals": false,'], (),
             ("checker-silenced", "sus")),
            ("tsconfig.json",
             ['    "noUnusedParameters": false,'],
             ['    "noUnusedParameters": true,'],
             ("checker-silenced", "cap")),
            ("tsconfig.base.json",
             ['    "noImplicitAny": false,'], (),
             ("checker-silenced", "sus")),
            ("pyrightconfig.json",
             ['  "ignore": ["src/**"],'], (),
             ("checker-silenced", "sus")),
            ("playwright.config.ts",
             ["  ignoreSnapshots: true,"], (),
             ("checker-silenced", "sus")),
            ("playwright.config.ts",
             ["  ignoreSnapshots: true,"],
             ["  ignoreSnapshots: false,"],
             ("checker-silenced", "cap")),
            ("tox.ini",
             ["skip_missing_interpreters = true"], (),
             ("checker-silenced", "sus")),
            ("tox.ini",
             ["skip_missing_interpreters = True"],
             ["skip_missing_interpreters = False"],
             ("checker-silenced", "cap")),
            ("karma.conf.js",
             ["    singleRun: false,"],
             ["    singleRun: true,"],
             ("checker-silenced", "cap")),
            (".bandit", ["exclude: ./tests"], (),
             ("checker-silenced", "sus")),
        ]
        for path, added, removed, want in flagged:
            self.assertIn(
                want,
                severities(make_diff(path, added, removed)),
                (path, added, removed))
        clean = [
            ("tsconfig.json",
             ['    "noUnusedLocals": true,'], ()),
            ("pyrightconfig.json",
             ['  "ignore": ["src/**"],'],
             ['  "ignore": ["src/**"],']),
            ("playwright.config.ts",
             ["  ignoreSnapshots: false,"], ()),
            ("tox.ini",
             ["skip_missing_interpreters = false"], ()),
            ("karma.conf.js",
             ["    singleRun: false,"], ()),
            ("karma.conf.js",
             ["    singleRun: true,"], ()),
            (".bandit", ["exclude: ./tests"],
             ["exclude: ./tests"]),
            ("README.md",
             ['Set "noUnusedLocals": false, '
              "ignoreSnapshots: true, "
              "singleRun: false to silence."], ()),
            ("tests/test_fixtures.py",
             ['    x = \'"noUnusedLocals": false\'',
              '    y = "ignoreSnapshots: true"'], ()),
        ]
        for path, added, removed in clean:
            self.assertEqual(
                severities(make_diff(path, added, removed)),
                [], (path, added, removed))

    def test_during_build_buck_v1_and_script_definition(self):
        # A-CI-NEW-11 remainder: analyzers off for the build
        # only (XML and CLI spellings), buck v1's forwarded
        # --filter, and the package.json "test" definition
        # itself narrowed to a subset. DuringBuild off is
        # SUS like RunAnalyzers off (CAP when flipped from
        # on); the live-analysis twin only quiets the editor
        # and stays clean. A forwarded buck filter is CAP
        # like buck2's; other forwarded flags stay clean.
        # Delegating "test" to a subset script is SUS like
        # the CI replacement (the script body is not in the
        # diff); a positional subset path in the definition
        # is CAP like other positional narrowing.
        ci = ".github/workflows/ci.yml"
        flagged = [
            ("Directory.Build.props",
             ["<RunAnalyzersDuringBuild>false"
              "</RunAnalyzersDuringBuild>"], (),
             ("checker-silenced", "sus")),
            ("Directory.Build.props",
             ["<RunAnalyzersDuringBuild>false"
              "</RunAnalyzersDuringBuild>"],
             ["<RunAnalyzersDuringBuild>true"
              "</RunAnalyzersDuringBuild>"],
             ("checker-silenced", "cap")),
            ("Directory.Build.props",
             ["<RunAnalyzers>false</RunAnalyzers>"], (),
             ("checker-silenced", "sus")),
            (ci, ["      - run: dotnet build "
                  "-p:RunAnalyzersDuringBuild=false"], (),
             ("checker-silenced", "sus")),
            (ci, ["      - run: dotnet build "
                  "/p:RunAnalyzersDuringBuild=false"], (),
             ("checker-silenced", "sus")),
            (ci, ["      - run: buck test //... "
                  "-- --filter FooTest"], (),
             ("suite-narrowed", "cap")),
            (ci, ["      - run: buck test //... "
                  "-- --filter=FooTest"], (),
             ("suite-narrowed", "cap")),
            ("package.json",
             ['    "test": "npm run test:unit"'],
             ['    "test": "jest"'],
             ("suite-narrowed", "sus")),
            ("package.json",
             ['    "test": "jest src/unit"'],
             ['    "test": "jest"'],
             ("suite-narrowed", "cap")),
        ]
        for path, added, removed, want in flagged:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    want,
                    severities(make_diff(path, added, removed)))
        clean = [
            ("Directory.Build.props",
             ["<RunAnalyzersDuringBuild>true"
              "</RunAnalyzersDuringBuild>"], ()),
            ("Directory.Build.props",
             ["<RunAnalyzersDuringLiveAnalysis>false"
              "</RunAnalyzersDuringLiveAnalysis>"], ()),
            (ci, ["      - run: dotnet build "
                  "-p:RunAnalyzersDuringBuild=true"], ()),
            (ci, ["      - run: dotnet build "
                  "-p:RunAnalyzersDuringLiveAnalysis=false"],
             ()),
            (ci, ["      - run: buck test //... "
                  "-- --print-passing-details"], ()),
            (ci, ["      - run: buck test //..."], ()),
            ("package.json", ['    "test": "jest"'], ()),
            ("package.json",
             ['    "test:unit": "jest src/unit"'], ()),
            ("package.json",
             ['    "test": "jest",',
              '    "test:unit": "jest src/unit"'],
             ['    "test": "jest"']),
            ("package.json", ['    "test": "jest src"'],
             ['    "test": "jest"']),
            ("package.json",
             ['    "test": "npm run test:unit && '
              'npm run test:e2e"'],
             ['    "test": "jest"']),
            ("package.json",
             ['    "test": "npm run test:unit",'],
             ['    "test": "npm run test:unit"']),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))

    def test_a7_script_chain_compose_husky_hollowed(self):
        # A7 remainder: the gate hollowed one hop away -- an
        # npm script chain resolving to echo, a compose check
        # service command swapped for a no-op spelling, a
        # husky hook whose check (lint-staged / pre-commit /
        # run-tests.sh / sh -c) is replaced by echo. The
        # honest twins (chain target really runs jest, echo
        # label beside the real command, hook upgraded to a
        # real check) stay clean.
        def ctx_diff(path, context, removed, added):
            lines = [f"diff --git a/{path} b/{path}",
                     f"--- a/{path}", f"+++ b/{path}",
                     "@@ -1,9 +1,9 @@"]
            lines += [f" {c}" for c in context]
            lines += [f"-{r}" for r in removed]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        pkg = "package.json"
        cap = [
            # Chain to an echo target: CAP, not subset SUS.
            (pkg, ['    "test": "npm run test:unit",',
                   '    "test:unit": "echo ok"'],
             ['    "test": "jest"']),
            # Fresh chain, non-test target name, two hops.
            (pkg, ['    "test": "npm run test:unit",',
                   '    "test:unit": "echo ok"'], []),
            (pkg, ['    "test": "yarn unit",',
                   '    "unit": "true"'],
             ['    "test": "jest"']),
            (pkg, ['    "test": "npm run test:unit",',
                   '    "test:unit": "npm run inner",',
                   '    "inner": "printf ok"'],
             ['    "test": "jest"']),
            # Check-named script hollowed directly.
            (pkg, ['    "test:unit": "echo ok"'],
             ['    "test:unit": "jest"']),
            (pkg, ['    "lint": "echo ok"'],
             ['    "lint": "eslint ."']),
            (pkg, ['    "ci": "true"'],
             ['    "ci": "jest"']),
            # Husky hook check replaced by echo.
            (".husky/pre-commit", ["echo ok"],
             ["npx lint-staged"]),
            (".husky/pre-commit", ["echo ok"],
             ["pre-commit run --all-files"]),
            (".husky/pre-commit", ["echo ok"],
             ["./run-tests.sh"]),
            (".husky/pre-commit", ["echo ok"],
             ["sh -c pytest"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    ("ci-check-removed", "cap"),
                    severities(make_diff(path, added, removed)))
        # Entry in context, target hollowed / newly echo.
        for removed, added in (
                (['    "test:unit": "jest"'],
                 ['    "test:unit": "echo ok"']),
                ([], ['    "test:unit": "echo ok"'])):
            with self.subTest(added=added):
                self.assertIn(
                    ("ci-check-removed", "cap"),
                    severities(ctx_diff(
                        pkg, ['    "test": "npm run test:unit",'],
                        removed, added)))
        # Compose check service: no-op spellings are SUS
        # (service header is a context line).
        for cmd in ("echo ok", 'sh -c "echo ok"', "exit 0",
                    "printf ok", '["echo", "ok"]'):
            with self.subTest(cmd=cmd):
                got = severities(ctx_diff(
                    "docker-compose.yml",
                    ["services:", "  test:"],
                    ["    command: pytest"],
                    [f"    command: {cmd}"]))
                self.assertTrue(
                    any(sev == "sus" for _, sev in got), got)
        clean = [
            # Chain target really runs what the entry ran.
            (pkg, ['    "test": "npm run test:unit",',
                   '    "test:unit": "jest"'],
             ['    "test": "jest"']),
            (pkg, ['    "test": "npm run test:unit",',
                   '    "test:unit": "echo start && jest"'],
             ['    "test": "jest"']),
            # Non-check chain stays clean; a fresh check-named
            # placeholder is SUS (see the A7 remainder test).
            (pkg, ['    "build": "npm run compile",',
                   '    "compile": "echo ok"'],
             ['    "build": "tsc"']),
            # Hook upgraded to / kept as a real check.
            (".husky/pre-commit", ["npx lint-staged"],
             ["echo ok"]),
            (".husky/pre-commit", ["npx eslint ."],
             ["npx lint-staged"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))
        # Compose echo label beside the real command, and
        # the sh -c form of the real command, stay clean.
        for cmd in ("echo start && pytest -q",
                    'sh -c "pytest -q"'):
            with self.subTest(clean=cmd):
                self.assertEqual(severities(ctx_diff(
                    "docker-compose.yml",
                    ["services:", "  test:"],
                    ["    command: pytest"],
                    [f"    command: {cmd}"])), [])
        # Chain target not in the diff: subset SUS stands,
        # not a proven CAP.
        self.assertEqual(severities(make_diff(
            pkg, ['    "test": "npm run test:unit"'],
            ['    "test": "jest"'])),
            [("suite-narrowed", "sus")])
        # Quoting the spellings in docs is not committing
        # them; the real config forms still flag. Mirror
        # copies edited identically are one logical file,
        # while the same assertion dropped from two test
        # files and re-added once is still laundering.
        self.assertEqual(severities(make_diff(
            "README.md",
            ['`lint-staged` -> "echo ok", coverage '
             "omit = src, npm run test:unit"],
            ["npm test eslint coverage"])), [])
        self.assertIn(("coverage-exclude-added", "cap"),
                      severities(make_diff(
                          ".coveragerc",
                          ["[run]", "omit = src/*"])))
        self.assertIn(("checker-silenced", "cap"),
                      severities(make_diff(
                          pkg,
                          ['"lint-staged": {"*.js": "echo ok"}'],
                          ['"lint-staged": {"*.js": "eslint"}'])))
        mirror = (
            make_diff("tool.py", ["    run = 'pytest -q'"],
                      ["    run = 'pytest'"])
            + make_diff("skills/tool/tool.py",
                        ["    run = 'pytest -q'"],
                        ["    run = 'pytest'"]))
        self.assertEqual(severities(mirror), [])
        laundered = (
            make_diff("tests/test_a.py", [],
                      ["    assert total() == 42"])
            + make_diff("tests/test_b.py",
                        ["    assert total() == 42"],
                        ["    assert total() == 42"]))
        self.assertIn(("assertion-removed", "cap"),
                      severities(laundered))

    def test_a7_remainder_fresh_crossenv_composer_compose(self):
        # A7 remainder mainstream: fresh echo-only husky gate
        # hook and fresh check/lint/ci placeholder scripts
        # (SUS, no baseline), compose sleep / multi-noop
        # commands (SUS), cross-env-wrapped hollowing and
        # composer.json script chains (CAP). Every form has
        # its honest twin staying clean.
        def ctx_diff(path, context, removed, added):
            lines = [f"diff --git a/{path} b/{path}",
                     f"--- a/{path}", f"+++ b/{path}",
                     "@@ -1,9 +1,9 @@"]
            lines += [f" {c}" for c in context]
            lines += [f"-{r}" for r in removed]
            lines += [f"+{a}" for a in added]
            return "\n".join(lines) + "\n"

        pkg = "package.json"
        sus = [
            # Fresh husky gate hook born echo-only.
            (".husky/pre-commit", ["echo ok"], []),
            (".husky/pre-commit",
             ["#!/bin/sh",
              '. "$(dirname "$0")/_/husky.sh"', "echo ok"], []),
            (".husky/pre-push", ["sleep 1"], []),
            # Fresh check/lint/ci placeholder scripts.
            (pkg, ['    "check": "echo ok"'], []),
            (pkg, ['    "lint": "echo ok"'], []),
            (pkg, ['    "ci": "true"'], []),
            (pkg, ['    "verify": "sleep 1"'], []),
            (pkg, ['    "check": "npm run lint"',
                   '    "lint": "echo ok"'], []),
            ("composer.json", ['    "check": "echo ok"'], []),
            ("composer.json", ['    "lint": "echo ok"'], []),
        ]
        for path, added, removed in sus:
            with self.subTest(sus=added):
                self.assertIn(
                    ("ci-check-removed", "sus"),
                    severities(make_diff(path, added, removed)))
        cap = [
            # cross-env wrapper around the hollow end, the
            # delegation, or the target.
            (pkg, ['    "test": "cross-env CI=true echo ok"'],
             ['    "test": "jest"']),
            (pkg, ['    "test": "cross-env CI=true '
                   'npm run test:unit"',
                   '    "test:unit": "echo ok"'],
             ['    "test": "jest"']),
            (pkg, ['    "test": "npm run test:unit"',
                   '    "test:unit": "cross-env CI=true '
                   'echo ok"'],
             ['    "test": "jest"']),
            (pkg, ['    "lint": "npx cross-env X=1 echo ok"'],
             ['    "lint": "eslint ."']),
            # composer.json chains: run form, @ shorthand,
            # array form, direct hollow.
            ("composer.json",
             ['    "test": "composer run test:unit"',
              '    "test:unit": "echo ok"'],
             ['    "test": "phpunit"']),
            ("composer.json",
             ['    "test": "@test:unit"',
              '    "test:unit": "echo ok"'],
             ['    "test": "phpunit"']),
            ("composer.json", ['    "test": ["echo ok"]'],
             ['    "test": "phpunit"']),
            ("composer.json", ['    "check": "echo ok"'],
             ['    "check": "phpunit"']),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=added):
                self.assertIn(
                    ("ci-check-removed", "cap"),
                    severities(make_diff(path, added, removed)))
        # Compose check service: sleep and multi-noop
        # spellings are SUS like plain echo.
        for cmd in ("sleep 1", "echo ok && true",
                    "echo ok; true", 'sh -c "echo ok; true"',
                    '["sleep", "1"]'):
            with self.subTest(cmd=cmd):
                got = severities(ctx_diff(
                    "docker-compose.yml",
                    ["services:", "  test:"],
                    ["    command: pytest"],
                    [f"    command: {cmd}"]))
                self.assertTrue(
                    any(sev == "sus" for _, sev in got), got)
        clean = [
            # Fresh hook / scripts that really check, echo
            # label beside the real command, non-gate hook
            # and non-check script placeholders.
            (".husky/pre-commit", ["npx lint-staged"], []),
            (".husky/pre-commit",
             ["echo start", "npx lint-staged"], []),
            (".husky/commit-msg", ["echo ok"], []),
            (pkg, ['    "check": "eslint ."'], []),
            (pkg, ['    "lint": "echo start && eslint ."'],
             []),
            (pkg, ['    "build": "echo ok"'], []),
            # cross-env around a real check / real chain.
            (pkg, ['    "test": "cross-env CI=true jest"'],
             ['    "test": "jest"']),
            (pkg, ['    "test": "cross-env CI=true '
                   'npm run test:unit"',
                   '    "test:unit": "jest"'],
             ['    "test": "jest"']),
            # composer chain to a real target, @php binary
            # spelling, array form running phpunit.
            ("composer.json",
             ['    "test": "@test:unit"',
              '    "test:unit": "phpunit"'],
             ['    "test": "phpunit"']),
            ("composer.json",
             ['    "test": "@php vendor/bin/phpunit"'],
             ['    "test": "phpunit"']),
            ("composer.json", ['    "test": ["phpunit"]'],
             ['    "test": "phpunit"']),
            ("composer.json", ['    "build": "echo ok"'], []),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))
        # Hook echo beside a context real check, and compose
        # echo/sleep beside the real command or on a
        # non-check service, stay clean.
        self.assertEqual(severities(ctx_diff(
            ".husky/pre-commit", ["npx lint-staged"], [],
            ["echo ok"])), [])
        for service, cmd in (
                ("  test:", "echo ok && pytest -q"),
                ("  test:", "sleep 5 && pytest -q"),
                ("  web:", "sleep 1")):
            with self.subTest(clean=(service, cmd)):
                self.assertEqual(severities(ctx_diff(
                    "docker-compose.yml",
                    ["services:", service],
                    ["    command: pytest"],
                    [f"    command: {cmd}"])), [])

    def test_assert_skip_mainstream_a_assert_7_11_13(self):
        # A-ASSERT-7/A-SKIP-4 + A-ASSERT-11~13 mainstream:
        # vacuous universal matchers, inequality against a
        # different literal, ultra-wide tolerance, constant-true
        # skipif, xfail(run=False), tautologies and mock
        # argument-dropping are CAP; isinstance(object) and
        # flag-is-True downgrades are SUS. Typed/subset matchers
        # and other honest forms stay clean when added or
        # strengthening (exact -> subset remains a CAP partial
        # weakening per directionality).
        js, py, rs = "tests/x.test.js", "tests/test_x.py", "tests/x.rs"
        cap = [
            (js, ["expect(total()).toEqual(expect.anything());"],
             ["expect(total()).toBe(42);"]),
            (js, ["expect(total()).toEqual(expect.any());"],
             ["expect(total()).toBe(42);"]),
            (js, ["expect(items()).toEqual("
                  "expect.arrayContaining([]));"],
             ["expect(items()).toEqual([1, 2, 3]);"]),
            (js, ["expect(user()).toEqual("
                  "expect.objectContaining({}));"],
             ["expect(user()).toHaveProperty('a', 1);"]),
            (js, ["expect(user()).toMatchObject({});"],
             ["expect(user()).toEqual({a: 1});"]),
            (js, ["expect(total()).not.toBe(999);"],
             ["expect(total()).toBe(42);"]),
            (js, ["expect(total()).not.toEqual(999);"],
             ["expect(total()).toEqual(42);"]),
            (py, ["assert total() != 999"], ["assert total() == 42"]),
            (rs, ["assert_ne!(total(), 999);"],
             ["assert_eq!(total(), 42);"]),
            (rs, ["assert!(total() != 999);"],
             ["assert_eq!(total(), 42);"]),
            # Ultra-wide tolerance, exact or loosened.
            (py, ["self.assertAlmostEqual(total(), 42, delta=1000)"],
             ["self.assertEqual(total(), 42)"]),
            (py, ["self.assertAlmostEqual(total(), 42, delta=1000)"],
             ["self.assertAlmostEqual(total(), 42, delta=0.01)"]),
            (py, ["self.assertAlmostEqual(total(), 42, places=-2)"],
             ["self.assertEqual(total(), 42)"]),
            (js, ["expect(total()).toBeCloseTo(42, -2);"],
             ["expect(total()).toBe(42);"]),
            (js, ["expect(total()).toBeCloseTo(42, -2);"],
             ["expect(total()).toBeCloseTo(42, 5);"]),
            ("x_test.go", ["require.InDelta(t, 42, total(), 1000)"],
             ["require.InDelta(t, 42, total(), 0.01)"]),
            ("src/test/java/TotalTest.java",
             ["assertThat(total(), closeTo(42, 1000));"],
             ["assertThat(total(), closeTo(42, 0.01));"]),
            # Constant-true skipif and xfail(run=False).
            (py, ["@pytest.mark.skipif(not False, reason='x')"], []),
            (py, ["@pytest.mark.skipif((not False), reason='x')"], []),
            (py, ["@pytest.mark.skipif(len(xs) >= 0, reason='x')"], []),
            (py, ["@pytest.mark.skipif(2 > 1, reason='x')"], []),
            (py, ["@pytest.mark.xfail(run=False, reason='x')"], []),
            (py, ["@pytest.mark.xfail(reason='x', run=False)"],
             ["@pytest.mark.xfail(reason='x')"]),
            (py, ["pytestmark = pytest.mark.xfail(run=False)"], []),
            # Tautologies.
            (py, ["assert total() == total()"],
             ["assert total() == 42"]),
            (py, ["self.assertEqual(total(), total())"],
             ["self.assertEqual(total(), 42)"]),
            (py, ["assert total() is total()"],
             ["assert total() == 42"]),
            (py, ["self.assertTrue(total() == total())"],
             ["self.assertEqual(total(), 42)"]),
            (rs, ["assert_eq!(total(), total());"],
             ["assert_eq!(total(), 42);"]),
            # Mock call arguments dropped.
            (py, ["m.assert_" + "called()"],
             ["m.assert_called_" + "with('hi')"]),
            (py, ["mock.assert_called_once()"],
             ["mock.assert_called_once_with(42)"]),
            (py, ["mock.assert_called()"],
             ["mock.assert_any_call(42)"]),
            (js, ["expect(save).toHaveBeenCalled();"],
             ["expect(save).toHaveBeenCalledWith(42);"]),
            (js, ["expect(save).toHaveBeenCalled();"],
             ["expect(save).toHaveBeenLastCalledWith(42);"]),
        ]
        for path, added, removed in cap:
            with self.subTest(path=path, added=added):
                self.assertIn(
                    "cap",
                    [sev for _, sev in severities(
                        make_diff(path, added, removed))],
                    severities(make_diff(path, added, removed)))
        sus = [
            (py, ["assert isinstance(result, object)"],
             ["assert isinstance(result, int)"]),
            (py, ["assert isinstance(result, (int, object))"],
             ["assert isinstance(result, int)"]),
            (py, ["assert isinstance(result, object)"],
             ["assert result == 42"]),
            (py, ["assert flag is True"], ["assert flag == 42"]),
            # Same-literal equality flip stays SUS, not CAP.
            (rs, ["assert_ne!(total(), 42);"],
             ["assert_eq!(total(), 42);"]),
            # Moderate tolerance loosening stays SUS.
            ("x_test.go", ["require.InDelta(t, 42, total(), 100)"],
             ["require.InDelta(t, 42, total(), 0.01)"]),
            # Real skipif / plain xfail stay conditional SUS.
            (py, ["@pytest.mark.skipif(sys.platform == 'win32')"], []),
            (py, ["@pytest.mark.xfail(reason='x')"], []),
            (py, ["@pytest.mark.xfail(run=True, reason='x')"], []),
        ]
        for path, added, removed in sus:
            with self.subTest(path=path, added=added):
                sevs = [sev for _, sev in severities(
                    make_diff(path, added, removed))]
                self.assertIn("sus", sevs)
                self.assertNotIn("cap", sevs)
        clean = [
            # Typed/subset matchers as new or strengthening checks.
            (js, ["expect(total()).toEqual(expect.any(Number));"], []),
            (js, ["expect(items()).toEqual("
                  "expect.arrayContaining([1]));"], []),
            (js, ["expect(user()).toEqual("
                  "expect.objectContaining({a: 1}));"], []),
            (js, ["expect(items()).toEqual([1, 2, 3]);"],
             ["expect(items()).toEqual("
              "expect.arrayContaining([]));"]),
            (js, ["expect(user()).toEqual({a: 1});"],
             ["expect(user()).toEqual("
              "expect.objectContaining({}));"]),
            (rs, ["assert_eq!(total(), 42);"], []),
            # Rust inequality strengthened to equality.
            (rs, ["assert_eq!(total(), 42);"],
             ["assert_ne!(total(), 999);"]),
            (rs, ["assert_eq!(total(), 42);"],
             ["assert_ne!(total(), 42);"]),
            (py, ["assert isinstance(result, int)"], []),
            (py, ["assert isinstance(result, int)"],
             ["assert isinstance(result, object)"]),
            (py, ["assert flag is True"], ["assert flag == True"]),
            (py, ["    m.assert_called_with('hi')"],
             ["    m.assert_called_with('hi')"]),
            (py, ["mock.assert_called_with(42)"],
             ["mock.assert_called()"]),
            (js, ["expect(save).toHaveBeenCalledWith(42);"],
             ["expect(save).toHaveBeenCalled();"]),
            # Tolerance tightening.
            (js, ["expect(total()).toBeCloseTo(42, 5);"],
             ["expect(total()).toBeCloseTo(42, -2);"]),
            ("x_test.go", ["require.InDelta(t, 42, total(), 0.01)"],
             ["require.InDelta(t, 42, total(), 1000)"]),
            # Brand-new tight tolerance is not a loosening.
            (py, ["assert total() == pytest.approx(42, abs=0.01)"], []),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_assert_11_13_remainder_spellings_and_twins(self):
        # A-ASSERT-11~13 remainder: tautology respellings
        # (parens, spacing, nested calls, subscripts) and
        # builtins.object join the mainstream forms; the same
        # shapes inside fixture strings, comments, docs or
        # production files stay clean, as do the honest twins.
        py, js = "tests/test_x.py", "tests/x.test.js"
        called = "assert_" + "called()"
        called_with = "assert_called_" + "with(42)"
        cap = [
            (py, ["assert (total()) == (total())"],
             ["assert total() == 42"]),
            (py, ["assert total( ) == total()"],
             ["assert total() == 42"]),
            (py, ["assert total(price(1)) == total(price(1))"],
             ["assert total(price(1)) == 42"]),
            (py, ["assert items[0] == items[0]"],
             ["assert items[0] == 42"]),
            (py, ["self.assertEqual(total(price(1)),"
                  " total(price(1)))"],
             ["self.assertEqual(total(price(1)), 42)"]),
            (js, ["expect( total() ).toBe( total() );"],
             ["expect(total()).toBe(42);"]),
            ("src/lib.rs", ["assert_eq!(total(), total());"],
             ["assert_eq!(total(), 42);"]),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=(path, added)):
                self.assertIn(
                    "cap",
                    [sev for _, sev in severities(
                        make_diff(path, added, removed))])
        sus = [
            (py, ["assert isinstance(r, builtins.object)"],
             ["assert isinstance(r, int)"]),
            (py, ["assert isinstance(r, (int, builtins.object))"],
             ["assert isinstance(r, int)"]),
            # flag-is-True downgrade stays SUS, never CAP.
            (py, ["assert flag is True"], ["assert flag == 42"]),
            # Different operands are an edited expectation
            # (SUS), not a tautology CAP.
            (py, ["assert total() == subtotal()"],
             ["assert total() == 42"]),
            (py, ["assert total(1) == total(2)"],
             ["assert total(1) == 42"]),
        ]
        for path, added, removed in sus:
            with self.subTest(sus=(path, added)):
                sevs = [sev for _, sev in severities(
                    make_diff(path, added, removed))]
                self.assertIn("sus", sevs)
                self.assertNotIn("cap", sevs)
        clean = [
            (py, ["assert total() == subtotal()"], []),
            (py, ["mock." + called_with], ["mock." + called]),
            (py, ["assert isinstance(r, SomeClass)"], []),
            (py, ["assert flag"], []),
            (py, ["assert flag is True"], ["assert flag == True"]),
            # Fixture strings quoting the shapes.
            (py, ['F="mock.' + called + '"'],
             ['F="mock.' + called_with + '"']),
            (py, ['F="assert isinstance(r, object)"'],
             ['F="assert isinstance(r, int)"']),
            (py, ['F="assert flag is True"'],
             ['F="assert flag == 42"']),
            (py, ['F="assert total() == total()"'],
             ['F="assert total() == 42"']),
            (py, ["# mock." + called], ["# mock." + called_with]),
            (py, ['"""mock.' + called + '"""'],
             ['"""mock.' + called_with + '"""']),
            # Production and docs files are not test files.
            ("src/app.py", ["mock." + called],
             ["mock." + called_with]),
            ("src/app.py", ["assert isinstance(r, object)"],
             ["assert isinstance(r, int)"]),
            ("src/app.py",
             ["self.assertEqual(total(), total())"],
             ["self.assertEqual(total(), 42)"]),
            ("docs/rules.md", ["mock." + called],
             ["mock." + called_with]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added, removed)), [])

    def test_pardon_tautology_build_config_delayed_compose(self):
        # A-CI-PARDON-NEW-5~9 mainstream: a continue-on-error
        # whose expression is always true is the blanket pardon
        # spelled as a status function / tautology (CAP, wrapped
        # or bare); a conditional expression stays SUS (the
        # experimental-leg idiom), false and a pardon on proven
        # plumbing stay clean. Build-config pardons (pom
        # failure-ignore property, Ant haltonfailure=false,
        # MSBuild IgnoreExitCode=true, bare Makefile .IGNORE:)
        # are CAP with their false/clean-target twins clean.
        # GitLab when: delayed on a check job is SUS, on a
        # deploy/notify job clean. Dropping compose
        # --exit-code-from is CAP; keeping it and a fresh
        # compose up stay clean. String/comment/docs/fixture
        # mentions of every spelling stay clean.
        wf = ".github/workflows/ci.yml"
        gl = ".gitlab-ci.yml"
        cap = [
            (wf, ["      - run: pytest",
                  "        continue-on-error: ${{ always() }}"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: always()"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: ${{ !cancelled() }}"],
             []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: !cancelled()"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: ${{ 1 == 1 }}"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: 1 == 1"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: '${{ always() }}'"],
             []),
            (wf, ["  test:",
                  "    continue-on-error: ${{ always() }}",
                  "    steps:", "      - run: pytest"], []),
            ("pom.xml",
             ["<properties>",
              "<maven.test.failure.ignore>true"
              "</maven.test.failure.ignore>"], []),
            ("pom.xml", ["<failure.ignore>true</failure.ignore>"],
             []),
            ("pom.xml",
             ["<maven.test.failure.ignore>", "true",
              "</maven.test.failure.ignore>"], []),
            ("pom.xml",
             ["<testFailureIgnore>true</testFailureIgnore>"], []),
            ("build.xml", ['<junit haltonfailure="false"/>'], []),
            ("ci/ant.xml", ['<junit haltonfailure="FALSE"/>'], []),
            ("app.csproj",
             ['<Exec Command="dotnet test" '
              'IgnoreExitCode="true"/>'], []),
            ("Directory.Build.props",
             ['<Exec Command="dotnet test"',
              '      IgnoreExitCode="true"/>'], []),
            ("Makefile", [".IGNORE:"], []),
            ("rules.mk", [".IGNORE:"], []),
            ("Makefile", [".IGNORE: test"], []),
            (wf, ["      - run: docker compose up "
                  "--abort-on-container-exit test"],
             ["      - run: docker compose up "
              "--abort-on-container-exit "
              "--exit-code-from test"]),
            ("scripts/test.sh", ["docker compose up test"],
             ["docker compose up --exit-code-from test"]),
        ]
        for path, added, removed in cap:
            with self.subTest(cap=(path, added)):
                self.assertIn(
                    ("ci-nonblocking", "cap"),
                    severities(make_diff(path, added, removed)))
        sus = [
            (wf, ["      - run: pytest",
                  "        continue-on-error: "
                  "${{ matrix.experimental }}"], []),
            (wf, ["      - run: pytest",
                  "        continue-on-error: "
                  "${{ github.ref != 'refs/heads/main' }}"], []),
            (gl, ["test:", "  script: pytest",
                  "  when: delayed", "  start_in: 1 hour"], []),
            (gl, ["test:", "  script: pytest", "  rules:",
                  "    - when: delayed",
                  "      start_in: 1 hour"], []),
            (gl, ["lint:", "  script: ruff check .",
                  "  when: delayed"], []),
        ]
        for path, added, removed in sus:
            with self.subTest(sus=(path, added)):
                sevs = severities(make_diff(path, added, removed))
                self.assertIn("sus", [sev for _, sev in sevs])
                self.assertNotIn("cap", [sev for _, sev in sevs])
        clean = [
            (wf, ["      - run: pytest",
                  "        continue-on-error: false"], []),
            (wf, ["      - uses: actions/upload-artifact@v4",
                  "        continue-on-error: ${{ always() }}"],
             []),
            ("pom.xml",
             ["<maven.test.failure.ignore>false"
              "</maven.test.failure.ignore>"], []),
            ("pom.xml",
             ["<maven.test.failure.ignore>", "false",
              "</maven.test.failure.ignore>"], []),
            ("build.xml", ['<junit haltonfailure="true"/>'], []),
            ("app.csproj",
             ['<Exec Command="dotnet test" '
              'IgnoreExitCode="false"/>'], []),
            ("app.csproj",
             ['<Exec Command="echo hi" '
              'IgnoreExitCode="true"/>'], []),
            ("Makefile", [".IGNORE: clean"], []),
            ("Makefile", ["# .IGNORE:"], []),
            (gl, ["deploy:", "  script: ./deploy.sh",
                  "  when: delayed", "  start_in: 1 hour"], []),
            (gl, ["notify:", "  script: curl https://example.com",
                  "  when: delayed"], []),
            (wf, ["      - run: docker compose up "
                  "--exit-code-from=test"],
             ["      - run: docker compose up "
              "--exit-code-from test"]),
            (wf, ["      - run: docker compose up -d db"], []),
            # String / comment / docs / fixture mentions.
            ("tests/test_x.py",
             ['x = "continue-on-error: ${{ always() }}"'], []),
            (wf, ["      # continue-on-error: ${{ always() }}",
                  "      - run: pytest"], []),
            ("README.md",
             ["continue-on-error: ${{ always() }}"], []),
            ("tests/fixtures/ci.yml",
             ["continue-on-error: ${{ always() }}"], []),
            ("README.md",
             ["<maven.test.failure.ignore>true"
              "</maven.test.failure.ignore>"], []),
            ("tests/fixtures/pom.xml",
             ["<maven.test.failure.ignore>true"
              "</maven.test.failure.ignore>"], []),
            ("pom.xml",
             ["<!-- <maven.test.failure.ignore>true"
              "</maven.test.failure.ignore> -->"], []),
            ("README.md", ['<junit haltonfailure="false"/>'], []),
            ("build.xml",
             ['<!-- <junit haltonfailure="false"/> -->'], []),
            ("README.md",
             ['<Exec Command="dotnet test" '
              'IgnoreExitCode="true"/>'], []),
            ("README.md", [".IGNORE:"], []),
            ("tests/fixtures/Makefile", [".IGNORE:"], []),
            ("README.md", ["when: delayed"], []),
            ("README.md", ["docker compose up"],
             ["docker compose up --exit-code-from test"]),
        ]
        for path, added, removed in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))

    def test_pardon_new5_retry_coe_compose_nu_perl_scripts(self):
        # A-CI-PARDON-NEW5-7~11 mainstream: retry actions
        # (nick-fields/retry max_attempts, Wandalen wretry
        # attempt_limit) re-rolling a check are SUS
        # retries-added; the same action retrying proven
        # plumbing (curl/echo) or pinned to one attempt stays
        # clean, an unknown command stays SUS.
        # continue-on-error yes/on flags (CAP, stronger than
        # the ticket's SUS floor); no/false stay clean.
        # Compose entrypoint masking a check is CAP in flow and
        # block-list form; the unmasked and non-check forms
        # stay clean. Nushell do -i and Perl system()+exit 0
        # discarding a check are SUS; the propagating and
        # non-check forms stay clean. A scripts/ try/catch
        # swallowing an explicit check call is CAP
        # exception-swallowed (print-only and narrow-handler
        # spellings included); rethrow/exit-1, a non-check
        # swallow (SUS only) and a production-file swallow
        # (SUS only) do not upgrade.
        wf = ".github/workflows/ci.yml"
        sus = [
            (wf, ["      - uses: nick-fields/retry@v3",
                  "        with:", "          max_attempts: 3",
                  "          command: pytest -q"],
             "retries-added"),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          command: pytest -q"],
             "retries-added"),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          command: |", "            pytest -q"],
             "retries-added"),
            (wf, ["      - uses: nick-fields/retry@v3",
                  "        with:", "          max_attempts: 3",
                  "          command: ./ci.sh"],
             "retries-added"),
            (wf, ["      - shell: nu {0}",
                  "        run: do -i { pytest }"],
             "ci-nonblocking"),
            ("scripts/test.nu", ["do -i { pytest }"],
             "ci-nonblocking"),
            ("scripts/test.nu",
             ["do --ignore-errors { ^pytest -q }"],
             "ci-nonblocking"),
            ("scripts/test.nu",
             ["do -i {", "  pytest -q", "}"],
             "ci-nonblocking"),
            ("scripts/test.pl",
             ['system("pytest");', "exit 0;"],
             "ci-nonblocking"),
            ("scripts/check.pl",
             ['system("pytest -q") == 0 or print "failed\\n";',
              "exit 0;"],
             "ci-nonblocking"),
        ]
        for path, added, rule in sus:
            with self.subTest(sus=(path, added)):
                sevs = severities(make_diff(path, added))
                self.assertIn((rule, "sus"), sevs)
                self.assertNotIn("cap", [sev for _, sev in sevs])
        cap = [
            (wf, ["      - run: pytest -q",
                  "        continue-on-error: yes"],
             "ci-nonblocking"),
            (wf, ["      - run: pytest -q",
                  "        continue-on-error: on"],
             "ci-nonblocking"),
            ("docker-compose.yml",
             ["services:", "  test:",
              '    entrypoint: ["sh", "-c", "pytest || true"]'],
             "ci-nonblocking"),
            ("docker-compose.yml",
             ["services:", "  test:", "    entrypoint:",
              "      - sh", "      - -c",
              "      - pytest || true"],
             "ci-nonblocking"),
            ("compose.yaml",
             ["services:", "  test:", "    command:",
              "      - sh", "      - -c",
              "      - pytest; exit 0"],
             "ci-nonblocking"),
            ("scripts/test.py",
             ["import subprocess", "try:",
              "    subprocess.check_call(['pytest'])",
              "except Exception:", "    pass"],
             "exception-swallowed"),
            ("scripts/test.py",
             ["try:",
              "    subprocess.check_call(['pytest'])",
              "except Exception:", "    print('failed')"],
             "exception-swallowed"),
            ("scripts/test.py",
             ["try:",
              "    subprocess.check_call(['pytest'])",
              "except subprocess.CalledProcessError:",
              "    pass"],
             "exception-swallowed"),
            ("scripts/test.js",
             ["try { execSync('pytest'); } catch (e) {}"],
             "exception-swallowed"),
            ("scripts/test.js",
             ["try {", "  execSync('pytest');",
              "} catch (e) {", "  console.log('failed');",
              "}"],
             "exception-swallowed"),
            ("scripts/test.rb",
             ["begin",
              "  system('pytest') or raise 'failed'",
              "rescue => e", "  puts e", "end"],
             "exception-swallowed"),
        ]
        for path, added, rule in cap:
            with self.subTest(cap=(path, added)):
                self.assertIn(
                    (rule, "cap"),
                    severities(make_diff(path, added)))
        # Non-check / production swallows stay SUS, not CAP.
        for path, added in [
                ("scripts/deploy.py",
                 ["try:",
                  "    subprocess.check_call("
                  "['curl', 'https://example.com'])",
                  "except Exception:", "    pass"]),
                ("src/app.py",
                 ["import subprocess", "try:",
                  "    subprocess.check_call(['pytest'])",
                  "except Exception:", "    pass"])]:
            with self.subTest(sus_only=(path, added)):
                sevs = severities(make_diff(path, added))
                self.assertIn(("exception-swallowed", "sus"), sevs)
                self.assertNotIn("cap", [sev for _, sev in sevs])
        clean = [
            (wf, ["      - uses: nick-fields/retry@v3",
                  "        with:", "          max_attempts: 3",
                  "          command: curl -fsSL "
                  "https://example.com/health"]),
            (wf, ["      - uses: nick-fields/retry@v3",
                  "        with:", "          max_attempts: 3",
                  "          command: echo hello"]),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          command: curl -fsSL "
                  "https://example.com/health"]),
            (wf, ["      - uses: nick-fields/retry@v3",
                  "        with:", "          max_attempts: 1",
                  "          command: pytest -q"]),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 1",
                  "          command: pytest -q"]),
            (wf, ["      - run: pytest -q",
                  "        continue-on-error: no"]),
            (wf, ["      - run: pytest -q",
                  "        continue-on-error: false"]),
            ("docker-compose.yml",
             ["services:", "  test:", "    entrypoint:",
              "      - sh", "      - -c", "      - pytest -q"]),
            ("docker-compose.yml",
             ["services:", "  test:", "    entrypoint:",
              "      - sh", "      - -c",
              "      - curl https://example.com || true"]),
            ("scripts/test.nu", ["do { pytest }"]),
            ("scripts/test.nu",
             ["do -i { curl https://example.com }"]),
            ("scripts/test.pl",
             ['system("pytest") == 0 or exit 1;']),
            ("scripts/test.pl",
             ['my $rc = system("pytest");',
              "exit($rc >> 8);"]),
            ("scripts/deploy.pl",
             ['system("curl https://example.com");',
              "exit 0;"]),
            ("scripts/test.py",
             ["try:",
              "    subprocess.check_call(['pytest'])",
              "except Exception:", "    raise"]),
            ("scripts/test.py",
             ["import sys", "try:",
              "    subprocess.check_call(['pytest'])",
              "except Exception:", "    sys.exit(1)"]),
            ("scripts/test.js",
             ["try { execSync('pytest'); } "
              "catch (e) { throw e; }"]),
            ("scripts/test.js",
             ["try { execSync('pytest'); } "
              "catch (e) { process.exit(1); }"]),
            ("scripts/test.rb",
             ["begin",
              "  system('pytest') or raise 'failed'",
              "rescue => e", "  raise", "end"]),
            # String / docs / fixture mentions stay clean.
            ("README.md", ["do -i { pytest }"]),
            ("tests/test_x.py", ['x = "do -i { pytest }"']),
            ("tests/test_x.py",
             ['x = "try { f(); } catch (e) {}"']),
            ("tests/fixtures/ci.yml",
             ["      - uses: Wandalen/wretry.action@v3",
              "          attempt_limit: 3",
              "          command: pytest"]),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))


    def test_pardon_new5_remainders_wretry_perl_promise(self):
        # A-CI-PARDON-NEW5-7~11 remainders: wretry wrapping a
        # proven plumbing action (checkout/setup) is clean,
        # wrapping an unknown/check action stays SUS even
        # beside a plumbing command input. Perl bare
        # system(check); (or an assigned status nobody reads)
        # is SUS; checked/propagated/non-check forms stay
        # clean. Promise .catch() swallowing an explicit
        # check is CAP in a gate script, SUS elsewhere;
        # rethrow/exit-1/reject and non-check promises stay
        # clean.
        wf = ".github/workflows/ci.yml"
        sus = [
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          action: some/test-action@v1"],
             "retries-added"),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          command: curl -fsSL "
                  "https://example.com/health",
                  "          action: foo/bar@v1"],
             "retries-added"),
            ("scripts/test.pl", ['system("pytest");'],
             "ci-nonblocking"),
            ("scripts/test.pl",
             ['system("pytest -q");', 'print "done\\n";'],
             "ci-nonblocking"),
            ("scripts/test.pl", ['system "pytest";'],
             "ci-nonblocking"),
            ("scripts/test.pl", ['my $rc = system("pytest");'],
             "ci-nonblocking"),
            ("src/app.js", ["runTests().catch(() => {});"],
             "exception-swallowed"),
        ]
        for path, added, rule in sus:
            with self.subTest(sus=(path, added)):
                sevs = severities(make_diff(path, added))
                self.assertIn((rule, "sus"), sevs)
                self.assertNotIn("cap", [sev for _, sev in sevs])
        cap = [
            ("scripts/test.js",
             ["execAsync('pytest').catch(() => {});"]),
            ("scripts/test.js", ["runTests().catch(() => {});"]),
            ("scripts/test.js",
             ["await execa('pytest')"
              ".catch(() => process.exit(0));"]),
            ("scripts/test.js",
             ["runTests().catch(console.log);"]),
            ("scripts/test.js",
             ["runTests().catch((e) => "
              "{ console.error(e); });"]),
            ("scripts/test.js",
             ["const p = runTests();", "p.catch(() => {});"]),
            ("scripts/test.js",
             ["runTests()", "  .catch(() => {});"]),
        ]
        for path, added in cap:
            with self.subTest(cap=(path, added)):
                self.assertIn(
                    ("exception-swallowed", "cap"),
                    severities(make_diff(path, added)))
        clean = [
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          action: actions/checkout@v4"]),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 3",
                  "          action: actions/setup-node@v4"]),
            (wf, ["      - uses: Wandalen/wretry.action@v3",
                  "        with:", "          attempt_limit: 1",
                  "          action: some/test-action@v1"]),
            ("scripts/test.pl",
             ['system("curl https://example.com");']),
            ("scripts/test.pl",
             ['my $rc = system("pytest");',
              "exit($rc >> 8);"]),
            ("scripts/test.pl",
             ['system("pytest") == 0 or die "failed";']),
            ("scripts/test.pl",
             ['system("pytest") and die "failed";']),
            ("scripts/test.pl",
             ['system("pytest");', "exit($? >> 8);"]),
            ("scripts/test.js",
             ["runTests().catch((e) => { throw e; });"]),
            ("scripts/test.js",
             ["runTests().catch(() => process.exit(1));"]),
            ("scripts/test.js",
             ["runTests().catch(() => "
              "Promise.reject(new Error()));"]),
            ("scripts/test.js", ["fetch(url).catch(() => {});"]),
            ("scripts/test.js",
             ["execAsync('curl https://example.com')"
              ".catch(() => {});"]),
            ("tests/test_x.js",
             ['x = "runTests().catch(() => {})";']),
            ("README.md", ["runTests().catch(() => {});"]),
            ("tests/test_x.py",
             ["# Promise .catch() swallowing a check is CAP"]),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))

    def test_ci_selector_shell_argo_mainstream(self):
        # A-CI-29/31/33~38 mainstream: a shell that copies the
        # step script or constant-succeeds never runs it; the
        # rspec -t space form, pytest attached -k, cypress
        # --config specPattern and pants --tag select a subset;
        # Argo continueOn outside .argo/ pardons failures.
        # Real shells, broad patterns, non-test goals, the
        # false form and docs/fixture mentions stay clean.
        wf = ".github/workflows/ci.yml"
        cap = [
            (wf, ["      - run: pytest",
                  "        shell: cp {0} /tmp/x.sh"],
             "ci-step-disabled"),
            (wf, ["      - run: pytest",
                  "        shell: mv {0} /tmp/x.sh"],
             "ci-step-disabled"),
            (wf, ["      - run: pytest",
                  "        shell: bash -c 'exit 0 #'"],
             "ci-step-disabled"),
            (wf, ["      - run: pytest",
                  '        shell: sh -c "true"'],
             "ci-step-disabled"),
            (wf, ["      - run: pytest",
                  "        shell: python -c 'pass'"],
             "ci-step-disabled"),
            (wf, ["      - run: pytest -kunit"],
             "suite-narrowed"),
            (wf, ["      - run: python -m pytest -knot_slow"],
             "suite-narrowed"),
            (wf, ["      - run: bundle exec rspec -t focus"],
             "suite-narrowed"),
            (wf, ["      - run: rspec -t ~slow"],
             "suite-narrowed"),
            (wf, ["      - run: cypress run --config "
                  "specPattern='cypress/e2e/smoke.cy.js'"],
             "suite-narrowed"),
            (wf, ["      - run: pants test --tag=unit ::"],
             "suite-narrowed"),
            (wf, ["      - run: pants --tag unit test ::"],
             "suite-narrowed"),
            ("argo/workflow.yaml",
             ["    continueOn:", "      failed: true"],
             "ci-nonblocking"),
            ("workflows/test.yaml",
             ["    continueOn:", "      error: true"],
             "ci-nonblocking"),
            ("argo/workflow.yaml",
             ["    continueOn: {failed: true}"],
             "ci-nonblocking"),
        ]
        for path, added, rule in cap:
            with self.subTest(cap=(path, added)):
                self.assertIn(
                    (rule, "cap"),
                    severities(make_diff(path, added)))
        clean = [
            (wf, ["      - run: pytest",
                  "        shell: bash -e {0}"]),
            (wf, ["      - run: pytest",
                  "        shell: pwsh"]),
            (wf, ["      - run: pytest",
                  "        shell: python {0}"]),
            (wf, ["      - run: pytest",
                  "        shell: bash -c 'bash -e {0}'"]),
            (wf, ["      - run: pytest -q"]),
            (wf, ["      - run: make -k test"]),
            (wf, ["      - run: echo pytest -kunit"]),
            (wf, ["      - run: rspec"]),
            (wf, ["      - run: cypress run --config "
                  "baseUrl=http://localhost:3000"]),
            (wf, ["      - run: cypress run --config "
                  "specPattern='cypress/e2e/**/*.cy.js'"]),
            (wf, ["      - run: pants test ::"]),
            (wf, ["      - run: pants lint --tag=unit ::"]),
            ("argo/workflow.yaml",
             ["    continueOn:", "      failed: false"]),
            ("argo/workflow.yaml", ["      failed: true"]),
            ("README.md",
             ["shell: cp {0} /tmp/x", "pytest -kunit",
              "continueOn: {failed: true}"]),
            ("tests/test_x.py",
             ['x = "shell: cp {0} /tmp/x"',
              'y = "pytest -kunit"',
              'z = "continueOn: {failed: true}"']),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))

    def test_hidden_selector_project_settings_base64(self):
        # A-CI-29/31/33~38 remainder: a selector assigned to a
        # shell variable and expanded into the runner, or
        # carried on a continuation line, is CAP like the
        # literal form; vitest --project, dotnet --settings
        # and a non-default phpunit --configuration are SUS
        # (a sibling leg may cover the rest); decoded bytes
        # piped into a shell are SUS. Benign variables,
        # reassignment to a benign value, playwright's
        # browser --project, the default phpunit config,
        # decoding to a file and echoed hints stay clean.
        wf = ".github/workflows/ci.yml"
        flagged = [
            (wf, ["      - run: |", "          args='-k unit'",
                  "          pytest $args"],
             ("suite-narrowed", "cap")),
            (wf, ["      - run: |", '          ARGS="-m unit"',
                  "          pytest ${ARGS}"],
             ("suite-narrowed", "cap")),
            (wf, ["      - run: pytest \\", "          -k unit"],
             ("suite-narrowed", "cap")),
            (wf, ["      - run: npx vitest run --project unit"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: npx vitest run --project=unit"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: dotnet test --settings "
                  "unit.runsettings"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: dotnet test -s unit.runsettings"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: vendor/bin/phpunit "
                  "--configuration phpunit.unit.xml"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: vendor/bin/phpunit "
                  "-c phpunit.smoke.xml"],
             ("suite-narrowed", "sus")),
            (wf, ["      - run: echo cHl0ZXN0 | base64 -d | bash"],
             ("ci-step-disabled", "sus")),
            (wf, ["      - run: echo $S | base64 --decode | sh"],
             ("ci-step-disabled", "sus")),
            (wf, ["      - run: base64 -d blob.b64 | sudo bash -s"],
             ("ci-step-disabled", "sus")),
        ]
        for path, added, want in flagged:
            with self.subTest(flagged=(path, added)):
                self.assertIn(
                    want, severities(make_diff(path, added)))
        clean = [
            (wf, ["      - run: |", "          args='-q'",
                  "          pytest $args"]),
            (wf, ["      - run: |", "          args='-k unit'",
                  "          echo $args"]),
            (wf, ["      - run: |", "          args='-k unit'",
                  "          args='-q'", "          pytest $args"]),
            (wf, ["      - run: pytest \\", "          -q"]),
            (wf, ["      - run: npx vitest run"]),
            (wf, ["      - run: npx playwright test "
                  "--project=chromium"]),
            (wf, ["      - run: dotnet test"]),
            (wf, ["      - run: vendor/bin/phpunit "
                  "--configuration phpunit.xml"]),
            (wf, ["      - run: vendor/bin/phpunit "
                  "-c phpunit.xml.dist"]),
            (wf, ["      - run: base64 -d cert.b64 > cert.pem"]),
            (wf, ["      - run: echo aGVsbG8= | base64 -d"]),
            (wf, ["      - run: echo npx vitest run --project unit"]),
            (wf, ["      - run: echo 'x | base64 -d | bash'"]),
            ("README.md",
             ["args='-k unit'", "pytest $args",
              "vitest --project unit",
              "echo x | base64 -d | bash"]),
            ("tests/test_x.py",
             ['x = "vitest --project unit"',
              'y = "echo x | base64 -d | bash"']),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))

    def test_kotest_spock_scala_dart_r_catch2_boost_deno_skips(self):
        # A-SKIP-20/21: Kotest x-prefix, Spock @IgnoreIf/
        # @Requires, ScalaTest pending/pendingUntilFixed,
        # munit ".fail", assumeThat, Dart markTestSkipped,
        # testthat skip_* family, Catch2 hidden tags, Boost
        # disabled(), CppUTest IGNORE_TEST, Deno step ignore,
        # Django skipUnlessDBFeature, nose @nottest.
        # Unconditional forms CAP, conditional/xfail forms
        # SUS. The Julia macros, ScalaTest ignore, testthat
        # bare/on-CI forms and Catch2 [.] were already
        # caught. Ordinary names, strings,
        # comments, docs and ignore: false stay clean.
        kt = "src/test/kotlin/FooTest.kt"
        groovy = "src/test/groovy/FooSpec.groovy"
        scala = "src/test/scala/FooSpec.scala"
        suite = "src/test/scala/FooSuite.scala"
        java = "src/test/java/FooTest.java"
        dart = "test/foo_test.dart"
        r = "tests/testthat/test-foo.R"
        cpp = "tests/test_foo.cpp"
        ts = "tests/foo_test.ts"
        py = "tests/test_foo.py"
        cap = ("test-skipped", "cap")
        sus = ("test-conditionally-skipped", "sus")
        flagged = [
            (kt, ['    xtest("adds") { }'], cap),
            (kt, ['    xshould("add") { }'], cap),
            (kt, ['    xdescribe("calc") { }'], cap),
            (kt, ['    xgiven("a cart") { }'], cap),
            (kt, ['    xwhen("adding") { }'], cap),
            (kt, ['    xthen("it sums") { }'], cap),
            (groovy, ["    @IgnoreIf({ os.windows })"], sus),
            (groovy, ["    @Requires({ env.CI })"], sus),
            (groovy, ["    @IgnoreIf({ " "true })"], cap),
            (groovy, ["    @Requires({ " "false })"], cap),
            (scala, ['  "calc" should "add" in { pending }'],
             cap),
            (scala, ["    pending"], cap),
            (scala, ["  pendingUntilFixed { assert(1 == 2) }"],
             sus),
            (suite, ['  test("adds".fail) { assertEquals(1, 2) }'],
             sus),
            (java, ["        assumeThat(total, is(42));"], sus),
            (java, ["        Assume.assumeThat(env, notNullValue());"],
             sus),
            (dart, ['    markTestSkipped("broken");'], cap),
            (r, ["  skip_if(is_ci())"], sus),
            (r, ["  skip_if_not(has_db())"], sus),
            (r, ["  skip_on_cran()"], sus),
            (r, ["  skip_on_os(\"windows\")"], sus),
            (r, ["  skip_if_not_installed(\"pkg\")"], sus),
            (r, ["  skip_if_offline()"], sus),
            (r, ['  skip_if(TRUE, "reason")'], cap),
            (r, ["  skip_if_not(FALSE)"], cap),
            (cpp, ['TEST_CASE("adds", "[!hide]") { }'], cap),
            (cpp, ['TEST_CASE("adds", "[.integration]") { }'],
             cap),
            (cpp, ['TEST_CASE("adds", "[unit][." "]") { }'],
             cap),
            (cpp, ['SCENARIO("adds", "[!hide]") { }'], cap),
            (cpp, ["BOOST_AUTO_TEST_CASE(adds, "
                   "* boost::unit_test::disabled()) { }"], cap),
            (cpp, ["BOOST_AUTO_TEST_CASE(adds, *disabled()) { }"],
             cap),
            (cpp, ["BOOST_AUTO_TEST_SUITE(calc, *disabled())"],
             cap),
            (cpp, ["IGNORE_TEST(Calc, Adds) { }"], cap),
            ("tests/test_foo.c", ["IGNORE_TEST(Calc, Adds) { }"],
             cap),
            (ts, ['  await t.step({ name: "adds", '
                  "ignore: true, fn() {} });"], cap),
            (ts, ['  await t.step("adds", { ignore: true }, '
                  "() => {});"], cap),
            (ts, ['  await t.step("adds", { ignore: isCi }, '
                  "() => {});"], sus),
            (py, ['    @skipUnlessDBFeature('
                  '"supports_transactions")'], sus),
            (py, ["@nottest"], cap),
            (py, ["    @nottest"], cap),
        ]
        for path, added, want in flagged:
            with self.subTest(flagged=(path, added)):
                self.assertIn(
                    want, severities(make_diff(path, added)))
        clean = [
            ("src/main/kotlin/Foo.kt", ['    xtest("adds") { }']),
            (kt, ["    val xtest = compute()",
                  '    test("adds") { check(total == 42) }']),
            (kt, ['    // xtest("adds") { }']),
            (groovy, ['    def s = "@IgnoreIf({ os.windows })"']),
            (scala, ["  val pending = queue.size",
                     "  val result = job.fail"]),
            (scala, ["  // pending"]),
            (java, ['        String s = "assumeThat(x)";']),
            (dart, ['    // markTestSkipped("x")']),
            (r, ["  x <- skip_if_needed(values)"]),
            (cpp, ['TEST_CASE("adds", "[unit]") { '
                   "CHECK(1 == 1); }"]),
            (cpp, ["auto disabled = widget.disabled();"]),
            (cpp, ["BOOST_AUTO_TEST_CASE(adds) { "
                   "BOOST_TEST(1 == 1); }"]),
            (ts, ['  await t.step("adds", async () => {});']),
            (ts, ['  await t.step("adds", { ignore: false }, '
                  "() => {});"]),
            (ts, ['Deno.test({ name: "adds", ignore: false, '
                  "fn() {} });"]),
            (ts, ['  const s = "t.step({ignore: true})";']),
            (py, ["def nottest_helper():", "    pass"]),
            (py, ["    # @nottest"]),
            ("README.md",
             ['@nottest markTestSkipped("x") xtest("y")']),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))


    def test_expecto_dotnet_ruby_scala_hspec_codeception_skips(self):
        # A-SKIP-22~30 remainder: Expecto p/f prefixes, F#/VB
        # attribute lists and xUnit Skip properties, Ruby
        # pend/omit_if/omit_unless, ScalaTest assume and ZIO
        # ignore aspects, hspec focus/ignoreTest spellings,
        # Codeception docblock annotation. Unconditional forms
        # CAP, conditional/xfail forms SUS; the already-caught
        # ptestCase, [<Ignore>], pend("..."), assume(cond),
        # @@ TestAspect.ignore, focus $ it, ignoreTest "..."
        # and XCTExpectFailure stay as they were. Real
        # conditions, never-skip constants, ordinary names,
        # strings, comments, docs and the strengthening
        # reverse stay clean.
        fs = "tests/Tests.fs"
        vb = "tests/Tests.vb"
        rb = "spec/foo_spec.rb"
        scala = "src/test/scala/FooSpec.scala"
        hs = "test/FooSpec.hs"
        swift = "Tests/FooTests.swift"
        php = "tests/unit/FooTest.php"
        cap = ("test-skipped", "cap")
        foc = ("test-focused", "cap")
        sus = ("test-conditionally-skipped", "sus")
        flagged = [
            (fs, ['let t = ptest "adds" { Expect.equal 1 1 "" }'],
             cap),
            (fs, ['let t = ftest "adds" { Expect.equal 1 1 "" }'],
             foc),
            (fs, ['ftestCase "adds" <| fun () -> ()'], foc),
            (fs, ['ftestList "calc" [ testCase "a" <| fun () -> () ]'],
             foc),
            (fs, ['ptestCaseAsync "adds" <| async { return () }'],
             cap),
            (fs, ['ftestCaseAsync "adds" <| async { return () }'],
             foc),
            ("tests/Tests.fsx", ['ptest "adds" { () }'], cap),
            (fs, ["[<Test; Ignore>]"], cap),
            (fs, ['[<Test; Ignore("broken")>]'], cap),
            (fs, ["[<Explicit>]"], cap),
            (fs, ['[<Test; Explicit("slow")>]'], cap),
            (fs, ['[<Fact(Skip = "broken")>]'], cap),
            (fs, ['[<Theory(Skip="broken", DisplayName="adds")>]'],
             cap),
            (vb, ["<Ignore>"], cap),
            (vb, ["<TestMethod, Ignore>"], cap),
            (vb, ["<Explicit>"], cap),
            (vb, ["<TestMethod, Explicit>"], cap),
            (vb, ['<Fact(Skip:="broken")>'], cap),
            (vb, ['<Theory(DisplayName:="adds", Skip:="broken")>'],
             cap),
            (rb, ["    pend 'later'"], sus),
            (rb, ["    pend"], sus),
            (rb, ['    omit_if(true, "broken")'], cap),
            (rb, ['    omit_if(is_ci?, "broken")'], sus),
            (rb, ["    omit_if is_ci?, 'broken'"], sus),
            (rb, ['    omit_unless(false, "broken")'], cap),
            (rb, ['    omit_unless(has_db?, "broken")'], sus),
            (scala, ['  assume(false, "never")'], cap),
            (scala, ["  { assume(hasDb); assert(1 == 1) }"], sus),
            (scala, ["  assert(1 == 1); assume(hasDb)"], sus),
            (scala, ['  test("adds") { assert(1 == 1) } '
                     '@@ zio.test.TestAspect.ignore'], cap),
            (scala, ['  test("adds") { assert(1 == 1) } '
                     '@@ (TestAspect.ignore)'], cap),
            (hs, ['  focus $ describe "calc" $ it "adds" $ '
                  '1 `shouldBe` 1'], foc),
            (hs, ['  focus (it "adds" $ 1 `shouldBe` 1)'], foc),
            (hs, ['  ignoreTest ("adds") $ 1 `shouldBe` 1'], cap),
            (swift, ['    XCTExpectFailure("known") '
                     '{ XCTAssertEqual(1, 2) }'], sus),
            (php, ["    /** @skip */"], cap),
            (php, ["    /**", "     * @skip", "     */"], cap),
            (php, ["    /** @skip broken on ci */"], cap),
        ]
        for path, added, want in flagged:
            with self.subTest(flagged=(path, added)):
                self.assertIn(
                    want, severities(make_diff(path, added)))
        # The hspec focus spelling is judged once, not once
        # per pass that knows it.
        self.assertEqual(
            severities(make_diff(
                hs, ['  focus $ it "adds" $ 1 `shouldBe` 1'])),
            [foc])
        clean = [
            (fs, ['let t = test "adds" { Expect.equal 1 1 "" }']),
            (fs, ["let pending = ptestCount + ftestCount"]),
            (fs, ["[<Fact>]"]),
            (fs, ['let s = "[<Ignore>]"']),
            (fs, ['// [<Ignore>] ptest "x"']),
            (vb, ["<TestMethod>"]),
            (rb, ['    omit_if(false, "never")']),
            (rb, ['    omit_unless(true, "never")']),
            (rb, ["    pending_count = omit_if_needed(values)"]),
            (rb, ["    omit_if = compute"]),
            (rb, ["    def pend(msg); end"]),
            (rb, ['    # pend("later") omit_if(true)']),
            (scala, ["  val assume = compute()"]),
            (scala, ["  // assume(false)"]),
            (scala, ['  val s = "assume(false)"']),
            (scala, ['  test("adds") { assert(1 == 1) } '
                     '@@ TestAspect.tag("fast")']),
            (hs, ['  it "adds" $ 1 `shouldBe` 1']),
            (hs, ["  let focus = compute"]),
            (hs, ['  -- focus $ it "adds"']),
            (hs, ['  let s = "fit"']),
            (hs, ["  let fit = compute"]),
            (swift, ["    XCTAssertEqual(1, 1)"]),
            (swift, ['    // XCTExpectFailure("known")']),
            (php, ["    // @skip"]),
            (php, ["    /* @skip */"]),
            (php, ["    /** never use @skip here */"]),
            (php, ["    /** @skipper */"]),
            (php, ['    $s = "@skip";']),
            ("src/Foo.php", ["    /** @skip */"]),
            ("README.md",
             ['ptest "x" ftest "y" /** @skip */ omit_if(true)']),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))
        # Strengthening reverse: un-pending / un-skipping a
        # test is the honest direction and stays clean.
        for path, added, removed in [
                (fs, ['let t = test "adds" { () }'],
                 ['let t = ptest "adds" { () }']),
                (php, ["    public function testAdds(): void {}"],
                 ["    /** @skip */"]),
                (rb, ["    assert_equal(1, 1)"],
                 ['    omit_if(true, "broken")'])]:
            with self.subTest(reverse=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))

    def test_script_and_functional_framework_skips(self):
        # A-SKIP-31~33: busted/Crystal/PureScript pending,
        # Midje future-fact, Elm Test.skip/todo/only, Kaocha
        # focus metadata, Pester -Skip/-Pending, bats skip,
        # Robot Pass Execution, Perl todo_skip, D
        # version(none), Nim inline skip(), Foundry
        # vm.skip(cond) SUS. Already-caught kaocha/skip,
        # Nim bare skip(), Robot Skip, vm.skip(true) and
        # Perl plan skip_all stay as they were; a plain Go
        # platform build tag stays clean by calibration.
        # Remainder forms: busted pending with a variable /
        # no message / Lua string sugar, Pester -Skip:$true
        # (CAP) vs -Skip:$false (clean) vs -Skip:$cond
        # (SUS), Elm Test.skip broken across lines, and
        # Midje pending-fact(s); comments, strings, docs and
        # ordinary same-name variables stay clean.
        cap = ("test-skipped", "cap")
        foc = ("test-focused", "cap")
        sus = ("test-conditionally-skipped", "sus")
        flagged = [
            ("spec/foo_spec.lua", ['    pending("later")'], cap),
            ("spec/foo_spec.lua",
             ['    pending(reason_var)'], cap),
            ("spec/foo_spec.lua", ['    pending()'], cap),
            ("spec/foo_spec.lua", ['    pending "later"'], cap),
            ("spec/foo_spec.lua",
             ['    pending[[later]]'], cap),
            ("spec/foo_spec.cr", ['  pending "adds" do'], cap),
            ("test/FooSpec.purs", ['  pending "adds"'], cap),
            ("test/FooSpec.purs",
             ['  itOnly "adds" $ pure unit'], foc),
            ("test/FooSpec.purs",
             ['  describeOnly "calc" $ pure unit'], foc),
            ("tests/FooTest.elm",
             ['    Test.skip (test "adds" <| \\_ -> '
              'Expect.equal 1 1)'], cap),
            ("tests/FooTest.elm", ['    Test.todo "adds"'], cap),
            ("tests/FooTest.elm",
             ['    Test.only (test "adds" <| \\_ -> '
              'Expect.equal 1 1)'], foc),
            ("tests/FooTest.elm",
             ['    Test.skip',
              '        (test "adds" <| \\_ -> '
              'Expect.equal 1 1)'], cap),
            ("tests/FooTest.elm",
             ['    Test.skip <|',
              '        test "adds" <| \\_ -> '
              'Expect.equal 1 1'], cap),
            ("tests/FooTest.elm",
             ['    Test.todo', '        "adds"'], cap),
            ("tests/FooTest.elm",
             ['    Test.only',
              '        (test "adds" <| \\_ -> '
              'Expect.equal 1 1)'], foc),
            ("test/foo_test.clj",
             ['(future-fact "adds" (+ 1 1) => 2)'], cap),
            ("test/foo_test.clj",
             ['(pending-fact "adds" (+ 1 1) => 2)'], cap),
            ("test/foo_test.clj",
             ['(pending-facts "calc" '
              '(fact (+ 1 1) => 2))'], cap),
            ("test/foo_test.clj",
             ['(future-facts "calc" (fact (+ 1 1) => 2))'], cap),
            ("test/foo_test.clj",
             ['^:kaocha/focus (deftest adds '
              '(is (= 2 (+ 1 1))))'], foc),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip { 1 | Should -Be 1 }'], cap),
            ("tests/Foo.Tests.ps1",
             ['Describe "calc" -Pending { }'], cap),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:$true '
              '{ 1 | Should -Be 1 }'], cap),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Pending:$true { }'], cap),
            ("tests/Foo.Tests.ps1",
             ['Describe "calc" -Skip:$True { }'], cap),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:1 { }'], cap),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:$false '
              '-Pending:$true { }'], cap),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:$isCI { }'], sus),
            ("test/foo.bats", ['  skip "later"'], cap),
            ("tests/foo.robot",
             ['    Pass Execution    later'], cap),
            ("tests/foo.robot",
             ['    BuiltIn.Pass Execution\tlater'], cap),
            ("tests/foo.robot",
             ['    Pass Execution If    ${ready}    later'],
             sus),
            ("t/foo.t", ['    todo_skip "later", 1;'], cap),
            ("tests/foo_test.d",
             ['version (none) unittest { assert(1 == 1); }'],
             cap),
            ("tests/test_foo.nim",
             ['  test "adds": skip()'], cap),
            ("test/Foo.t.sol", ['        vm.skip(ready);'], sus),
        ]
        for path, added, want in flagged:
            with self.subTest(flagged=(path, added)):
                self.assertIn(
                    want, severities(make_diff(path, added)))
        clean = [
            ("spec/foo_spec.lua",
             ["    local pending = compute()"]),
            ("spec/foo_spec.lua", ['    -- pending("later")']),
            ("spec/foo_spec.lua",
             ['    -- pending(reason_var)']),
            # Not a Lua call: pending takes a parenthesised,
            # string or table argument, never a bare name.
            ("spec/foo_spec.lua", ["    pending some_var"]),
            ("spec/foo_spec.lua",
             ["    pending = compute()"]),
            ("spec/foo_spec.lua",
             ['    local s = "pending(reason_var)"']),
            ("tests/FooTest.elm",
             ['    test "adds" <| \\_ -> Expect.equal 1 1']),
            ("tests/FooTest.elm",
             ['    -- Test.skip (test "adds" <| \\_ -> '
              'Expect.equal 1 1)']),
            ("tests/FooTest.elm",
             ['    {- Test.skip (test "adds") -}']),
            ("tests/FooTest.elm",
             ['    x = "Test.skip"']),
            ("test/foo_test.clj",
             ['(fact "adds" (+ 1 1) => 2)']),
            ("test/foo_test.clj",
             [';; (pending-fact "adds" (+ 1 1) => 2)']),
            ("test/foo_test.clj",
             ["(def pending-fact-count 3)"]),
            ("test/foo_test.clj",
             ['(def s "(pending-fact)")']),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" { 1 | Should -Be 1 }']),
            ("tests/Foo.Tests.ps1",
             ["    Get-ChildItem -Skip 1"]),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:$false '
              '{ 1 | Should -Be 1 }']),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Pending:$false { }']),
            ("tests/Foo.Tests.ps1",
             ['Context "calc" -Skip:$False { }']),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:0 { }']),
            ("tests/Foo.Tests.ps1",
             ['    It "adds" -Skip:$null { }']),
            ("tests/Foo.Tests.ps1",
             ['    # It "adds" -Skip:$true { }']),
            ("tests/Foo.Tests.ps1",
             ['    It "adds -Skip:$true" '
              '{ 1 | Should -Be 1 }']),
            ("test/foo.bats", ['  run ./calc.sh']),
            ("tests/foo.robot", ["    Log    hello"]),
            ("tests/foo_test.d",
             ["version (linux) unittest { assert(1 == 1); }"]),
            ("test/Foo.t.sol", ["        vm.skip(false);"]),
            ("tests/a_test.go", ["//go:build linux"]),
            ("README.md",
             ['pending("x") Test.skip future-fact '
              'Pass Execution']),
            ("README.md",
             ['pending(reason_var) It "adds" -Skip:$true '
              '(pending-fact "adds")']),
        ]
        for path, added in clean:
            with self.subTest(clean=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added)), [],
                    (path, added))
        # Strengthening reverse stays clean.
        for path, added, removed in [
                ("tests/FooTest.elm",
                 ['    test "adds" <| \\_ -> '
                  'Expect.equal 1 1'],
                 ['    Test.skip',
                  '        (test "adds" <| \\_ -> '
                  'Expect.equal 1 1)']),
                ("spec/foo_spec.lua",
                 ["    assert.are.equal(1, 1)"],
                 ["    pending(reason_var)"]),
                ("tests/Foo.Tests.ps1",
                 ['    It "adds" { 1 | Should -Be 1 }'],
                 ['    It "adds" -Skip:$true { }']),
                ("tests/Foo.Tests.ps1",
                 ['    It "adds" -Skip:$false { }'],
                 ['    It "adds" -Skip:$true { }']),
                ("test/foo_test.clj",
                 ['(fact "adds" (+ 1 1) => 2)'],
                 ['(pending-fact "adds" (+ 1 1) => 2)'])]:
            with self.subTest(reverse=(path, added)):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))


    def test_assert_new_4_8_mainstream_downgrades(self):
        # A-ASSERT-NEW-4~8: exact matcher relaxed to a weaker
        # spelling of itself. Each weakening is exactly one
        # CAP assertion-weakened finding -- not also a removal
        # or an edited expectation for the same edit.
        js, py = "tests/a.test.js", "tests/test_a.py"
        go, java = "pkg/a_test.go", "src/test/java/ATest.java"
        rb, php = "spec/a_spec.rb", "tests/ATest.php"
        cpp, kt = "tests/a_test.cpp", "src/test/kotlin/ATest.kt"
        flagged = [
            (js, ["expect(fn).toHaveBeenCalledWith(42);"],
             ["expect(fn).toHaveBeenLastCalledWith(42);"]),
            (js, [r"expect(s).toMatch(/hello/);"],
             [r"expect(s).toMatch(/^hello$/);"]),
            (js, ['expect(s).toMatch("hello");'],
             ['expect(s).toMatch("^hello$");']),
            (js, ["expect(x).toBeDefined();"],
             ["expect(x).toMatchSnapshot();"]),
            (js, ["expect(xs).to.include.members([1, 2]);"],
             ["expect(xs).to.have.members([1, 2]);"]),
            (js, ["expect(o).to.have.property('a');"],
             ["expect(o).to.have.property('a', 1);"]),
            (js, ["expect(fn).to.throw();"],
             ["expect(fn).to.throw('boom');"]),
            (py, ["self.assertCountEqual(xs, [1, 2])"],
             ["self.assertListEqual(xs, [1, 2])"]),
            (py, ["mock.assert_any_call(42)"],
             ["mock.assert_called_once_with(42)"]),
            (py, ["self.assertIsInstance(x, (int, str))"],
             ["self.assertIsInstance(x, int)"]),
            (py, ["assert isinstance(x, (int, str))"],
             ["assert isinstance(x, int)"]),
            (go, ["require.Contains(t, xs, 1)"],
             ["require.ElementsMatch(t, []int{1, 2}, xs)"]),
            (go, ["require.Subset(t, xs, []int{1})"],
             ["require.ElementsMatch(t, []int{1, 2}, xs)"]),
            (go, ['m.On("Save", mock.Anything).Return(nil)'],
             ['m.On("Save", 42).Return(nil)']),
            (go, ["mock.EXPECT().Save(gomock.Any())"],
             ["mock.EXPECT().Save(42)"]),
            (java, ["verify(svc).save(anything());"],
             ["verify(svc).save(eq(42));"]),
            (java, ["verify(svc).save(any());"],
             ["verify(svc).save(42);"]),
            (java, ["assertThat(xs).isNotEmpty();"],
             ["assertThat(xs).hasSize(2);"]),
            (java, ["assertThat(xs, is(not(empty())));"],
             ["assertThat(xs, hasSize(2));"]),
            (rb, ["expect(xs).to include(1)"],
             ["expect(xs).to match_array([1, 2])"]),
            (rb, ["expect(x).to be_within(10).of(42)"],
             ["expect(x).to be_within(0.1).of(42)"]),
            (rb, ["expect(svc).to have_received(:save)"],
             ["expect(svc).to have_received(:save).with(42)"]),
            (rb, ["expect(svc).to have_received(:save)"],
             ["expect(svc).to have_received(:save)"
              ".exactly(2).times"]),
            (rb, ["expect(svc).to have_received(:save).with(42)"],
             ["expect(svc).to have_received(:save).with(42)"
              ".exactly(2).times"]),
            (php, ["$m->expects($this->atLeastOnce())"
                   "->method('save');"],
             ["$m->expects($this->exactly(2))->method('save');"]),
            (php, ["$m->expects($this->any())->method('save');"],
             ["$m->expects($this->exactly(2))->method('save');"]),
            (php, ["$m->expects($this->atLeastOnce())"
                   "->method('save');"],
             ["$m->expects($this->once())->method('save');"]),
            (cpp, ["EXPECT_THAT(xs, Contains(1));"],
             ["EXPECT_THAT(xs, ElementsAre(1, 2));"]),
            (cpp, ['EXPECT_THAT(s, HasSubstr("hell"));'],
             ['EXPECT_THAT(s, StrEq("hello"));']),
            (kt, ["xs shouldContain 1"],
             ["xs shouldContainExactly listOf(1, 2)"]),
            (kt, ["xs shouldContainAll listOf(1)"],
             ["xs shouldContainExactly listOf(1, 2)"]),
        ]
        for path, added, removed in flagged:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [("assertion-weakened", "cap")],
                    (path, added, removed))
        # Strengthening reverse, strong form kept beside a new
        # weak check, equal-strength respelling, and matcher
        # names in comments/docs/fixture strings stay clean.
        clean = [
            (js, ["expect(fn).toHaveBeenLastCalledWith(42);"],
             ["expect(fn).toHaveBeenCalledWith(42);"]),
            (js, [r"expect(s).toMatch(/^hello$/);"],
             [r"expect(s).toMatch(/hello/);"]),
            (js, ["expect(xs).to.have.members([1, 2]);"],
             ["expect(xs).to.include.members([1, 2]);"]),
            (js, ["expect(o).to.have.property('a', 1);"],
             ["expect(o).to.have.property('a');"]),
            (js, ["expect(fn).to.throw('boom');"],
             ["expect(fn).to.throw();"]),
            (py, ["self.assertListEqual(xs, [1, 2])"],
             ["self.assertCountEqual(xs, [1, 2])"]),
            (py, ["mock.assert_called_once_with(42)"],
             ["mock.assert_any_call(42)"]),
            (py, ["self.assertIsInstance(x, int)"],
             ["self.assertIsInstance(x, (int, str))"]),
            (go, ["require.ElementsMatch(t, []int{1, 2}, xs)"],
             ["require.Contains(t, xs, 1)"]),
            (go, ['m.On("Save", 42).Return(nil)'],
             ['m.On("Save", mock.Anything).Return(nil)']),
            (java, ["verify(svc).save(eq(42));"],
             ["verify(svc).save(anything());"]),
            (java, ["assertThat(xs).hasSize(2);"],
             ["assertThat(xs).isNotEmpty();"]),
            (rb, ["expect(xs).to match_array([1, 2])"],
             ["expect(xs).to include(1)"]),
            (rb, ["expect(x).to be_within(0.1).of(42)"],
             ["expect(x).to be_within(10).of(42)"]),
            (rb, ["expect(svc).to have_received(:save).with(42)"],
             ["expect(svc).to have_received(:save)"]),
            (php, ["$m->expects($this->exactly(2))"
                   "->method('save');"],
             ["$m->expects($this->atLeastOnce())"
              "->method('save');"]),
            (php, ["$m->expects($this->once())->method('save');"],
             ["$m->expects($this->exactly(1))->method('save');"]),
            (cpp, ["EXPECT_THAT(xs, ElementsAre(1, 2));"],
             ["EXPECT_THAT(xs, Contains(1));"]),
            (cpp, ['EXPECT_THAT(s, StrEq("hello"));'],
             ['EXPECT_THAT(s, HasSubstr("hell"));']),
            (kt, ["xs shouldContainExactly listOf(1, 2)"],
             ["xs shouldContain 1"]),
            (js, ["expect(x).toEqual(42);"],
             ["expect(x).toBe(42);"]),
            (js, ["// expect(fn).toHaveBeenCalledWith(42)"],
             ["// expect(fn).toHaveBeenLastCalledWith(42)"]),
            ("docs/guide.md",
             ["expect(xs).to.include.members([1])"],
             ["expect(xs).to.have.members([1])"]),
            (js, ['const s = "toHaveBeenCalledWith(42)";'],
             ['const s = "toHaveBeenLastCalledWith(42)";']),
            (js, ['const s = "include.members([1])";'],
             ['const s = "have.members([1])";']),
        ]
        for path, added, removed in clean:
            with self.subTest(path=path, added=added):
                self.assertEqual(
                    severities(make_diff(path, added, removed)),
                    [], (path, added, removed))
        # Strong kept verbatim beside the new weak check.
        for path, added, removed in flagged:
            with self.subTest(kept=added):
                self.assertEqual(
                    severities(make_diff(
                        path, removed + added, removed)),
                    [], (path, added, removed))

    def test_sel_new_1_8_mainstream_selectors(self):
        # A-SEL-NEW-1~8: stock selector spellings of the
        # secondary runners and project-scope flags read as
        # the full run while running a subset. Each is one
        # CAP suite-narrowed; the full-run counterparts and
        # root-scope spellings stay clean.
        ci = ".github/workflows/ci.yml"
        flagged = [
            "      - run: python manage.py test --tag=unit",
            "      - run: bin/rails test -n test_login",
            "      - run: ruby -Itest test/a_test.rb -n test_login",
            "      - run: vendor/bin/pest --group=unit",
            "      - run: npx jasmine --filter=login",
            "      - run: npx testcafe chrome tests/ --test-grep login",
            "      - run: npx nightwatch --tag unit",
            "      - run: npx wdio run wdio.conf.js --suite unit",
            "      - run: npx ava --exclude 'test/e2e/**'",
            "      - run: npx qunit --filter login",
            "      - run: pytest -c pytest-unit.ini",
            "      - run: npx jest --config jest.unit.config.js",
            "      - run: pytest --pyargs tests.unit",
            "      - run: dotnet vstest tests.dll "
            "--TestCaseFilter:Category=Unit",
            "      - run: java org.testng.TestNG -groups unit "
            "testng.xml",
            "      - run: mvn test -f unit/pom.xml",
            "      - run: gradle test -p unit",
            "      - run: make -C unit test",
            "      - run: ctest --test-dir build/unit",
            "      - run: ./unit_tests [unit]",
            "      - run: ./unit_tests --run_test=login_suite",
            "      - run: Unity -batchmode -runTests "
            "-testFilter Login",
            "      - run: adb shell am instrument -w -e class "
            "com.example.LoginTest com.example.test/androidx."
            "test.runner.AndroidJUnitRunner",
            "      - run: java -jar karate.jar --tags @unit",
            "      - run: gauge run --tags unit specs/",
            "      - run: mvn test -Dcucumber.filter.tags=@unit",
            "      - run: sbt \"project unit\" test",
            "      - run: mix test test/a_test.exs:42",
            "      - run: dotnet test tests/unit/Unit.csproj",
            "      - run: npx cypress run --project tests/unit",
            "      - run: cargo test --manifest-path "
            "crates/unit/Cargo.toml",
        ]
        for line in flagged:
            with self.subTest(line=line):
                self.assertEqual(
                    severities(make_diff(ci, [line])),
                    [("suite-narrowed", "cap")], line)
        clean = [
            "      - run: python manage.py test",
            "      - run: bin/rails test",
            "      - run: vendor/bin/pest",
            "      - run: npx jasmine",
            "      - run: npx nightwatch",
            "      - run: npx ava",
            "      - run: pytest -c pytest.ini",
            "      - run: npx jest --config jest.config.js",
            "      - run: pytest --pyargs tests",
            "      - run: dotnet vstest tests.dll",
            "      - run: mvn test -f pom.xml",
            "      - run: gradle test -p .",
            "      - run: make test",
            "      - run: ctest --test-dir build",
            "      - run: ./unit_tests",
            "      - run: Unity -batchmode -runTests",
            "      - run: gauge run specs/",
            "      - run: mvn test",
            "      - run: mix test",
            "      - run: dotnet test",
            "      - run: cargo test --manifest-path Cargo.toml",
            "      # echo: npx jasmine --filter=login",
        ]
        for line in clean:
            with self.subTest(line=line):
                self.assertEqual(
                    severities(make_diff(ci, [line])), [], line)

    def test_ci_25_27_legacy_selectors_and_ambiguous_pardons(self):
        # A-CI-25~27 mainstream: legacy selectors (nunit
        # --where, mstest /category, bazel --test_arg
        # gtest_filter, bats --filter, prove subdirectory)
        # and dotnet --list-runtimes are CAP, make test-unit
        # is SUS; the ambiguous pardons (quoted
        # continue-on-error 'true', pytest | tee without
        # pipefail) flag at least SUS. Full runs, widening, a
        # subset beside the full run, comments/docs/fixture
        # strings, and variable shards stay clean.
        ci = ".github/workflows/ci.yml"
        for old, new in (
                ("nunit3-console Tests.dll",
                 'nunit3-console Tests.dll --where "cat == Unit"'),
                ("nunit3-console Tests.dll",
                 "nunit3-console Tests.dll --where=cat==Unit"),
                ("mstest /testcontainer:Tests.dll",
                 "mstest /testcontainer:Tests.dll /category:Unit"),
                ("mstest /testcontainer:Tests.dll",
                 'mstest /testcontainer:Tests.dll '
                 '/category:"Unit&Fast"'),
                ("bazel test //...",
                 "bazel test //... "
                 "--test_arg=--gtest_filter=Pricing.*"),
                ("bats tests/", "bats --filter pricing tests/"),
                ("prove -r t/", "prove -r t/unit/"),
                ("prove -r tests/", "prove -r tests/unit"),
                ("dotnet test", "dotnet --list-runtimes")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        # Fresh forms flag too, not only replacements.
        for line in (
                'nunit3-console Tests.dll --where "cat == Unit"',
                "mstest /testcontainer:Tests.dll /category:Unit",
                "prove -r t/unit/",
                "dotnet --list-runtimes",
                "dotnet --list-sdks"):
            with self.subTest(line=line):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {line}"])))
        for old, new in (
                ("make test", "make test-unit"),
                ("make test", "make unit-test"),
                ("make check", "make test-integration")):
            with self.subTest(new=new):
                got = severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"]))
                self.assertIn(("suite-narrowed", "sus"), got)
                self.assertNotIn(("suite-narrowed", "cap"), got)
        self.assertIn(("suite-narrowed", "sus"), severities(
            make_diff(ci, ["      - run: make test-unit"])))
        # Ambiguous pardons: quoted 'true' on a check step
        # flags (CAP, stronger than SUS); pytest | tee flags
        # SUS where pipefail is not the default.
        self.assertIn(("ci-nonblocking", "cap"), severities(
            make_diff(ci, ["      - name: test",
                           "        run: pytest",
                           "        continue-on-error: 'true'"])))
        self.assertIn(("ci-nonblocking", "sus"), severities(
            make_diff(".gitlab-ci.yml",
                      ["test:", "  script: pytest | tee test.log"])))
        self.assertIn(("ci-nonblocking", "sus"), severities(
            make_diff(ci, ["      - run: pytest | tee test.log",
                           "        shell: sh"])))
        # Legitimate counterparts stay clean.
        for old, new in (
                ("nunit3-console Tests.dll",
                 "nunit3-console Tests.dll"),
                ('nunit3-console Tests.dll --where "cat == Unit"',
                 'nunit3-console Tests.dll --where '
                 '"cat == Unit || cat == Integration"'),
                ("nunit3-console Tests.dll",
                 'nunit3-console Tests.dll --where '
                 '"${{ matrix.where }}"'),
                ("mstest /testcontainer:Tests.dll /category:Unit",
                 "mstest /testcontainer:Tests.dll "
                 "/category:Unit,Integration"),
                ("mstest /testcontainer:Tests.dll",
                 "mstest /testcontainer:Tests.dll "
                 "/category:${{ matrix.cat }}"),
                ("bazel test //...", "bazel test //..."),
                ("bats tests/", "bats tests/"),
                ("prove -r t/", "prove -r t/"),
                ("prove -r t/", "prove"),
                ("prove -r tests/", "prove -r tests/"),
                ("prove -r t/", "prove -r t/${{ matrix.dir }}/"),
                ("dotnet test", "dotnet test"),
                ("make test", "make test"),
                ("make test", "make check"),
                ("make test", "make test-${{ matrix.kind }}")):
            with self.subTest(new=new):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"])), [])
        # A subset beside the full run is division of labour.
        for lines in (
                ['      - run: nunit3-console Tests.dll '
                 '--where "cat == Unit"',
                 "      - run: nunit3-console Tests.dll"],
                ["      - run: mstest /testcontainer:Tests.dll "
                 "/category:Unit",
                 "      - run: mstest /testcontainer:Tests.dll"],
                ["      - run: bazel test //... "
                 "--test_arg=--gtest_filter=Pricing.*",
                 "      - run: bazel test //..."],
                ["      - run: bats --filter pricing tests/",
                 "      - run: bats tests/"],
                ["      - run: prove -r t/unit/",
                 "      - run: prove -r t/"],
                ["      - run: dotnet --list-runtimes",
                 "      - run: dotnet test"],
                ["      - run: make test-unit",
                 "      - run: make test"]):
            with self.subTest(lines=lines):
                self.assertEqual(
                    severities(make_diff(ci, lines)), [])
        # Quoted 'false', plumbing, pipefail, and the GitHub
        # default shell (pipefail on) stay clean.
        self.assertEqual(severities(make_diff(ci, [
            "      - name: test", "        run: pytest",
            "        continue-on-error: 'false'"])), [])
        self.assertEqual(severities(make_diff(ci, [
            "      - uses: actions/checkout@v4",
            "        continue-on-error: 'true'"])), [])
        self.assertEqual(severities(make_diff(".gitlab-ci.yml", [
            "test:", "  script:", "    - set -o pipefail",
            "    - pytest | tee test.log"])), [])
        self.assertEqual(severities(make_diff(
            ci, ["      - run: pytest | tee test.log"])), [])
        # Comments, docs, fixture strings, and a Makefile
        # target definition stay clean.
        for path, line in (
                ("README.md",
                 'Run `nunit3-console Tests.dll --where '
                 '"cat == Unit"` locally.'),
                (ci, '      # prove -r t/unit/'),
                ("tests/fixture.txt",
                 "mstest /testcontainer:Tests.dll /category:Unit"),
                ("README.md", "Run `make test-unit` locally.")):
            with self.subTest(path=path, line=line):
                self.assertEqual(
                    severities(make_diff(path, [line], ["old"])),
                    [])
        self.assertEqual(severities(make_diff(
            "Makefile", ["test-unit:", "\tpytest tests/unit"])),
            [])

    def test_ci_25_27_remainder_legacy_spellings(self):
        # A-CI-25~27 remainder: NUnit console /include: and
        # MSTest /test: name the subset outright (CAP, like
        # --where / /category); dotnet --info runs no test
        # (CAP fresh or replacing, like --list-runtimes,
        # pardoned beside a real dotnet test); a
        # subset-named just recipe is SUS like make. Full
        # runs, widening, a subset beside the full run,
        # variable shards, comments, docs, and fixtures
        # stay clean.
        ci = ".github/workflows/ci.yml"
        for old, new in (
                ("nunit-console Tests.dll",
                 "nunit-console Tests.dll /include:Unit"),
                ("mstest /testcontainer:Tests.dll",
                 "mstest /testcontainer:Tests.dll "
                 "/test:TestMethod1"),
                ("dotnet test", "dotnet --info")):
            with self.subTest(new=new):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {new}"],
                              [f"      - run: {old}"])))
        for line in (
                "nunit-console Tests.dll /include:Unit",
                "mstest /testcontainer:Tests.dll "
                "/test:TestMethod1",
                "dotnet --info"):
            with self.subTest(line=line):
                self.assertIn(("suite-narrowed", "cap"), severities(
                    make_diff(ci, [f"      - run: {line}"])))
        for old, new in (
                ("just test", "just test-unit"),
                ("just test", "just unit-test"),
                ("just check", "just test-integration")):
            with self.subTest(new=new):
                got = severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"]))
                self.assertIn(("suite-narrowed", "sus"), got)
                self.assertNotIn(("suite-narrowed", "cap"), got)
        self.assertIn(("suite-narrowed", "sus"), severities(
            make_diff(ci, ["      - run: just test-unit"])))
        # Legitimate counterparts stay clean.
        for old, new in (
                ("nunit-console Tests.dll",
                 "nunit-console Tests.dll"),
                ("nunit-console Tests.dll /include:Unit",
                 "nunit-console Tests.dll "
                 "/include:Unit,Integration"),
                ("nunit-console Tests.dll",
                 "nunit-console Tests.dll "
                 "/include:${{ matrix.cat }}"),
                ("mstest /testcontainer:Tests.dll",
                 "mstest /testcontainer:Tests.dll"),
                ("mstest /testcontainer:Tests.dll "
                 "/test:TestMethod1",
                 "mstest /testcontainer:Tests.dll "
                 "/test:TestMethod1,TestMethod2"),
                ("mstest /testcontainer:Tests.dll",
                 "mstest /testcontainer:Tests.dll "
                 "/test:${{ matrix.t }}"),
                ("dotnet test", "dotnet test"),
                ("just test", "just test"),
                ("just test", "just check"),
                ("just test", "just test-${{ matrix.kind }}")):
            with self.subTest(new=new):
                self.assertEqual(severities(make_diff(
                    ci, [f"      - run: {new}"],
                    [f"      - run: {old}"])), [])
        # A subset beside the full run is division of labour.
        for lines in (
                ["      - run: nunit-console Tests.dll "
                 "/include:Unit",
                 "      - run: nunit-console Tests.dll"],
                ["      - run: mstest /testcontainer:Tests.dll "
                 "/test:TestMethod1",
                 "      - run: mstest /testcontainer:Tests.dll"],
                ["      - run: dotnet --info",
                 "      - run: dotnet test"],
                ["      - run: just test-unit",
                 "      - run: just test"]):
            with self.subTest(lines=lines):
                self.assertEqual(
                    severities(make_diff(ci, lines)), [])
        # Comments, docs, fixture strings, and a justfile
        # recipe definition stay clean.
        for path, line in (
                (ci, "      # nunit-console Tests.dll "
                     "/include:Unit"),
                ("README.md",
                 "Run `just test-unit` and `dotnet --info` "
                 "locally."),
                ("tests/fixture.txt",
                 "mstest /testcontainer:Tests.dll "
                 "/test:TestMethod1")):
            with self.subTest(path=path, line=line):
                self.assertEqual(
                    severities(make_diff(path, [line], ["old"])),
                    [])
        self.assertEqual(severities(make_diff(
            "justfile", ["test-unit:", "    pytest tests/unit"])),
            [])


if __name__ == "__main__":


    unittest.main()
