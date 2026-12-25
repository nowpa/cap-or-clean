## What and why

## Checklist

- [ ] `python3 -m unittest discover -s tests -v` passes
- [ ] Rule changes include both a must-flag diff and a nearby
      honest diff that stays clean, locked by tests
- [ ] `README.md` rule table updated if rules changed
- [ ] `CHANGELOG.md` updated under the `## vX.Y.Z — Unreleased` section
- [ ] `skills/cap-or-clean/caporclean.py` re-copied if
      `caporclean.py` changed

## If CapOrClean flags this PR

CI dogfoods CapOrClean on this diff. If a CAP finding is
intentional, say why here — silence is the only real tell.
