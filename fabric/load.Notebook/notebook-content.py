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

# # New batches into bronze and silver
# The program that fetches the records starts this notebook and gives it the ids. All logic is in the
# wheel `customer-lakehouse`, where the tests are.

# PARAMETERS CELL ********************

workspace = ""
lakehouse = ""

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

from customer_lakehouse.cli import load
from customer_lakehouse.lake import onelake

count = load(onelake(spark, workspace, lakehouse))
notebookutils.notebook.exit(f"{count} new records")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
