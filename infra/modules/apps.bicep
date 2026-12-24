// The containers: the graph database, the API, and the job that refreshes the graph.

param prefix string
param location string
param tags object
param subnetId string
param workspaceId string

@description('Connection string of Application Insights.')
@secure()
param tracesConnection string
param registryServer string
param vaultUrl string
param apiIdentityId string
param refreshIdentityId string
param graphDisk { server: string, path: string }

@description('The two images with their digests, so that a deployment always starts what was tested.')
param images { app: string, graph: string }
param settings AppSettings
param models { resource: string, assistant: string, reader: string }
param documentsUrl string
param signIn SignIn
param fabric FabricItems
param systems SourceSystems

@description('When the graph is refreshed, in UTC.')
param refreshSchedule string

@description('How the API is reached from outside, if not by the name that Container Apps gives it.')
param publicUrl string?

@export()
type AppSettings = {
  @description('Mail domain of the own company, to tell its people from customers.')
  ownDomain: string
  customerSites: string[]
  contractSites: string[]
  notesSites: string[]
  allSites: string[]
  questionsPerHour: int
}

@export()
@description('The two app registrations in Entra ID; docs/runbook.md says how to make them.')
type SignIn = {
  apiClientId: string
  pageClientId: string
}

@export()
@description('Ids of the items that .github/workflows/deploy-fabric.yml creates.')
type FabricItems = {
  workspace: string
  lakehouse: string
  loadNotebook: string
  publishNotebook: string
  onelakeHost: string
}

@export()
type SourceSystems = {
  salesforce: { url: string, clientId: string }
  clari: { url: string, forecastId: string }
  jira: { url: string, email: string, projects: string[] }
  serviceNow: { url: string, clientId: string }
}

// What only a person can enter: names in the vault, and which setting each becomes.
var sourceSecrets = [
  { setting: 'CG_SALESFORCE__CLIENT_SECRET', secret: 'salesforce-client-secret' }
  { setting: 'CG_CLARI__API_KEY', secret: 'clari-api-key' }
  { setting: 'CG_JIRA__API_TOKEN', secret: 'jira-api-token' }
  { setting: 'CG_SERVICENOW__CLIENT_SECRET', secret: 'servicenow-client-secret' }
  { setting: 'CG_FALKORDB_PASSWORD', secret: 'graph-password' }
]
var graphPort = 6379
var graphFolder = '/var/lib/falkordb/data'

var sharedSettings = [
  { name: 'CG_OWN_DOMAIN', value: settings.ownDomain }
  { name: 'CG_CUSTOMER_SITES', value: string(settings.customerSites) }
  { name: 'CG_CONTRACT_SITES', value: string(settings.contractSites) }
  { name: 'CG_NOTES_SITES', value: string(settings.notesSites) }
  { name: 'CG_FALKORDB_URL', value: 'redis://${graph.name}:${graphPort}' }
  { name: 'CG_MODEL__PROVIDER', value: 'foundry' }
  { name: 'CG_MODEL__RESOURCE', value: models.resource }
  { name: 'CG_MODEL__ASSISTANT', value: models.assistant }
  { name: 'CG_MODEL__READER', value: models.reader }
]

resource apiIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: last(split(apiIdentityId, '/'))
}
resource refreshIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: last(split(refreshIdentityId, '/'))
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: '${prefix}-apps'
  location: location
  tags: tags
  properties: {
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    vnetConfiguration: { infrastructureSubnetId: subnetId, internal: false }
    // The graph speaks no TLS itself, so the environment encrypts what its containers send each other.
    peerTrafficConfiguration: { encryption: { enabled: true } }
    appLogsConfiguration: { destination: 'azure-monitor' }
    appInsightsConfiguration: { connectionString: tracesConnection }
    openTelemetryConfiguration: { tracesConfiguration: { destinations: ['appInsights'] } }
  }

  resource disk 'storages' = {
    name: 'graph'
    properties: { nfsAzureFile: { server: graphDisk.server, shareName: graphDisk.path, accessMode: 'ReadWrite' } }
  }
}

#disable-next-line use-recent-api-versions // there is no newer one
resource logs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'logs'
  scope: environment
  properties: { workspaceId: workspaceId, logs: [{ categoryGroup: 'allLogs', enabled: true }] }
}

