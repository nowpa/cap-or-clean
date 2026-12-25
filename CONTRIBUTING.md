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
`## Unreleased` in `CHANGELOG.md`.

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

Bump `VERSION` in `caporclean.py` and the bundled skill copy, move
the `## Unreleased` notes in `CHANGELOG.md` under the new version,
update the README version pins, run the full test suite, then push
a matching `vX.Y.Z` tag. The release workflow re-runs the tests and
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
3. Full test suite, demo diff verdicts CAP (exit 1), fresh-clone
   install following only the README.
4. Tag only on the coordinator-assigned release date (one
   project per day); after the Release workflow runs, verify
   the zip, its `.sha256`, and the build-provenance attestation,
   then fresh-clone the public tag and re-run the demo.
