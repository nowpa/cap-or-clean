# Governance

CapOrClean is a single-maintainer project (bus factor 1). This
file records who decides what, so the decisions are reviewable
even though one person makes them. It does not claim controls
that are not switched on.

## Decision rights

- **Rule severity (CAP vs SUS):** the maintainer. A new CAP
  spelling is a minor-version change; a patch release only
  fixes false positives. Historical exception: v0.3.1
  shipped new spellings in a patch release before this
  contract was written; it is recorded here, not repeated. Every rule change needs a must-flag
  diff and a nearby honest diff that stays clean, locked by
  tests (see the PR template).
- **Exemptions:** only through the reviewed, time-boxed,
  base-side exemptions file. A PR cannot exempt itself; the
  Action reads the file at the base ref. Expiry is a strict
  `YYYY-MM-DD` date and every entry needs a review reason.
- **Appeals:** a CAP finding you believe is a false positive
  is appealed by opening an issue with the smallest diff that
  reproduces the verdict, the command run, and the expected
  verdict (see `SUPPORT.md`). Until a fix ships, the reviewed
  exemptions file is the sanctioned workaround — not an
  inline suppression comment.
- **Security patches** may jump the one-project-per-day
  release queue when the flaw lets a crafted diff crash the
  tool, hang it, or forge its report/annotations (see
  `SECURITY.md` for severity and timelines).
- **Yank / supersede:** releases are immutable. A broken
  release is never edited or re-uploaded; it is superseded
  by a new patch version, and the CHANGELOG says why.
- **Archive:** if maintenance stops, the repository is
  archived read-only with a note in the README; the MIT
  licence keeps forks possible.

## Single-maintainer exception (recorded, not hidden)

`CODEOWNERS` names the maintainer for the whole tree, but
required code-owner review and admin enforcement
(`enforce_admins`) are **not** currently switched on: with one
maintainer, required review would block every merge, and the
maintainer can in principle bypass required checks. That is
a real gap against the advice in `SECURITY.md`, recorded
here rather than papered over.

Compensating controls that are on: required status checks
(six CI legs, strict), secret scanning with push protection,
private vulnerability reporting, immutable releases, a tag
ruleset protecting release tags, SHA-pinned Actions with an
allowlist, and CapOrClean dogfooding its own diff in CI.

Options awaiting a maintainer decision (not yet applied):
enable `enforce_admins`, require code-owner review once a
second reviewer exists, add a required-reviewer rule to the release
Environment (the workflow already references
`environment: release`; no reviewer rule exists yet), upload the social-preview image, and list
on the GitHub Marketplace. Each is a repository-settings
action; this file is updated when one is taken.

## Dependabot SLA

Owner: the maintainer. Security updates: immediately.
Routine major bumps (for example `actions/checkout`,
`actions/setup-python`): evaluate within 7 days of the PR
opening, on a branch rebased onto the current tree — never
merged into a tree that is ahead for an unreleased version
pin. The `github-actions` ecosystem with directory `/`
covers every workflow file including `smoke.yml`; only the
`pre-commit` pip pin is outside Dependabot's coverage and
is bumped by hand in the same pass. If a major bump cannot be evaluated in 7 days,
the PR gets a comment with the reason and a new date; two
missed dates escalate it to the release ledger as a blocker.
Fallback if a bump breaks CI: keep the old pin, record the
failure in the ledger, and re-evaluate at the next release.

## Labels and pins

`.github/labels.yml` mirrors the repository labels; it is
not an applied sync — changing it does not change GitHub
until someone applies it. Version pins (README, CITATION.cff,
CHANGELOG, skill copy, smoke pins) are kept in sync by the
release checklist in `CONTRIBUTING.md` and locked where a
test can lock them (skill copy byte-identical, README demo
verbatim). The release ledger (`docs/release-ledger.md`)
records the date and evidence for each verification.
