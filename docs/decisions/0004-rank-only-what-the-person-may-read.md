# 4. The search filters by reader first and then ranks exactly

2026-12-24

Two things go wrong when a search ranks everything and filters afterwards. The best eight hits may
all be hidden, and the person gets nothing though there is something. And with a full-text index the
order of the visible hits depends on how often a word occurs in the hidden ones, which tells an
attacker what is in them.

**Decision.** The readable passages are selected first. By meaning they are compared one by one with
the question. By words the index only finds the passages, and the weight of a word (BM25) is counted
over what the person may read. Both rankings are joined by reciprocal rank with a constant of 5.

**Consequences.** What others may read no longer moves the order; a test holds that. Measured on 157
searches that were set aside, with the invented company's 1,496 passages:

| | first | first 3 | first 8 |
|---|---|---|---|
| by meaning | 62 % | 85 % | 90 % |
| by words | 71 % | 89 % | 89 % |
| both | 68 % | 95 % | 98 % |
| both, with the index's own ranking of words | 14 % | 23 % | 67 % |

The last line is what this project did first, and nobody had noticed: the name of the customer beat
the word that mattered. The way of weighing and the constant were chosen on the other half of the searches.

Comparing one by one takes 8 ms here. With 100,000 passages, half of them readable, it takes 0.18 s,
and 0.02 s within one customer. An index for vectors would be needed at some millions, together with
an answer to the first problem.
