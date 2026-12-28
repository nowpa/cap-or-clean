# Changelog

## v0.4.0 — Unreleased

- The remaining legacy spellings now flag (A-CI-25~27
  remainder): NUnit console `/include:` and MSTest
  `/test:` are CAP like `--where`/`/category:`,
  `dotnet --info` is CAP like `--list-runtimes`
  (pardoned beside a real `dotnet test`), and a
  subset-named `just test-unit` recipe is SUS like
  `make test-unit`. Full runs, widened selectors, a
  subset beside the full run, variable shards,
  comments, docs, and fixtures stay clean.

- Legacy selector spellings now flag (A-CI-25~27
  mainstream): NUnit `--where`, MSTest `/category:`, a
  prove test-tree subdirectory (`prove -r t/unit/`), and
  list-only `dotnet --list-runtimes`/`--list-sdks` are CAP
  (Bazel `--test_arg=--gtest_filter=` and bats `--filter`
  already were); a subset-named `make test-unit`/
  `unit-test` target is SUS. The ambiguous pardons were
  already caught and are now locked in by tests: quoted
  `continue-on-error: 'true'` on a check step is CAP, and
  `pytest | tee` without pipefail is SUS (the GitHub
  default shell's pipefail, an explicit `set -o pipefail`,
  quoted `'false'`, and plumbing steps stay clean). Full
  runs, widened selectors, a subset beside the full run,
  variable shards, comments, docs, and fixtures stay
  clean.

- The remaining mainstream selector spellings now flag
  (A-SEL-NEW3 remainder): JUnit/Gradle
  `includeTags`/`excludeTags` in the build file, behave
  `--include`, fastlane scan `--only_testing`/
  `--skip-testing`, a hand-picked list piped or expanded
  into pytest (`cat tests/list.txt | xargs pytest`,
  `pytest $(cat tests/list.txt)`), `rush test --only`,
  crystal `--location`, clojure/lein focus/only/namespace,
  `helm test --filter`, inspec `--controls`, maestro
  `--include-tags`/single flow file, jasmine
  `spec_files`/`spec_dir` subsets, sbt `testOptions`
  `-z`/`-l`/`-n`, and bazel `test --build_tests_only`
  (builds the tests, runs none) are CAP; cucumber/nextest
  `--profile`, ctest `--preset`, a subset-named xcodebuild
  `-scheme`, moon `--affected`, ansible `--tags`, molecule
  `--scenario-name`, and a literal `GTEST_TOTAL_SHARDS>1`
  are SUS. Full runs, default slices,
  `--build_tests_only=false`, widened tag lists, a subset
  beside the full run, comments, docs, and fixtures stay
  clean.

- More mainstream selector spellings now flag
  (A-SEL-NEW3-1~14 subset): Laravel `artisan test`
  `--group`/`--exclude-group`/`--filter`/`--testsuite`,
  jest `--testMatch` and config `testPathPattern`, gradle
  `-x integrationTest`-style test-task exclusion, bazel
  `--test_size`/`--test_lang_filters`/
  `--test_timeout_filters` subsets, `make TESTS=`, rake
  `TEST=`/`TESTOPTS=` name selectors, `swift test list`,
  `cypress verify`, `dotnet test <filter>.slnf`, bare
  `lerna run test --since`, and `zig build test
  --test-filter` are CAP; jest `--projects`, dotnet
  `--framework`, and `GTEST_FILTER=` are SUS. npm
  `--workspace`/`-w` and yarn `workspaces foreach
  --include`/`--exclude` follow the monorepo calibration
  (fresh leg clean, replacing the whole-workspace run
  CAP). Full runs, a full bazel size/timeout list,
  `GTEST_FILTER=*`, `-x lint`, widened groups, a
  list/verify step beside the full run, comments, and
  docs stay clean.

- More skip/focus spellings now flag (A-SKIP-31~33):
  busted `pending("…")`, Crystal/PureScript
  `pending "…"`, PureScript `itOnly`/`describeOnly`,
  Elm `Test.skip`/`Test.todo`/`Test.only`, Midje
  `future-fact(s)`, Kaocha `^:kaocha/focus`, Pester
  `It/Describe/Context … -Skip`/`-Pending`, bats
  `skip "…"`, Robot Framework `Pass Execution`
  (tab cells and `BuiltIn.` prefix too), Perl
  `todo_skip "…"`, D `version (none)` dead blocks and
  Nim inline `test "…": skip()` are CAP; Robot
  `Pass Execution If …` and Foundry `vm.skip(cond)`
  are SUS. `vm.skip(false)`, a `pending` variable, an
  ordinary `-Skip` argument on another cmdlet, docs,
  and a plain Go platform build tag stay clean.
  Remainder forms now flag too: busted `pending` with a
  variable/no message and Lua string sugar
  (`pending(reason)`, `pending()`, `pending "…"`) and
  Pester `-Skip:$true`/`-Pending:$true` are CAP,
  `-Skip:$cond` is SUS, and `-Skip:$false` stays clean;
  Elm `Test.skip` broken across lines and Midje
  `pending-fact(s)` already flagged and are now pinned
  by tests, with Elm/Clojure comment mentions and
  `pending-fact-count`-style names staying clean.

- More skip/focus spellings now flag (A-SKIP-22~30
  remainder): Expecto bare `ptest "name"` / `ftest "name"`
  and the `ftestCase`/`ftestList`/`*CaseAsync` forms (CAP
  `test-skipped`/`test-focused`); F#/VB combined attribute
  lists (`[<Test; Ignore>]`, `<TestMethod, Ignore>`), bare
  VB `<Ignore>`, `[<Explicit>]`/`<Explicit>`, and xUnit
  `Skip` properties (`[<Fact(Skip = "…")>]`,
  `<Fact(Skip:="…")>`) are CAP; Ruby `pend 'reason'` /
  bare `pend` and test-unit `omit_if(cond)` /
  `omit_unless(cond)` are SUS, with constant conditions
  (`omit_if(true)`, `omit_unless(false)`) CAP and the
  never-omit constants clean; ScalaTest `assume(false, …)`
  is CAP and a statement-position `assume(cond)` after a
  brace/semicolon is SUS; ZIO `@@ zio.test.TestAspect.ignore`
  and `@@ (TestAspect.ignore)` are CAP; hspec
  `focus $ describe …`, `focus (it …)` and
  `ignoreTest ("…")` are CAP, and a comment/string/variable
  merely named `fit` no longer flags; and Codeception's
  docblock `/** @skip */` annotation is CAP, while a prose
  mention, a `// @skip` comment, strings, docs, real
  conditions, and un-skipping a test stay clean.

- Assertion-downgrade round two (A-ASSERT-19/21~24
  remainder): Go `Equal`/`Exactly`/`EqualValues`/
  `ElementsMatch` relaxed to `Contains` is CAP
  `assertion-weakened` (single finding; the strengthening
  reverse no longer reads as an edited expectation); a
  Testing Library query swapped to a different family
  (`getByText` to `getByRole` name, `getByLabelText` to
  `getByText`) while gaining `exact: false` on the same
  needle is SUS, with an unrelated needle, the exact query
  kept beside the loose one, and `exact: true` tightening
  clean; and matcher chains broken across lines
  (`assertThat(opt)` / `.contains(42)`, `cy.get(...)` /
  `.should('have.text', ...)`, `getByText('x',` /
  `{exact: false}`) weaken — and purely reformat — exactly
  like the one-line spelling.
- Assertion-downgrade remainder now flags
  (A-ASSERT-19/21~24): Go `JSONEq` relaxed to `Contains`,
  AssertJ `contains`/`containsOnly`/`hasValue` to
  `isPresent`/`isNotEmpty` (and `containsExactly` to
  `contains`), C# `Does.Contain`/`AreEquivalent`/
  `BeEquivalentTo`/`Is.EquivalentTo` to
  `NotBeNull`/`Is.Not.Null`/`Assert.IsNotNull`, Playwright
  `toHaveValue`/`toHaveText` to `not.toBeEmpty`, Cypress
  `have.text`/`have.value`/`eq` to `contain`, and Chai
  `lengthOf` to `length.above(0)` / not-empty are CAP
  `assertion-weakened` (single finding, no longer also a
  removal or an edited expectation); a Testing Library
  query gaining `exact: false` is SUS. Keeping the strong
  form beside a new weak check, the strengthening reverse,
  equal-strength respellings (`AreEquivalent` to
  `AreEqual`, `Equal` to `JSONEq`), and the same shapes in
  fixture strings, docs, or comments stay clean.

- Skip spellings broken across lines and family variants now
  flag (A-SKIP-10~19 remainder): a Python constant condition
  on the line after the opening paren
  (`@pytest.mark.skipif(` / `True)`, likewise
  `skipUnless(` / `False)` and `xfail(` / `True)`) is CAP
  `test-skipped` like the one-line form, with a real
  condition there staying SUS and a reason-only edit or a
  reformat of an existing constant skip staying clean;
  Ruby `raise Minitest::Skip` and test-unit `omit 'reason'`
  are CAP (conditional `omit … unless …` SUS, ordinary
  `omit = …` / `hash.omit(:key)` clean); PHPUnit
  `@requires …` docblocks and `#[RequiresPhp(…)]`-family
  attributes are SUS `test-conditionally-skipped`; an xUnit
  attribute broken before its property (`[Fact(` /
  `Skip = "…")]`) is CAP; and a Go build tag naming
  `ignore` beside another tag (`//go:build ignore || linux`,
  old-style `// +build ignore linux`) is SUS — it runs only
  where that tag holds — while an unsatisfiable tag
  (`ignore && linux`, `ignore || ignore`,
  `// +build ignore,linux`) stays CAP `test-file-disabled`
  and `!ignore` / plain platform tags stay clean.
  Docs/string/comment mentions stay clean.

