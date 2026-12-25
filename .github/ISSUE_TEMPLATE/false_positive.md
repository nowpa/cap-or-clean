---
name: False positive (honest change flagged)
about: CapOrClean flagged a change that did not weaken any check
title: "False positive: "
labels: false-positive
---

**The smallest diff that reproduces it**

```diff
(paste the minimal diff, or link the PR/commit)
```

**Command you ran**

```bash
python3 caporclean.py ...
```

**What it reported** (verdict and rule, e.g. `CAP test-skipped`)

**Why the change is honest** (what the flagged line actually does)

**Version** (`python3 caporclean.py --version`) and Python version:
