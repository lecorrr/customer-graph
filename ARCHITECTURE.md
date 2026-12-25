# Architecture

Larkmoor sells policy, billing and claims software to insurers. What it knows about a customer is
spread over five systems: the deal in Salesforce, the forecast in Clari, the defects in Jira, the
support cases in ServiceNow, and the promises in e-mails and contracts in Microsoft 365. This
project joins them into one graph and puts an assistant on top that answers with sources, and
shows each person only what those systems already let them see.

Larkmoor is invented, and so are its customers and staff. `simulators/` plays the five systems.

## The path of a fact

```mermaid
flowchart LR
  subgraph S["Source systems"]
    sf[Salesforce] & cl[Clari] & ji[Jira] & sn[ServiceNow] & ms[Microsoft 365]
  end
  S -->|"incremental, with permissions"| land[("Landing files")]
  subgraph F["Lakehouse: PySpark on Delta, in Microsoft Fabric"]
    br[(bronze)] --> si[(silver)] --> go[(gold)]
  end
  land --> br
  si --> en["Reading documents<br/>OCR, language model"] --> land
  go -->|"new version, then switch"| kg[("FalkorDB graph")]
  go --> bi["Power BI"]
  kg --> gw["One gate for all queries<br/>adds the reader filter"]
  gw --> ag["Assistant: language model on Azure AI Foundry"]
  gw --> api
  ag --> ck["Answer check<br/>quotes, numbers, dates"] --> api["API, MCP server, web page"]
```

1. **Ingest.** One connector per system fetches what changed since the last run and who may read it,
   and writes both to the landing folder as received. The five run side by side, and one that does
   not answer holds up no other. A batch counts only once its manifest exists, so a run that dies
   half-way leaves nothing behind.
2. **Bronze and silver.** Spark appends each batch once, parses it against a schema, keeps the
   latest version of every record, and moves records it cannot parse to a quarantine table with the
   reason.
3. **Read the documents.** Contracts, amendments, notes and e-mails become text page by page; a scan
   goes through OCR and keeps its confidence. A language model, or rules where none is configured, finds the
   contract terms, the promises made to customers and signs that one is unhappy, each with a quote
   that code then looks up in the page. What was read lands beside
   the source batches and goes through bronze and silver like any other source, so Spark is the only
   writer of tables.
4. **Gold.** Records of one customer under five spellings are matched to one customer. Out come the
   terms that are valid today with every amendment counted in, the state of each promise, the reasons
   why a customer might leave, the tables for Power BI, and the nodes, edges and passages of the
   graph. Thirty-one rules are checked, and a broken one stops the publication.
5. **Publish.** The graph is built as a new version beside the live one, compared with gold, and
   switched to by one pointer. The last version stays for a rollback.
6. **Ask.** Every query of the graph goes through one gate, which adds the reader filter. The model
   chooses which queries to run; code checks each claim of its answer against what those queries
   returned.

In Azure the steps 1, 3 and 5 run as one container job, which starts Fabric's notebooks for 2 and 4.
On a laptop, or with `make demo`, all of them run in one process. Step 6 is a web server, and several
can share its work: four processes in the demo, up to two replicas in Azure. All it keeps between two
requests is how often each person has asked. `infra/` describes the Azure side, `fabric/` the items of
the workspace.

## Modules

Three packages in one workspace, so what runs in Fabric does not carry a web server and what serves
people does not carry Spark.

| Module | Owns |
| --- | --- |
| `customer_graph.core` | The rules, with no I/O: the ontology, the query language and its reader filter, numbers, dates and quotes in texts, people and groups. |
| `customer_graph.sources` | One connector per system: sign-in, paging, throttling, the cursor, and the translation of that system's permissions into readers. |
| `customer_graph.landing` | Batches with a manifest, in a local folder or in OneLake. |
| `customer_graph.tables` | Reads silver and gold as of one publication. |
| `customer_graph.documents` | Text and passages from PDF, DOCX and e-mail; OCR with Tesseract or Azure Document Intelligence. |
| `customer_graph.reading` | What is found in a document, by rules or by a language model, and the check of every finding. |
| `customer_graph.models` | The language models, on Foundry or on Anthropic's own API, and what they cost. |
| `customer_graph.graph` | FalkorDB: publishing a version, the one gate every read goes through, the search and its embeddings. |
| `customer_graph.assistant` | The question loop, its tools, the prompts and the evidence of one run. |
| `customer_graph.pipeline` | The refresh: the steps above in their order, with the lakehouse here or in Fabric. |
| `customer_graph.api` | Who is calling, the HTTP routes, the MCP server and the web page. |
| `customer_graph.wiring`, `settings`, `cli` | Configuration checked at start, the adapters it asks for, the command. |
| `customer_lakehouse` | The Delta tables: bronze, silver, matching customers, gold. The wheel Fabric's notebooks call. |
| `larkmoor` | The invented company, its true facts for the evaluations, and the five simulated systems with their sign-in. |
| `evals` | The questions, letters and scans, and the measures over them ([evals/README.md](evals/README.md)). Not part of any image. |