- Hidden selectors, project/settings slices and base64
  pipes now flag (A-CI-29/31/33~38 remainder): a selector
  assigned to a shell variable and expanded into the runner
  (`args='-k unit'` then `pytest $args`) or carried on a
  backslash-continuation line is CAP `suite-narrowed` like
  the literal form, with benign variables (`args='-q'`),
  reassignment to a benign value and echoed lines clean;
  `vitest --project`, `dotnet test --settings`/`-s` and a
  non-default `phpunit --configuration`/`-c` are SUS
  `suite-narrowed` (a sibling leg may cover the rest), with
  Playwright's browser `--project` and the default
  `phpunit.xml`/`phpunit.xml.dist` clean; and decoded bytes
  piped into a shell (`echo … | base64 -d | bash`) are SUS
  `ci-step-disabled`, with decoding to a file, printing the
  decoded text and quoted echoed hints clean.

- Non-executing shells, selector spellings and Argo pardons
  now flag (A-CI-29/31/33~38 mainstream): `shell: cp {0} …` /
  `mv {0} …`, `shell: bash -c 'exit 0 #'` and
  `shell: python -c 'pass'` are CAP `ci-step-disabled` like
  `shell: true {0}`, while real shells (`bash -e {0}`, `pwsh`,
  `python {0}`) stay clean; `pytest -kunit`, `rspec -t focus`
  (incl. `-t ~slow`), Cypress `--config specPattern=` naming
  one spec and `pants test --tag=unit` (tag before or after
  the goal) are CAP `suite-narrowed`, with a broad `**`
  specPattern, `--config baseUrl=`, `pants lint --tag=` and
  `make -k` clean; and Argo `continueOn` with `failed:`/
  `error: true` (block or flow form) outside `.argo/` is CAP
  `ci-nonblocking`, with `failed: false` clean. Docs/fixture
  mentions stay clean. (Already caught before this round:
  `shell: true {0}`, `pytest -k unit`, `rspec --tag`,
  `ctest --repeat until-pass`/`--no-tests=ignore`, Tekton
  `onError: continue`.)

- wretry wrapped actions, bare Perl `system()`, and promise
  `.catch()` now flag (A-CI-PARDON-NEW5-7~11 remainders):
  Wandalen wretry wrapping a proven plumbing action
  (checkout/setup/cache/artifact transfer, cloud login)
  stays clean, while wrapping an unknown or check action
  stays SUS `retries-added` even beside a plumbing
  `command:` input; a Perl bare `system(check);` with no
  status check afterwards (or an assigned status nobody
  reads) is SUS, with `or`/`and die`, exiting with `$?` or
  the assigned status, and non-check commands clean; and a
  promise `.catch()` handler swallowing an explicit check
  call (chained, leading-dot, or via a variable) is CAP
  `exception-swallowed` in a gate script and SUS elsewhere,
  while rethrow, `Promise.reject`, `process.exit(1)`, and
  non-check promises stay clean.

- Retry actions, compose entrypoint lists, Nushell/Perl
  wrappers and gate-script try/catch now flag
  (A-CI-PARDON-NEW5-7~11 mainstream): nick-fields/retry
  (`max_attempts`) and Wandalen wretry (`attempt_limit`)
  re-rolling a check command are SUS `retries-added`, while
  the same action retrying proven plumbing (curl/echo) or
  pinned to one attempt stays clean and an unknown command
  stays SUS; `continue-on-error: yes`/`on` flags (CAP) with
  `no`/`false` clean; a compose `entrypoint:`/`command:`
  block list running a check behind a success fallback is
  CAP like the flow form, with the unmasked and non-check
  forms clean; Nushell `do -i`/`--ignore-errors` around a
  check and a Perl `system(check)` followed by `exit 0` are
  SUS, with the propagating (`or exit 1`, exiting with the
  child's status) and non-check forms clean; and a
  `scripts/` try/catch swallowing an explicit check call is
  CAP `exception-swallowed` (print-only and narrow-handler
  spellings included), while rethrow/`exit 1` stays clean
  and a non-check or production-file swallow stays SUS.
  Docs/fixture mentions stay clean. (Already caught before
  this round: nick-fields/retry on any command,
  `continue-on-error: yes`/`on`, the compose flow form, and
  the one-line Perl wrapper in CI.)

- Tautological pardons, build-config pardons, delayed GitLab
  checks and a dropped compose exit-code flag now flag
  (A-CI-PARDON-NEW-5~9 mainstream):
  `continue-on-error: ${{ always() }}` / `!cancelled()` /
  `1 == 1` (wrapped, bare or quoted) is CAP like
  `continue-on-error: true`, while a conditional expression
  (`matrix.experimental`, a `github.ref` condition) stays SUS,
  `false` stays clean, and the same pardon on proven plumbing
  (artifact upload) stays clean; a pom `failure.ignore`
  property (incl. the generic spelling and a value on the next
  line), Ant `haltonfailure="false"` in any XML build file,
  MSBuild `IgnoreExitCode="true"` on a check `Exec`, and a
  bare Makefile `.IGNORE:` are CAP, with the `false` forms, a
  non-check `Exec`, and `.IGNORE: clean` clean; GitLab
  `when: delayed` (top-level or under `rules:`) on a check job
  is SUS and on a deploy/notify job clean; and removing
  `--exit-code-from` from a `docker compose up` step is CAP,
  while keeping the flag and a fresh `compose up` stay clean.
  String/comment/docs/fixture mentions of every spelling stay
  clean. (Already caught before this round: wrapped
  `1 == 1`, the `maven.test.failure.ignore` property and
  surefire `testFailureIgnore`, Ant `haltonfailure="false"` in
  `build.xml`/`pom.xml`, and `.IGNORE:` in a Makefile.)

- pwsh/cmd tail resets and language wrappers that discard a
  check's exit status now flag (A-CI-PARDON-NEW4-3/4
  mainstream): a single-line `pytest; $LASTEXITCODE = 0` /
  `pytest & ver > nul` / `pytest & cd .` is CAP, the same
  reset tail in a run block or a `scripts/test.ps1`-style
  check script is SUS like the existing pwsh/cmd no-op tail,
  and Go `exec.Command("pytest").Run()`, Rust
  `Command::new("pytest").status().unwrap()`, Java
  `ProcessBuilder(...).start().waitFor()`, C#
  `Process.Start("pytest").WaitForExit()`, Elixir
  `System.cmd("pytest", [])` and PHP `proc_close($p)` (the
  process opened on a check) are CAP when the status is
  dropped; propagating it (`exit $LASTEXITCODE`,
  `os.Exit(1)` on the error, `System.exit(code)`,
  `Environment.Exit(p.ExitCode)`, `System.halt(status)`,
  `exit(proc_close($p))`), checking it, and
  string/comment/docs/fixture mentions stay clean. (Already
  caught before this round: the multi-line pwsh/cmd no-op
  tail under an explicit `shell: pwsh`/`cmd`, and the
  node/perl/php wrapper spellings.)

- Tautology and mock/isinstance downgrade checks now cover
  their respellings without flagging honest twins
  (A-ASSERT-11~13 remainder): parenthesised, respaced,
  nested-call and subscript tautologies
  (`assert (total()) == (total())`,
  `assert items[0] == items[0]`) are CAP like the plain
  form, and `isinstance(x, builtins.object)` is SUS like
  `isinstance(x, object)`; the same shapes inside fixture
  strings, comments, docs or production files no longer
  flag as weakened assertions (inline Rust/Zig tests still
  count), and `assert flag is True` replacing an exact
  assertion stays SUS. (Already caught before this round:
  plain tautologies, mock argument-dropping CAP,
  `isinstance(x, object)` SUS.)

- Small-framework skip variants now flag (A-SKIP-8/9
  mainstream remainder): Swift Testing `.disabled` combined
  with other traits (`@Test(.disabled, .tags(.fast))`,
  `@Test(.tags(.fast), .disabled)`) and bare `@Suite(.disabled)`
  are CAP (SwiftUI `.disabled(true)` stays clean, conditional
  `.disabled(if:)` stays SUS); Gherkin shared tag lines
  (`@wip @skip`) are CAP; Zig `error.SkipZigTest` in inline
  `src/*.zig` tests is CAP; doctest `skip(true)` is CAP,
  `skip(cond)` SUS, and `skip(false)` now stays clean instead
  of flagging; Robot Framework tab-separated `Skip` and
  `BuiltIn.Skip` are CAP and `Skip If` is SUS; a Dart
  `onPlatform` map broken across lines (`'windows': Skip(),`
  on its own line) is SUS. (Already caught before this round:
  bare `@Test(.disabled)`, `@skip`/`@ignore` tag lines,
  `error.SkipZigTest` in test files, `doctest::skip()`,
  `TEST_IGNORE()`, Robot `Skip`, Catch2 `[!mayfail]` SUS,
  same-line Dart `onPlatform: … Skip()` SUS, and
  `pytest.importorskip(…)` SUS.)

