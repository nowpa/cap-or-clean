# Release ledger — v0.4.0 (unreleased)

State: NOT frozen, NOT a release GO. A/B/C NO-GO rounds
are still landing (subset-beside-full, snapshot-exact,
matrix-include, async escape, threshold lowering, symmetric
swap and equivalent-rewrite pardons, CircleCI background,
abstract test class, degenerate matchers); freeze requires
the full suite green in segments plus the Smoke self-audit
shape measured (action-strict over the whole batch diff
against origin/main — CPU time and verdict recorded here
once measured without load; a timeout under load is not CI
evidence either way).
Local `main` carries the unreleased v0.4.0 batch on top of
`origin/main` (`c8cc99b`), committed locally, never pushed
before the designated day (one project per day,
Asia/Taipei; queue collisions are the coordinator's
ledger, not this file's). Skill copy byte-identical to
`caporclean.py`, benchmark corpus 48/48 (19 CLEAN /
20 CAP / 9 SUS; a regression corpus, not a measured
false-positive rate), demo diff CAP, clean example CLEAN.
Dependabot: the `github-actions` ecosystem at directory
`/` covers every workflow including `smoke.yml`; only the
`pre-commit` pip pin is hand-bumped. Release Environment:
`release.yml` references `environment: release`; no
required-reviewer rule is configured (maintainer Settings
decision) — GOVERNANCE.md, release.yml and this ledger use
this same wording.

Release sequence (one version in every document), in
order, on the designated day:
1. Finalize CHANGELOG date and CITATION `date-released`
   IN the batch to be pushed — before the push, never
   after CI — so the tagged tree is byte-identical to
   the CI-verified tree. Any post-push fix is a new
   commit and the full sequence re-runs.
2. Before pushing, confirm in repo Settings: CodeQL
   default setup still enabled (there is no codeql.yml
   in the repo; without default setup no rescan happens),
   the release Environment exists (add its reviewer rule
   then, or record its absence), and branch protection
   state (`enforce_admins` off means an admin push can
   bypass required checks — the stop-loss is: do not
   use admin bypass to land the release batch).
3. Push the frozen tree; wait for CI six legs + Smoke
   green (cancelled is not a pass) and CodeQL rescan
   zero (no suppression). Stop-loss: if CodeQL does not
   reach zero or a leg stays cancelled/red, do not tag
   that day — fix forward with a new commit and re-run
   the sequence, or defer to the next designated day.
4. Tag in the same release window. The release workflow
   first runs on that tag (no dry-run exists); its zip
   allowlist is exact-match for files (ROADMAP.md and
   docs/assets/demo.gif ship so README links inside the
   zip resolve; this ledger does not ship).
README install pins stay at the latest released tag
(v0.3.1) while v0.4.0 is Unreleased — pinning an
unreleased version was a first-contact P0 (copy-paste
404). The `readme-version` CI job and the docs-contract
test enforce pin == latest tag, with one exception: the
release commit itself, once the CHANGELOG section is
dated, may pin v0.4.0 ahead of its tag. Dependabot
majors stay frozen until after the tag, then are
rebased and evaluated within the 7-day SLA. Cross-
midnight stop-loss: if CI/CodeQL verification crosses
midnight (Asia/Taipei), the tag counts against the new
day's one-project quota; if that quota is taken, defer
the tag rather than double-publishing. Deferral means
the CHANGELOG/CITATION date changes, which is a new
commit, so the full sequence (push, CI six legs +
Smoke, CodeQL zero) re-runs on the new tree. The
release-day anchor is the tag push (the Release is
created by that tag's workflow); start the sequence
only if it can plausibly finish the same day, else
defer the start to the next designated day.

## 156 + 24 checklist (summary ledger)

The full rule text lives in the maintainer memory PDF; this
ledger records disposition, not the rules themselves.

- Release gates: complete-before-publish, name/trademark,
  originality, LICENSE attribution, no secrets/PII, noreply
  commits, README demo/install verified, tests green,
  CHANGELOG/tag/Release/SHA-256, one project per day.
- Queue/security: release queue ledger (this file), security
  patch exception, private-staging checklist, cancelled CI is
  not a pass, Dependabot SLA, flaky-test root cause.
- Quality: fuzz/property and mutation where applicable,
  critical-path coverage, SBOM/provenance, reproducible zip,
  yank/rollback, support matrix/EOL, dependency age, license
  scan, least-privilege tokens, CODEOWNER review.
- Product: user-problem evidence, competitor ceiling,
  kill criteria, north-star metric, 10-second demo,
  one-command install, dry-run/undo, log redaction.
- Enterprise items (SOC 2, GDPR, pen test, SLA, DR, …):
  not activated — no paying/enterprise users; recorded, not
  faked with empty documents.
- Implementation queue: SARIF/exemptions/PR comment/benchmark
  done; PyPI/uvx, Homebrew/Docker, MCP, VS Code, docs site,
  Sponsor — prepared only where no account/commercial
  decision is needed.

## External blockers (not fixable from the working tree)

- CI macOS leg cancelled on origin (run 51795831231 failure:
  ubuntu/windows 4 success, macos 3.9/3.12 cancelled; the six
  legs are the required checks, strict, enforce_admins=false)
  — needs a green re-run on the release batch; cancelled is
  not a pass. Dependabot PR CI runs 51796056865/51796030376
  also failure for the same macOS cancellation.
- CodeQL alerts #1-6, all `py/redos` high, open on origin
  (main file + skill copy, 3 each). The flagged patterns are
  already bounded/disjoint in the local candidate; rescan
  after the batch pushes must show zero — no suppression.
- Dependabot #1 checkout 4.4.0->7.0.1 and #2 setup-python
  5.6.0->7.1.0: OPEN, MERGEABLE, BLOCKED by required checks;
  major bumps to evaluate after the batch (rebase onto the
  new smoke.yml, then CI decides). Dependabot alerts: 0.
- Verified 2026-12-26: Actions allowed=selected with SHA
  pinning required; secret scanning + push protection
  enabled; private vulnerability reporting enabled;
  immutable releases enabled; tag ruleset "Protect release
  tags" active; labels.yml matches the 17 remote labels;
  discussions/wiki/projects off (deliberately); action.yml
  branding shield/green, no outputs by design (exit code is
  the verdict), python resolved from PATH with a clear
  error. Marketplace listing and social-preview upload are
  maintainer/Settings actions, recorded not done.
- Smoke workflow is not a required status check and is not
  live on origin until the batch pushes; branch protection
  (`enforce_admins`, required checks) is a repo-settings
  action for the maintainer.
- Social preview image exists in `docs/assets/`; uploading it
  in repo settings is a maintainer action.
- `security.txt` canonical URL points at the in-repo archival
  copy; there is no live `/.well-known/security.txt` host.
- CITATION.cff / CHANGELOG stay "Unreleased" until the
  designated day, then date + version are finalized in the
  same batch before tagging (sequence above).
- Maintainer decisions pending (recorded in GOVERNANCE.md,
  not applied): release date; `enforce_admins` / required
  code-owner review / Smoke as required check; release
  Environment reviewer; social-preview upload; Marketplace
  listing; Scorecard allowlist. Dependabot majors #1/#2
  disposition date is set at the release batch per the
  GOVERNANCE.md SLA (evaluate within 7 days, rebased).

## Disposition notes (2026-12-26)

- Scorecard: not added. Actions are `selected` with an empty
  pattern allowlist, so the ossf action would be blocked;
  adding it needs a maintainer allowlist decision (SHA pin),
  or a read-only CLI run. No score is claimed.
- Marketplace: not listed. Branding/description/inputs are
  ready; listing is a maintainer decision at release.
- README slimming: the spelling catalogue stays in README
  for v0.4.0 (demo/install verbatim, docs/rules.md is the
  index); moving it to docs/ is queued post-release so the
  first screen and claims cannot drift during freeze.
- Release sequence: as stated at the top (push -> CI six
  legs + Smoke green -> CodeQL zero -> tag, same window;
  dead-link pin window recorded). Immutable releases: the
  workflow publishes from a draft and never edits/re-uploads
  a published release; repair means a new patch version.
  Zip ships an allowlist verified in-workflow; write
  permissions are job-level; release Environment referenced
  (reviewer rule is a maintainer settings decision).
- Self-check: dogfood step in CI plus Smoke cover the
  repo's own settings; no separate doctor command.

- A/B/C rounds (2026-12-26, this batch): Zuul/Prow/Concourse/
  Buildbot/Harness/TeamCity/Tekton pardons + Azure
  condition:always()/dependsOn shrink; quality knobs B1-B11
  at weakest setting; npm/lerna workspace shrink; README
  pipefail form; assertion-unit cache + 20k-removed-assert
  perf shape in the budget test; re.* AST arity test.
  Self-check re-evaluated: CI dogfood + Smoke remain the
  self-check; no doctor command (recorded, not faked).
  Scorecard/social/Marketplace: unchanged maintainer actions
  above; nothing claimed.
- A/B/C final rounds (2026-12-26): honest merges/migrations
  pardoned (parametrize/table/JUnit/PHP/JS-each, matrix
  include product, workflow merge, Azure template, runner/
  task-runner, sharding, alias rename, duplicate deletion,
  `$PYTHON`, eql strengthening); missed weakenings flagged
  (matrix exclude, golden emptied, Terraform/ruleset
  governance, Playwright visible, approx >=100x, boolean
  flip, suppress, dict hardcoding, Bazel manual, snapshot
  freeze, trigger paths, after-phase, Go want edit,
  test:unit-only, empty waitFor); TeamCity spelling is
  `nonZeroExitCode`/`testFailure` (no `failBuildOnExitCode`);
  pardon family covers quoted/flow/comment + nested paths,
  born-advisory SUS, non-gating removal clean, cross-system
  spellings clean. GOVERNANCE.md added; SECURITY/CoC/SUPPORT/
  PR-template governance fields; release workflow immutable
  draft-publish + zip allowlist + job permissions.
  Fuzz/property: property-knob weakenings flag; no fuzz
  harness claimed. Performance budget: perf-shape tests in
  suite (bound recorded there), no README number claimed
  beyond them.

- Final rounds (2026-12-26): pipe grep/xargs/|& and
  just/Taskfile pipes, alias/table-row equivalence
  pardons, CodeQL removal/downgrade, dependency-edge
  and block-if gates, cargo alias semantics, matrix
  flow-map legs, Go wantErr/require.True, Cucumber
  rows/tags, coverage thresholds, whole-tree exemption
  globs; benchmark 48/48. Zip allowlist exact-match
  with parent directory entries allowed, ROADMAP and
  demo.gif ship, this ledger does not. 156+24 items
  remain grouped above by disposition; no per-item
  evidence table is claimed beyond those groups and
  the maintainer memory PDF.

- Must/should-fix batch (2026-12-26, no release today):
  CodeQL py/redos #7/#8 fixed in main + skill copy
  (comma-anchored turbo/nx inputs pattern, adversarial
  regression test); rescan after push must show zero.
  v0.3.0 Release has no .sha256 asset and cannot gain one:
  immutable releases are enabled and the upload was
  rejected (HTTP 422 "Cannot upload assets to an immutable
  release", 2026-12-26). The published zip was downloaded
  and hashed instead: cap-or-clean-v0.3.0.zip SHA-256
  228376cd4bc48b689b166ef3ec3ee9b34b191df3c3f71b74fca7daf01a0c6e87
  (matches the local archive byte for byte). Repair means
  a new patch version per GOVERNANCE.md, not editing the
  published release. Scorecard: workflow added and
  `ossf/scorecard-action@*` added to the Actions allowlist
  (mirroring TriggerKiln), superseding the earlier
  not-added disposition; badge in README, score claimed
  only from the published run. Marketplace prep: action.yml
  now declares verdict/cap-count/sus-count outputs
  (branding shield/green already present); listing itself
  remains a maintainer action. Demo GIF + alt already in
  README (verified accurate: 3 CAP, 1 SUS, exit 1) and now
  also in README.zh-TW with Traditional-Chinese alt text;
  zh-TW stays short-form by design.
