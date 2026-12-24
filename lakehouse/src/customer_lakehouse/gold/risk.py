"""Promises made to customers, and the reasons why a customer might not renew.

A reason carries points and the readers of the record behind it. There is no total here: whoever
asks sees the sum of the reasons they may see, in the graph and in Power BI alike."""

# The promises in the current text of each document that belongs to a customer. The same feature in
# capitals and without is one promise, shown in the words of its first passage.
PROMISES_MADE = """
SELECT d.document_id, d.customer_id, d.happened_at, d.author, d.readers, min(p.passage) AS passage,
       p.issue_key AS named, min_by(p.feature, struct(p.passage, p.feature)) AS feature,
       max(p.due_on) AS due_on, min_by(p.quote, p.passage) AS quote
FROM promises p
JOIN document_texts x ON x.document = p.document AND x.version = p.version
JOIN gold_documents d ON d.document_id = p.document
WHERE d.customer_id IS NOT NULL AND d.happened_at <= session.now
GROUP BY d.document_id, d.customer_id, d.happened_at, d.author, d.readers, p.issue_key, lower(p.feature)
"""

# The feature in Jira each promise is about. One that names no key is compared with the summaries,
# those the customer has asked for first.
PROMISED_FEATURES = """
SELECT document_id, feature, issue_key FROM (
  SELECT c.*, row_number() OVER (PARTITION BY document_id, feature
           ORDER BY issue_key = named DESC, is_wanted DESC, likeness DESC, issue_key) AS place
  FROM (
    SELECT p.document_id, p.feature, p.named, i.issue_key, same_feature(p.feature, i.summary) AS likeness,
           w.issue_key IS NOT NULL AS is_wanted
    FROM gold_promises_made p
    CROSS JOIN gold_issues i
    LEFT JOIN gold_issue_customers w ON w.issue_key = i.issue_key AND w.customer_id = p.customer_id
    WHERE i.kind = 'New Feature'
  ) c
  WHERE issue_key = named OR (named IS NULL AND likeness >= 0.85)
) WHERE place = 1
"""

# A later promise of the same thing replaces the earlier one. A promise without a feature in Jira is
# a finding too: somebody promised what nobody builds.
COMMITMENTS = """
WITH linked AS (
  SELECT s.*, r.issue_key,
         substr(sha2(concat_ws('|', s.document_id, lower(s.feature)), 256), 1, 16) AS commitment_id,
         coalesce(r.issue_key, lower(s.feature)) AS subject
  FROM gold_promises_made s
  LEFT JOIN gold_promised_features r ON r.document_id = s.document_id AND r.feature = s.feature
), ordered AS (
  SELECT *, lag(commitment_id) OVER again AS replaces, lead(commitment_id) OVER again IS NULL AS is_current
  FROM linked
  WINDOW again AS (PARTITION BY customer_id, subject ORDER BY happened_at, document_id)
)
SELECT o.commitment_id, o.customer_id, o.feature, o.issue_key, o.due_on, CAST(o.happened_at AS DATE) AS made_on,
       o.author AS made_by, o.quote, o.document_id, o.passage, o.replaces, o.is_current,
       CASE WHEN o.issue_key IS NULL THEN 'no work item'
            WHEN i.is_done AND r.is_released AND r.release_date <= o.due_on THEN 'kept'
            WHEN i.is_done AND r.is_released THEN 'late'
            WHEN o.due_on < session.today THEN 'broken'
            WHEN r.release_date IS NULL OR r.release_date > o.due_on THEN 'at risk'
            ELSE 'on track' END AS status,
       r.release_date AS delivery_on,
       meet_readers(filter(array(o.readers, i.readers, r.readers), x -> x IS NOT NULL)) AS readers
FROM ordered o
LEFT JOIN gold_issues i ON i.issue_key = o.issue_key
LEFT JOIN gold_releases r ON r.release_id = i.release_id
"""

RISK_SIGNALS = """
SELECT 'close date moved' AS kind, customer_id, least(10 * times_moved, 30) AS points,
       concat('The close date of "', name, '" moved ', times_moved, if(times_moved = 1, ' time', ' times'), ', from ',
              first_close_date, ' to ', close_date, '.') AS text,
       CAST(session.today AS DATE) AS since, 'Opportunity' AS source_label, opportunity_id AS source_id, readers
FROM gold_opportunities WHERE is_open AND kind = 'Renewal' AND times_moved > 0
UNION ALL
SELECT 'urgent case open', customer_id, if(priority = 1, 15, 10),
       concat('Priority ', priority, ' case ', number, ' has been open since ', CAST(opened_at AS DATE), ': ',
              subject, '.'),
       CAST(opened_at AS DATE), 'Case', number, readers
FROM gold_cases WHERE is_open AND priority <= 2 AND opened_at < session.now - INTERVAL 3 DAYS
UNION ALL
SELECT 'answered late', customer_id, 15,
       concat('Priority 1 case ', number, if(is_waiting, ' has waited ', ' was answered after '), response_hours,
              ' hours; the contract allows ', allowed_hours, '.'),
       CAST(opened_at AS DATE), 'Case', number, readers
FROM gold_late_answers WHERE opened_at >= session.now - INTERVAL 180 DAYS
UNION ALL
SELECT concat('promise ', status), customer_id, if(status IN ('broken', 'no work item'), 25, 10),
       concat('Promised by ', due_on, ' and ', CASE status WHEN 'broken' THEN 'not delivered' WHEN 'late' THEN
              concat('delivered on ', delivery_on) WHEN 'at risk' THEN coalesce(concat('planned for ', delivery_on),
              'planned for no release') ELSE 'not on any plan' END, ': ', feature, '.'),
       made_on, 'Commitment', commitment_id, readers
FROM gold_commitments
WHERE is_current AND (status IN ('broken', 'at risk', 'no work item')
                      OR (status = 'late' AND delivery_on >= date_sub(session.today, 180)))
UNION ALL
SELECT c.kind, d.customer_id, if(c.kind = 'lost trust', 15, 30), concat('The customer wrote: "', c.quote, '"'),
       CAST(d.happened_at AS DATE), 'Document', d.document_id, d.readers
FROM concerns c
JOIN document_texts x ON x.document = c.document AND x.version = c.version
JOIN gold_documents d ON d.document_id = c.document
WHERE d.customer_id IS NOT NULL AND d.happened_at BETWEEN session.now - INTERVAL 120 DAYS AND session.now
UNION ALL
SELECT 'contact left', customer_id, 10, concat(name, ' (', title, ') left the customer on ', left_on, '.'),
       left_on, 'Contact', contact_id, readers
FROM gold_contacts WHERE left_on BETWEEN date_sub(session.today, 180) AND session.today
UNION ALL
SELECT 'notice day near', c.customer_id, 10, concat('The customer can give notice until ', c.last_notice_day, '.'),
       CAST(session.today AS DATE), 'Contract', c.contract_id, meet_readers(array(c.readers, o.readers))
FROM gold_contracts c
JOIN gold_opportunities o ON o.customer_id = c.customer_id AND o.kind = 'Renewal' AND o.is_open
WHERE c.last_notice_day BETWEEN session.today AND date_add(session.today, 60)
"""