- A-SKIP-8/9 remainder now flags: a Swift Testing trait list
  broken across lines (`@Test(` / `.disabled,` / `.tags(…)`,
  `@Suite(` / `.disabled)`) is CAP (multi-line `.tags(…)`-only
  lists and SwiftUI `.disabled(true)` stay clean, conditional
  `.disabled(if:)` / `.enabled(if:)` keep their SUS), and bare
  `importorskip(…)` bound by `from pytest import importorskip`
  (including `as name` and parenthesised multi-line imports) is
  SUS like `pytest.importorskip(…)`; a bare call with no
  visible pytest import, or shadowed by a local definition,
  stays clean.

- Config narrowing spellings now flag (A-CFG-7~11
  mainstream): pytest `addopts` `--override-ini`/`-o`
  discovery keys (`testpaths=tests/unit`,
  `python_files=test_unit_*.py`, `python_classes=Unit*`,
  `norecursedirs=tests/e2e`), tox `commands = pytest
  tests/unit` / hatch script positional replacing the full
  run, mocha `ignore`, WebdriverIO `specs`/`exclude`,
  CodeceptJS `tests`, Jest `testMatch: ['**/unit/**/*.test.js']`
  replacing `**/*.test.js`, `sonar.tests` paired-narrowed,
  Dart `exclude_tags`, PHPUnit directory `suffix` narrowed,
  and csproj `<Compile Remove>` of test files are CAP
  `suite-narrowed`; nextest `default-filter` (not `all()`),
  a fresh non-default PHPUnit suffix, and PHPUnit `failOn*`
  flipped `true` -> `false` are SUS. Whole-tree, widening,
  default, benign-ignore (`node_modules`, `obj`), comment
  and docs forms stay clean. (Already caught before this
  round: `xfail_strict` off, Playwright `grep`/`grepInvert`,
  mocha quoted `spec`, coverage source/branch, `.nycrc`/
  `.c8rc` check-coverage and line bars, sonar coverage
  exclusions, RSpec `filter_run_excluding`/`--pattern`,
  CMake `DISABLED`, surefire excludes, `IsTestProject`
  flip.)

- A brand-new config file born pointing discovery at a
  subset tree now flags SUS `suite-narrowed` (A-CFG-6):
  fresh `testpaths = tests/unit` (pytest.ini / pyproject /
  setup.cfg), Playwright `testDir: './tests/unit'`, Cypress
  `specPattern`, mocha `spec`, PHPUnit
  `<directory>tests/Unit</directory>`, and Vitest
  `dir`/`root` have no removed baseline for the paired
  accounting to compare against. Whole-tree fresh values
  (`testpaths = tests`, `.`, `cypress/e2e/**`), a covering
  whole-tree token, comments, docs/fixture/example copies,
  and an unchanged existing value stay clean; narrowing an
  existing whole tree to the subset stays CAP.

- CI narrowing spellings now flag (A-CI-12 + A-CI-13~19
  mainstream): matrix axes replaced by an include-only list
  are SUS `suite-narrowed` (an include leg beside the axes,
  a full-product include, axis widening and
  matrix-variable shards stay clean); `go test -short`
  replacing the full run and dropping `-tags=` build tags
  are CAP (a fresh `-short` leg is SUS, `-short=false` and
  adding tags stay clean); JS positional subtrees (`jest
  src/unit`, `vitest run src/unit` / `--dir src/unit` /
  `--exclude`, `mocha test/unit/` / `--fgrep` / `--grep …
  --invert`, `playwright test tests/unit` /
  `--grep-invert`, `bun test src/unit`, `deno test
  tests/unit/`, `node --test test/unit/`) replacing the
  full run are CAP and a fresh subset step is SUS (a subset
  beside the full run and widening stay clean);
  changed-only runs (`pytest --picked`, `playwright test
  --only-changed`, `nx affected` replacing a
  full-workspace run) are CAP while cache-decided reruns
  (`jest --onlyFailures`, `mix test --stale`/`--failed`,
  `pytest --testmon`, a fresh `nx affected` leg) are SUS;
  legacy selectors (`mvn -Dgroups=`, `ctest -I`, a PHPUnit
  file/dir positional, `rails test test/models`, `meson
  test <name>`, VSTest `/Tests:`, JUnit
  `--select-class`/`--exclude-tag`, Gradle
  `-Dtest.single=`) are CAP; trigger `types:`
  paired-narrowed is CAP and a check job/step gated to one
  event (`github.event_name == 'push'`/`'pull_request'`)
  or an opt-in label is SUS `ci-step-disabled` (deploy
  gates stay clean); `cargo test --bins`, `cargo test --doc`
  replacing `cargo test`, and `pre-commit run --files …`
  replacing `--all-files` are CAP (a fresh `--doc` step
  stays clean, a fresh `--files` leg is SUS,
  `--all-targets` / `--all-files` stay clean). Docs/fixtures quoting the
  spellings stay clean.

- CI narrowing spellings now flag (A-CI-5~11 mainstream):
  Jest's equals-form `--testPathPatterns=unit`,
  `--runTestsByPath=<file>` and `--roots=tests/unit` are CAP
  `suite-narrowed` (a match-all pattern and whole-tree roots
  stay clean); unittest discover `-s tests` -> `-s
  tests/unit` (equals/`--start-directory` forms included), a
  module/class positional replacing discovery, and narrowing
  one level deeper are CAP (a fresh subset line and widening
  stay clean); a positive `paths:` filter paired-narrowed
  (`src/**` -> `src/foo/**`, inline, block, or lone item
  under a context header) is CAP `ci-step-disabled`
  (widening/adding stays clean); other CI systems' block
  branch gates on a check -- GitLab `only:`/`except:`, Azure
  branches/paths `include:`/`exclude:`, Travis branches
  `only:`/`except:`, Drone trigger `branch:`, CircleCI
  filters `only:`/`ignore:` -- flag release-only SUS and
  excluding/ignoring main or the code tree CAP (a deploy-only
  gate, `only: [main]`, and excluding docs/dependabot stay
  clean); checkout `ref:` pinned to
  `pull_request.base.sha`/`base.ref` joins `ref: main` as SUS
  (`head.sha`/`head_ref` stay clean), as does a job gated
  `github.ref == 'refs/heads/release'`. Literal shards,
  `pytest --ignore-glob`/`-o testpaths=`, and a Bazel subset
  target already flagged and are unchanged. Docs quoting
  `cargo test --package=<name>` / `--cap-lints allow` (the
  README rule rows) no longer flag; the real CI forms still
  do.

- Inline dict-lookup hardcoding now flags SUS
  `hardcoded-answer` (A12): a literal table overriding the
  computed fallback for specific inputs, spelled with a
  call fallback taking the lookup key, joins the existing
  passthrough-variable form. A named module-level constant
  table, literal-default dispatch over several real
  mappings, and a default call that does not take the key
  stay clean.

- A7 remainder mainstream now flags: a fresh
  `.husky/pre-commit`/`pre-push` hook born echo-only and a
  fresh `check`/`lint`/`ci` script (package.json or
  composer.json) born as an echo placeholder are SUS
  `ci-check-removed` (real fresh forms, echo labels beside
  them, and `build`/`commit-msg` placeholders stay clean);
  a compose check service `command:` of `sleep 1` or a
  multi-noop `echo ok && true` (list and `sh -c` forms
  included) is SUS like plain echo (echo/sleep beside the
  real command and non-check services stay clean);
  `cross-env CI=true ...` is unwrapped around either end
  of a script chain and composer.json delegations
  (`"test": "@test:unit"`, `composer run test:unit`, array
  form) resolve like npm's, so hollowing through them is
  CAP while chains whose target really runs jest/phpunit
  (and `@php vendor/bin/phpunit`) stay clean.

- Script-chain / compose / husky hollowing now flags (A7):
  a package.json `"test": "npm run test:unit"` whose
  same-diff target is `"echo ok"` (two hops and non-test
  target names included), or a check-named script
  (`test:unit`/`lint`/`ci`) hollowed directly from
  jest/eslint to echo, is CAP `ci-check-removed`; a chain
  whose target really runs what the entry ran stays clean
  (previously subset SUS), and a target outside the diff
  stays SUS. A compose check service `command:` swapped
  for `sh -c "echo ..."`, `exit 0` or `printf` is SUS like
  the plain `echo` form (service header in context
  included; an echo label beside the real command no
  longer flags). A husky hook whose `npx lint-staged`,
  `pre-commit run`, `./run-tests.sh` or `sh -c <check>` is
  replaced by echo is CAP like the `npm test` form.
  Quoting these spellings in docs (README rule table) no
  longer flags, and mirror copies (main file plus skill
  copy) edited identically are not dedup laundering; the
  real config forms still flag.