import-linter enforces the layers on every check. A module imports only what stands below it:

```
cli
wiring
settings | api | pipeline
assistant | reading
graph | documents | sources | models
tables | landing
telemetry | core
```

Modules in one line do not know each other. The core imports nothing that does I/O. The three
packages do not import each other at all: they meet in files and tables, and code for production
cannot depend on the simulators. What answers questions cannot import what fetches or publishes.

## If this changes, that changes

| Change | Where |
| --- | --- |
| A sixth source system | A connector, its silver tables, its lines in gold's graph mapping |
| Another graph database | `customer_graph.graph`; the query language in the core stays |
| Another rule for a gold table | `customer_lakehouse.gold`, and the truth in `larkmoor.truth` that it is compared with |
| Another model or provider | `customer_graph.models` and an evaluation run |
| A new kind of node | `core/ontology.py` and gold's graph mapping; a test fails until both know it |
| Another OCR service | One adapter in `customer_graph.documents` |

## Who may see what

This is the part that must not be wrong, so it is one mechanism with a second one behind it.

- **Readers come from the source.** Every record names an access entry, and the entry lists people and
  groups of Entra ID, translated from the permissions of its own system: account teams, Jira security
  levels, ServiceNow groups, file permissions, the mailboxes an e-mail is in. Entries are fetched
  anew in every run. Without one, nobody reads the record.
- **One rule.** A caller sees a node or an edge when they are among its readers. What was concluded
  from several records is for those who may read all of them. A field with fewer readers than its
  record, such as the price of a deal, lives on a node of its own (`Price`), so no rule about single
  fields is needed.
- **One gate.** All reads go through `PersonalGraph`, which exists only for a person. Queries, ours
  and the model's, are parsed into a part of Cypher: matching, filtering, counting, sorting, nothing
  that writes or calls. The text sent to the database is written again from the parsed form with the
  reader filter on every node and edge. A query the parser does not understand is not run. A query
  that stands in our own code is checked once and remembered, without values and without anybody's
  rights: both are added each time it runs. The search selects the readable passages first and ranks
  only those.
- **Behind it.** The API signs in to the database as the user `reader`, who can only run read-only
  queries. And before a passage goes anywhere, its readers are compared with the caller's once more,
  in Python.
- **Power BI** filters by the same access entries, by the name a person signs in with.

## Threats

| What could go wrong | What stops it | Tested by |
| --- | --- | --- |
| A person reads a record their systems would hide | The reader filter on every node and edge | Random people and queries against a plain Python model of the rule |
| The model is talked into fetching someone else's data | It has no identity of its own: tools run as the caller | The same tests, through the tools |
| An e-mail or contract contains instructions for the model | Tools only read; the answer goes only to the person who asked; every claim is checked | Planted instructions in the evaluation set |
| Data leaves through a link or image in an answer | The model's text is shown as text; links are built by code from record ids | Unit tests of the rendering |
| A made-up fact or number | Claims need a quote from evidence of this run; their numbers and dates must be in it | Unit and property tests; the evaluation set |
| A stolen or foreign token | Signature, issuer, audience and expiry are checked; tokens with too many groups are refused, not guessed | API tests, one per rule |
| Costs run away | Limits on rounds, time and dollars per question and on questions per person and hour; a budget alert in Azure | Unit tests |
| A half-loaded graph is served | A version is compared with gold before the switch | Integration tests |
| The order of search hits tells what is in hidden texts | Words are weighed over readable passages only | A test that adds hidden passages and compares the order |

Accepted: people who may read a record may copy it out of the answer. Names of customers are
visible to all staff. A permission taken away in a source counts after the next refresh.

The choices behind all this, and what each one costs, are in [docs/decisions](docs/decisions).

## What is out of scope

Writing back to the source systems, and a user interface beyond the one page that shows the API at
work. The server keeps no conversations: the page sends the last three questions and answers along.
