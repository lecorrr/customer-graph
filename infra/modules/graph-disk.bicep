// A small share for the graph, so that a restart does not empty it. It is no backup and needs none:
// `customer-graph publish` builds the graph again from the lakehouse in about a minute.

@maxLength(24)
param name string
param location string
param tags object

@description('The only subnet that may connect.')
param subnetId string

resource account 'Microsoft.Storage/storageAccounts@2026-09-01' = {
  name: name
  location: location
  tags: tags
  kind: 'FileStorage'
  sku: { name: 'Premium_LRS' }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    // Container Apps mounts NFS shares without encryption, so the network rule below is what protects them.
    supportsHttpsTrafficOnly: false
    networkAcls: {
      defaultAction: 'Deny'
      bypass: 'None'
      virtualNetworkRules: [{ id: subnetId }]
    }
  }

  resource files 'fileServices' = {
    name: 'default'
    properties: { protocolSettings: { nfs: { encryptionInTransit: { required: false } } } }

    resource share 'shares' = {
      name: 'graph'
      // The container gives the folder to its own user when it starts, which needs root on the share.
      properties: { enabledProtocols: 'NFS', rootSquash: 'NoRootSquash', shareQuota: 100 }
    }
  }
}

output server string = '${account.name}.file.${environment().suffixes.storage}'
output path string = '/${account.name}/${account::files::share.name}'
