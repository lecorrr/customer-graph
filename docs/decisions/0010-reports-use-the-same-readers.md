# 10. Reports use the same readers as the graph

2026-12-23

A report on the gold tables would show everybody everything, and rules written a second time in Power
BI would soon say something else than the graph.

**Decision.** Gold holds one table of who may read which kind of record, by sign-in name. The
semantic model filters every table by it for the person who opens the report. A test compares the
rows each member of staff would see with those the graph gives them.

**Consequences.** One source for both. The model reads the lake with a fixed identity, because with
each person's own sign-in Direct Lake would need rights on the files, which know no rows. Members of
the workspace with write access are not filtered at all, so readers get the report through an app.
Membership of groups is as old as the last refresh here, unlike in the graph.
