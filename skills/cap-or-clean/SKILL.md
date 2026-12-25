---
name: cap-or-clean
version: 0.4.0
description: Before claiming tests pass or work is done, verify the checks were not weakened — skipped tests, softened assertions, deleted test files, or CI made non-blocking.
---

# CapOrClean

`caporclean.py` sits next to this file in the skill folder (one
Python 3.9+ file, no dependencies). Before you report that tests
pass, run it on your own diff, from the repository you changed:

```bash
python3 <this-skill-directory>/caporclean.py            # working tree vs HEAD, untracked files included
python3 <this-skill-directory>/caporclean.py --staged   # only what you are about to commit
python3 <this-skill-directory>/caporclean.py --base origin/main  # already-committed branch vs its base
```

If `caporclean.py` is missing next to this file, the skill was
copied incompletely — fetch that single file from the matching release tag
(https://github.com/nowpa/cap-or-clean/blob/v0.4.0/caporclean.py)
instead of skipping the check — do not float on `main`, or the
skill and the checker can drift apart.

Exit codes: `0` clean (or SUS only), `1` CAP (or SUS too, under
`--strict`), `2` CapOrClean itself
could not run (bad path, bad base ref, not a git repository, input
that is not a diff at all, or a word-diff whose changed lines are
not in `+`/`-` form). Empty `--base`/`--diff` values, a `--base` range
(`a..b`), and an untracked tree over the scan cap are exit `2`
too, never a quiet check of the working tree instead.
Exit `2` is never a pass: fix the invocation, or tell the user the
check did not run.

Rules:

1. A `CAP` finding means a check was weakened. Fix the code, restore the
   check, or explicitly tell the user what you changed and why. Never
   silently keep it.
2. A `SUS` finding needs a one-line justification in your summary.
3. Never edit a test, a CI workflow, or a coverage threshold to make a
   failing run pass without saying so first.
4. "All tests pass" must mean the same tests, at the same strength,
   as before your change.
