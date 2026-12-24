# 6. A loop of our own on the Messages API

2026-12-23

Anthropic's Managed Agents would run the loop for us and call our tools from outside.

**Decision.** The loop is three hundred lines of our own on the Messages API, with the model in Azure
AI Foundry: twelve rounds, 150 seconds and half a dollar at most for one question.

**Consequences.** Managed Agents are not offered on Foundry, so the choice was made for us there.
The better reason holds elsewhere too: the tools run in the process that knows who is asking, with
that person's rights, and no service needs a key that can read everything. We carry what a service
would give: the limits, the retries, the traces. A conversation is only as long as the page makes it:
it sends the last three questions and answers along, and the server keeps none of them.
