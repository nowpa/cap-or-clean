# Security policy

## Supported versions

Only the latest release is supported. CapOrClean is a local,
zero-dependency, zero-network tool: it reads a diff and prints a
report. It never executes the code in the diff and makes no
network calls, which keeps its attack surface small — but a
crafted diff that crashes it, hangs it, or forges its report or
GitHub annotations is a security bug, not just a bug.

## Threat model and non-goals

CapOrClean defends against careless or opportunistic weakening of
tests and CI — an agent (or a tired human) skipping a failing test,
softening an assertion, or making a check non-blocking so the run
goes green. It reads one diff and flags the lines that weaken a
check; a human still decides whether a flagged change is intended.

It does **not** defend against a malicious insider with repository
admin rights: someone who can edit branch protection, required
checks, or the workflow files themselves can remove CapOrClean
from the gate entirely, and no diff auditor can stop that. It also
does not judge whether the remaining tests are good, whether the
code is correct, or whether a change that keeps every check intact
is safe — only whether the checks themselves were weakened.

Pair it with the platform controls that close the insider gap:
branch protection with CapOrClean (and your test suite) as
**required status checks**, and a `CODEOWNERS` rule requiring
review for `.github/workflows/` and other CI configuration, so
changing the gate itself always needs a second pair of eyes.

## Reporting a vulnerability

Please report privately through GitHub's private vulnerability
reporting: the **Security** tab of this repository, then
**Report a vulnerability**. Do not open a public issue with the
details. If that option is unavailable, open a public issue that
only asks for a private channel, without any details of the flaw.

The in-repo `.well-known/security.txt` is an archival copy
only — GitHub does not serve it from the repository, so it is
not a live security.txt. The effective reporting paths are
private vulnerability reporting (above) and this file.

Include the smallest diff or invocation that reproduces the
problem and what you expected instead. You will get an
acknowledgement and a fix or an explanation; there is no bounty
program.
