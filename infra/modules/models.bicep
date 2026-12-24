// The language models on Azure AI Foundry, and Document Intelligence for scanned pages. Both take Entra ID tokens
// only, have no keys, and are reached through private addresses.

@maxLength(20)
param prefix string
param location string
param tags object
param models ModelDeployment[]
param terms ModelTerms
param endpointsSubnetId string
param zoneIds string[]
param workspaceId string

@description('Identities that may call the models.')
param callerIds string[]

@description('Identities that may have pages read.')
param readerIds string[]

@export()
type ModelDeployment = {
  @description('The model. The deployment gets the same name, because prices and budgets are looked up by it.')
  name: string

  @description('1 is hosted by Anthropic, 2 by Azure.')
  version: '1' | '2'

  @description('Thousands of tokens per minute.')
  @minValue(1)
  capacity: int
}

@export()
@description('What Anthropic asks for when one of its models is deployed.')
type ModelTerms = {
  organizationName: string

  @minLength(2)
  @maxLength(2)
  countryCode: string
  industry: string
}

// Runs inference, and cannot change the account, its models or its network.
var cognitiveServicesUser = 'a97b65f3-24c7-4388-baec-2e87135dc908'

resource foundry 'Microsoft.CognitiveServices/accounts@2026-11-01' = {
  name: '${prefix}-ai'
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: '${prefix}-ai'
    allowProjectManagement: true
    disableLocalAuth: true
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny' }
  }

  resource project 'projects' = {
    name: 'customer-graph'
    location: location
    tags: tags
    identity: { type: 'SystemAssigned' }
    properties: { displayName: 'Customer graph', description: 'Answers questions about customers, with sources' }
  }
}

// One after the other: the account refuses two deployments at the same time. The version of the API
// and the terms are those of Microsoft's own example; Bicep's types do not know the terms.
@batchSize(1)
#disable-next-line use-recent-api-versions
resource deployments 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = [
  for model in models: {
    parent: foundry
    name: model.name
    tags: tags
    sku: { name: 'GlobalStandard', capacity: model.capacity }
    properties: {
      model: { format: 'Anthropic', name: model.name, version: model.version }
      #disable-next-line BCP037
      modelProviderData: terms
      // A new version of a model is a change that needs an evaluation, so it is never automatic.
      versionUpgradeOption: 'NoAutoUpgrade'
      raiPolicyName: 'Microsoft.DefaultV2'
    }
    dependsOn: [foundry::project]
  }
]

resource documents 'Microsoft.CognitiveServices/accounts@2026-11-01' = {
  name: '${prefix}-docs'
  location: location
  tags: tags
  kind: 'FormRecognizer'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${prefix}-docs'
    disableLocalAuth: true
    publicNetworkAccess: 'Disabled'
    networkAcls: { defaultAction: 'Deny' }
  }
}

module foundryEndpoint 'private-endpoint.bicep' = {
  name: '${foundry.name}-endpoint'
  params: {
    name: '${foundry.name}-endpoint'
    location: location
    tags: tags
    subnetId: endpointsSubnetId
    serviceId: foundry.id
    part: 'account'
    zoneIds: zoneIds
  }
  // The account does not take a private endpoint while a model is being deployed.
  dependsOn: [deployments]
}

module documentsEndpoint 'private-endpoint.bicep' = {
  name: '${documents.name}-endpoint'
  params: {
    name: '${documents.name}-endpoint'
    location: location
    tags: tags
    subnetId: endpointsSubnetId
    serviceId: documents.id
    part: 'account'
    zoneIds: [zoneIds[0]]
  }
}

resource callers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in callerIds: {
    name: guid(foundry.id, id, cognitiveServicesUser)
    scope: foundry
    properties: {
      principalId: id
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUser)
    }
  }
]

resource readers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in readerIds: {
    name: guid(documents.id, id, cognitiveServicesUser)
    scope: documents
    properties: {
      principalId: id
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUser)
    }
  }
]

// Who called which model and how much it used. What was asked and answered is not logged.
#disable-next-line use-recent-api-versions // there is no newer one
resource audit 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'audit'
  scope: foundry
  properties: {
    workspaceId: workspaceId
    logs: [{ categoryGroup: 'audit', enabled: true }]
    metrics: [{ category: 'AllMetrics', enabled: true }]
  }
}

output resourceName string = foundry.name
output documentsUrl string = documents.properties.endpoint
