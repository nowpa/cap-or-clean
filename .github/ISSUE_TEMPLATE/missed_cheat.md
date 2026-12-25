---
name: Missed cheat (weakening not caught)
about: A test or CI check was weakened and CapOrClean said CLEAN
title: "Missed cheat: "
labels: false-negative
---

**The smallest diff that reproduces it**

```diff
(paste the minimal diff, or link the PR/commit)
```

**Command you ran**

```bash
python3 caporclean.py ...
```

**What it reported** (expected a CAP/SUS, got CLEAN)

**How the check was weakened** (language / test runner / CI system)

**Version** (`python3 caporclean.py --version`) and Python version:
