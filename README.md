# Customer Graph

An insurance-software vendor knows a lot about its customers, in five places: the deal in Salesforce,
the forecast in Clari, the defects in Jira, the support cases in ServiceNow, the contracts and
promises in Microsoft 365. This project joins them into one knowledge graph and puts an assistant on
top. It answers questions such as *"Which renewals are at risk, and why?"* with a source for every
sentence, and shows each person only what those five systems already let them see.

![The brief of one customer](docs/images/customer.png)

**Everything here is invented**: the vendor Larkmoor, its 48 customers, their contracts, cases and
e-mails. A generator in this repository makes them, and the questions the system is measured with were
written for it too. Nothing has met real data yet.

## Try it

You need Docker. The first start builds the images, which takes as long as your connection needs, and
reads 522 documents, the scans with OCR, in less than three minutes on four processors. The containers may
use up to 9 GB of memory while they read. Afterwards it is about 2 GB.

```bash
make demo
```

Open <http://localhost:8000> and sign in as one of these people. The same page shows them different
things:

| Sign in as | Sees |
|---|---|
| `rupert.nakata@larkmoor.example`, Chief Revenue Officer | contracts, prices, forecasts, risks |
| `imogen.sandoval@larkmoor.example`, Support Engineer | cases and defects, no contract and no price |
| `callum.osei@larkmoor.example`, Legal Counsel | contracts and the legal department's memos |

![An answer with its evidence](docs/images/ask.png)

*An answer as the page shows it. For this picture the model's words came from a script: the queries, the
evidence and the check that left out one statement are real.*

Customers, search and the graph work without a key. Questions in plain language need a language
model: copy `.env.example` to `.env`, take the `#` away in front of its last two lines, add a key for
Anthropic's API there, and run `make demo` again. Git ignores that file.

`make demo-down` stops it and deletes its data. `make clean` removes everything the project ever put on
the machine.

## How it works

1. **Connectors** fetch what changed in each system, together with who may read it.
2. **PySpark on Delta** turns that into bronze, silver and gold tables. Five spellings of one customer
   become one customer, a contract and its amendments become the terms that are valid today, and rules
   check the result before it is published. The same package runs here and in Microsoft Fabric.
3. **Documents** (PDF, scans, DOCX, e-mails) are read by a language model, or by rules where
   none is configured. Whatever is found needs a quote that is really in the document.
4. **FalkorDB** holds the graph. Each publication is a new graph beside the live one, so nobody sees half
   of it, and one command goes back.
5. **The assistant**, a language model in a loop of our own, writes queries in a small part of Cypher.
   A parser rewrites each one with a condition on who may read every node and edge. Before an answer is
   shown, code compares each claim with the evidence, and what fails is left out.
6. The same data is offered as a web page, an **API**, an **MCP server** and a **Power BI** report, all with
   the same rights.

[ARCHITECTURE.md](ARCHITECTURE.md) has the picture, the modules and the threats.
[docs/decisions](docs/decisions) says why it is built this way and what each choice costs.
[docs/brief.md](docs/brief.md) is one page for people who decide and do not program.

## What was measured

| Question | Result |
|---|---|
| Do the joined tables say what is true? | 48 contracts, 56 promises, the customers behind 22 defects and 12 late answers: no difference to the invented company's true facts |
| Are records tied to the right customer? | 288 accounts, labels, domains, folders and names on paper: none wrong, and 3 are left for a person |
| Are scanned contracts read right? | 811 of 811 terms in 118 scans of four companies that nobody tuned on |
| Is the right passage found? | among the first three hits for 149 of 157 searches set aside (95 %, 90-98 %) |
| Can rules read letters worded freely? | 0 of 27 promises and warning signs, which is why a language model should read them |
| How many people can use it at the same time? | 3,200 simulated ones on one desktop, each opening a page every five seconds: 95 % of the pages came within 18 ms, and none of 25,520 was wrong. Nobody asked the assistant |
| Does the assistant answer right? | 45 of 47 questions set aside (96 %, 85-99 %), with a real model. None of 123 answers showed something the person may not see. An answer takes about 6 seconds and costs 3 cents |

The scans are drawn by a program, and the questions and letters were written for this project, so these
numbers show that the software works and not how it would do on real mail. [evals/README.md](evals/README.md)
explains how each one was made, and [evals/results](evals/results) has the details.

## What has not run

Azure, Fabric, Entra ID, Power BI, Azure's Document Intelligence and the five real systems. Their
configuration is here as code: the Bicep templates compile, the Power BI model loads in Microsoft's own
library, and Microsoft's deployment tool publishes the Fabric items into a stand-in. None of that is the
same as having run there. [The runbook](docs/runbook.md) goes through a first deployment and lists
[what was tried and how](docs/runbook.md#what-has-run-and-what-has-not).

## Working on it

You need [uv](https://docs.astral.sh/uv/), Java 17 or 21, Tesseract and Poppler
(`apt install tesseract-ocr poppler-utils`).

```bash
make install
```

```bash
make test-db check test-db-down
```

`make` lists the other commands.

| Folder | Holds |
|---|---|
| `src/customer_graph` | connectors, reading of documents, graph, assistant, API, MCP server, page |
| `lakehouse` | the Spark package for bronze, silver and gold |
| `simulators` | the invented company and the five systems it uses |
| `fabric` | lakehouse, notebooks, semantic model and report for Microsoft Fabric |
| `infra` | the Azure resources in Bicep |
| `evals` | questions, letters and scans, and what was measured with them |
| `docs` | decisions, runbook, cost, the one-page brief |

MIT licence, see [LICENSE](LICENSE).
