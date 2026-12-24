# Search

Is the passage with the answer among the first hits? `python -m evals search` over the graph of `make demo`
(1,496 passages), 2026-12-24. 310 searches: contract terms, clauses, promises and record numbers, asked by
somebody who may read the answer. Half of the customers, drawn once by a fixed shuffle, are held out. The way
words are weighed and the constant that joins both rankings were chosen on the development half. Two graphs
that were built separately, one in containers and one without, give the same numbers.

| development, by meaning | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| all | 97 of 153 (63 %, 55-71 %) | 128 of 153 (84 %, 76-89 %) | 139 of 153 (91 %, 85-95 %) |

| development, by words | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| all | 104 of 153 (68 %, 60-75 %) | 129 of 153 (84 %, 77-90 %) | 130 of 153 (85 %, 78-90 %) |

| development, by meaning and words | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| notice_days | 6 of 24 (25 %, 11-45 %) | 20 of 24 (83 %, 64-94 %) | 23 of 24 (96 %, 79-100 %) |
| p1_response_hours | 22 of 24 (92 %, 74-98 %) | 24 of 24 (100 %, 86-100 %) | 24 of 24 (100 %, 86-100 %) |
| uplift_cap_pct | 22 of 24 (92 %, 74-98 %) | 24 of 24 (100 %, 86-100 %) | 24 of 24 (100 %, 86-100 %) |
| annual_fee | 10 of 24 (42 %, 24-62 %) | 23 of 24 (96 %, 79-100 %) | 24 of 24 (100 %, 86-100 %) |
| clause | 15 of 24 (62 %, 42-79 %) | 22 of 24 (92 %, 74-98 %) | 24 of 24 (100 %, 86-100 %) |
| promise | 15 of 23 (65 %, 44-82 %) | 22 of 23 (96 %, 79-100 %) | 23 of 23 (100 %, 85-100 %) |
| record number | 8 of 10 (80 %, 49-95 %) | 10 of 10 (100 %, 72-100 %) | 10 of 10 (100 %, 72-100 %) |
| all | 98 of 153 (64 %, 56-72 %) | 145 of 153 (95 %, 90-98 %) | 152 of 153 (99 %, 96-100 %) |

| held out, by meaning | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| all | 98 of 157 (62 %, 54-70 %) | 134 of 157 (85 %, 78-91 %) | 141 of 157 (90 %, 84-94 %) |

| held out, by words | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| all | 110 of 157 (70 %, 62-77 %) | 139 of 157 (89 %, 82-93 %) | 140 of 157 (89 %, 83-94 %) |

| held out, by meaning and words | in the first 1 | in the first 3 | in the first 8 |
|---|---|---|---|
| notice_days | 13 of 24 (54 %, 35-73 %) | 20 of 24 (83 %, 64-94 %) | 21 of 24 (88 %, 68-96 %) |
| p1_response_hours | 18 of 24 (75 %, 55-89 %) | 24 of 24 (100 %, 86-100 %) | 24 of 24 (100 %, 86-100 %) |
| uplift_cap_pct | 19 of 24 (79 %, 59-91 %) | 24 of 24 (100 %, 86-100 %) | 24 of 24 (100 %, 86-100 %) |
| annual_fee | 12 of 24 (50 %, 31-69 %) | 22 of 24 (92 %, 74-98 %) | 24 of 24 (100 %, 86-100 %) |
| clause | 12 of 24 (50 %, 31-69 %) | 22 of 24 (92 %, 74-98 %) | 24 of 24 (100 %, 86-100 %) |
| promise | 22 of 27 (81 %, 63-92 %) | 27 of 27 (100 %, 87-100 %) | 27 of 27 (100 %, 87-100 %) |
| record number | 10 of 10 (100 %, 72-100 %) | 10 of 10 (100 %, 72-100 %) | 10 of 10 (100 %, 72-100 %) |
| all | 106 of 157 (68 %, 59-75 %) | 149 of 157 (95 %, 90-98 %) | 154 of 157 (98 %, 94-100 %) |
