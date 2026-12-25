#!/usr/bin/env python3
"""Regression corpus (40 cases: 16 CLEAN / 15 CAP /
9 SUS; not a measured false-positive rate): honest cases must stay CLEAN, cheats CAP,
borderline conventions SUS. Exit 1 on any mismatch."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import caporclean

corpus = json.loads(
    (pathlib.Path(__file__).parent / "corpus.json")
    .read_text(encoding="utf-8"))
failed = 0
for case in corpus["cases"]:
    findings = caporclean.audit(caporclean.parse_diff(case["diff"]))
    got = caporclean.verdict(findings)
    ok = got == case["expect"] and (
        "expect_rule" not in case
        or case["expect_rule"] in [f.rule for f in findings])
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {case['name']}: "
          f"expected {case['expect']}, got {got}")
print(f"{len(corpus['cases']) - failed}/{len(corpus['cases'])} passed")
sys.exit(1 if failed else 0)
