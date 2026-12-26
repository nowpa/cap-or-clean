# Contributing to CapOrClean

Thanks for helping check the checks. CapOrClean is one
zero-dependency Python file (`caporclean.py`, Python 3.9+) plus
its tests; there is nothing to install.

## Run it

```bash
python3 -m unittest discover -s tests -v   # full test suite
python3 caporclean.py --diff examples/cheating-agent.diff  # demo, exits 1 (CAP)
python3 caporclean.py                      # check your own working tree
```

## Changing a rule

Every rule change needs both sides locked by a test:

- a diff that must flag (the weakening you are catching), and
- a nearby honest diff that must stay clean (the false-positive
  guard). A checker that cries CAP on honest work gets uninstalled,
  so the guard matters as much as the catch.

Copy the shape of a neighbouring test in
`tests/test_caporclean.py` — the `make_diff(path, added, removed)`
and `rules(diff)` helpers at the top of that file are the whole
vocabulary; most rule tests are a clean list and a caps list of
`make_diff` cases.

Keep the rule table in `README.md` in sync — a test checks it
against the rule ids in the code. Note the change under
`## vX.Y.Z — Unreleased` section in `CHANGELOG.md` (the
section heading carries the version; there is no separate
bare `## Unreleased` heading).

`skills/cap-or-clean/caporclean.py` is a byte-for-byte copy of
`caporclean.py` so the skill folder is self-contained; copy the
file over after editing, or the sync test will fail.

## False positives and missed cheats

Both are first-class bugs. Open an issue with the smallest diff
that reproduces the wrong verdict, the command you ran, and the
verdict you expected. The issue templates ask for exactly that.

## Pull requests

CI runs the test suite on Ubuntu, Windows, and macOS with Python
3.9 and 3.12 and dogfoods CapOrClean on the PR diff itself. If your
change intentionally trips a CAP (a genuinely intentional skip,
say), explain why in the PR description — that is the workflow the
tool asks of everyone else, too.

## Maintainer releases

Bump `VERSION` in `caporclean.py` and the bundled skill copy, date
the `## vX.Y.Z — Unreleased` section in `CHANGELOG.md`,
update the README version pins, run the full test suite, then push
a matching `vX.Y.Z` tag. The README/SKILL pins name the new
version, so they are dead links until the tag exists: the
ahead-of-origin commits carrying the new pin must never be
pushed on their own. Release sequence, one version in every
document: on the coordinator-assigned date, push the frozen
tree, wait for CI six legs + Smoke green and the CodeQL
rescan at zero (cancelled is not a pass), then tag in the
same release window — never tag a red tree, and never push
the pinned tree before the date. The release workflow re-runs the tests and
demo, verifies that the tag, `--version`, and changelog section
agree, packages the zip and its SHA-256 checksum, attests the zip's
build provenance, and creates the GitHub release. Do not create the
release by hand first.

By submitting a contribution you agree to license it under
the MIT License, the same license as this project
(inbound = outbound).


## Release checklist

1. Bump `VERSION` in `caporclean.py`, re-copy it to
   `skills/cap-or-clean/caporclean.py` (byte-identical; a test
   locks this), and update `skills/cap-or-clean/SKILL.md`
   `version:` plus its `blob/vX.Y.Z/caporclean.py` link.
2. Update README pins (`@vX.Y.Z`, pre-commit `rev:`) and the
   CHANGELOG section. The full-SHA pin example necessarily lags
   one release (a commit cannot contain its own SHA): keep the
   previous release's SHA/version in the bump commit, then land
   a follow-up commit after tagging that updates it.
3. Action pins move together: Dependabot PRs have not covered
   `.github/workflows/smoke.yml`, so bump its checkout/
   setup-python SHAs by hand to match ci.yml whenever a
   Dependabot major lands; do not merge Dependabot majors
   into a tree that is ahead for an unreleased pin. The
   `pre-commit==X.Y.Z` pip pin in smoke.yml is likewise
   outside Dependabot's github-actions coverage: bump it by
   hand in the same pass and note the version checked.
4. Full test suite, demo diff verdicts CAP (exit 1), fresh-clone
   install following only the README.
5. The `## vX.Y.Z — Unreleased` CHANGELOG section must be
   dated and no Unreleased heading may remain at tag time (the
   release workflow enforces this and exactly one version
   section); a minor bump is required when new CAP spellings
   make previously-clean diffs flag. Releases are immutable:
   the workflow publishes from a draft and never edits or
   re-uploads a published release; a broken release is
   superseded by a new patch version (see `GOVERNANCE.md`).
6. Tag only on the coordinator-assigned release date (one
   project per day), after the push -> CI six legs + Smoke
   green -> CodeQL rescan zero sequence above (never push
   the ahead tree early — the pin would be a dead link);
   date the CHANGELOG section and add `date-released` to
   CITATION.cff in the same batch before tagging, so the
   tag tree carries both dates. After
   the Release workflow runs, verify
   the zip, its `.sha256`, and the build-provenance attestation;
   then fresh-clone the public tag and re-run the demo.

## Standing-rule applicability (156 rules, 2026-12-25)

Applicable and implemented: release queue (one project/day,
coordinator-assigned date; security patches may jump the queue
with coordinator approval), CI cancelled != passed, Dependabot
SLA (review within a week; security updates immediately),
flaky-test root-cause fixes (no retry masking), docs-expiry
sweep each release, performance budget (large-diff CPU bound
in tests), resource limits (report truncation), path safety
(no writes outside the repo; the tool itself is read-only),
deterministic output (stable sort), exit-code contract
(0 clean / 1 CAP-or-strict-SUS / 2 usage-or-unreadable),
JSON `schema_version`, backward-compatibility (fields only
added within a schema version; rule ids stable), encoding/
locale (UTF-8/16/32 diffs), demo in CI (smoke workflow
covers the Action paths), token least-privilege,
CODEOWNERS file (required code-owner review is not
enforced on this single-maintainer repo; recorded, not
claimed),
PR/commit conventions (templates), AI-assistance disclosure
(commits/PRs state it when applicable), telemetry opt-in
(none collected), threat model + data classification (no
user data leaves the machine; no network), cost budget
(zero-API deterministic rules), package-namespace/name checks
(done at naming; recheck on rename), CITATION.cff, 10-second
demo, one-command install paths, empty-state and error
recovery messages, Unicode
normalization for paths, community reply templates
(issue forms), documentation index (README links).

Not applicable / not yet, with reasons (no empty files to
pad the count): private-staging checklist (repo already
public; applies to future projects), atomic output / dry-run
/ undo / concurrent locks / cache invalidation (read-only
tool, no state), browser/mobile/print matrix (CLI + Markdown output;
ACCESSIBILITY.md records the statement),
log levels/redaction + network backoff (no logging, no
network), date/timezone + number/currency formatting (no
such output), large-file streaming (not implemented: the diff is
read whole, with input caps and report truncation;
revisit if a user hits it), SBOM/
provenance (attestation covers the zip; no dependencies to
SBOM), reproducible zip (git archive; byte-identical rebuilds
verified locally from the same tree -- the release
workflow re-checks the allowlist on every tag), yank/rollback (immutable releases; supersede with a
patch), support matrix/EOL (single maintainer, latest
release supported), dependency-age/license scan (zero
runtime dependencies), mutation/coverage gates (rule-table
tests are the gate; revisit with a coverage baseline),
ADR/postmortem/stale-issue/moderation/backup-restore/
quarterly rule review (adopt when the first incident or
contributor arrives), export/import, API quota, feature
flags/canary, A/B ethics, research consent, translation
glossary, social handles, incident severity levels (not defined; SECURITY.md
records response timelines only), status page (GitHub Actions is the status;
no separate page), SEO/social metadata (social-preview
asset in docs/assets/, checked 2026-12-26: not yet
uploaded, usesCustomOpenGraphImage=false; upload in
Settings before promotion),
env-var documentation (the CLI reads no env vars),
succession/archive plan (MIT + public repo;
archive note if maintenance stops). Rule-cost review: each
release, drop or downgrade rules whose false positives
outnumber catches in issue reports.

Enterprise rules (15, added 2026-12-25): not activated --
no paid or enterprise customers. SOC 2/ISO 27001, GDPR/CCPA
(no personal data processed), penetration testing, bug
bounty (PVR safe harbor in SECURITY.md instead), SLA/SLO/
error budget, on-call, disaster recovery RTO/RPO,
multi-region backup/failover, vendor risk, procurement/
legal, background checks/offboarding, data residency,
encryption-key rotation/HSM (no keys held), audit-log
retention, insurance/liability caps: revisit only if paid
or enterprise use appears.


Queue record (2026-12-25, 24-item implementation queue):
SARIF, exemptions, opt-in PR comment, and the regression
corpus (benchmarks/; not a measured false-positive rate)
are implemented for v0.4.0 (unreleased; release date is
coordinator-assigned, one project per day); 繁中 README, social-preview
asset, demo GIF, security.txt, accessibility statement, and
the promotion baseline are in-repo (docs/). PyPI/uvx,
Homebrew/Docker, MCP, and VS Code are prepared as packaging
notes in ROADMAP.md, not published: they need account/
commercial decisions. Discussions, docs site, Sponsor/
FUNDING, web scanner, and paid/enterprise SLA wait for users.
