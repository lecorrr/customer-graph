# Changelog

## 0.1.8, 2026-12-28

- The assistant is measured with a real model. It answered 45 of 47 questions right that had been set aside
  (96 %, 85-99 %), and none of 123 answers showed something the person may not see.
  [The results](evals/results/assistant.md) also say what went wrong, in the grading too.
- A list, a count or "the only one" now says that it holds for what the person can see. Before, "the only customer
  still waiting" was the answer to somebody who may know about one of six. Whoever asks for an action, such as
  sending an e-mail, gets a plain refusal.
- `python -m evals report --again <file>` grades saved answers once more after a grader was corrected, for free.

## 0.1.7, 2026-12-27

- `make stress` finds out how many people can use the demo at the same time, and whether each of them still
  sees only their own pages. On a desktop with 24 processor threads it is 3,200, the last level of the test, and
  with version 0.1.5 it was 1,000. [The results](evals/results/stress.md) also say what that does not mean.
- The pipeline lets 200 people use the demo at the same time. `make check` checks the types in `scripts` too.

## 0.1.6, 2026-12-25

- The page carries almost three times as many people. On a machine with four processor threads it stays quick
  for 1,000 who each open a page every five seconds; before, for 350. A query of our own code is checked once
  and remembered, and `customer-graph serve --processes` shares the work between processes. The demo starts
  four, and uses about 2 GB of memory after its start.
- When very many people ask at once, they wait. Before, the database refused some of their queries. When it
  does not answer at all, the page says so, instead of "Internal Server Error".
- `make demo` can be run again over the same data, as the README says to do after adding a key. Before, the
  refresh stopped, because in the demo the clock stands still.
- onnxruntime, which runs the model of the search, told Microsoft about every start. That is switched off.

## 0.1.5, 2026-12-24

- pypdf 7.4.1 closes two ways to fill the memory with a prepared PDF. It reads the invented company's papers
  as before. FastAPI is 0.168.2.

## 0.1.4, 2026-12-24

- Ten packages are newer, among them tokenizers 1.0, rapidfuzz 4.0 and reportlab 5.1. The results are the
  same as before to the last bit: the vectors of 814 texts, 28,000 pairs of names, 3,000 quotes, 301 papers.
- Fabric installs the version of rapidfuzz the tests ran with, and a test compares the two.

## 0.1.3, 2026-12-24

- `make check` runs all tests in one go. Before, two test folders had the same name for Python, and it
  stopped before the first test. `make test-db check` finds the database it has just started.
- The pipeline's search for known holes passes over CVE-2026-137940 in Pillow, with the reason beside it.
- Dependabot leaves Spark and Delta alone, and three actions of the pipeline are newer.

## 0.1.2, 2026-12-24

- `CG_FINDER=model` has documents read by a language model. The names in the code and the documents say what
  a part does. Which models are used stands in one place, beside their prices.

## 0.1.1, 2026-12-24

- The evaluation with a real model ends at the first refusal that will not go away (a wrong key, no credit,
  no such model) and says why. Before, it failed once for every question. What was answered is kept.
- `--first 10` takes questions of all kinds, so a pilot shows what the whole run will cost.
- One reply of the model may use 16,000 tokens, its thinking included, instead of 8,000.

## 0.1.0, 2026-12-24

The first version.

- Connectors for Salesforce, Clari, Jira, ServiceNow and Microsoft 365 that fetch what changed and who
  may read it.
- A lakehouse in PySpark and Delta for Fabric's runtime 2.0: bronze, silver, matching of customers, gold,
  and rules that stop a wrong publication.
- Reading of contracts, amendments, notes and e-mails, with OCR for scans, by rules or by a language model.
- A knowledge graph in FalkorDB with one gate for all queries, versions and a way back.
- An assistant whose every claim is compared with its evidence, on a web page, an API and an MCP server.
- Azure resources in Bicep, Fabric items, and a Power BI model and report as code.
- An invented company with simulated systems, and measures from the scan to the answer.
