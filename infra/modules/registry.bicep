// The images. Containers fetch them with their identity; nobody has a password.

param name string
param location string
param tags object
param pullerIds string[]

var acrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'

resource registry 'Microsoft.ContainerRegistry/registries@2026-11-01' = {
  name: name
  location: location
  tags: tags
  // A private address would need the Premium tier, for about ten times the price.
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false, anonymousPullEnabled: false }
}

resource pullers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for id in pullerIds: {
    name: guid(registry.id, id, acrPull)
    scope: registry
    properties: {
      principalId: id
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPull)
    }
  }
]

output server string = registry.properties.loginServer
