param accountName string
param projectName string

resource account 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = {
  name: accountName
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-04-01-preview' existing = {
  parent: account
  name: projectName
}

output projectEndpoint string = project.properties.endpoints['AI Foundry API']
output modelEndpoint string = account.properties.endpoints['OpenAI Language Model Instance API']
