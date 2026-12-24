# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "environment": {
# META       "environmentId": "8a01f964-ca69-5fd7-8e80-beda57d5e789",
# META       "workspaceId": "00000000-0000-0000-0000-000000000000"
# META     }
# META   }
# META }

# MARKDOWN ********************

# # Gold tables
# Matches customers, builds gold as of `now` and publishes it only if every quality rule holds.

# PARAMETERS CELL ********************

workspace = ""
lakehouse = ""
now = ""
own_domain = ""
customer_sites = "[]"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import json
from datetime import datetime

from customer_lakehouse.cli import publish
from customer_lakehouse.company import Company
from customer_lakehouse.lake import onelake

company = Company(own_domain, tuple(json.loads(customer_sites)))
findings = publish(onelake(spark, workspace, lakehouse), company, datetime.fromisoformat(now))
notebookutils.notebook.exit(f"{len(findings)} rules hold")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
