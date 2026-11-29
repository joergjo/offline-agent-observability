targetScope = 'resourceGroup'

param namePrefix string
param location string
param storageAccountName string
param fileShareName string
param workspaceId string
param traceEndpoint string
param infrastructureSubnetId string

var collectorImage = 'otel/opentelemetry-collector-contrib:0.165.0@sha256:e40d61f10c9a617cca1ffd1be4d7e2b3a4b0f0001798ff07e58cabe82e618cea'
var collectorConfig = loadTextContent('../../otel-collector-config/collector.aca.yaml')

resource storageAccount 'Microsoft.Storage/storageAccounts@2026-09-01' existing = {
  name: storageAccountName
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: '${namePrefix}-env'
  location: location
  properties: {
    vnetConfiguration: {
      infrastructureSubnetId: infrastructureSubnetId
      internal: false
    }
    appLogsConfiguration: {
      destination: 'azure-monitor'
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

// The stable Diagnostic Settings API only supports the legacy 'service' setting.
resource environmentDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'container-app-logs'
  scope: environment
  properties: {
    workspaceId: workspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        category: 'ContainerAppConsoleLogs'
        enabled: true
      }
      {
        category: 'ContainerAppSystemLogs'
        enabled: true
      }
    ]
  }
}

resource replayMount 'Microsoft.App/managedEnvironments/storages@2026-07-01' = {
  parent: environment
  name: 'replay'
  properties: {
    azureFile: {
      accessMode: 'ReadOnly'
      accountName: storageAccount.name
      accountKey: storageAccount.listKeys().keys[0].value
      shareName: fileShareName
    }
  }
}

resource replayStateMount 'Microsoft.App/managedEnvironments/storages@2026-07-01' = {
  parent: environment
  name: 'replay-state'
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountName: storageAccount.name
      accountKey: storageAccount.listKeys().keys[0].value
      shareName: fileShareName
    }
  }
}

resource collector 'Microsoft.App/containerApps@2026-07-01' = {
  name: '${namePrefix}-collector'
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
    }
    template: {
      containers: [
        {
          name: 'collector'
          image: collectorImage
          args: [
            '--config=env:COLLECTOR_CONFIG'
          ]
          env: [
            {
              name: 'COLLECTOR_CONFIG'
              value: collectorConfig
            }
            {
              name: 'TRACES_ENDPOINT'
              value: traceEndpoint
            }
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/'
                port: 13133
                scheme: 'HTTP'
              }
              initialDelaySeconds: 10
              periodSeconds: 10
              timeoutSeconds: 3
              failureThreshold: 3
            }
          ]
          volumeMounts: [
            {
              volumeName: 'replay'
              mountPath: '/file-exporter'
            }
            {
              volumeName: 'replay-state'
              mountPath: '/var/lib/otelcol'
            }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
      volumes: [
        {
          name: 'replay'
          storageType: 'AzureFile'
          storageName: replayMount.name
        }
        {
          name: 'replay-state'
          storageType: 'AzureFile'
          storageName: replayStateMount.name
          mountOptions: 'uid=10001,gid=10001,dir_mode=0700,file_mode=0600'
        }
      ]
    }
  }
}

output collectorAppName string = collector.name
output collectorPrincipalId string = collector.identity.principalId
