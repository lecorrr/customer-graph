# Many people at the same time

How many people can use the demo at the same time, and does each of them still see only their own pages?
`make stress`, on a cloud machine on 2026-12-25 and on a desktop on 2026-12-27. The people are simulated. Each
opens a customer, the list or a search about every five seconds, and nobody asks the assistant.

| Machine | Version | Quick for | Pages a second | 95 % came within | The next level that was tried |
|---|---|---|---|---|---|
| desktop, 24 threads | 0.1.6 | **3,200 people** | 646 | 18 ms | none, so the limit is higher |
| the same | 0.1.5 | 1,000 people | 193 | 301 ms | 1,200 people: 95 % within 1,612 ms |
| cloud machine, 4 threads | 0.1.6 | 1,000 people | 191 | 341 ms | 1,200 people: 95 % within 5,283 ms |
| the same | 0.1.5 | 350 people | 63 | 858 ms | 400 people: 95 % within 1,951 ms |

Quick means that 95 % of the pages came within a second, at most 1 % failed and none was wrong. Each row is one
run. No page was wrong in any of them, not even when far more people came than the app could take. Of the
25,520 pages in the first row none failed either.

**What was in the way.** Version 0.1.5 was one process. It kept two threads of the desktop busy at most, and
85 % of the machine did nothing while people waited. It also checked each of its own queries again for every
page. Version 0.1.6 checks them once and shares the work between four processes.

[The script](../../scripts/stress.py) came into the repository after these runs, and how it measures has not
changed since. It talks to the running demo only, so it can measure an older version as well.
[The README](../README.md#many-people-at-the-same-time) says how it works.

## What this does not say

- **Nothing about the assistant.** Its answers wait for a language model, and nobody asked it here. Whether they
  are right was [measured apart from this](assistant.md).
- Everything ran on one machine: the app, the graph, the invented company and the people. There was no network
  in between, and the people took a part of the processor for themselves.
- A page means the data that a browser fetches to show it. How long the browser then draws was not measured.
- Twelve accounts were shared by all. That does not make it quicker, because the app remembers no pages.
- The invented company has 48 customers. A larger one has longer lists and a larger graph.
- Each level was counted for 20 seconds. Whether it holds for days has not been tried.

## The desktop, level by level

AMD Ryzen 9 7900X3D with 24 threads, 30 GB, Ubuntu 26.04.1, Docker 29.0.4. The numbers for the app and the
graph say how many threads each kept busy. The app used 1.6 GB of memory at every level, and 0.5 GB with
version 0.1.5.

| People, version 0.1.6 | Pages a second | Half within | 95 % within | 99 % within | App | Graph | Whole machine |
|---|---|---|---|---|---|---|---|
| 50 | 10 | 6 ms | 9 ms | 10 ms | 0.1 | 0.0 | 6 % |
| 100 | 19 | 5 ms | 8 ms | 9 ms | 0.2 | 0.1 | 6 % |
| 200 | 41 | 5 ms | 8 ms | 9 ms | 0.4 | 0.1 | 7 % |
| 400 | 80 | 5 ms | 8 ms | 9 ms | 0.7 | 0.3 | 9 % |
| 800 | 160 | 6 ms | 9 ms | 10 ms | 1.4 | 0.5 | 13 % |
| 1,600 | 320 | 6 ms | 11 ms | 14 ms | 2.8 | 1.0 | 22 % |
| 3,200 | 646 | 9 ms | 18 ms | 24 ms | 5.6 | 2.1 | 40 % |

| People, version 0.1.5 | Pages a second | Half within | 95 % within | 99 % within | App | Graph | Whole machine |
|---|---|---|---|---|---|---|---|
| 50 | 10 | 8 ms | 14 ms | 23 ms | 0.1 | 0.0 | 3 % |
| 100 | 19 | 8 ms | 14 ms | 19 ms | 0.2 | 0.1 | 4 % |
| 200 | 41 | 8 ms | 16 ms | 28 ms | 0.5 | 0.1 | 6 % |
| 400 | 80 | 9 ms | 25 ms | 35 ms | 0.8 | 0.3 | 8 % |
| 800 | 159 | 24 ms | 100 ms | 129 ms | 1.6 | 0.5 | 11 % |
| 1,000 | 193 | 174 ms | 301 ms | 342 ms | 1.9 | 0.6 | 16 % |
| 1,200 | 193 | 1,289 ms | 1,612 ms | 1,657 ms | 1.9 | 0.6 | 15 % |
| 1,600 | 186 | 3,535 ms | 3,865 ms | 3,931 ms | 1.9 | 0.6 | 14 % |
| 4,800 | 309, of which 56 % failed | 7,021 ms | 9,144 ms | 9,830 ms | 2.0 | 0.6 | 15 % |

With 4,800 people, a page that had not come after ten seconds counts as failed. Twelve seconds after everybody
had left, the app was as quick as before, and nothing had to be restarted.

## The cloud machine

Intel Xeon at 2.1 GHz with 4 threads, 16 GB, Ubuntu 24.04.5, Docker 29.10.1. It shares its hardware with other
machines, so its numbers change from day to day. Both versions were measured within an hour. Two days later
version 0.1.6 was quick for 850 people there, and not for 900.

With 4,800 people Docker's own proxy in front of version 0.1.6 ran out of open files and ended, so that step
says nothing about the app.
