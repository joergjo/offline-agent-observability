targetScope = 'resourceGroup'

@description('Lowercase resource name prefix: start with a letter, end with a letter or digit, and use only letters, digits and nonconsecutive hyphens.')
@minLength(2)
@maxLength(22)
param namePrefix string

var location = resourceGroup().location

module monitor '../modules/monitor.bicep' = {
  name: '${namePrefix}-monitor'
  params: {
    namePrefix: namePrefix
    location: location
  }
}

module storage '../modules/storage.bicep' = {
  name: '${namePrefix}-storage'
  params: {
    namePrefix: namePrefix
    location: location
    currentUserPrincipalId: deployer().objectId
  }
}

module network '../modules/network.bicep' = {
  name: '${namePrefix}-network'
  params: {
    namePrefix: namePrefix
    location: location
    storageAccountName: storage.outputs.storageAccountName
  }
}

module collector '../modules/collector.bicep' = {
  name: '${namePrefix}-collector'
  params: {
    namePrefix: namePrefix
    location: location
    storageAccountName: storage.outputs.storageAccountName
    fileShareName: storage.outputs.fileShareName
    workspaceId: monitor.outputs.workspaceId
    traceEndpoint: monitor.outputs.traceEndpoint
    infrastructureSubnetId: network.outputs.infrastructureSubnetId
  }
}

output collectorAppName string = collector.outputs.collectorAppName
output collectorPrincipalId string = collector.outputs.collectorPrincipalId
output storageAccountName string = storage.outputs.storageAccountName
output fileShareName string = storage.outputs.fileShareName
output logAnalyticsWorkspaceName string = monitor.outputs.workspaceName
output applicationInsightsName string = monitor.outputs.applicationInsightsName
output dataCollectionRuleResourceId string = monitor.outputs.dataCollectionRuleResourceId
output traceEndpoint string = monitor.outputs.traceEndpoint
