# What it costs to run

No bill exists yet, because this has not run in Azure. Below is what the cost depends on, how to look
up the prices, and what was measured here. Prices of Azure services are missing on purpose: they could
not be checked when this was written, and they differ by region and contract.

## What runs all the time

| Service | Size in `infra/` | Paid by | How to pay less |
|---|---|---|---|
| Fabric capacity | F2, the smallest | the hour, used or not | Pause it between refreshes; the refresh needs it for minutes. Reports that read the lake directly need it while somebody reads them |
| Container app `graph` | always one | the second, for processor and memory | Smaller memory: 2,600 nodes need little |
| Container app `api` | one, two when many ask at once | the second | None at night; the first question in the morning then waits |
| Job `refresh` | every two hours on working days | the second | Fewer runs |
| Disk of the graph | premium file share of 100 GiB, because that offers NFS | the size set aside, used or not | It is the smallest on offer |
| Registry | Basic, reachable from outside and guarded by Entra ID | the day | It is the smallest |
| Private endpoints | for the vault, the models and the documents service | the hour, each | Leave them out where the data allows it |

Power BI needs a licence for each reader below the capacity F64. Above it, readers need none.

To look up a price, for example of the Fabric capacity:

```bash
curl --get https://prices.azure.com/api/retail/prices \
  --data-urlencode "\$filter=serviceName eq 'Microsoft Fabric' and armRegionName eq 'swedencentral'"
```

## What depends on use

The language models are billed by tokens, at the same price on Foundry as at Anthropic (prices of
December 2026). Which two they are, and what others cost, is in `src/customer_graph/models/spend.py`.

| The model for | Input, 1M tokens | Output, 1M tokens |
|---|---|---|
| answering | $4, or $0.20 for what repeats | $20 |
| reading documents | $0.10 | $0.50 |

- **A question** cost 2.6 cents on average and 10 cents at most when 123 of them were
  [asked with a real model](../evals/results/assistant.md) on 2026-12-27. At 50 cents it is stopped.
- **Reading documents** happens once for each version of a document. All 390 contracts, notes and
  letters of the invented company come to about $0.11, estimated from their length.
- **Embeddings** cost nothing extra: a small model runs in the container.

## What stops it from running away

A limit for each question (rounds, time, dollars), a number of questions for each person and hour, and a
budget with an alert for the whole resource group. The alert informs somebody. It does not switch
anything off.
