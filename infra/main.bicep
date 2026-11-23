targetScope = 'resourceGroup'

@description('Lowercase resource name prefix: start with a letter, end with a letter or digit, and use only letters, digits and nonconsecutive hyphens.')
@minLength(2)
@maxLength(22)
param namePrefix string

var location = resourceGroup().location
var currentUserPrincipalId = deployer().objectId
var storageFileDataPrivilegedContributorRoleId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '69566ab7-960f-475b-8e7c-b3118f30c6bd'
)

var shareName = 'replay'
var collectorImage = 'otel/opentelemetry-collector-contrib:0.165.0@sha256:e40d61f10c9a617cca1ffd1be4d7e2b3a4b0f0001798ff07e58cabe82e618cea'
var collectorConfig = loadTextContent('../config/collector.aca.yaml')

module monitor './monitor.bicep' = {
  name: '${namePrefix}-monitor'
  params: {
    namePrefix: namePrefix
    location: location
  }
}

resource storageAccount 'Microsoft.Storage/storageAccounts@2026-09-01' = {
  name: 'otr${uniqueString(resourceGroup().id, namePrefix)}'
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource currentUserStorageFileRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storageAccount.id, currentUserPrincipalId, storageFileDataPrivilegedContributorRoleId)
  scope: storageAccount
  properties: {
    roleDefinitionId: storageFileDataPrivilegedContributorRoleId
    principalId: currentUserPrincipalId
    principalType: 'User'
  }
}

resource fileService 'Microsoft.Storage/storageAccounts/fileServices@2026-09-01' = {
  parent: storageAccount
  name: 'default'
}

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2026-09-01' = {
  parent: fileService
  name: shareName
  properties: {
    enabledProtocols: 'SMB'
  }
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: '${namePrefix}-env'
  location: location
  properties: {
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
    workspaceId: monitor.outputs.workspaceId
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
      shareName: share.name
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
      shareName: share.name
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
              value: monitor.outputs.traceEndpoint
            }
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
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
output storageAccountName string = storageAccount.name
output fileShareName string = share.name
output logAnalyticsWorkspaceName string = monitor.outputs.workspaceName
output applicationInsightsName string = monitor.outputs.applicationInsightsName
output dataCollectionRuleResourceId string = monitor.outputs.dataCollectionRuleResourceId
output traceEndpoint string = monitor.outputs.traceEndpoint
