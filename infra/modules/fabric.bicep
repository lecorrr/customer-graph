// The capacity that Fabric's workspace runs on. The items inside the workspace are deployed by
// .github/workflows/deploy-fabric.yml, because Azure Resource Manager does not know them.

@minLength(3)
param name string
param location string
param tags object

@description('Users by e-mail address and service principals by object id.')
param administrators string[]
param size 'F2' | 'F4' | 'F8' | 'F16' | 'F32' | 'F64' = 'F2'

resource capacity 'Microsoft.Fabric/capacities@2023-11-01' = {
  name: name
  location: location
  tags: tags
  sku: { name: size, tier: 'Fabric' }
  properties: { administration: { members: administrators } }
}

output name string = capacity.name
