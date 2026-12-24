"""One connector per system. Each fetches what changed and who may read it."""

from customer_graph.sources.clari import Clari
from customer_graph.sources.http import Api, ClientCredentials, SourceError
from customer_graph.sources.jira import Jira
from customer_graph.sources.microsoft import MicrosoftGraph
from customer_graph.sources.salesforce import Salesforce
from customer_graph.sources.servicenow import ServiceNow
from customer_graph.sources.source import Source, collect

__all__ = [
    "Api",
    "Clari",
    "ClientCredentials",
    "Jira",
    "MicrosoftGraph",
    "Salesforce",
    "ServiceNow",
    "Source",
    "SourceError",
    "collect",
]
