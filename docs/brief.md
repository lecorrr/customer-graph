# Customer Graph in one page

*For whoever decides whether to try this. No technical background needed.*

## The problem

What a company knows about a customer is spread over five systems. Sales sees the deal, support the
cases, engineering the defects, the lawyers the contract. Before a renewal somebody spends half a day
asking around, and still learns too late that a promise from June was never kept, or that the last
day to give notice was last week.

## What this does

It brings the five together every two hours on working days and answers questions in plain language:

- *Which renewals of this quarter are at risk, and why?*
- *What did we promise this customer, and is it delivered?*
- *Which customers does this defect hit?*

Every sentence of an answer names its source, one click away. If the systems do not hold the answer,
it says so.

## Why you can let people use it

**Everybody sees what they could already see, and nothing more.** The rights come from the five
systems themselves. Somebody in support gets no prices, however they ask. This is built into the way
data is fetched and does not depend on the good behaviour of an AI.

**Made-up numbers do not get through.** Ordinary software compares each claim with the source it names
before anybody reads it, and leaves out what is not there. The assistant can still misread a source,
so the source stands beside every claim.

**It changes nothing.** It reads. It cannot write into a system or send a message.

## What it costs

Three things: the cloud services that run all the time, the work with each question, and a person who
looks after it. The first two are described in [cost.md](cost.md). A question is stopped once it has cost
half a dollar, and a monthly budget raises an alarm. The person is likely to be the largest part: five
systems change, and somebody has to notice.

## What is not known yet

The system works against an invented company with 48 customers. There the assistant answered 45 of 47 new
questions right, and showed nobody what they may not see. It has never met real data. Before a decision for
or against it, three things need an answer, and a trial of four weeks can give them:

1. **Do the answers hold?** Thirty real questions from three teams, with answers these teams agree on,
   graded before anybody else gets access.
2. **Are the rights right?** Two people with different rights try to see what they should not, together
   with whoever is responsible for data protection.
3. **Is it used?** If the account managers do not open it before their meetings, it is not worth
   running, however good the answers are.

It should be stopped if fewer than nine in ten of the agreed answers are right, or if one single
answer shows somebody what they may not see.