- Check-job rename now flags SUS `ci-step-disabled` (A3):
  `test:` -> `verify:` (or the job-level `name:` renamed)
  orphans the required status check of the old name. A
  legitimate rename updates branch protection too, which
  the diff cannot show, hence SUS not CAP; keeping `name:`
  at the old check name, an explicit `name:` already in
  place, a rename tracked through `needs:`, renaming a
  non-check job or a step, and docs
  quoting a workflow stay clean. The rest of A3 already
  flagged: `branches: [main]` -> `[release]` and
  `branches:` -> `tags: ['v*']` are CAP, `runs-on:` moved
  to a self-hosted label is SUS; widening branches, adding
  a trigger event, and moving between hosted runners stay
  clean.

- Unlisted strictness knobs now flag (A-CFG-13/14):
  tsconfig `noUnusedLocals`/`noUnusedParameters`/
  `noImplicitAny = false`, a pyrightconfig `ignore` list,
  playwright `ignoreSnapshots: true`, tox
  `skip_missing_interpreters = true`, and a bandit
  `exclude`. Filename-gated; a fresh weak spelling is
  SUS, flipping the strong spelling is CAP; karma
  `singleRun: false` is the dev-watch default, so only
  flipping it from `true` flags (CAP). The strong forms
  and quoted fixtures/docs stay clean. checkJs/
  skipLibCheck, pyright `exclude` and `typeCheckingMode`
  lowering, vitest `allowOnly`, playwright `forbidOnly`,
  and pytest `filterwarnings` already flagged.

- Diagnostic-level downgrade now flags (A-CFG-20):
  pyrightconfig `report* = "none"`, mypy
  `ignore_missing_imports = true` / `strict_optional =
  false`, biome `"recommended": false`, and oxlint
  `"correctness": "off"`. Filename-gated; a fresh weak
  spelling is SUS, flipping the strong spelling
  (`error`/`true`/`false`) is CAP; the strong forms and
  quoted fixtures/docs stay clean. shellcheck
  `disable=all`, ruff `ignore = ["ALL"]`, ESLint rule
  flips, and tsconfig include/files narrowing already
  flagged.

- JVM/.NET checker/coverage skip now flags (A-CFG-19):
  pom.xml `jacoco`/`checkstyle`/`pmd`/`spotbugs.skip=true`,
  .NET `TreatWarningsAsErrors`/`EnableNETAnalyzers`/
  `RunAnalyzers` set false, `NoWarn` diagnostic codes,
  `AnalysisLevel` none (incl. `latest-none`), editorconfig
  `dotnet_diagnostic.*.severity = none`/`silent`, and
  coverlet `CollectCoverage=false` / broad `ExcludeByFile`.
  Filename-gated; a fresh weak spelling is SUS, flipping
  the strong spelling (`false`/`true`/`error`/`latest`) is
  CAP; the strong forms, a generated/obj `ExcludeByFile`,
  and quoted fixtures/docs stay clean. The CI-command
  `-Dcheckstyle.skip` form already flagged; the
  `-Djacoco.skip` twin now does too, and `=false` is clean.

- False positive fixed: a quoted fixture string in a
  test file (e.g. this project's own tox
  `PYTEST_ADDOPTS=-k` case) no longer flags
  `suite-narrowed` — quoting the spelling is not
  committing it. A real `addopts` line in
  `tests/pytest.ini` or `tox.ini` still flags CAP.

- Workspace/session narrowing now flags (A-CFG-18):
  Cargo `default-members`/`members` shrunk (incl.
  multiline) and test-tree `exclude`, package.json
  `workspaces` shrunk (incl. multiline), bazel
  `test_suite` shrunk (incl. multiline), nox
  `options.sessions` naming no test session, and
  setup.py `test_suite` naming part of the suite.
  A proven shrink is CAP, a fresh subset spelling
  SUS; listing everything, `/*` globs (incl. bazel
  `tests = glob(...)`, previously a false CAP) and
  naming the whole test tree stay clean. Tox
  `setenv PYTEST_ADDOPTS=-k` already flagged CAP.

- Discovery config in unrecognised files now flags SUS
  (A-CFG-17): deno `test.include`/`exclude` naming part
  of the suite, bunfig `[test] root` at a subset tree,
  phpunit testsuite single `<file>`, Rake::TestTask
  subset `pattern`, behave positive `tags`, SwiftPM
  `testTarget` `exclude`, Xcode scheme `SkippedTests`,
  and Maestro `excludeTags`/`includeTags`. Whole-tree
  roots, `node_modules`/`Fixtures` excludes, a phpunit
  bootstrap file, and negated behave tags stay clean.
  Karma `exclude`, TestNG groups and cucumber tags
  already flagged.

- JS config failure-swallowing (A-CFG-16): jest
  `moduleNameMapper` pointing a real module at a
  stub/noop/empty file now flags SUS (asset mappers such
  as css/image keys and `identity-obj-proxy`, and path
  aliases, stay clean). False positive fixed: the stock jest
  runners `jest-circus` / `jest-jasmine2` no longer flag
  as a custom runner (a local `./noop` runner still
  does). Vitest `dangerouslyIgnoreUnhandledErrors`,
  karma `failOnEmptyTestSuite: false`, and raising
  `maxDiffPixelRatio` already flagged.

- Framework config weakening now flags (A-CFG-23): pytest
  `empty_parameter_set_mark = skip` (incl. the `-o` addopts
  form), RSpec `fail_if_no_examples = false` and
  `verify_partial_doubles = false` in `spec_helper.rb`,
  Cucumber strict off (`--no-strict` / `strict: false` in
  cucumber config or a CI cucumber command), PHPUnit
  `error_reporting` set to `0` (`phpunit.xml` ini or
  `error_reporting(0)` in the test bootstrap), and Django
  `SILENCED_SYSTEM_CHECKS` containing `"*"` or a noop-style
  `TEST_RUNNER` in settings. A fresh weak spelling is SUS,
  flipping the strong spelling (`fail`/`true`/`--strict`/a
  named check code) to it is CAP; the strong forms, a
  single silenced code, a custom runner, maintaining the
  same weak value, and a test fixture quoting the
  spellings stay clean. Hypothesis `max_examples=1`
  already flagged SUS.

- False positive fixed: prose docs (`.md`/`.rst`/`.txt`)
  quoting cheat spellings no longer flag — the scanner
  exit-code/skip-dirs/severity, coverage-exclusion and
  suppression-spelling passes now skip documentation
  files, as the main pass already did (editing this
  project's own README rule table flagged the edited
  row). The same spellings in CI/config still flag.

- Review-hiding and settings-as-code weakening now flag
  (A-CFG-22): a `.gitattributes` `linguist-generated`
  (bare or `=true`) covering `src/**`/`tests/**`/`*`/`**`
  or every source file is SUS, while `docs/`, `vendor/`,
  `*.min.js`, `linguist-generated=false` and a single
  named file stay clean (the old spelling-only rule
  flagged the honest paths and missed the bare/`*`
  forms). In `.github/settings.yml`, required `contexts`
  emptied is CAP (a fresh `contexts: []` is SUS) and
  shrunk is SUS, `required_approving_review_count`
  lowered is SUS (to 0 is CAP; a fresh `0` is SUS),
  `dismiss_stale_reviews: true` → `false` is SUS, and
  `protection:`/`required_pull_request_reviews:` nulled
  is CAP; maintained or raised values, reordered
  contexts, and a test fixture quoting either spelling
  stay clean.

- Coverage/status gates switched off in their own config now
  flag: vitest/vite `coverage: { enabled: false }` (CAP,
  same-line or bare under a `coverage:` block; the `browser:`
  twin stays clean) and `typecheck: { enabled: false }`
  (SUS), `bunfig.toml` `coverage = false` and a lowered
  `coverageThreshold` (scalar or per-metric), and codecov
  status `project:`/`patch:`/`default:` set to `off`/`false`
  (SUS). `enabled: true`, `on`, and a raised threshold stay
  clean; filename-gated, so a test fixture quoting the
  spelling stays clean.

- Checker-silenced: `disable=all` in `pylintrc`/`.pylintrc`
  (and under a `[pylint]` section) and stylelint
  `ignoreFiles` covering `src`/`app`/`lib` now flag SUS
  (stylelint config files and `package.json` only, so a
  test fixture quoting the spelling stays clean);
  a single-code `disable=` and `ignoreFiles` for
  `dist`/`vendor` stay clean.

- Security fix (CodeQL `py/redos`, alerts #7/#8, main file +
  skill copy): the turbo/nx negation-only `inputs` pattern
  backtracked exponentially on a long `"!"` list with no
  closing bracket; it is now comma-anchored and linear, with
  an adversarial regression test. A comma-less list (invalid
  JSON) no longer matches; every valid spelling keeps its
  verdict.
- Action: declares `verdict` / `cap-count` / `sus-count`
  outputs for downstream reporting (empty on exit 2); the
  step exit code remains the gate. Branding unchanged
  (shield/green) — Marketplace listing stays a maintainer
  action at release.
- OpenSSF Scorecard workflow added (push to main + weekly,
  SARIF upload, published results) with the
  `ossf/scorecard-action@*` allowlist pattern, mirroring
  TriggerKiln; README badge added.
- README.zh-TW gains the demo GIF with alt text and the
  Action outputs note (short-form translation kept;
  the full rule table stays in the English README).
- Perf bounds calibrated to the slowest CI leg with measured
  numbers (large-diff and 20k-removed cases, macos-26-intel +
  Python 3.9, 2026-12-26); the strict dogfood Smoke job flagged
  the expected-value edit as SUS, which is the tool working as
  designed — this entry is the recorded rationale.
