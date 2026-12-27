# Runbook

What to do when something is wrong, how a first deployment goes, and how to take everything away
again. The commands for Azure are written after the documentation and have not run yet: this project
has had no Azure subscription so far. [What has run](#what-has-run-and-what-has-not) says it in full.

## The graph is stale

*The alert fires when no refresh has finished without a failure for as long as `main.bicep` says.*

People still get answers, from the last good graph. The page shows how old each system's data is.

1. See which system failed. The last line of a refresh names it:

   ```bash
   az containerapp job execution list --name refresh --resource-group "$RESOURCE_GROUP" --output table
   ```

   In Log Analytics: `ContainerAppConsoleLogs | where Log has "refresh finished" | top 5 by TimeGenerated`.
2. One system failed: the others are up to date. Usual reasons are an expired secret and an API that
   answers "too many requests" for hours. Renew the secret in the vault and start the job again.
3. The publication was refused: a rule of `gold/quality.py` is broken, and the message names it with
   the number of rows. The data of a source has changed its shape. Nothing wrong was published. Look
   at the rows, then decide whether the source or the rule is right.
4. Start a refresh by hand. It goes on where the last one stopped, so doing it twice harms nothing:

   ```bash
   az containerapp job start --name refresh --resource-group "$RESOURCE_GROUP"
   ```

## Questions fail

*The alert fires on errors in the log of the API.*

1. `/healthz` says that the process runs, `/readyz` that it reaches the graph. If only the second one
   fails, look at the container app `graph`.
2. The brief of a customer and the search work, and questions fail: it is the model. A log line
   `the model did not answer` carries the reason. Typical are a deployment that is missing in
   Foundry, a quota, and terms that nobody has accepted yet.
3. After a new version of the application: deploy the commit before it. The workflow *Deploy to
   Azure* takes any commit.

## The last publication is wrong

```bash
customer-graph status      # which version is live, and how old each system's data is
customer-graph roll-back   # the version before it, at once
```

The next refresh publishes a new version, so stop its schedule until the reason is found. When a
column of silver changed or a table is damaged, silver can be made again from everything that ever
arrived:

```bash
customer-lakehouse rebuild
```

## A customer is matched wrongly, or not at all

Where two customers fit equally well, nobody guesses. The table `silver.matches_to_review` lists
what waits for a person. The decision goes into the lakehouse as one line of
`Files/decisions/customer_matches.jsonl` and wins over everything else from the next publication on:

```json
{"system": "jira", "kind": "label", "key": "cust-fjellheim", "customer_id": "C-1204"}
```

## Fabric alone, from a laptop

The shortest way to see the lakehouse run where it belongs. Nothing else in Azure is needed: the invented
company, the documents and the graph stay on the laptop. You need a work or school account, because private
addresses such as Gmail are refused, [say the answers in Microsoft's
forum](https://learn.microsoft.com/en-us/answers/questions/2114450/do-i-need-a-corporate-email-to-open-free-trial-fab),
and one of these two:

- [A Fabric trial](https://learn.microsoft.com/en-us/fabric/fundamentals/fabric-trial), free for 60 days.
  Microsoft may refuse it to a tenant that has just been made, or give it only a small capacity (F4).
- The smallest paid capacity (F2) in an Azure subscription. It is paid by the hour and can be
  [paused](https://learn.microsoft.com/en-us/fabric/enterprise/pause-resume) when nobody needs it.

The notebooks ask for eight cores, which [both sizes
allow](https://learn.microsoft.com/en-us/fabric/data-engineering/spark-job-concurrency-and-queueing).

1. Make a workspace on the capacity, and copy its id out of the address of the page.
2. Sign in and put the items there. The last command prints three ids:

   ```bash
   az login --allow-no-subscriptions
   ```

   ```bash
   make install fabric-wheel
   ```

   ```bash
   uv run --group deploy python scripts/deploy_fabric.py <workspace id>
   ```

3. `cp .env.example .env`, and add the four ids at its end as `CG_FABRIC__WORKSPACE`,
   `CG_FABRIC__LAKEHOUSE`, `CG_FABRIC__LOAD_NOTEBOOK` and `CG_FABRIC__PUBLISH_NOTEBOOK`.
4. Fetch the small model for embeddings, start the graph, and let the company run in a second terminal:

   ```bash
   uv run customer-graph download-model
   ```

   ```bash
   docker compose up --build --detach --wait graph
   ```

   ```bash
   uv run larkmoor serve --port 8900
   ```

5. Refresh. The records go to OneLake, both notebooks run in Fabric, and the tables come back from there:

   ```bash
   uv run customer-graph refresh
   ```

## First deployment

Needed: an Azure subscription, a Fabric tenant in which service principals may use the APIs, the
right to register applications in Entra ID, and somebody who may grant them permissions.

1. **Let the pipeline in.** Register an application for it, give it `Contributor` and `Role Based
   Access Control Administrator` on one resource group, and add a federated credential for this
   repository and the GitHub environment. Make a second one with `Reader` for the environment
   `<name>-preview`, which only shows what would change. Name reviewers for the real one.
2. **Register the API.** An application with the scope `Customers.Read`, access tokens of version 2,
   and the claim `groups` with *Groups assigned to the application*. Without the last setting, people
   in more than 200 groups get a token without groups and are refused.
3. **Register the page.** An application of the type *single-page*, with the address of the page as
   redirect, and permission for the scope of the API. Entra ID does not let clients of the MCP server
   register themselves, so each one (a chat program, an IDE) needs a registration of its own with its
   redirect address, and people enter its id there.
4. **Parameters.** Copy `infra/main.bicepparam`, and enter the names, the mail address for alerts, the
   budget and the terms of the language models. Look at the region: the models and Document Intelligence
   have to be offered there. Anthropic's models need a paid subscription, and one of Microsoft's training
   pages even asks for an enterprise agreement (December 2026). Clear this first. The application can use a
   key of Anthropic instead (`CG_MODEL__PROVIDER=anthropic`), but the template does not set that up.
5. **Deploy without the containers**: the workflow *Deploy to Azure* with *Start the containers* off and
   *Open the vault* on. It makes the network, the vault, the registry, the models, the Fabric capacity and
   the disk, and prints its outputs.
6. **Enter the six secrets** in the vault: `graph-password` and `graph-reader-password`, long and
   random, then `salesforce-client-secret`, `clari-api-key`, `jira-api-token` and
   `servicenow-client-secret`. The last four belong to technical users that can only read. Whoever enters
   them needs the role `Key Vault Secrets Officer` on the vault, and gives it back afterwards.
7. **Let the refresh read Microsoft 365.** The output `refreshIdentity` names its identity. It needs
   the application permissions `User.Read.All`, `GroupMember.Read.All`, `Mail.Read`, `Files.Read.All`
   and `Sites.Read.All`. For reading who may see a file, [Microsoft asks for
   `Sites.FullControl.All`](https://github.com/OneDrive/onedrive-api-docs/blob/live/docs/rest-api/concepts/scan-guidance.md),
   which is far more than this project wants. Try `Sites.Selected` with full control on the five sites
   first. Limit `Mail.Read` to the mailboxes of the customer teams with an application access policy.
8. **Fabric.** Make a workspace on the new capacity, and give the pipeline's application the role `Admin`
   and the refresh identity the role `Contributor`. Run *Deploy to Fabric*. It prints the ids of the
   lakehouse and of both notebooks.
9. **Deploy again** with the containers on and the vault closed. Start the refresh. The first one
   fetches everything and takes longest.
10. **Power BI.** Make a connection to the lakehouse with a fixed identity and single sign-on switched
    off, enter `FABRIC_CONNECTION_ID`, and run *Deploy to Fabric* once more. Add the group of the
    readers to the role `Reader` of the semantic model. Give people the report through an app or as
    viewers: **admins, members and contributors of the workspace are not filtered and see every row.**
11. **Look at it as two people** who may see different things, before anybody else gets the address.

The workflows read these variables of the GitHub environment. The preview environment needs the same ones,
with its own `AZURE_CLIENT_ID`:

| Variable | Known after step |
|---|---|
| `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `RESOURCE_GROUP` | 1 |
| `API_CLIENT_ID` | 2 |
| `PAGE_CLIENT_ID` | 3 |
| `FABRIC_ADMINISTRATOR`: the sign-in name of whoever looks after the capacity | 4 |
| `REGISTRY`: the output `registryServer` | 5 |
| `FABRIC_WORKSPACE_ID`, `FABRIC_LAKEHOUSE_ID`, `FABRIC_LOAD_NOTEBOOK_ID`, `FABRIC_PUBLISH_NOTEBOOK_ID` | 8 |
| `FABRIC_CONNECTION_ID` | 10 |

## Take it away again

On a machine: `make clean`. It removes the containers, images and volumes of this project, its data,
its virtual environment and its caches, and says what it leaves.

In Azure everything is in one resource group:

```bash
az group delete --name "$RESOURCE_GROUP"
```

The vault stays recoverable for 90 days, because purge protection cannot be switched off. The Fabric
workspace, the applications in Entra ID and the federated credentials are not part of the group and
are deleted by hand.

## What has run, and what has not

| | How it was tried |
|---|---|
| Connectors, lakehouse, reading, graph, API, MCP server, page | For real, against the invented company, in the test suite and in containers |
| Sign-in | Against a stand-in for Entra ID that signs tokens the same way |
| The assistant | 123 questions to a real model on Anthropic's own API ([the results](../evals/results/assistant.md)). Its limits and checks also with scripted answers. The same model on Foundry, where Azure would run it: **never** |
| Many people at the same time | 3,200 simulated ones, with everything on one desktop ([the results](../evals/results/stress.md)). Nobody asked the assistant |
| Azure templates | Compiled and checked by the Bicep linter |
| Fabric items | Published by Microsoft's own tool into a stand-in for its API |
| Power BI model | Loaded by Microsoft's library, the report checked against its schemas. No formula was evaluated |
| Azure, Fabric, Entra ID, Power BI, Document Intelligence, the five real systems | **Never** |

The answers of the simulated systems follow their documentation. The names of the fields in Clari's
exports could not be checked there and are the most likely to be wrong.
