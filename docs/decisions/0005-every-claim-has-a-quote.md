# 5. An answer is a list of claims, and code checks each one

2026-12-23

A model that writes free text with footnotes can cite a source that says something else. A second
model that checks the first shares its weaknesses and costs as much.

**Decision.** The model answers in a fixed form: claims, each with the evidence it rests on and,
where the evidence is a text, the words that say so. Code looks the words up in what the tools
returned in this run and compares every number, date and record number of the claim with it. Claims
that fail go back once, with the reason. What fails again is left out, and the answer says that
something was left out. Links are made by code from record numbers.

**Consequences.** A number that is not in the evidence cannot reach the reader. A wrong conclusion
from right quotes still can, so `evals/` grades the answers themselves. Answers read a little like a
list, and there is no answer from the model's general knowledge at all.
