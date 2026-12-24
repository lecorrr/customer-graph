// Everything the customer graph needs in Azure, in one resource group.
//
// The first deployment runs with `withApps = false`: it makes the vault, the registry, the models and
// the network. Then a person enters six secrets, the pipeline pushes the images, Fabric gets its
// items, and the second deployment starts the containers. docs/runbook.md goes through it.

targetScope = 'resourceGroup'

import { ModelDeployment, ModelTerms } from 'modules/models.bicep'
import { AppSettings, SignIn, FabricItems, SourceSystems } from 'modules/apps.bicep'

@description('Short name in front of every resource, for example custgraph-test.')
@minLength(3)
@maxLength(18)
param prefix string

@description('Region of everything but the model deployments\' processing, which is global.')
@allowed(['swedencentral', 'eastus2'])
param location string = 'swedencentral'

param withApps bool
param images { app: string, graph: string }?
param fabric FabricItems?
param signIn SignIn?
param systems SourceSystems?
param settings AppSettings
param publicUrl string?
param refreshSchedule string = '20 4-18/2 * * 1-5'

param models ModelDeployment[]
@description('Names out of `models`: who answers questions, and who reads documents.')
param assistantModel string
param readerModel string
param modelTerms ModelTerms

param fabricSize 'F2' | 'F4' | 'F8' | 'F16' | 'F32' | 'F64' = 'F2'
param fabricAdministrators string[]

@description('Opens the vault to the internet while a person enters the secrets. Entra ID still decides who may.')
param vaultIsOpen bool = false

param alertEmail string
param monthlyBudget int
param budgetStart string

var tags = { application: 'customer-graph', environment: prefix }
// Names of these kinds are shared with all of Azure and take no dashes.
var unique = take(uniqueString(resourceGroup().id), 6)
var plain = replace(prefix, '-', '')

module monitor 'modules/monitor.bicep' = {
  name: 'monitor'
  params: {
    name: prefix
    location: location
    tags: tags
    alertEmail: alertEmail
    monthlyBudget: monthlyBudget
    budgetStart: budgetStart
  }
}

module network 'modules/network.bicep' = {
  name: 'network'
  params: { name: '${prefix}-net', location: location, tags: tags }
}

// Two identities, because they may do different things: the API can only read the graph and call the
// model; the refresh can read the source systems and write the lakehouse.
resource apiIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${prefix}-api'
  location: location
  tags: tags
}

resource refreshIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' = {
  name: '${prefix}-refresh'
  location: location
  tags: tags
}

module registry 'modules/registry.bicep' = {
  name: 'registry'
  params: {
    name: '${plain}${unique}'
    location: location
    tags: tags
    pullerIds: [apiIdentity.properties.principalId, refreshIdentity.properties.principalId]
  }
}

module vault 'modules/vault.bicep' = {
  name: 'vault'
  params: {
    name: take('${plain}${unique}', 24)
    location: location
    tags: tags
    endpointsSubnetId: network.outputs.endpointsSubnetId
    zoneIds: network.outputs.vaultZoneIds
    workspaceId: monitor.outputs.workspaceId
    readerIds: [apiIdentity.properties.principalId, refreshIdentity.properties.principalId]
    isOpen: vaultIsOpen
  }
}

module ai 'modules/models.bicep' = {
  name: 'models'
  params: {
    prefix: prefix
    location: location
    tags: tags
    models: models
    terms: modelTerms
    endpointsSubnetId: network.outputs.endpointsSubnetId
    zoneIds: network.outputs.aiZoneIds
    workspaceId: monitor.outputs.workspaceId
    callerIds: [apiIdentity.properties.principalId, refreshIdentity.properties.principalId]
    readerIds: [refreshIdentity.properties.principalId]
  }
}

module graphDisk 'modules/graph-disk.bicep' = {
  name: 'graph-disk'
  params: {
    name: take('${plain}${unique}', 24)
    location: location
    tags: tags
    subnetId: network.outputs.appsSubnetId
  }
}

module capacity 'modules/fabric.bicep' = {
  name: 'fabric'
  params: {
    name: '${plain}${unique}'
    location: location
    tags: tags
    administrators: fabricAdministrators
    size: fabricSize
  }
}

module apps 'modules/apps.bicep' = if (withApps) {
  name: 'apps'
  params: {
    prefix: prefix
    location: location
    tags: tags
    subnetId: network.outputs.appsSubnetId
    workspaceId: monitor.outputs.workspaceId
    tracesConnection: monitor.outputs.tracesConnection
    registryServer: registry.outputs.server
    vaultUrl: vault.outputs.url
    apiIdentityId: apiIdentity.id
    refreshIdentityId: refreshIdentity.id
    graphDisk: { server: graphDisk.outputs.server, path: graphDisk.outputs.path }
    images: images!
    settings: settings
    models: { resource: ai.outputs.resourceName, assistant: assistantModel, reader: readerModel }
    documentsUrl: ai.outputs.documentsUrl
    signIn: signIn!
    fabric: fabric!
    systems: systems!
    refreshSchedule: refreshSchedule
    publicUrl: publicUrl
  }
}

output registryServer string = registry.outputs.server
output vaultUrl string = vault.outputs.url
output capacityName string = capacity.outputs.name

@description('Gets the role Contributor in the Fabric workspace, and the Graph permissions in the runbook.')
output refreshIdentity { name: string, principalId: string } = {
  name: refreshIdentity.name
  principalId: refreshIdentity.properties.principalId
}
output url string = apps.?outputs.url ?? ''
