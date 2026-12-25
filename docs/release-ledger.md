# Release ledger — v0.4.0 (unreleased)

State at freeze audit (2026-12-26): local `main` is ahead of
`origin/main` (`c8cc99b`) plus this batch, committed locally
at freeze, never pushed before the designated day; skill
copy byte-identical to `caporclean.py`, benchmark corpus
26/26, demo diff CAP, clean example CLEAN.

Release sequence (one version in every document): on the
designated day, push the frozen tree, wait for CI six legs
+ Smoke green and CodeQL rescan zero (cancelled is not a
pass), then tag in the same release window. Honest cost of
that order: between push and tag the public tree's
`@v0.4.0` pins point at a tag that does not exist yet — a
short, same-day dead-link window, accepted so a red tree is
never tagged. Do not push the pinned tree before the
designated day, and do not "fix" the pin to an older
release. CHANGELOG date and CITATION `date-released` are
finalized in the same batch before tagging.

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
