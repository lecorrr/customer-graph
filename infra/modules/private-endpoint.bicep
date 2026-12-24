// A private address for one service, and the DNS records that lead to it.

param name string
param location string
param tags object
param subnetId string
param serviceId string

@description('The part of the service to connect to, for example `account` or `vault`.')
param part string
param zoneIds string[]

resource endpoint 'Microsoft.Network/privateEndpoints@2026-05-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    subnet: { id: subnetId }
    privateLinkServiceConnections: [
      { name: name, properties: { privateLinkServiceId: serviceId, groupIds: [part] } }
    ]
  }

  resource records 'privateDnsZoneGroups' = {
    name: 'default'
    properties: {
      privateDnsZoneConfigs: [
        // The rule does not follow the loop variable back to the parameter, which holds ids.
        #disable-next-line use-resource-id-functions
        for (zoneId, i) in zoneIds: { name: 'zone-${i}', properties: { privateDnsZoneId: zoneId } }
      ]
    }
  }
}
