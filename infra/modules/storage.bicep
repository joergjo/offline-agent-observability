targetScope = 'resourceGroup'

param namePrefix string
param location string
param currentUserPrincipalId string

@description('Optional new Storage account name. Empty preserves the standalone/development naming scheme.')
@maxLength(24)
param storageAccountName string = ''

var shareName = 'replay'
var storageFileDataPrivilegedContributorRoleId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '69566ab7-960f-475b-8e7c-b3118f30c6bd'
)

resource storageAccount 'Microsoft.Storage/storageAccounts@2026-09-01' = {
  name: empty(storageAccountName) ? 'otr${uniqueString(resourceGroup().id, namePrefix)}' : storageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  tags: {
    SecurityControl: 'Ignore'
  }
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Allow'
    }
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

output storageAccountName string = storageAccount.name
output fileShareName string = share.name
