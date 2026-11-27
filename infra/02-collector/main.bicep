targetScope = 'resourceGroup'

@description('Lowercase resource name prefix: start with a letter, end with a letter or digit, and use only letters, digits and nonconsecutive hyphens.')
@minLength(2)
@maxLength(22)
param namePrefix string

@description('Full HTTPS OTLP traces endpoint of the existing Application Insights destination.')
@minLength(1)
param tracesEndpoint string

@description('Full ARM resource ID of the existing destination data collection rule. The deployment scripts grant the collector access at this scope.')
@minLength(1)
param existingDataCollectionRuleResourceId string

@description('Optional new collector Storage account name supplied by 01-foundry. Empty preserves the standalone naming scheme.')
@maxLength(24)
param storageAccountName string = ''

var location = resourceGroup().location

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2026-03-01' = {
  name: '${namePrefix}-law'
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

module storage '../modules/storage.bicep' = {
  name: '${namePrefix}-storage'
  params: {
    namePrefix: namePrefix
    location: location
    currentUserPrincipalId: deployer().objectId
    storageAccountName: storageAccountName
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
    workspaceId: logAnalytics.id
    traceEndpoint: tracesEndpoint
    infrastructureSubnetId: network.outputs.infrastructureSubnetId
  }
}

output collectorAppName string = collector.outputs.collectorAppName
output collectorPrincipalId string = collector.outputs.collectorPrincipalId
output storageAccountName string = storage.outputs.storageAccountName
output fileShareName string = storage.outputs.fileShareName
output logAnalyticsWorkspaceName string = logAnalytics.name
output dataCollectionRuleResourceId string = existingDataCollectionRuleResourceId
output traceEndpoint string = tracesEndpoint
