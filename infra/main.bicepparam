// An example for the invented company. A real environment gets a copy of this file, named after it.
// Values that differ between deployments of one environment come from the pipeline's variables.
using 'main.bicep'

param prefix = 'custgraph-test'
param withApps = readEnvironmentVariable('WITH_APPS', 'false') == 'true'
param vaultIsOpen = readEnvironmentVariable('VAULT_IS_OPEN', 'false') == 'true'

param images = {
  app: readEnvironmentVariable('APP_IMAGE', '')
  graph: readEnvironmentVariable('GRAPH_IMAGE', '')
}
param fabric = {
  workspace: readEnvironmentVariable('FABRIC_WORKSPACE_ID', '')
  lakehouse: readEnvironmentVariable('FABRIC_LAKEHOUSE_ID', '')
  loadNotebook: readEnvironmentVariable('FABRIC_LOAD_NOTEBOOK_ID', '')
  publishNotebook: readEnvironmentVariable('FABRIC_PUBLISH_NOTEBOOK_ID', '')
  onelakeHost: 'swedencentral-onelake.dfs.fabric.microsoft.com'
}
param signIn = {
  apiClientId: readEnvironmentVariable('API_CLIENT_ID', '')
  pageClientId: readEnvironmentVariable('PAGE_CLIENT_ID', '')
}

param settings = {
  ownDomain: 'larkmoor.example'
  customerSites: ['Contracts', 'Customer Success']
  contractSites: ['Contracts']
  notesSites: ['Customer Success']
  allSites: ['Contracts', 'Customer Success', 'Releases', 'Legal', 'Revenue']
  questionsPerHour: 60
}
param systems = {
  salesforce: { url: 'https://larkmoor.my.salesforce.example', clientId: 'set-me' }
  clari: { url: 'https://api.clari.com/v4', forecastId: 'renewals' }
  jira: { url: 'https://larkmoor.atlassian.example', email: 'graph@larkmoor.example', projects: ['POL', 'BIL', 'CLM', 'PRT', 'ANL'] }
  serviceNow: { url: 'https://larkmoor.service-now.example', clientId: 'set-me' }
}

// Version 2 of a model is the one that Azure hosts itself.
var assistant = 'claude-opus-5-5'
var reader = 'claude-haiku-5-5'
param models = [
  { name: assistant, version: '2', capacity: 100 }
  { name: reader, version: '2', capacity: 200 }
]
param assistantModel = assistant
param readerModel = reader
param modelTerms = { organizationName: 'Larkmoor', countryCode: 'SE', industry: 'Software' }

param fabricAdministrators = [readEnvironmentVariable('FABRIC_ADMINISTRATOR', 'admin@larkmoor.example')]
param alertEmail = 'platform@larkmoor.example'
param monthlyBudget = 900
param budgetStart = '2027-01-01'
