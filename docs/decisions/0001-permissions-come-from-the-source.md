# 1. Permissions come from the source systems, with the data

2026-12-23

The graph joins what five systems keep apart. A price that Salesforce hides from support must not
come out of an answer about a customer. The usual ways are a permission model of our own, which
drifts away from the real ones within weeks, or asking each source at the moment of the question,
which is slow and fails when one of them is down.

**Decision.** Every connector fetches who may read a record together with the record, as ids of
people and groups in Entra ID, and fetches the permissions again in every run. A permission that
cannot be translated gives nobody access. Something concluded from several records can be read by
those who may read all of them.

**Consequences.** No list of permissions has to be kept here. A change in a source shows after the
next refresh, every two hours on working days as the template is set. Membership of a group counts
at once, because it comes with the person's token. Some conclusions have no reader at all: a late answer to a security
case would need somebody who may read the case and the contract. That is right, and a quality rule
stops the publication if more than 2 % of the facts end like that.
