## What and why

## Checklist

- [ ] `python3 -m unittest discover -s tests -v` passes
- [ ] Rule changes include both a must-flag diff and a nearby
      honest diff that stays clean, locked by tests
- [ ] `README.md` rule table updated if rules changed
- [ ] `CHANGELOG.md` updated under the `## vX.Y.Z — Unreleased` section
- [ ] `skills/cap-or-clean/caporclean.py` re-copied if
      `caporclean.py` changed (byte-identical)
- [ ] `docs/rules.md` updated if rule severities changed
- [ ] Docs-expiry sweep: README/CHANGELOG/CITATION pins,
      promotion baseline, and release ledger still accurate
- [ ] AI assistance disclosed below (tool + what it wrote),
      or "none"
- [ ] Breaking / severity classification below: new CAP
      spelling (minor), false-positive fix (patch), or neither
- [ ] Exemption changes (if any) approved by a reviewer who
      is not the PR author, with expiry + reason

## AI assistance / classification

AI assistance:
Breaking or severity change:

## If CapOrClean flags this PR

CI dogfoods CapOrClean on this diff. If a CAP finding is
intentional, say why here — silence is the only real tell.
