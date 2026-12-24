"""What only Power BI needs: a calendar, and who may see which rows.

Reports show each person the same as the graph does. Every row carries ``access_id``, and
``access_people`` lists the people behind it by the name they sign in with; the semantic model
filters by the signed-in user."""

CALENDAR = """
SELECT day, year(day) AS year, concat(year(day), '_Q', quarter(day)) AS quarter, month(day) AS month_number,
       date_format(day, 'MMM yyyy') AS month, CAST(year(day) * 100 + month(day) AS INT) AS month_order
FROM (SELECT explode(sequence(CAST(date_trunc('YEAR', add_months(session.today, -36)) AS DATE),
                              add_months(session.today, 24), INTERVAL 1 DAY)) AS day)
"""

# The nodes hold the reader lists of all facts.
ACCESS_PEOPLE = """
SELECT DISTINCT l.access_id, p.sign_in_name
FROM (SELECT access_id, explode(people_of(any_value(readers))) AS person FROM gold_nodes GROUP BY access_id) l
JOIN people p ON p.key = l.person
"""
