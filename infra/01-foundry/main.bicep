targetScope = 'resourceGroup'

@description('Common resource name prefix: 2-22 lowercase letters, digits and nonconsecutive hyphens; start with a letter and end with a letter or digit. Storage removes hyphens and takes at most 17 prefix characters.')
@minLength(2)
@maxLength(22)
param namePrefix string

@description('Stable naming seed for the Foundry resources. Keep unchanged on redeployment; changing it creates new resource names.')
@minLength(1)
param deploymentSeed string = 'v1'

@description('First Foundry project name, independent of namePrefix and without a uniqueness suffix.')
param firstProjectName string = 'offline-agents'
param projectDescription string = 'Offline agent telemetry replay'
param displayName string = firstProjectName

param modelName string = 'gpt-5.2'
param modelFormat string = 'OpenAI'
param modelVersion string = '2025-12-11'
param modelSkuName string = 'GlobalStandard'
// GlobalStandard capacity is in units of 1,000 tokens per minute: 250 = 250,000 TPM.
param modelCapacity int = 250

@description('Optional existing AI Search service ARM resource ID.')
param aiSearchResourceId string = ''
@description('Optional existing Foundry agent Storage account ARM resource ID; separate from collector Azure Files.')
param azureStorageAccountResourceId string = ''
@description('Optional existing Cosmos DB account ARM resource ID.')
param azureCosmosDBAccountResourceId string = ''

param projectCapHost string = 'caphostproj'
param accountCapHost string = 'caphostacc'

@description('Foundry and monitoring region. Allowed regions match the pinned sample; normally use the resource group location.')
@allowed([
  'australiaeast'
  'canadaeast'
  'eastus'
  'eastus2'
  'francecentral'
  'japaneast'
  'koreacentral'
  'norwayeast'
  'polandcentral'
  'southindia'
  'swedencentral'
  'switzerlandnorth'
  'uaenorth'
  'uksouth'
  'westus'
  'westus2'
  'westus3'
  'westeurope'
  'southeastasia'
  'brazilsouth'
  'germanywestcentral'
  'italynorth'
  'southafricanorth'
  'southcentralus'
])
param location string

module foundry './vendor/standard-agent-setup/main.bicep' = {
  name: '${namePrefix}-foundry'
  params: {
    location: location
    namePrefix: namePrefix
    firstProjectName: firstProjectName
    projectDescription: projectDescription
    displayName: displayName
    modelName: modelName
    modelFormat: modelFormat
    modelVersion: modelVersion
    modelSkuName: modelSkuName
    modelCapacity: modelCapacity
    aiSearchResourceId: aiSearchResourceId
    azureStorageAccountResourceId: azureStorageAccountResourceId
    azureCosmosDBAccountResourceId: azureCosmosDBAccountResourceId
    projectCapHost: projectCapHost
    accountCapHost: accountCapHost
    deploymentTimestamp: deploymentSeed
    deployApplicationInsights: false
  }
}

module deployingUserRole './modules/foundry-user-role.bicep' = {
  name: '${namePrefix}-foundry-user-role'
  params: {
    accountName: foundry.outputs.accountName
    currentUserPrincipalId: deployer().objectId
  }
}

module monitor '../modules/monitor.bicep' = {
  name: '${namePrefix}-foundry-monitor'
  params: {
    namePrefix: '${namePrefix}-foundry'
    location: location
  }
}

module connection './modules/app-insights-connection.bicep' = {
  name: '${namePrefix}-foundry-appinsights'
  params: {
    accountName: foundry.outputs.accountName
    appInsightsName: monitor.outputs.applicationInsightsName
  }
}

module projectFoundryRole './modules/project-foundry-role.bicep' = {
  name: '${namePrefix}-foundry-project-role'
  params: {
    accountName: foundry.outputs.accountName
    projectPrincipalId: foundry.outputs.projectPrincipalId
  }
}

module telemetryReadRoles './vendor/standard-agent-setup/modules-standard/application-insights-role-assignment.bicep' = {
  name: '${namePrefix}-foundry-telemetry-roles'
  params: {
    appInsightsName: monitor.outputs.applicationInsightsName
    projectPrincipalId: foundry.outputs.projectPrincipalId
  }
}

module endpoints './modules/foundry-endpoints.bicep' = {
  name: '${namePrefix}-foundry-endpoints'
  params: {
    accountName: foundry.outputs.accountName
    projectName: firstProjectName
  }
}

output foundryAccountName string = foundry.outputs.accountName
output foundryAccountResourceId string = foundry.outputs.accountId
output foundryProjectResourceId string = foundry.outputs.projectId
output foundryProjectName string = firstProjectName
output foundryProjectEndpoint string = endpoints.outputs.projectEndpoint
@description('Azure OpenAI base endpoint; append openai/v1/ for the OpenAI v1 API.')
output foundryModelEndpoint string = endpoints.outputs.modelEndpoint
output foundryModelDeploymentName string = modelName
output foundryModelVersion string = modelVersion
output applicationInsightsName string = monitor.outputs.applicationInsightsName
output applicationInsightsResourceId string = monitor.outputs.applicationInsightsResourceId
output azureMonitorWorkspaceResourceId string = monitor.outputs.azureMonitorWorkspaceResourceId
output applicationInsightsLogAnalyticsWorkspaceName string = monitor.outputs.workspaceName
output applicationInsightsLogAnalyticsWorkspaceResourceId string = monitor.outputs.workspaceId
output traceEndpoint string = monitor.outputs.traceEndpoint
output dataCollectionRuleResourceId string = monitor.outputs.dataCollectionRuleResourceId
output collectorNamePrefix string = namePrefix
output collectorStorageAccountName string = foundry.outputs.collectorStorageAccountName
