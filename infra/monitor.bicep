param namePrefix string
param location string
param collectorPrincipalId string

var traceStreams = [
  'Microsoft-OTel-Traces-Spans'
  'Microsoft-OTel-Traces-Events'
  'Microsoft-OTel-Traces-Resources'
]
var insightsReference = 'replayInsights'
var workspaceDestination = 'replayWorkspace'
var metricsPublisherRoleId = '3913510d-42f4-4e42-8a64-420c390055eb'

resource workspace 'Microsoft.OperationalInsights/workspaces@2026-03-01' = {
  name: '${namePrefix}-law'
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-appi'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    IngestionMode: 'LogAnalytics'
    DisableLocalAuth: true
  }
}

resource endpoint 'Microsoft.Insights/dataCollectionEndpoints@2024-03-11' = {
  name: '${namePrefix}-dce'
  location: location
  properties: {
    networkAcls: {
      publicNetworkAccess: 'Enabled'
    }
  }
}

resource rule 'Microsoft.Insights/dataCollectionRules@2024-03-11' = {
  name: '${namePrefix}-dcr'
  location: location
  properties: {
    dataCollectionEndpointId: endpoint.id
    references: {
      applicationInsights: [
        {
          name: insightsReference
          resourceId: insights.id
        }
      ]
    }
    directDataSources: {
      otelTraces: [
        {
          name: 'replayTraces'
          streams: traceStreams
          enrichWithResourceAttributes: [
            '*'
          ]
          enrichWithReference: insightsReference
          replaceResourceIdWithReference: true
        }
      ]
    }
    destinations: {
      logAnalytics: [
        {
          name: workspaceDestination
          workspaceResourceId: workspace.id
        }
      ]
    }
    dataFlows: [
      {
        streams: traceStreams
        destinations: [
          workspaceDestination
        ]
      }
    ]
  }
}

resource publishTraces 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(rule.id, collectorPrincipalId, metricsPublisherRoleId)
  scope: rule
  properties: {
    principalId: collectorPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', metricsPublisherRoleId)
  }
}

output traceEndpoint string = '${endpoint.properties.logsIngestion.endpoint}/datacollectionRules/${rule.properties.immutableId}/streams/Microsoft-OTLP-Traces/otlp/v1/traces'
output workspaceId string = workspace.id
output workspaceName string = workspace.name
output applicationInsightsName string = insights.name