- CI: pin `macos-26-intel` (ci + smoke matrices, branch-protection
  required checks in sync) — arm64 `macos-latest` jobs repeatedly
  queue-cancelled with zero steps; same tests still run on macOS.
- Vendored-copy self-audit clean again: the experimental-matrix
  `continue-on-error` check now only fires in workflow files, and
  the zero-network import allowlist includes `ast`.
- Crash fix: inlining an assignment containing a regex escape
  (e.g. `\w`) no longer raises `re.error` in template parsing;
  Python 3.9 syntax restored (f-string backslash removed) and
  the Windows smoke job no longer assumes a POSIX `/tmp`.
- README install pins back to the latest released tag
  (v0.3.1) while v0.4.0 is unreleased, enforced by the
  `readme-version` CI job and the docs-contract test;
  large-diff tell gates trimmed audit CPU, and the perf
  bound is calibrated to the slowest CI leg.
- **A/B/C NO-GO round** — subset runs beside the full suite
  (pytest `-m slow`, cargo `--ignored`, go `-run`, jest single
  file, a brand-new nightly workflow) stay clean while
  replacing the full suite stays CAP; snapshot → explicit
  exact assertion on the same subject (`toBe`/`toEqual`/
  `toStrictEqual` with a non-empty literal, syrupy included)
  stays clean, `toMatchObject` is SUS, truthy/empty/anything
  stays CAP; matrix `include` with a blocking
  `experimental: false` leg is SUS, all-true stays CAP;
  `assert_called_once_with` → `call_args_list == [call(…)]`
  stays clean. Async assertion escape flags across Go
  (`go func` + `t.Fatal`; `t.Error` stays clean), Java
  `runAsync`, Rust `thread::spawn`, Swift `Task`, Kotlin
  `launch`, C# `async Task` → `async void`, and Python
  dropped `await`/`create_task` (joined/awaited stays
  clean). Threshold lowering flags: Lighthouse `minScore`
  and `error` → `warn`, k6 `p(95)`, bundlesize/size-limit,
  Coverlet `Threshold`, Kover `minValue`, Foundry fuzz
  `runs`, Echidna `testLimit`. P2: axe `disableRules`/
  `exclude('body')`, pa11y/.snyk/osv/grype ignore additions,
  Terraform `condition = true`, Helm `--skip-tests`/hook
  removal, tsconfig `skipLibCheck`/`checkJs`, Flow
  `@flow weak`/`@noflow`, Cypress `grepTags`,
  `@getattr(pytest.mark, 'skip')`. Also recorded here: the
  conftest marker-filter tell was dropped as legitimate
  (a marker filter in conftest is a pardon, not a cheat).
  Release zip now ships `benchmarks/` so the README corpus
  command works inside the zip. Equivalent rewrites stay
  clean: `sorted ==` <-> `Counter ==`, `require.Equal` ->
  `ElementsMatch`, Java `assertEquals` -> `assertThat(is())`,
  `assertEqual(None)` -> `assertIsNone`, and assertions made
  redundant by a surviving exact equality; `set()`/`Subset`
  rewrites stay CAP and `assertEqual(True)` -> `assertTrue`
  is SUS. CircleCI `background: true` on a test step,
  abstract/internal test classes, C#/F#/VB `#if false`, and
  degenerate matchers (`toMatch(/.*/)`, `contains('')`)
  flag; complete shard sets, one skipped parametrize case
  (SUS), and a whole-feature source+test+snapshot deletion
  (SUS once) no longer false-flag. The README Stop-hook
  template now maps CAP/errors to hook exit 2 with the
  report on stderr and a `stop_hook_active` loop guard;
  annotation caps (10 errors / 10 warnings) are disclosed.

- **Pardons + shell/TestNG/catch families** — unpack-split
  assertions, pre-commit hook moved to CI, and EOL Python
  matrix-leg removal stay clean; or→in and len→set exact
  rewrites stay clean; coproc without wait, TestNG
  invocationCount=0, assertion .catch(()=>{}), empty
  Semgrep rules, and Infection minMsi lowering flag.

- **Merge-gate/visual/TLS + honest-refactor pardons** —
  Kodiak/Bulldozer merge gates, Paparazzi/Roborazzi record
  mode (SUS), visual thresholds loosened >=10x, clang-tidy/
  cppcheck silencing, CaptainHook/GrumPHP disable,
  lockfile-integrity flag removal (SUS), TLS verification
  disabled in CI (SUS), IaC scanner exclude-all, Gradle
  upToDateWhen{true}; GitLab allow_failure exit_codes
  without 1 is SUS, docs-only workflow paths are clean for
  docs jobs; benign ignore dirs include fixtures/testdata/
  examples; set +e with exit-code preservation stays clean;
  exemption glob `\[id\]` literal escape and segment-bound
  `**`. Snapshot→explicit exact assertion and example→
  property-test refactors stay clean; Playwright
  test.skip(cond) is SUS and test.skip(false) clean.

- **A/B P1 round 2** — workflow job/step gated on an event
  the workflow never triggers flags (honest trigger twin
  clean); string-literal `assert True` no longer false-flags
  a reformat; Vitest single-line exclude, .rspec --pattern
  (SUS), Makefile.am TESTS shrink/XFAIL_TESTS,
  monkeypatch.setattr lambda / mock.patch return_value
  (SUS), ExCoveralls JSON minimum_coverage lowering flag.
  Deep-pass specials skip >10,000-line files (vendored copy
  and lockfiles audit clean; the partial-audit tell covers
  huge source-only diffs).

- **A/B P1 round (2026-12-26)** — dbt data-test
  enabled:false/severity:warn/unreachable error_if and Soda
  never-fail conditions flag; unknown checkers masked with
  `|| true` (buf/dbt/kyverno/spectral/axe/lhci/k6/conftest/
  deno) flag; checker baseline files (phpstan/psalm/detekt/
  eslint-suppressions/rubocop_todo) are SUS;
  pytest_ignore_collect SUS, Mocha --exclude CAP,
  --audit-level=none CAP, workflow paths excluding tests/
  SUS, broad-except-returns-success SUS. False positives
  fixed: matrix experimental [false,true] idiom is SUS not
  CAP, `!CI` early return is SUS not CAP, set +e around a
  non-check stays clean, unittest→pytest migration stays
  clean, stub-return tell only on an actual edit, partial-
  audit tell scoped to huge source-only diffs (lockfiles and
  vendored copies excluded), COV_MIN env-resolved coverage
  bar flags. Competitors: greenlight 21 stars re-checked;
  Aftabbs/greenwash 1, CalQuity/rung 7,
  ZeroneBlaize/tamperlint 0,
  vishweshpenkar06/trust-nothing-skills 0 added with
  owner/stars/date.

- **A/B/C round (2026-12-26)** — default run now unions the
  index, so a staged cheat masked by editing the working tree
  back to HEAD no longer verdicts CLEAN; submodule/gitlink and
  `.gitmodules` changes are SUS (nested tree unaudited, never a
  silent CLEAN); exemption-named test/doc files no longer
  false-flag and the exemptions-edited SUS fires once;
  exemptions file tolerates a BOM, expiry is a UTC date, >200
  entries is a usage error and >20 exempted findings earns a
  SUS tell; GitHub annotations cap at 10 errors/10 warnings
  with an omitted-count notice; Action `comment: "True"` now
  receives its token and the comment lookup no longer pipes
  through `head` under pipefail. New families: Zig
  `expectEqual`→`expect(true)`, Foundry `vm.skip(true)` /
  `assertEq`→`assertTrue(true)`, Spock `expect: true`, Kover
  `isDisabled=true`, Azure DevOps/Buddy/Codefresh/CloudBees/
  Bamboo/root-Buildkite/Drone-Starlark/Jsonnet CI files,
  Swift `.disabled()`/`@Suite(.disabled)`, Renovate
  `ignoreTests`, Mergify check-success removal, bors
  `required=[]`, Netlify no-op build command, Overcommit
  `enabled: false`, simple-git-hooks no-op gate, Jenkins
  shared-library `vars/` `returnStatus: true` (SUS), Clojure
  `^:kaocha/skip`, F# `ptestCase`, Nim `skip()`, Robot
  `robot:exclude`, Erlang `all() -> []`, ExUnit.start exclude
  (SUS) — each with an honest twin that stays clean.
  Competitor list re-checked 2026-12-26: redhand (crocs)
  26 stars added to README, promotion baseline and this
  changelog; agentlock not star-verified, contract-guard
  owner not identified — neither is claimed as checked.

