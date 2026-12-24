// The few secrets that cannot be replaced by an identity: the source systems' and the graph's passwords.

@maxLength(24)
param name string
param location string
param tags object
param endpointsSubnetId string
param zoneIds string[]
param workspaceId string

@description('Identities that may read secrets.')
param readerIds string[]

@description('Allows entering the secrets from outside the network. Closed again once they are in.')
param isOpen bool

var secretsUser = '4633458b-17de-408a-b874-0445c86b69e6'

resource vault 'Microsoft.KeyVault/vaults@2026-05-15' = {
  name: name
  location: location
  tags: tags
  properties: {
    tenantId: tenant().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
    publicNetworkAccess: isOpen ? 'Enabled' : 'Disabled'
    networkAcls: { bypass: 'AzureServices', defaultAction: isOpen ? 'Allow' : 'Deny' }
  }
}

resource readers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in readerIds: {
    name: guid(vault.id, id, secretsUser)
    scope: vault
    properties: {
      principalId: id
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', secretsUser)
    }
  }
]

module endpoint 'private-endpoint.bicep' = {
  name: '${name}-endpoint'
  params: {
    name: '${name}-endpoint'
    location: location
    tags: tags
    subnetId: endpointsSubnetId
    serviceId: vault.id
    part: 'vault'
    zoneIds: zoneIds
  }
}

#disable-next-line use-recent-api-versions // there is no newer one
resource audit 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'audit'
  scope: vault
  properties: {
    workspaceId: workspaceId
    logs: [{ categoryGroup: 'audit', enabled: true }]
  }
}

output url string = vault.properties.vaultUri
