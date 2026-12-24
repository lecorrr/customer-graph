# Reading of free letters by rules

Are promises and warning signs found in letters worded freely? `python -m evals read`, 2026-12-24, over the 44
invented letters in `evals/letters.jsonl`. This is the baseline that a model has to beat. On the
invented company's own mail, which follows templates, the same rules find 56 of 56 promises.

| letters | found | of what was reported, right | letters read without a mistake |
|---|---|---|---|
| promises in our letters | 0 of 14 (0 %, 0-22 %) | 0 of 1 (0 %, 0-80 %) | 9 of 22 (41 %, 23-62 %) |
| warning signs in theirs | 0 of 13 (0 %, 0-23 %) | nothing was reported | 10 of 22 (45 %, 26-66 %) |

Refused by the checks: 0.
- ours-01: missed two-factor login, 2026-12-18
- ours-02: missed claims export, 2027-01-15
- ours-03: missed audit log, 2027-02-01
- ours-05: missed migration scripts, 2027-01-22; missed training videos, 2027-02-28
- ours-06: missed premium statement, 2027-01-29
- ours-09: missed interface for your archive system, 2027-06-30
- ours-10: missed duplicate payment letters, 2027-01-12
- ours-12: missed single sign-on, 2027-03-05
- ours-14: missed tariff import, 2027-02-10
- ours-17: missed solvency report, 2027-03-31
- ours-19: missed sandbox, 2027-01-11
- ours-21: missed extended support hours, 2027-01-01; missed named support engineer, 2027-01-08
- ours-22: invented the new scanner driver, 2027-02-28
- theirs-01: missed other supplier
- theirs-02: missed renewal in doubt
- theirs-03: missed lost trust
- theirs-05: missed renewal in doubt
- theirs-07: missed other supplier
- theirs-09: missed lost trust
- theirs-11: missed other supplier
- theirs-13: missed renewal in doubt
- theirs-15: missed lost trust
- theirs-18: missed other supplier
- theirs-20: missed renewal in doubt
- theirs-22: missed lost trust; missed other supplier