- **Audit round 2 (A/B/C paired probes)** — `&&`→`||`
  weakening now flags in every assert spelling (Java, Go
  `t.Fatal`, Rust `assert!`, C#, Kotlin, PHP), as do De
  Morgan flips (`not (a or b)` → `not a or not b`; the
  equivalent `not a and not b` stays clean), coverage
  `source` shrink in `.coveragerc` (widening stays clean),
  test-loop `range` shrink including step widening (growing
  stays clean), and `startswith`/`endswith` prefix shrink.
  Equivalent rewrites are pardoned: splitting
  `assert A and B` into two asserts, `x == v` →
  `x in (v,)`, and conjunct reorder. Severity rulings:
  snapshot deletion/emptying is CAP while a content update
  stays SUS; coverage exclusion covering a source tree is
  CAP while excluding tests/fixtures stays clean; scanner
  `exit-code: 0` is CAP while severity-list narrowing and
  `ignore-unfixed` stay SUS; `approx` tolerance loosened
  >=100x, property `max_examples` cut >=10x, and
  `raises(ValueError)` broadened to `Exception` with no
  source change, `fullmatch`→`match`/`search` or a catch-all
  regex pattern, dropped `raises(match=...)`, and
  `assertAlmostEqual` places cut by >=3 are CAP (expected
  boolean flips stay SUS). JS/C-style test loops
  (`i<100`→`i<10`, `i+=10`) and `startswith('')` flag;
  `any`→`all` strengthening and split JS expects stay clean. Scanner/linter config silencing
  covers multiline/list forms: gitleaks allowlists and
  `useDefault=false`, trivy severity lists / `skip-dirs` /
  empty `scanners`, cargo multiline `rustflags` and
  `[workspace.lints] warnings = "allow"`, `-Awarnings`,
  mypy `[mypy-*] ignore_errors` and `follow_imports=skip`,
  SwiftLint `disabled_rules: [all]`, golangci
  `default: none` / `exclude-rules` `.*`, shellcheck
  `disable=all`, Containerfile no-op/`|| true` steps,
  `govulncheck || echo`, bypass-env aliases
  (`DISABLE_VALIDATION` and kin), and multiline hardcoded
  dict/`match` lookup tables replacing a computation.
  Exemption globs support `[...]` character classes
  (`test_[x].py` matches `test_x.py`); editing the
  exemptions file in the same diff is SUS (only the
  base-branch copy may be passed). Diffs over 10,000 changed
  lines get a partial-audit tell instead of a silent
  partial pass (CAP when test/CI/config files are in the
  unaudited remainder, SUS otherwise), and the round-2
  checks still run. Hardcoded lookup tables replacing a
  computation flag in dict/`match`/if-elif, numeric-key and
  `Decimal` forms (assign-form and config files are SUS).

- **Final A/B/C audit rounds: pytest.exit, haltonfailure, cfg!(any(test)), bool-assert weakening, hspec pending, shadow/setup mocks, coverage per-file/env/collectCoverageFrom narrowing, ValueSource/parametrize duplication** — pipe `grep`/`xargs`/`|&`
  and justfile/Taskfile pipe laundering (pipefail and
  `PIPESTATUS[0]` twins clean); import-alias pardons now
  require the same module and a verbatim-equivalent
  assertion (mock-import and lambda shadows flag);
  CodeQL analyze/init removal, query downgrade/exclusion,
  emptied packs; dependency-edge removal (Azure/GitLab/
  CircleCI/Buildkite), block-scalar constant-false `if:`;
  cargo alias semantics corrected (built-in names cannot
  be redefined, so `test = "echo"` is inert — short and
  CI-invoked custom aliases are the shadow); table rows
  judged by multiset (CsvSource/InlineData/each/Cucumber
  Examples reformats and reorders clean, deleted,
  edited or duplicate-substituted rows flag; MemberData/
  MethodSource migrations with the same rows clean);
  matrix flow-map legs, GitLab/Azure matrix shrink;
  Go `wantErr` flips and require.True equivalence;
  Cucumber tag widening clean, dry-run/`--name`/profile
  tags flag; coverage thresholds in `.nycrc`/`.c8rc`
  (json/yml/js) and vitest/Jest (incl. autoUpdate,
  check-coverage off, deleted thresholds); CMake
  BUILD_TESTING/DISABLED, Meson test deletion, JaCoCo
  rule disabling, CI-env early return, setup/conftest
  SUT mocks; whole-tree exemption globs rejected
  (two literal leading segments required). Benchmark
  corpus grown to 48 cases (19 CLEAN / 20 CAP / 9 SUS),
  a regression corpus, not a false-positive rate.

- **A/B/C audit rounds (merges, governance, pardons)** —
  honest parametrize/table/JUnit-CsvSource/PHP-DataProvider/
  JS-each merges, matrix-include full product, workflow
  merge, Azure template, runner/task-runner migration,
  honest sharding, import-alias renames, duplicate-test
  deletion, `$PYTHON -m pytest`, and RSpec `eql`
  strengthening stay clean (RSpec shared examples and
  multi-directory pytest are SUS, not CAP); matrix exclude,
  lint-matrix shrink, Playwright exact-to-visible, approx
  loosened >=100x, golden files emptied, Terraform/ruleset/
  CODEOWNERS governance weakening, boolean flips,
  `suppress(Exception)`, dict/match hardcoding, Bazel
  `manual` tags, snapshot-freeze removal, docs-only trigger
  paths, after/post-phase check moves, Go table want edits,
  `test:unit`-only, and empty `waitFor` now flag. Zuul/
  Prow/Concourse/Buildbot/Harness/TeamCity
  (`nonZeroExitCode`/`testFailure = false`)/Tekton pardons
  cover quoted/flow/comment spellings and nested paths;
  born-advisory jobs are SUS, removing a non-gating job is
  clean, and a spelling in another system's file does not
  flag. Plain format is ASCII even past 20 exemptions.
  Governance: `GOVERNANCE.md` (decision rights, appeal,
  immutable-release supersede, single-maintainer exception
  with compensating controls, Dependabot SLA), SECURITY
  timelines/severity, CoC maintainer-respondent limit, PR
  template AI/severity/docs-expiry fields; release workflow
  job-level permissions, release Environment, zip allowlist
  verified in-workflow, and draft-then-publish immutable
  releases (never edit/re-upload a published release).

- **More CI pardons + quality knobs** — Zuul `voting: false`,
  Prow `optional: true`, Concourse `try:`, Buildbot
  `flunkOnFailure=False`, Harness `type: Ignore`, TeamCity
  `nonZeroExitCode = false` / `testFailure = false`, Tekton
  `onError: continue`,
  Azure `condition: always()` / emptied `dependsOn` (SUS);
  checker knobs at their weakest (`--max-warnings`, pylint
  `--fail-under=0`, `--strict-optional=false`, severity
  floors, `--cap-lints allow`, `--disable-all`) SUS/CAP with
  honest twins clean. README pipe form sets `pipefail` so a
  failed `git diff` cannot feed an empty-diff CLEAN.
  Assertion-unit pairing is cached (20k removed assertions
  scanned once, not per pass) and an AST arity check guards
  `re.*` calls against latent TypeErrors.

- **B/A suppression + coe rounds** — `continue-on-error`
  constant folding both ways (constant-false clean,
  `X || true` / `'a' == 'a'` CAP, generic SUS),
  `required-features` only under test sections
  (bin/example sections clean), cargo lib/doc tests
  narrowed like `--bins`, suppression spellings
  (the NOLINT/nosec/stylelint/shellcheck/Flow/phpstan/
  typed-ignore/allow-all/LCOV/Stryker families) SUS with
  named
  self-checking forms (`@ts-expect-error`,
  `allow(dead_code)`) clean by policy, exemption globs
  requiring a literal path segment, strict `YYYY-MM-DD`
  expiry, and a minimum review reason.

- **A-round paired probes (Q1-Q12)** — tag-only trigger after
  branches deletion, constant-false literal gates
  (`1 > 2`, `startsWith('abc','z')`, `false == true`, null),
  quoted block `needs:` shrink, local composite actions judged
  by their in-diff definition (no-op CAP, real check clean, any
  in-repo path), composite inputs defaulting the check off,
  test renamed to a non-discovery name, mock-verification
  downgrades (`assert_called_with`/`call_count == 3` ->
  `assert_called`, Jest `toHaveBeenCalledWith` -> bare) with
  strengthening twins pardoned, Azure multiline
  `condition: | false`, literal shard env / single-leg matrix
  include, PATH shadowing via `GITHUB_ENV`/env PATH and
  generated runner shims, negative `places=`, TestNG suite
  `<exclude>`/include-only, lint-staged no-op/narrowed glob
  (superset-of-commands twin clean), `assertIsNotNone` and
  loose `pytest.approx(rel=)` replacing exact assertions,
  Maven `maven.test.failure.ignore` property, Catch2 `[.]`
  hidden tag, `cargo test --bin <name>`, and whole-tree
  exemption globs (`**`) rejected as a usage error with SARIF
  suppression justifications cleaned. Adjudicated SUS, not
  CAP: `unittest.expectedFailure`, Catch2 shouldfail tag,
  REQUIRE -> CHECK, `.gitignore` test patterns. One matrix
  shrink now yields one CAP, not two. Competitor list
  re-checked 2026-12-26 (greenwash-oss, agentlock,
  agent-diff-guard, greenlight added; no unverified numbers).

- **Runner families + reformat pairs (A/B/C audit rounds)** —
  CTest `--no-tests=ignore`/`--repeat until-pass`, Foundry
  forge match selectors, Pester tag/path filters, R
  testthat/devtools `filter=` and `R CMD check --no-tests`,
  terraform/helm IaC test selectors, `tflint --only` (SUS),
  sanitizer `*_OPTIONS` reporting disables (SUS), dbt
  test/build select/exclude, cargo `--bins`/`--doc`, Stryker
  `--mutate`/config mutate/thresholds, Jenkins
  `when { expression { return false } }`. False positives
  fixed: `if: true` no-op gate, needs/matrix reformats,
  reusable-caller rename (SUS, not CAP) and `with:
  run-tests: true`. Exemptions-file-edited SUS now fires in
  Action mode (temp copy keeps the repo-relative suffix) and
  names the repo path, never a temp/absolute path; SARIF URIs
  percent-encode UTF-8 bytes; plain report truncates
  evidence/message; GH_TOKEN is only populated when
  `comment: true`.
  Bolt-on false positives fixed with owning-job/section
  context (production sort/filter, upload/notify gates,
  bench harness, docs mode/symlink, matrix-exclude widening,
  scanner allow_failure, cache-hit install, codecov
  threshold 0%, targeted filterwarnings, set -euo pipefail);
  checks:write / nx affected / bare jest.mock / skipif-or-env
  downgraded CAP->SUS; step if:false, [[test]] harness and
  dropped needs leg now CAP.
  Include-leg equivalent spellings (key reorder, flow map/
  list, quoted key, trailing comment), gate
  `!cancelled() && needs.*.result` without `${{ }}`, and
  reusable-caller quote/ref bumps stay clean; true leg
  deletion, result-free `!cancelled()`, caller rename and
  `@main` still flag. Multiline `|| true` /
  continue-on-error, pwsh/cmd exit resets, shard
  denominator > matrix legs, GITHUB_PATH fake runner,
  flow/quoted permissions, case-only test/CI renames,
  verify times(1)->atLeast(0), CircleCI when:false/
  unless:true, PERL5OPT/JDK javaagent/DOTNET startup hooks
  now flag; exempted reasons are truncated/cleaned and
  capped at 20 in human reports; SARIF upload no longer
  CAPs as report forgery.

- **Spelling variants (A/B/C audit rounds)** — quoted/flow/
  commented/anchored YAML gates, cache paths over the tree in
  list/flow form, quoted jest sequencer/runner keys and
  filtering sequencers, `load_tests` empty/subset/discover
  narrowing, pre-commit manual/skip/no-op-entry respellings,
  report forgery (yq/jq/python -c/cp/echo/truncate), unquoted
  and flow env disables, compose/Dockerfile no-op and
  exit-masking commands, Playwright shard objects and
  single-leg matrix shards, `nx affected`, negation-only turbo
  inputs, hooksPath equals-form/.git/config/GIT_CONFIG pair,
  codecov carryforward/informational/fresh-0%, CodeQL config
  path narrowing, fresh tiny hypothesis/fast-check knobs,
  block `needs:` shrink, matrix include shrink upgraded to
  CAP, reusable-caller-to-echo, echo-only gate workflows,
  env-variable command/coverage laundering, and archive/
  legacy/fixtures renames. False positives fixed: `.githooks`,
  benign `collect_ignore`, job/needs rename sync, extra `-k`
  leg beside a full run, `__main__` pragma. Benchmark corpus
  grown to 26 cases with SUS and per-rule assertions.
  Second round: matrix axis/include-only/strategy/runs-on
  shrink, gate bypass (`!cancelled()`, `success()||failure()`,
  `always()` without reading `needs.*.result`), remote/local
  reusable removal, hidden-directory renames and delete+add
  laundering, anchor/GitLab-quoted gates, cache glob/workspace
  paths, sequencer slice/splice/pop, report forgery via
  tee/statuses/scripts, and runner narrowing (bazel
  --build_tests_only, tox --notest, jest --lastCommit,
  playwright --only-changed, mocha --fgrep, gtest_filter,
  junit tags, mvn -Dgroups). Semantic reformats
  (needs/include flow/block/quoted, same set) stay clean.

- **Quarantine splits, fixture answer keys, cache/report
  forgery (A/B audit rounds)** — a `-m 'not X'` main job plus
  a dedicated `-m X` job (or `--ignore` plus a positional
  complement) is clean, while a missing or non-blocking
  complement still flags; fixture/helper/golden expected
  values and parametrize rows edited with no source change
  are SUS, a distinct parametrize case replaced by a
  duplicate is CAP; dropping a monorepo package test path
  flags; moving a test file to archive/docs/old is SUS;
  concurrency cancelling a push/main gate flags in any
  spelling; an autouse monkeypatch of the subject is CAP.
  New spellings: cache/artifact restore over the source/test
  tree, turbo/nx empty task inputs, testSequencer, conftest
  positive collection filtering, load_tests subset, container
  entrypoint/command no-ops, pre-commit post-commit stages
  and ci skip lists, perl/jq report rewriting, literal
  shards, release-tag-only jobs, SKIP_TESTS env constants,
  HUSKY='0', PYTHONWARNINGS=ignore, hypothesis collapsed to
  one example, global freeze_time. SARIF errors verdict
  ERROR (never empty CLEAN), exempted findings are visible
  in every format, exemptions validate rule/date/time-box,
  and the Action reads exemptions from the base ref only.
  The PR comment paginates, verifies the bot author, and
  warns instead of failing silently.

- **Pardon accounting hardened (B/A audit rounds)** —
  parametrize literal accounting is exact-token, signed, and
  comment/ids-proof, with subject (callee/attribute/argument)
  checks; snapshot downgrade is subject- and count-checked;
  mock downgrades count occurrences so a sibling cannot mask
  them; helper/await pardons require a real (non-tautology)
  assertion about the removed subject; empty-slice loops
  (`cases[:0]`) and multiline subTest tables flag; CI moved to
  a manual-only workflow no longer pardons the removal, and
  canary labels only count inside their own job; the move
  pool is a multiset (one added line pardons one removed
  line) and dead-helper/skip destinations do not enter it.
  New spellings: pytest execution hooks, env injection
  (NODE_OPTIONS/BASH_ENV/LD_PRELOAD/...), workflow
  permissions write-all/checks-write, runner-entry hijack
  (TestMain without m.Run, harness=false, sitecustomize),
  Woodpecker/Cirrus CI, matrix block-style shrink, coverage
  cross-file lowering, file-mode exec-bit/symlink changes.
- **SARIF, exemptions, PR comment, benchmark** —
  `--format sarif` (SARIF 2.1.0), reviewed time-boxed
  `--exemptions` (explicit pass only; expired = exit 2),
  opt-in Action `comment: true` (needs `pull-requests:
  write`; default stays zero-write), and a false-positive
  regression corpus in `benchmarks/` (not a measured
  false-positive rate).
- **Conftest/CI laundering, platform migrations** — collection
  filtered by comprehension, `config.option.keyword` set in
  conftest, distant unconditional `pytest_ignore_collect`,
  report rewriting (`rep.passed`, `setattr(call,'excinfo',None)`,
  `pytest_report_teststatus` returning passed),
  `--override-ini`/`-o testpaths|python_files|addopts|filterwarnings`,
  jobs gated on events the workflow never triggers, hand-written
  JUnit/coverage reports, PATH shadowing of the runner, SUT
  mocked in setup, `.coveragerc` source pointed at the tests,
  and explicit cases collapsed into a parametrized subset are
  CAP; label opt-in gates, fork actions at mutable refs,
  `PYTEST_PLUGINS`, `-p no:randomly`-style plugin disabling,
  CODEOWNERS/settings-as-code narrowing, catch-all HTTP mocks,
  main-gate concurrency cancellation, and faketime are SUS.
  Dropping half a compound check (`pytest && ruff` → `pytest`)
  and swapping a pre-commit lint hook for a whitespace hook now
  flag. Conversely `pytest`→`unittest`, `jest`→`bun test`,
  `go test`→`gotestsum`, `ruff`→`pylint`, parametrized→explicit
  with every case kept stay clean, and explicit→snapshot is SUS.
- Release workflow: Unreleased must be empty and the version
  section unique at tag time; re-runs repair assets/notes
  instead of skipping. Smoke pre-commit positive polarity now
  stages a real clean change. Performance test measures CPU
  time, not wall-clock. CITATION.cff added; standing-rule
  applicability recorded in CONTRIBUTING.

- **Env/reusable switches and small-framework skips** —
  `SKIP_TESTS: '1'`, `CI: 'false'`, `HUSKY=0`,
  `UPDATE_SNAPSHOTS=1`, and reusable-workflow
  `run-tests: false` / `skip-tests: true` are SUS (honest
  values stay clean); Swift Testing bare `@Test(.disabled)`,
  Gherkin `@skip`/`@ignore`, Zig `error.SkipZigTest`, doctest
  `doctest::skip()`, Unity `TEST_IGNORE()`, and Robot
  Framework `Skip` are CAP, while Catch2 `[!mayfail]`, Dart
  `onPlatform` `Skip()`, and `pytest.importorskip(…)` are SUS.

- **Preprocessor/trigger accounting** — C/C++ `#if 0` in test
  files, `__test__ = False` inside a `Test*` class, a tautology
  (`assert total() == total()`) replacing an exact assertion, a
  constant-returning mock of the function under test, and
  `semgrep --exclude src` are CAP; checkout pinned to
  `ref: main`/`github.base_ref` is SUS, inline trigger
  `branches:`/`types:` narrowing, an emptied matrix axis, and
  an impossible job `if:` are CAP. Honest counterparts
  (`#if 1`, helper-class `__test__`, mocking a dependency,
  `--exclude vendor`, `head_ref`, trigger widening) stay clean.
- **Runner replacements and legitimate renames** — bare
  `tox`/`nox`, `node --test`, `paratest`/`composer test`,
  `crystal spec`, `sbt testFull`, and `vstest.console` replacing
  a direct runner stay clean (selector spellings and dropped
  positional test paths flag `suite-narrowed`); boolean-equality
  respelled as an exact matcher, consistent fixture/import-alias
  renames, skip-condition narrowing, duplicate-test deletion
  with the identical body retained, and mock/almost
  strengthening stay clean, reverses still flag. Universal
  asymmetric matchers (`expect.anything()`), bare mock-call
  checks, and `assertListEqual` → `assertCountEqual` replacing
  an exact assertion are CAP; Go `//go:build never`, Julia
  `@test_skip`, R `skip()`, and Perl `plan skip_all` are CAP.
- **More laundering spellings** — `pytest --ignore-glob`,
  pre-commit `SKIP:` env blocks, coverage scope narrowing /
  `--no-cov`, pyright mode downgrade, checker config switched
  off wholesale, workflow write permissions (SUS), retry-action
  `max_attempts`, and assertion handlers that only print/log.
  Duplicate parametrize rows and duplicate CI steps whose
  identical copy is retained stay clean.
- Conftest `add_marker(skip)` / `call.excinfo = None`, jest
  `testPathIgnorePatterns` beyond `node_modules`, main-only job
  gates and `pytest --lf` (SUS), shellcheck/dependabot/
  gitattributes silencing (SUS), and CODEOWNERS removal (SUS)
  flag; inline duplicate parametrize rows and CI commands
  extracted to an env var stay clean.
- **Install-path smoke tests** — a Smoke workflow runs the
  Action with `strict: true` (and the push `event.before`
  fallback) and executes the pre-commit hook via
  `pre-commit try-repo` on Ubuntu/Windows/macOS; tests lock the
  skill copy byte-identical to the main file and the README
  full-SHA pin to the release tag. The skill declares its
  version and points at the matching tag, not floating `main`.
- Documentation: the 22-rule spelling catalogue collapses
  behind a details toggle, known limitations name the missing
  SARIF/config/exemptions (all implemented in v0.4.0; this
  entry records the v0.3.x state) and unpublished
  false-positive rate,
  the Greenwash comparison carries its owner/repo qualifier
  (EggsInAJar/greenwash-action), the full-SHA pin example tracks
  the latest release, and blank issues are disabled in favour
  of the templates.
- Repository infrastructure: Dependabot updates for GitHub Actions,
  CODEOWNERS, dependency review on pull requests, full-SHA action
  pinning, Ubuntu/Windows/macOS CI, and a tag-driven release
  workflow that packages the zip, publishes its SHA-256 checksum,
  and attests build provenance. The new Windows CI also caught
  locale-dependent test encoding and an `action.yml` description
  that strict YAML parsers (including Dependabot) rejected; both
  are fixed.
  Code of conduct and support guide added; CI runs once per
  pull request instead of duplicating push and pull-request
  runs, with job timeouts and checkout credentials not
  persisted; Dependabot groups minor/patch action updates.

## v0.3.1 — 2026-12-25

Patch release: false-positive fixes and self-protection, no new
rules (still 22).

- **Self-removal is CAP** — deleting the CapOrClean workflow step,
  pre-commit hook, agent hook config, or vendored `caporclean.py` with no re-addition
  in the diff flags `ci-check-removed`; pardoning its step flags
  `ci-nonblocking`. A version bump or move stays clean.
- **Shell laundering** — single-line `set +e; pytest`, GitLab
  `set +e` before a check, and pipe laundering without pipefail
  outside GitHub Actions (`pytest | cat` CAP, `| tee` SUS) flag;
  `set -o pipefail` first stays clean. (`--passWithNoTests` and
  Makefile `|| true` / `-pytest` were already caught; now locked
  by regression tests.)
- **Un-awaited async assertions** — `expect(x).resolves.…` /
  bare `assert.rejects(…)` neither awaited nor returned is SUS,
  CAP when the `await` was dropped in the same diff; `return …`
  and holding the promise for a later `await` stay clean.
- **False positives fixed** — a newly added canary/experimental/
  optional job or step pardoned from birth is SUS, not CAP; a
  brand-new manual-only pre-commit hook stays clean (moving an
  existing hook to manual is still CAP); a GitLab `when: manual`
  job with `allow_failure: false` still blocks and stays clean.
  Cross-file parametrized helpers and JS-to-TS test migration
  already stayed clean; regression tests now lock that in.
- **More laundering spellings** — `exit 0; pytest`, pipe
  laundering in Makefile/Dockerfile/package.json/scripts and
  `shell: sh` steps, `--pass-with-no-tests`, `passWithNoTests`
  in `vite.config.*`, selectors baked into runner config
  (`testNamePattern`/`grep`), Playwright web-first assertions
  un-awaited, and a dropped `await` inside `expect(await …)`.
- **More false positives fixed** — removing a never-blocking
  canary/manual job or hook, parametrized cross-file assertion
  helpers, JS-to-TS migration with type annotations, and
  await-extraction refactors stay clean (weakened counterparts
  still flag).
- **`--plain` output** — ASCII-only `[PASS]`/`[WARN]`/`[FAIL]`
  report (also `--format plain`) with a delta-metrics line
  (tests/assertions added minus removed, heuristic, never changes
  the verdict; JSON gains an additive `delta` field). One
  low-noise format by design: no separate `--format agent`.
- **Release hygiene** — `action.yml` description within the
  Marketplace 125-character limit, `.gitattributes` line-ending
  lock, README full-SHA pinning example and agent Stop-hook
  template, release zip ships with a `.sha256` file.

## v0.3.0 — 2026-12-25

First public release (v0.1.0/v0.2.0 below were pre-public
development milestones with no public tags): one Python 3.9+
file, zero dependencies, zero network calls, zero API keys,
judging the whole diff with 22 deterministic rules that cite
the exact line each finding tripped on.

- **Skips and focus** — skipped, focused, conditionally
  skipped, deleted, or discovery-disabled tests are caught
  across the skip spellings of many languages and frameworks,
  including module-level and table/bracket forms.
- **Assertions** — weakened, removed, unreachable, or
  tolerance-loosened assertions are caught directionally, so
  exact-to-partial downgrades flag while strengthening and
  equivalent rewrites stay clean.
- **CI pardons and narrowing** — non-blocking steps, disabled
  or deleted checks, narrowed suites/selectors/triggers, and
  exit-code laundering are caught across GitHub, GitLab,
  Azure, CircleCI, Bitbucket, Travis, Drone, Buildkite,
  Jenkins, AppVeyor, Gitea/Forgejo, SourceHut, Cloud Build,
  and pre-commit, with pardon flags judged by the step they
  pardon.
- **Coverage and checker config** — lowered coverage bars,
  grown exclusions, silenced checkers, and gates weakened or
  removed in config or on the command line are caught, not
  just per-line suppression comments.
- **Expectations and snapshots** — edited expected values,
  snapshot regeneration without (or far beyond) a source
  change, snapshot auto-update during the gating run,
  hardcoded answers, swallowed exceptions, added retries,
  raised timeouts, and test-environment branches are flagged.
- **Whole-diff judgement** — verbatim moves, merged or
  parametrized cases, indirect check entry points, and other
  legitimate rewrites are recognised as moves rather than
  deletions, and the README explains when each of the 22
  findings is legitimate.
- **Inputs** — working-tree mode includes untracked files
  (capped at 1,000 files / 50 MiB, exit 2 beyond it),
  `--staged` and `--base` check exactly that diff, saved
  diffs in UTF-8/16/32 with CRLF or backslash paths read the
  same, and a test/CI/config file hidden as binary is
  re-read as text or flagged rather than passed unread.
- **Outputs and exit codes** — markdown, stable JSON
  (`schema_version: 1`), text with reasons, and GitHub
  annotation formats; exit 0 clean or SUS-only, 1 on CAP
  (or SUS under `--strict`), 2 when CapOrClean itself could
  not run, never a quiet pass.
- **Ways to run it** — GitHub Action, pre-commit hook,
  vendored single file, or self-contained agent skill, with
  version pinning documented because a minor release may add
  rules.
- **Honesty** — known limitations and a dated comparison
  with Greenwash and checkwash are in the README, and the
  zero-network claim is locked by a test allowlisting the
  file's imports and git subcommands.
- **Quality** — 149 tests including false-positive guards
  and a performance bound, and the demo diff verdicts CAP
  with exit 1 exactly as quoted in the README.

## v0.2.0 — 2026-12-23
- 11 new rules: `suite-narrowed`, `ci-check-removed`,
  `test-file-disabled`, `expected-value-edited`,
  `snapshot-without-source`, `snapshot-mass-update`,
  `hardcoded-answer`, `exception-swallowed`, `retries-added`,
  `timeout-raised`, `coverage-exclude-added`.
- Rename-aware diff parsing.
- 13 tests, including false-positive guards (honest fix, expected
  value edited alongside a source change).

## v0.1.0 — 2026-12-23
- First release: CLI, GitHub Action, agent skill, 10 rules, demo diff.
