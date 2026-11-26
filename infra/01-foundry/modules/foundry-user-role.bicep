param accountName string
param currentUserPrincipalId string

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: accountName
}

var foundryUserRoleDefinitionId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  '53ca6127-db72-4b80-b1b0-d745d6d5456d'
)

resource deployingUserFoundryRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(account.id, currentUserPrincipalId, foundryUserRoleDefinitionId)
  scope: account
  properties: {
    roleDefinitionId: foundryUserRoleDefinitionId
    principalId: currentUserPrincipalId
    principalType: 'User'
  }
}
