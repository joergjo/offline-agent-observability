param namePrefix string
param location string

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

resource monitorWorkspace 'Microsoft.Monitor/accounts@2025-10-03' = {
  name: '${namePrefix}-amw'
  location: location
  properties: {
    publicNetworkAccess: 'Enabled'
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-appi'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
    DisableLocalAuth: true
    // Managed OTLP provisioning properties are not yet in the Bicep schema.
    #disable-next-line BCP037
    AzureMonitorWorkspaceResourceId: monitorWorkspace.id
    #disable-next-line BCP037
    AzureMonitorWorkspaceIngestionMode: 'Enabled'
  }
}

output applicationInsightsName string = applicationInsights.name
output applicationInsightsResourceId string = applicationInsights.id
output azureMonitorWorkspaceResourceId string = monitorWorkspace.id
output workspaceId string = logAnalytics.id
output workspaceName string = logAnalytics.name
#disable-next-line BCP053
output traceEndpoint string = applicationInsights.properties.OTLPTracesEndpoint
#disable-next-line BCP053
output dataCollectionRuleResourceId string = applicationInsights.properties.DataCollectionRuleResourceId