resource graph 'Microsoft.App/containerApps@2026-07-01' = {
  name: 'graph'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${refreshIdentityId}': {} } }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      // Only containers of this environment reach it.
      ingress: { external: false, transport: 'tcp', targetPort: graphPort, exposedPort: graphPort }
      registries: [{ server: registryServer, identity: refreshIdentityId }]
      secrets: [
        for name in ['graph-password', 'graph-reader-password']: {
          name: name
          keyVaultUrl: '${vaultUrl}secrets/${name}'
          identity: refreshIdentityId
        }
      ]
      identitySettings: [{ identity: refreshIdentityId, lifecycle: 'None' }]
    }
    template: {
      // The share belongs to root when it is new, and the database does not run as root.
      initContainers: [
        {
          name: 'own-the-folder'
          image: 'mcr.microsoft.com/azurelinux/busybox:1.36.1-azl3.0.20261207@sha256:ea12e467dac59a1876be921efe1e5474183be0f402a289aa3fb85b4345700217'
          command: ['chown', '10002:10002', graphFolder]
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          volumeMounts: [{ volumeName: 'data', mountPath: graphFolder }]
        }
      ]
      containers: [
        {
          name: 'graph'
          image: images.graph
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: [
            { name: 'GRAPH_PASSWORD', secretRef: 'graph-password' }
            { name: 'GRAPH_READER_PASSWORD', secretRef: 'graph-reader-password' }
          ]
          volumeMounts: [{ volumeName: 'data', mountPath: graphFolder }]
          probes: [
            { type: 'Startup', tcpSocket: { port: graphPort }, periodSeconds: 5, failureThreshold: 30 }
            { type: 'Liveness', tcpSocket: { port: graphPort }, periodSeconds: 20 }
          ]
        }
      ]
      volumes: [{ name: 'data', storageType: 'NfsAzureFile', storageName: environment::disk.name }]
      // One writer, one copy. A second replica would be a second, different database.
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource api 'Microsoft.App/containerApps@2026-07-01' = {
  name: 'api'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${apiIdentityId}': {} } }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      maxInactiveRevisions: 5
      ingress: { external: true, transport: 'http', targetPort: 8000, allowInsecure: false }
      registries: [{ server: registryServer, identity: apiIdentityId }]
      secrets: [
        {
          name: 'graph-reader-password'
          keyVaultUrl: '${vaultUrl}secrets/graph-reader-password'
          identity: apiIdentityId
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'api'
          image: images.app
          args: ['serve', '--host', '0.0.0.0']
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat(sharedSettings, [
            { name: 'AZURE_CLIENT_ID', value: apiIdentity.properties.clientId }
            { name: 'CG_FALKORDB_READER_PASSWORD', secretRef: 'graph-reader-password' }
            { name: 'CG_PUBLIC_URL', value: publicUrl ?? 'https://api.${environment.properties.defaultDomain}' }
            { name: 'CG_QUESTIONS_PER_HOUR', value: string(settings.questionsPerHour) }
            { name: 'CG_SIGN_IN__ISSUER', value: '${az.environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0' }
            { name: 'CG_SIGN_IN__AUDIENCE', value: signIn.apiClientId }
            { name: 'CG_SIGN_IN__SCOPE', value: 'api://${signIn.apiClientId}/Customers.Read' }
            { name: 'CG_SIGN_IN__PAGE_CLIENT_ID', value: signIn.pageClientId }
          ])
          probes: [
            { type: 'Startup', httpGet: { path: '/healthz', port: 8000 }, periodSeconds: 3, failureThreshold: 40 }
            { type: 'Liveness', httpGet: { path: '/healthz', port: 8000 }, periodSeconds: 20 }
            { type: 'Readiness', httpGet: { path: '/readyz', port: 8000 }, periodSeconds: 10 }
          ]
        }
      ]
      // Questions are counted in each replica, so the limit per person grows with their number.
      scale: { minReplicas: 1, maxReplicas: 2, rules: [{ name: 'requests', http: { metadata: { concurrentRequests: '30' } } }] }
    }
  }
}

resource refresh 'Microsoft.App/jobs@2026-07-01' = {
  name: 'refresh'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${refreshIdentityId}': {} } }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Schedule'
      scheduleTriggerConfig: { cronExpression: refreshSchedule, parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 5400
      // The next run picks up where this one stopped, so a failed one is not repeated at once.
      replicaRetryLimit: 0
      registries: [{ server: registryServer, identity: refreshIdentityId }]
      secrets: [
        for item in sourceSecrets: {
          name: item.secret
          keyVaultUrl: '${vaultUrl}secrets/${item.secret}'
          identity: refreshIdentityId
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'refresh'
          image: images.app
          args: ['refresh']
          resources: { cpu: json('2.0'), memory: '4Gi' }
          env: concat(sharedSettings, map(sourceSecrets, item => { name: item.setting, secretRef: item.secret }), [
            { name: 'AZURE_CLIENT_ID', value: refreshIdentity.properties.clientId }
            { name: 'CG_FABRIC__WORKSPACE', value: fabric.workspace }
            { name: 'CG_FABRIC__LAKEHOUSE', value: fabric.lakehouse }
            { name: 'CG_FABRIC__LOAD_NOTEBOOK', value: fabric.loadNotebook }
            { name: 'CG_FABRIC__PUBLISH_NOTEBOOK', value: fabric.publishNotebook }
            { name: 'CG_FABRIC__ONELAKE_HOST', value: fabric.onelakeHost }
            { name: 'CG_FINDER', value: 'model' }
            { name: 'CG_OCR', value: 'azure' }
            { name: 'CG_DOCUMENT_INTELLIGENCE_URL', value: documentsUrl }
            { name: 'CG_GRAPH__SITES', value: string(settings.allSites) }
            { name: 'CG_SALESFORCE__URL', value: systems.salesforce.url }
            { name: 'CG_SALESFORCE__CLIENT_ID', value: systems.salesforce.clientId }
            { name: 'CG_CLARI__URL', value: systems.clari.url }
            { name: 'CG_CLARI__FORECAST_ID', value: systems.clari.forecastId }
            { name: 'CG_JIRA__URL', value: systems.jira.url }
            { name: 'CG_JIRA__EMAIL', value: systems.jira.email }
            { name: 'CG_JIRA__PROJECTS', value: string(systems.jira.projects) }
            { name: 'CG_SERVICENOW__URL', value: systems.serviceNow.url }
            { name: 'CG_SERVICENOW__CLIENT_ID', value: systems.serviceNow.clientId }
          ])
        }
      ]
    }
  }
}

output url string = publicUrl ?? 'https://${api.properties.configuration.ingress.fqdn}'
