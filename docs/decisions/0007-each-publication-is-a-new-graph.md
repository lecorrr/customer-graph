# 7. Each publication is a new graph beside the live one

2026-12-23

Updating a live graph means deciding for every node whether it is new, changed or gone, and answers
in between see half of it.

**Decision.** A publication builds a complete graph under a new number, compares the counts with
gold, and then moves one pointer. The version before stays, and `customer-graph roll-back` moves the
pointer back. Vectors of unchanged passages are copied from the live graph.

**Consequences.** A reader sees one moment and nothing in between. A failed run changes nothing. It
takes twice the memory for a short time and builds everything each time: seconds with 2,600 nodes,
and a reason to think again at a few million.
