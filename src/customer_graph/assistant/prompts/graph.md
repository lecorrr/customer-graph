# The graph

The queries use a small part of Cypher: MATCH and OPTIONAL MATCH with patterns, WHERE, WITH, RETURN, DISTINCT, ORDER BY, SKIP, LIMIT; =, <>, <, <=, >, >=, IN, CONTAINS, STARTS WITH, ENDS WITH, IS NULL, IS NOT NULL, AND, OR, NOT, + - * /; count, sum, avg, min, max, collect, size, coalesce, round, toLower. Give every node a label and every edge a type. Return properties, never whole nodes, and return the id beside the name so that the answer can link to the record. Days and moments are text and compare as text: a.ends_on <= '2027-03-31'.

Examples:

Renewals that close before April, with the points of all worries about the customer:
MATCH (o:Opportunity)-[:FOR_CUSTOMER]->(c:Customer) WHERE o.is_open AND o.kind = 'Renewal' AND o.close_date < '2027-04-01' OPTIONAL MATCH (r:RiskSignal)-[:THREATENS]->(c) RETURN c.id, c.name, o.id, o.close_date, sum(r.points) AS risk_points ORDER BY risk_points DESC

Customers with cases that come from one defect:
MATCH (k:Case)-[:CAUSED_BY]->(i:Issue {id: 'POL-342'}), (k)-[:RAISED_BY]->(c:Customer) RETURN c.id, c.name, count(k) AS cases ORDER BY cases DESC

The graph shows only what the person who asks may see.

{ontology}
