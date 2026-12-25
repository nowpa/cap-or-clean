# Changelog

## Unreleased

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
