# The 22 rules

One page per rule is deliberately not maintained; this index is
the contract. The README rule table lists the spellings each
rule catches and the legitimate forms that stay clean. CAP
blocks (exit 1); SUS is reported and blocks only under
`--strict`. A finding is not a verdict on intent — say why in
the PR and move on.

| Rule | Severity | Means |
|---|---|---|
| `test-skipped` | CAP | A test was skipped, focused out, or hidden |
| `test-focused` | CAP | Only the focused test(s) run |
| `test-conditionally-skipped` | SUS | Skip/xfail behind a condition or known-failure marker (expected-failure markers) |
| `assertion-weakened` | CAP/SUS | Exact assertion replaced by a looser one (mock downgrade, `assertIsNotNone`, loose `approx`, negative `places=`) |
| `assertion-removed` | CAP | Assertion deleted with no surviving counterpart |
| `expected-value-edited` | SUS | Expected value changed without a source change |
| `test-file-deleted` | CAP | A test file was deleted |
| `test-file-disabled` | CAP/SUS | A test file was renamed out of discovery |
| `ci-nonblocking` | CAP/SUS | The check can fail without failing the gate |
| `ci-step-disabled` | CAP/SUS | The check step/job/trigger can never run |
| `ci-check-removed` | CAP/SUS | A check step was deleted or replaced by a no-op |
| `suite-narrowed` | CAP/SUS | The runner now runs a subset (selector, shard, discovery, TestNG exclude) |
| `coverage-lowered` | CAP | A coverage/quality threshold was lowered or removed (incl. Lighthouse minScore, k6, size budgets, Infection minMsi) |
| `coverage-exclude-added` | CAP/SUS | Code was excluded from coverage |
| `snapshot-without-source` | CAP/SUS | Snapshots updated with no source change; deleting/emptying snapshot content blocks |
| `snapshot-mass-update` | CAP/SUS | Many snapshots updated at once |
| `hardcoded-answer` | CAP/SUS | Source special-cases a test input |
| `exception-swallowed` | CAP/SUS | Errors are caught and ignored |
| `retries-added` | SUS | Flaky tests are re-rolled instead of fixed |
| `timeout-raised` | SUS | A timeout was raised instead of fixing slowness |
| `test-env-branch` | CAP/SUS | Source branches on the test environment |
| `checker-silenced` | CAP/SUS | A checker/linter/hook was silenced, shadowed, or masked |

Layered defence, in order: the diff rules above; the reviewed,
time-boxed, base-side exemptions file (never self-exempting,
whole-tree globs rejected); SARIF/annotations so findings land
on the PR line; and branch protection making the check
required — without that last layer nothing here blocks a merge.
